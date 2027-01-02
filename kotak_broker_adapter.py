"""
Unified Broker Adapter & Execution Engine for Kotak Neo API & Paper Trading.
Implements:
- Direct high-speed order placement, modification, and cancellation via Kotak Neo.
- Standardized orderbook, positions, margin, and tradebook polling.
- Real-time option chain & expiries via Kotak Neo SDK.
- High-fidelity Paper Trading engine for risk-free strategy verification.
"""

import time
import json
import logging
import threading
import io
import os
import gzip
import re
import uuid
import math
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple
from pathlib import Path
import functools

import config
import kotak_auth
import concurrent.futures

_ORDER_THREAD_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=64, thread_name_prefix="KotakFastOrder")


class _KotakOrderRateLimiter:
    """Thread-safe token-bucket rate limiter for Kotak Neo order mutations (place/modify/cancel).
    Allows a burst of up to 16 simultaneous order slices (0ms wait for 200-lot multi-slice legs)
    while pacing sustained traffic at 15 req/s to prevent Kotak 429 / HTTP/2 GOAWAY drops.
    """
    def __init__(self, rate_per_sec: float = 15.0, burst_capacity: float = 16.0):
        self._lock = threading.Lock()
        self._rate = float(rate_per_sec)
        self._capacity = float(burst_capacity)
        self._tokens = float(burst_capacity)
        self._last_refill = time.monotonic()
        self._backoff_until = 0.0

    def acquire(self) -> None:
        while True:
            wait_s = 0.0
            with self._lock:
                now = time.monotonic()
                if now < self._backoff_until:
                    wait_s = self._backoff_until - now
                else:
                    elapsed = max(0.0, now - self._last_refill)
                    if elapsed > 0:
                        self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                        self._last_refill = now
                    if self._tokens >= 1.0:
                        self._tokens -= 1.0
                        return
                    wait_s = (1.0 - self._tokens) / self._rate
            if wait_s > 0:
                time.sleep(min(wait_s, 2.0))

    def backoff(self, pause_sec: float = 0.6) -> None:
        with self._lock:
            target = time.monotonic() + max(0.2, float(pause_sec))
            if target > self._backoff_until:
                self._backoff_until = target
            self._tokens = 0.0


_KOTAK_ORDER_LIMITER = _KotakOrderRateLimiter(rate_per_sec=15.0, burst_capacity=16.0)
_TAG_SEQ = 0
_TAG_LOCK = threading.Lock()
_IST_TZ = datetime.timezone(datetime.timedelta(hours=5, minutes=30)) if hasattr(datetime, "timezone") else None


def _now_ist_ms_str() -> str:
    """Returns current IST timestamp with millisecond precision (HH:MM:SS.mmm)."""
    from datetime import timezone, timedelta
    ist = timezone(timedelta(hours=5, minutes=30))
    dt = datetime.now(ist)
    return f"{dt.strftime('%H:%M:%S')}.{dt.microsecond // 1000:03d}"


def _format_fill_ts_ms(raw_ts: Any) -> str:
    """Ensure fill timestamps consistently carry HH:MM:SS.mmm millisecond precision."""
    now_ms = _now_ist_ms_str()
    s = str(raw_ts or "").strip()
    if not s:
        return now_ms
    m_full = re.search(r"(\d{2}:\d{2}:\d{2}\.\d{3})", s)
    if m_full:
        return m_full.group(1)
    m_hms = re.search(r"(\d{1,2}:\d{2}:\d{2})", s)
    if m_hms:
        hms = m_hms.group(1)
        if len(hms.split(":")[0]) == 1:
            hms = "0" + hms
        # Only use current ms suffix when HH:MM:SS matches current wall-clock second (live fill);
        # otherwise use .000 so historical fills don't borrow unrelated ms.
        if hms == now_ms[:8]:
            return now_ms
        return f"{hms}.000"
    return now_ms


def _next_unique_tag(tag_prefix: str) -> str:
    """Thread-safe, lock-free-speed unique tag generator (<1us) to prevent Kotak Issue #30 collisions."""
    global _TAG_SEQ
    clean_prefix = re.sub(r'[^a-zA-Z0-9]', '', str(tag_prefix))[:5] or "algo"
    with _TAG_LOCK:
        _TAG_SEQ = (_TAG_SEQ + 1) % 1000
        seq = _TAG_SEQ
    epoch_sub = int(time.time() * 1000) % 1000000
    return f"{clean_prefix}{epoch_sub:06d}{seq:03d}"

KOTAK_AUTH_ERROR_PATTERNS = kotak_auth.KOTAK_AUTH_ERROR_PATTERNS

logger = logging.getLogger("kotak_broker_adapter")
logger.setLevel(logging.INFO)

MONTH_CODE_MAP = {
    "01": "1", "JAN": "1",
    "02": "2", "FEB": "2",
    "03": "3", "MAR": "3",
    "04": "4", "APR": "4",
    "05": "5", "MAY": "5",
    "06": "6", "JUN": "6",
    "07": "7", "JUL": "7",
    "08": "8", "AUG": "8",
    "09": "9", "SEP": "9",
    "10": "O", "OCT": "O",
    "11": "N", "NOV": "N",
    "12": "D", "DEC": "D",
}

_KOTAK_TOKEN_MAP: Dict[str, str] = {}
_KOTAK_SYM_TO_TOKEN: Dict[str, str] = {}
_KOTAK_DISPLAY_MAP: Dict[str, str] = {}
_KOTAK_FREEZE_MAP: Dict[str, int] = {}
_KOTAK_LOT_MAP: Dict[str, int] = {}
_MAP_LOCK = threading.Lock()
_MAP_LOADED = False


def _is_kotak_disconnected() -> bool:
    """Helper checking if trader has disconnected Kotak Neo live connection in Settings.
    Under NO circumstances will orders, modifications, or cancellations be transmitted when True."""
    try:
        from straddle_engine import get_straddle_manager
        mgr = get_straddle_manager()
        if mgr and not mgr.is_broker_connected():
            return True
    except Exception:
        pass
    return False


def _normalize_kotak_freeze_qty(raw_frz: int, lot_size: int = 0, segment: str = "NSE_FO") -> int:
    """Normalize NSE lFreezeQty strict '>' thresholds (e.g. 1801 -> 1800, 601 -> 600)."""
    rf = int(raw_frz or 0)
    lr = int(lot_size or 0)
    if str(segment or "").upper() == "NSE_FO" and rf > 100 and (rf % 10 == 1 or (lr > 0 and (rf % lr) == 1)):
        return rf - 1
    return rf


def _init_kotak_symbol_maps():
    """Initializes high-speed token and symbol resolution cache."""
    global _KOTAK_TOKEN_MAP, _KOTAK_DISPLAY_MAP, _MAP_LOADED
    with _MAP_LOCK:
        if _MAP_LOADED and len(_KOTAK_TOKEN_MAP) > 1000:
            return

        # 1. Populate from local instruments.json.gz (Immediate availability)
        try:
            inst_path = getattr(config, "DATA_DIR", Path("data")) / "instruments.json.gz"
            if not inst_path.exists():
                inst_path = Path("data/instruments.json.gz")
            if inst_path.exists():
                with gzip.open(inst_path, "rt", encoding="utf-8") as f:
                    data = json.load(f)
                    for r in data:
                        seg = r.get("segment")
                        if seg in ("NSE_FO", "BSE_FO", "MCX_FO", "NSE_COM") and r.get("exchange_token"):
                            tok = str(r["exchange_token"]).strip()
                            tsym = str(r.get("trading_symbol", "")).strip()
                            ikey_r = str(r.get("instrument_key") or f"{seg}|{tok}").strip()
                            lot_r = int(r.get("lot_size") or 0)
                            raw_frz = int(float(r.get("freeze_quantity") or 0))
                            if lot_r > 0:
                                _KOTAK_LOT_MAP[ikey_r] = lot_r
                                if tsym:
                                    _KOTAK_LOT_MAP[tsym.upper()] = lot_r
                            if raw_frz > 0 and raw_frz < 90000000:
                                eff_frz = _normalize_kotak_freeze_qty(raw_frz, lot_r, seg)
                                if eff_frz > 0:
                                    _KOTAK_FREEZE_MAP[ikey_r] = eff_frz
                                    if tsym:
                                        _KOTAK_FREEZE_MAP[tsym.upper()] = eff_frz
                            if r.get("kotak_trading_symbol"):
                                canon = str(r["kotak_trading_symbol"]).strip()
                                _KOTAK_TOKEN_MAP[tok] = canon
                                _KOTAK_DISPLAY_MAP[tsym.upper()] = canon
                                _KOTAK_DISPLAY_MAP[tsym.upper().replace(" ", "")] = canon
                                _KOTAK_DISPLAY_MAP[canon.upper()] = canon
                                if lot_r > 0:
                                    _KOTAK_LOT_MAP[canon.upper()] = lot_r
                                if raw_frz > 0 and raw_frz < 90000000 and eff_frz > 0:
                                    _KOTAK_FREEZE_MAP[canon.upper()] = eff_frz
                                continue
                            parts = tsym.split()
                            if len(parts) >= 6:
                                und = parts[0].upper()
                                strike = parts[1]
                                opt_type = parts[2].upper()
                                day = parts[3].zfill(2)
                                month = parts[4].upper()
                                year = parts[5][-2:]
                                if seg == "MCX_FO" or any(c in und for c in ("CRUDE", "NATURAL", "NATGAS", "GOLD", "SILVER", "COPPER")):
                                    canon = f"{und}{day}{month}{year}{strike}{opt_type}"
                                else:
                                    is_w = bool(r.get("weekly", True))
                                    if is_w:
                                        canon = f"{und}{year}{MONTH_CODE_MAP.get(month, month[:1])}{day}{strike}{opt_type}"
                                    else:
                                        canon = f"{und}{year}{month}{strike}{opt_type}"
                                _KOTAK_TOKEN_MAP[tok] = canon
                                _KOTAK_DISPLAY_MAP[tsym.upper()] = canon
                                _KOTAK_DISPLAY_MAP[tsym.upper().replace(" ", "")] = canon
                            elif len(parts) >= 4 and parts[1].upper() == "FUT":
                                # Futures contract e.g. CRUDEOIL FUT 19 NOV 26
                                und = parts[0].upper()
                                day = parts[2].zfill(2) if len(parts) >= 5 else ""
                                month = parts[3].upper() if len(parts) >= 5 else parts[2].upper()
                                year = parts[4][-2:] if len(parts) >= 5 else parts[3][-2:]
                                if seg == "MCX_FO" or any(c in und for c in ("CRUDE", "NATURAL", "NATGAS", "GOLD", "SILVER", "COPPER")):
                                    canon = f"{und}{day}{month}{year}FUT"
                                else:
                                    canon = f"{und}{year}{month}FUT"
                                _KOTAK_TOKEN_MAP[tok] = canon
                                _KOTAK_DISPLAY_MAP[tsym.upper()] = canon
                                _KOTAK_DISPLAY_MAP[tsym.upper().replace(" ", "")] = canon
        except Exception as e:
            logger.warning(f"[Kotak Adapter] Note indexing instruments.json.gz: {e}")

        # 2. Enrich from Kotak Neo Scrip Master CSV if cached (NSE, BSE, MCX, NSE_COM)
        try:
            import neo_api_client.utils.scrip_cache as sc
            import pandas as pd
            for seg in ("nse_fo", "bse_fo", "mcx_fo", "nse_com"):
                try:
                    csv_bytes = sc.read_csv(seg)
                    if csv_bytes:
                        df = pd.read_csv(io.BytesIO(csv_bytes), usecols=["pSymbol", "pTrdSymbol"])
                        for _, row in df.iterrows():
                            tok = str(row["pSymbol"]).strip()
                            trd = str(row["pTrdSymbol"]).strip()
                            _KOTAK_TOKEN_MAP[tok] = trd
                            _KOTAK_SYM_TO_TOKEN[trd.upper()] = tok
                            _KOTAK_DISPLAY_MAP[trd.upper()] = trd
                            _KOTAK_DISPLAY_MAP[trd.upper().replace(" ", "")] = trd
                except Exception as e_seg:
                    logger.debug(f"[Kotak Adapter] Note reading {seg} cache: {e_seg}")
        except Exception as e:
            logger.debug(f"[Kotak Adapter] Note loading scrip cache: {e}")

        _MAP_LOADED = True
        logger.info(f"[Kotak Adapter] Initialized symbol resolution cache with {len(_KOTAK_TOKEN_MAP)} tokens.")


@functools.lru_cache(maxsize=4096)
def _resolve_kotak_trading_symbol(symbol: str, instrument_key: str = "") -> str:
    """
    Translates any input symbol (human display string, token, or Upstox format)
    into Kotak Neo's exact canonical exchange trading symbol format (e.g. NIFTY26O1922600CE).
    """
    if not _MAP_LOADED:
        _init_kotak_symbol_maps()

    # Priority 1: Match by token in instrument_key
    tok = str(instrument_key or "").split("|")[-1].strip()
    if tok and tok in _KOTAK_TOKEN_MAP:
        return _KOTAK_TOKEN_MAP[tok]

    # Priority 2: Direct lookup in display map
    clean_sym = str(symbol or "").strip().upper()
    if clean_sym in _KOTAK_DISPLAY_MAP:
        return _KOTAK_DISPLAY_MAP[clean_sym]

    # Priority 3: Check if already in canonical format (no spaces, e.g. NIFTY26O1922600CE)
    no_space = clean_sym.replace(" ", "")
    if no_space in _KOTAK_DISPLAY_MAP:
        return _KOTAK_DISPLAY_MAP[no_space]
    if bool(re.match(r"^[A-Z]+[0-9]{2}[A-Z0-9]+$", no_space)):
        return no_space

    # Priority 4: Algorithmic transformation of space-separated display string
    # e.g. "NIFTY 22600 CE 19 OCT 26" -> "NIFTY26O1922600CE"
    # e.g. "GOLD 138500 CE 27 NOV 26" -> "GOLD27NOV26138500CE"
    parts = clean_sym.split()
    if len(parts) >= 6:
        und = parts[0].upper()
        if parts[1].replace(".", "", 1).isdigit() and parts[2].upper() in ("CE", "PE"):
            strike = parts[1]
            opt_type = parts[2].upper()
            day = parts[3].zfill(2)
            month = parts[4].upper()
            year = parts[5][-2:]
        elif parts[-1].upper() in ("CE", "PE"):
            day = parts[1].zfill(2)
            month = parts[2].upper()
            year = parts[3][-2:]
            strike = parts[4]
            opt_type = parts[5].upper()
        else:
            strike = parts[1]
            opt_type = parts[2].upper()
            day = parts[3].zfill(2)
            month = parts[4].upper()
            year = parts[5][-2:]

        is_comm = any(c in und for c in ("CRUDE", "NATURAL", "NATGAS", "GOLD", "SILVER", "COPPER"))
        if is_comm or "MCX" in str(instrument_key).upper():
            return f"{und}{day}{month}{year}{strike}{opt_type}"
        else:
            m_code = MONTH_CODE_MAP.get(month, month[:1])
            return f"{und}{year}{m_code}{day}{strike}{opt_type}"

    return no_space


def _is_option_contract_symbol(symbol: str = "", instrument_key: str = "") -> bool:
    """Detect whether a symbol/instrument_key represents an Option (CE/PE) rather than Futures."""
    s_u = str(symbol or "").strip().upper()
    if not s_u:
        return False
    # Check space-separated tokens (e.g. "CRUDEOILM 8150 CE 16 DEC 2026") or compact suffixes ("...CE", "...PE")
    tokens = s_u.split()
    if any(t in ("CE", "PE", "CALL", "PUT") for t in tokens):
        return True
    if re.search(r"\d+(?:CE|PE)$", s_u):
        return True
    return False


def get_tick_size_for_symbol(symbol: str = "", instrument_key: str = "") -> float:
    s = f"{symbol} {instrument_key}".upper()
    is_opt = _is_option_contract_symbol(symbol, instrument_key)
    tick_map = getattr(config, "OPTION_TICK_SIZES", {}) if is_opt else getattr(config, "TICK_SIZES", {})
    fallback_map = getattr(config, "TICK_SIZES", {})
    if "NSE_COM" in s or "CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or "CRUDEOIL_NSE" in s or "CRUDEOILNSE" in s:
        is_mini_nse = ("CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or ("CRUDEOILM" in s and "NSE_COM" in s))
        key_nse = "CRUDEOILM_NSE" if is_mini_nse else "CRUDEOIL_NSE"
        default_nse_com = 0.05 if is_opt else 1.00
        return float(tick_map.get(key_nse, fallback_map.get(key_nse, default_nse_com)))
    for comm, ts in sorted(tick_map.items(), key=lambda x: len(x[0]), reverse=True):
        if comm in s:
            return float(ts)
    for comm, ts in sorted(fallback_map.items(), key=lambda x: len(x[0]), reverse=True):
        if comm in s:
            return float(ts)
    return 0.05


def get_lot_size_for_symbol(symbol: str = "", instrument_key: str = "") -> int:
    if not _MAP_LOADED:
        _init_kotak_symbol_maps()
    ik = str(instrument_key or "").strip()
    sym_u = str(symbol or "").strip().upper()
    for k in (ik, sym_u):
        if k and k in _KOTAK_LOT_MAP and _KOTAK_LOT_MAP[k] > 0:
            return _KOTAK_LOT_MAP[k]
    s = f"{symbol} {instrument_key}".upper()
    if "NSE_COM" in s or "CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or "CRUDEOIL_NSE" in s or "CRUDEOILNSE" in s:
        is_mini_nse = ("CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or ("CRUDEOILM" in s and "NSE_COM" in s))
        key_nse = "CRUDEOILM_NSE" if is_mini_nse else "CRUDEOIL_NSE"
        return getattr(config, "DEFAULT_LOT_SIZES", {}).get(key_nse, 1)
    for und, ls in sorted(getattr(config, "DEFAULT_LOT_SIZES", {}).items(), key=lambda x: len(x[0]), reverse=True):
        if und in s:
            return ls
    return 65 if "NIFTY" in s else 15


def get_freeze_limit_lots_for_symbol(symbol: str = "", instrument_key: str = "", underlying: str = "") -> int:
    if not _MAP_LOADED:
        _init_kotak_symbol_maps()
    ik = str(instrument_key or "").strip()
    sym_u = str(symbol or "").strip().upper()
    lot_sz = get_lot_size_for_symbol(symbol or underlying, instrument_key)
    for k in (ik, sym_u):
        if k and k in _KOTAK_FREEZE_MAP and _KOTAK_FREEZE_MAP[k] > 0 and lot_sz > 0:
            dyn_lots = _KOTAK_FREEZE_MAP[k] // lot_sz
            if dyn_lots > 0:
                return dyn_lots
    s = f"{symbol} {instrument_key} {underlying}".upper()
    if "NSE_COM" in s or "CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or "CRUDEOIL_NSE" in s or "CRUDEOILNSE" in s:
        is_mini_nse = ("CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or ("CRUDEOILM" in s and "NSE_COM" in s))
        key_nse = "CRUDEOILM_NSE" if is_mini_nse else "CRUDEOIL_NSE"
        return getattr(config, "FREEZE_LIMIT_LOTS", {}).get(key_nse, 1000 if is_mini_nse else 100)
    for und, fl_lots in sorted(getattr(config, "FREEZE_LIMIT_LOTS", {}).items(), key=lambda x: len(x[0]), reverse=True):
        if und in s:
            return fl_lots
    if underlying:
        norm_u = config.normalize_underlying_key(underlying)
        is_fut = "FUT" in sym_u and not _is_option_contract_symbol(symbol, instrument_key)
        if is_fut and norm_u in getattr(config, "FUTURES_FREEZE_LIMIT_LOTS", {}):
            return int(config.FUTURES_FREEZE_LIMIT_LOTS[norm_u])
        if norm_u in getattr(config, "FREEZE_LIMIT_LOTS", {}):
            return int(config.FREEZE_LIMIT_LOTS[norm_u])
    return 27 if "NIFTY" in s else 20


def get_freeze_limit_for_symbol(symbol: str = "", instrument_key: str = "") -> int:
    fl_lots = get_freeze_limit_lots_for_symbol(symbol, instrument_key)
    lot_size = get_lot_size_for_symbol(symbol, instrument_key)
    return fl_lots * lot_size


def get_exchange_segment_for_symbol(symbol: str = "", instrument_key: str = "") -> str:
    s = f"{symbol} {instrument_key}".upper()
    if "NSE_COM" in s or "CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or "CRUDEOIL_NSE" in s or "CRUDEOILNSE" in s:
        return "nse_com"
    if "NSE_CM" in s or (symbol and str(symbol).upper().strip().endswith(("-EQ", "-BE", "-BL", "-BZ", "-SM", "-ST"))):
        return "nse_cm"
    if "BSE_CM" in s:
        return "bse_cm"
    if any(m in s for m in ("MCX", "CRUDEOIL", "NATURALGAS", "NATGAS", "GOLD", "SILVER", "COPPER")):
        return "mcx_fo"
    if any(b in s for b in ("BSE", "SENSEX", "BANKEX")):
        return "bse_fo"
    return "nse_fo"


def round_to_tick(price: float, tick_size: float = 0.05, symbol: str = "", instrument_key: str = "") -> float:
    """Enforce exchange-mandated price tick multiples (0.05 for NSE/BSE, 0.10/1.00 for MCX)."""
    if not price or float(price) <= 0:
        return 0.0
    ts = tick_size
    if symbol or instrument_key:
        ts = get_tick_size_for_symbol(symbol, instrument_key)
    return round(round(float(price) / ts) * ts, 2)


class BaseBrokerAdapter:
    """Abstract interface for broker order execution and market depth."""

    def __init__(self, name: str = "BaseBroker"):
        self.name = name

    def get_status(self) -> Dict[str, Any]:
        return {"name": self.name, "connected": True, "mode": "BASE"}

    def place_order(
        self,
        symbol: str,
        instrument_key: str,
        transaction_type: str,
        quantity: int,
        product: str = "MIS",
        order_type: str = "LIMIT",
        price: float = 0.0,
        trigger_price: float = 0.0,
        tag: str = "straddle_algo",
        mkt_max_buffer_inr: Optional[float] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def modify_order(
        self,
        order_id: str,
        quantity: Optional[int] = None,
        price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        order_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def cancel_order(self, order_id: str) -> Dict[str, Any]:
        raise NotImplementedError

    def get_order_status(self, order_id: str) -> Dict[str, Any]:
        return {"status": "UNKNOWN", "order_id": order_id}

    def get_order_book(self, force: bool = False) -> List[Dict[str, Any]]:
        return []

    def get_trades(self) -> List[Dict[str, Any]]:
        return []

    def get_positions(self, force: bool = False) -> List[Dict[str, Any]]:
        return []

    def get_funds(self) -> Dict[str, Any]:
        return {"available_margin": 0.0, "used_margin": 0.0, "net_cash": 0.0}

    def get_historical_candles(
        self,
        instrument_key: str,
        interval: str = "1min",
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return []

    def get_live_quotes(self, instrument_tokens: List[str]) -> Dict[str, Any]:
        quotes = {}
        now_ts = time.time()
        import straddle_engine
        for tok in instrument_tokens:
            raw_tok = str(tok).strip()
            if not raw_tok:
                continue
            if raw_tok in _LIVE_ADAPTER._quotes_cache:
                quotes[raw_tok] = _LIVE_ADAPTER._quotes_cache[raw_tok]
                continue
            clean_sym = raw_tok.split("|")[-1].strip().upper()
            if clean_sym in straddle_engine._SPOT_CACHE and straddle_engine._SPOT_CACHE[clean_sym] > 0:
                p = straddle_engine._SPOT_CACHE[clean_sym]
                quotes[raw_tok] = {"ltp": p, "bid": p, "ask": p, "oi": 0, "volume": 0}
                continue
            if clean_sym in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"):
                try:
                    p = straddle_engine._fetch_live_index_spot_network(clean_sym)
                    if p > 0:
                        quotes[raw_tok] = {"ltp": p, "bid": p, "ask": p, "oi": 0, "volume": 0}
                except Exception:
                    pass
        return quotes

    def wait_for_order_fill(
        self,
        order_id: str,
        timeout_sec: float = 15.0,
        poll_interval_sec: float = 0.1,
    ) -> Dict[str, Any]:
        """Wait until an order is confirmed filled by broker exchange."""
        return {"filled": True, "status": "COMPLETE", "order_id": str(order_id)}

    def get_margin_required(
        self,
        symbol: str,
        instrument_key: str,
        transaction_type: str,
        quantity: int,
        product: str = "NRML",
        order_type: str = "MKT",
        price: float = 0.0,
        trigger_price: float = 0.0,
    ) -> Dict[str, Any]:
        """Query broker API for exact margin required for this order."""
        return {"success": False, "margin_required": 0.0}


class KotakNeoBrokerAdapter(BaseBrokerAdapter):
    """
    Direct High-Speed Kotak Neo F&O Broker Adapter.
    Translates algorithmic orders into Kotak Securities Trade API calls.
    """

    def __init__(self):
        super().__init__(name="Kotak Neo")
        self._lock = threading.Lock()
        self._quotes_cache: Dict[str, Dict[str, Any]] = {}
        self._quotes_cache_ts: Dict[str, float] = {}
        self._funds_cache: Dict[str, Any] = {}
        self._funds_cache_ts: float = 0.0
        self._positions_cache: List[Dict[str, Any]] = []
        self._positions_cache_ts: float = 0.0
        self._order_book_cache: List[Dict[str, Any]] = []
        self._order_book_cache_ts: float = 0.0
        self._order_book_lock = threading.Lock()
        self._order_book_rl_until: float = 0.0
        self._hist_rl_until: float = 0.0
        self._last_429_ts: float = 0.0
        self._ws_order_updates: Dict[str, Dict[str, Any]] = {}
        self._ws_order_events: Dict[str, threading.Event] = {}
        self._ws_order_feed_lock = threading.Lock()
        self._ws_order_feed_started: bool = False
        self._ws_order_feed_thread: Optional[threading.Thread] = None
        _init_kotak_symbol_maps()

    def _get_client(self, allow_force: bool = True):
        c = kotak_auth.get_authenticated_client(force=False)
        if (c is None or not kotak_auth.is_client_trading_ready(c)) and allow_force:
            c = kotak_auth.get_authenticated_client(force=True)
        if c is not None and kotak_auth.is_client_trading_ready(c):
            self._ensure_order_feed_started(c)
        return c

    def _ensure_order_feed_started(self, client=None):
        """Start a singleton background asyncio daemon listening to Kotak OrderFeedWebSocket for <5ms fill notifications."""
        if getattr(self, "_ws_order_feed_started", False):
            t = getattr(self, "_ws_order_feed_thread", None)
            if t is not None and t.is_alive():
                return
        with self._ws_order_feed_lock:
            t = getattr(self, "_ws_order_feed_thread", None)
            if getattr(self, "_ws_order_feed_started", False) and t is not None and t.is_alive():
                return
            cli = client or kotak_auth.get_authenticated_client(force=False)
            if cli is None or not kotak_auth.is_client_trading_ready(cli) or not hasattr(cli, "create_order_feed"):
                return
            self._ws_order_feed_started = True

            def _order_feed_runner():
                import asyncio
                backoff = 1.0
                while True:
                    try:
                        cur_cli = kotak_auth.get_authenticated_client(force=False)
                        if cur_cli is None or not kotak_auth.is_client_trading_ready(cur_cli):
                            time.sleep(2.0)
                            continue

                        async def _consume():
                            async with cur_cli.create_order_feed(reconnect_delay=2.0, max_reconnect_attempts=50) as feed:
                                async for msg in feed:
                                    try:
                                        msg_type = getattr(msg, "type", None) or (msg.get("type") if isinstance(msg, dict) else None)
                                        if msg_type and str(msg_type).lower() not in ("order", "orderupdate"):
                                            continue
                                        data_obj = getattr(msg, "data", None) or (msg.get("data") if isinstance(msg, dict) else msg)
                                        if data_obj is None:
                                            continue
                                        if isinstance(data_obj, dict):
                                            oid = str(data_obj.get("nOrdNo") or data_obj.get("order_id") or "").strip()
                                            ord_st = str(data_obj.get("ordSt") or data_obj.get("order_status") or "").strip()
                                            avg_prc = float(data_obj.get("avgPrc") or data_obj.get("average_price") or data_obj.get("prc") or 0.0)
                                            fld_qty = int(data_obj.get("fldQty") or data_obj.get("filled_quantity") or data_obj.get("qty") or 0)
                                            rej_rsn = str(data_obj.get("rejRsn") or data_obj.get("rejection_reason") or "").strip()
                                            fill_tm = str(data_obj.get("exchTm") or data_obj.get("ordDtTm") or "").strip()
                                        else:
                                            oid = str(getattr(data_obj, "order_id", None) or getattr(data_obj, "nOrdNo", None) or "").strip()
                                            ord_st = str(getattr(data_obj, "order_status", None) or getattr(data_obj, "ordSt", None) or "").strip()
                                            avg_prc = float(getattr(data_obj, "average_price", None) or getattr(data_obj, "avgPrc", None) or getattr(data_obj, "price", None) or 0.0)
                                            fld_qty = int(getattr(data_obj, "filled_quantity", None) or getattr(data_obj, "fldQty", None) or getattr(data_obj, "quantity", None) or 0)
                                            rej_rsn = str(getattr(data_obj, "rejRsn", None) or getattr(data_obj, "rejection_reason", None) or "").strip()
                                            fill_tm = str(getattr(data_obj, "exchTm", None) or getattr(data_obj, "ordDtTm", None) or "").strip()
                                        if not oid:
                                            continue
                                        with self._ws_order_feed_lock:
                                            self._ws_order_updates[oid] = {
                                                "status": ord_st,
                                                "avg_price": avg_prc,
                                                "filled_quantity": fld_qty,
                                                "rej_reason": rej_rsn,
                                                "exchange_filled_time": fill_tm or _now_ist_ms_str(),
                                                "ts": time.time(),
                                            }
                                            if len(self._ws_order_updates) > 1000:
                                                # Trim oldest entries
                                                oldest = sorted(self._ws_order_updates.items(), key=lambda kv: kv[1].get("ts", 0))[:200]
                                                for ok, _ in oldest:
                                                    self._ws_order_updates.pop(ok, None)
                                            ev = self._ws_order_events.get(oid)
                                            if ev is not None:
                                                ev.set()
                                    except Exception:
                                        continue

                        t_ws_start = time.time()
                        asyncio.run(_consume())
                        if (time.time() - t_ws_start) < 2.0:
                            backoff = min(30.0, max(5.0, backoff * 1.5))
                            time.sleep(backoff)
                        else:
                            backoff = 2.0
                    except Exception as e_of:
                        logger.debug(f"[Kotak OrderFeed WS] reconnect loop notice: {e_of}")
                        if kotak_auth.is_auth_error_text(str(e_of)):
                            try:
                                kotak_auth.invalidate_session(expected_client=cur_cli)
                                kotak_auth.get_authenticated_client(force=True)
                            except Exception:
                                pass
                        time.sleep(max(3.0, backoff))
                        backoff = min(30.0, backoff * 1.5)

            self._ws_order_feed_thread = threading.Thread(target=_order_feed_runner, name="kotak_order_feed_ws", daemon=True)
            self._ws_order_feed_thread.start()

    def get_status(self) -> Dict[str, Any]:
        client = self._get_client(allow_force=False)
        status_info = kotak_auth.get_auth_status()
        is_ready = bool(client is not None and kotak_auth.is_client_trading_ready(client))
        return {
            "name": "Kotak Neo",
            "connected": is_ready,
            "mode": "LIVE_BROKER",
            "ucc": status_info.get("ucc", "--"),
            "authenticated": is_ready
        }

    def _place_single_order(
        self,
        client,
        canonical_symbol: str,
        transaction_type: str,
        quantity: int,
        product: str = "MIS",
        order_type: str = "LIMIT",
        price: float = 0.0,
        trigger_price: float = 0.0,
        tag: str = "straddle_algo",
        segment: str = "nse_fo",
        tick_size: float = 0.05,
        retry_depth: int = 0,
        symbol: str = "",
        instrument_key: str = "",
        mkt_max_buffer_inr: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Places a single slice order with Kotak Neo API and confirms RMS status."""
        clean_tt = "B" if transaction_type.upper() in ("BUY", "B") else "S"
        clean_ot = "L" if order_type.upper() in ("LIMIT", "LMT", "L") else ("MKT" if order_type.upper() in ("MARKET", "MKT") else ("SL-M" if "M" in order_type.upper() else "SL"))
        clean_prod = "MIS" if product.upper() in ("MIS", "I", "INTRADAY") else "NRML"

        # INVIOLABLE EXCHANGE & KOTAK NEO RULE:
        # In NSE F&O (Options), pure Market ('MKT') orders are strictly blocked by Kotak Neo core RMS
        # and trigger 'error from core'. Always convert 'MKT' in 'nse_fo' into an instantaneous
        # Marketable Limit order with price protection ceiling/floor:
        def _fast_ltp_lookup() -> float:
            try:
                from straddle_engine import get_straddle_manager
                mgr = get_straddle_manager()
                if mgr is not None:
                    for k in (instrument_key, symbol, canonical_symbol):
                        if not k:
                            continue
                        mc = getattr(mgr, "_minute_candles", {}).get(k)
                        if mc:
                            today_s = time.strftime("%Y-%m-%d")
                            try:
                                from straddle_engine import today_ist_str
                                today_s = today_ist_str()
                            except Exception:
                                pass
                            valid_keys = [
                                hm for hm, bar in mc.items()
                                if isinstance(bar, dict) and (not bar.get("date") or bar.get("date") == today_s)
                            ]
                            if valid_keys:
                                last_b = mc[max(valid_keys)]
                                v = float(last_b.get("close") or last_b.get("ltp") or 0.0)
                                if v > 0:
                                    return v
            except Exception:
                pass
            if instrument_key or symbol:
                try:
                    q_res = self.get_live_quotes([instrument_key or symbol])
                    if q_res and isinstance(q_res, dict):
                        q_data = q_res.get(instrument_key) or q_res.get(symbol) or {}
                        if isinstance(q_data, dict):
                            return float(q_data.get("ltp") or q_data.get("last_price") or 0.0)
                        elif isinstance(q_data, (int, float)):
                            return float(q_data)
                except Exception as e_q:
                    logger.debug(f"Note fetching live quote for MKT order conversion: {e_q}")
            return 0.0

        is_opt_contract = _is_option_contract_symbol(symbol, instrument_key)
        if clean_ot == "MKT" and (segment == "nse_fo" or (is_opt_contract and segment in ("bse_fo", "mcx_fo"))):
            clean_ot = "L"
            p_flt = float(price or 0.0)
            if p_flt <= 0:
                p_flt = _fast_ltp_lookup()

            mkt_cap = max(1.0, float(mkt_max_buffer_inr)) if mkt_max_buffer_inr is not None else 15.0
            if clean_tt == "B":
                # Marketable Buy limit order: scaled buffer so order crosses ask immediately without sweeping thin wicks
                if p_flt > 0:
                    buf = 0.25 if p_flt < 5.0 else (0.60 if p_flt < 20.0 else max(1.00, min(mkt_cap, p_flt * 0.035)))
                    mkt_price = p_flt + buf
                else:
                    mkt_price = 5.0  # Safe non-zero fallback instead of 100.0
                clean_price = str(round_to_tick(max(tick_size, mkt_price), tick_size=tick_size))
            else:
                # Marketable Sell limit order: scaled buffer so order crosses bid immediately even during opening volatility
                if p_flt > 0:
                    buf = 0.25 if p_flt < 5.0 else (0.60 if p_flt < 20.0 else max(1.00, min(mkt_cap, p_flt * 0.035)))
                    mkt_price = max(tick_size, p_flt - buf)
                else:
                    mkt_price = tick_size
                clean_price = str(round_to_tick(max(tick_size, mkt_price), tick_size=tick_size))
        elif clean_ot in ("L", "SL"):
            p_flt = float(price or 0.0)
            if p_flt <= 0:
                p_flt = _fast_ltp_lookup()
                if p_flt <= 0:
                    p_flt = 5.0 if clean_tt == "B" else tick_size
            clean_price = str(round_to_tick(max(tick_size, p_flt), tick_size=tick_size))
        else:
            clean_price = "0"

        clean_trig = str(round_to_tick(trigger_price, tick_size=tick_size)) if trigger_price and trigger_price > 0 else "0"
        clean_qty = str(int(quantity))

        # Kotak Neo API Issue #30 & RMS Tag Uniqueness Protection:
        # Kotak Neo's backend core validation strictly enforces that if a 'tag' (ig parameter) is passed,
        # it must be globally unique across all orders. Hardcoded or sequential tags after restart collide
        # and cause Kotak Neo RMS to reject subsequent legs with 'error from core' (stCode: 32).
        # When tag is omitted or None, Kotak Neo completely bypasses tag validation.
        # If tag is passed and retry_depth == 0, generate an epoch-unique alphanumeric tag.
        # On ANY retry (retry_depth > 0) or error recovery, ALWAYS pass tag=None to guarantee 100% core acceptance!
        if tag and retry_depth == 0:
            unique_tag = _next_unique_tag(tag)
        else:
            unique_tag = None

        t_order_call_start = time.perf_counter()
        dispatch_epoch = time.time()
        try:
            _KOTAK_ORDER_LIMITER.acquire()
            res = client.place_order(
                exchange_segment=segment,
                product=clean_prod,
                price=clean_price,
                order_type=clean_ot,
                quantity=clean_qty,
                validity="DAY",
                trading_symbol=canonical_symbol,
                transaction_type=clean_tt,
                trigger_price=clean_trig,
                tag=unique_tag
            )
            broker_sent_ist = _now_ist_ms_str()
            order_call_ack_ms = round((time.perf_counter() - t_order_call_start) * 1000.0, 1)
            logger.info(f"[Kotak Neo] Order slice ({clean_qty} qty) response: {res}")

            order_id = None
            if isinstance(res, dict):
                order_id = res.get("nOrdNo") or res.get("order_id") or (res.get("data") or {}).get("nOrdNo")

            # Check if order was successfully acknowledged by OMS
            st_code = res.get("stCode") if isinstance(res, dict) else None
            stat = str(res.get("stat", "")).lower() if isinstance(res, dict) else ""
            is_error_response = (not order_id) or (st_code and int(st_code) != 200) or (stat in ("not_ok", "error", "failed"))

            if is_error_response:
                # Extract detailed error message across all Kotak Neo JSON schemas
                err_msg = ""
                if isinstance(res, dict):
                    err_msg = (
                        res.get("errMsg")
                        or res.get("emsg")
                        or res.get("message")
                        or res.get("Error Message")
                        or res.get("Error")
                        or res.get("rejectionReason")
                        or res.get("rejRsn")
                        or res.get("desc")
                        or ""
                    )
                    if not err_msg and "error" in res:
                        err_items = res.get("error")
                        if isinstance(err_items, list):
                            err_msg = "; ".join([e.get("message", str(e)) for e in err_items if isinstance(e, dict)])
                        else:
                            err_msg = str(err_items)
                    if not err_msg and "fault" in res:
                        f_item = res.get("fault")
                        if isinstance(f_item, dict):
                            err_msg = f_item.get("message") or str(f_item)
                        else:
                            err_msg = str(f_item)
                    if not err_msg and isinstance(res.get("data"), dict):
                        d = res["data"]
                        err_msg = d.get("errMsg") or d.get("emsg") or d.get("message") or ""
                    if not err_msg and st_code:
                        err_msg = f"Broker rejected with code {st_code}"
                    if not err_msg and stat == "not_ok":
                        err_msg = "Order rejected by broker OMS (not_ok)"
                    if not err_msg:
                        err_msg = str(res)
                else:
                    err_msg = str(res)

                # 1. Specialized Auto-Re-Authentication on Session Expiry or 2FA Incompletion:
                is_auth_err = kotak_auth.is_auth_error_text(err_msg) or kotak_auth.is_auth_error_response(res)
                if is_auth_err and retry_depth < 2:
                    logger.warning(
                        f"[Kotak Neo] Broker reported session/2FA auth error: '{err_msg}'. "
                        f"Auto-invalidating stale session and re-authenticating with fresh TOTP + MPIN (attempt {retry_depth + 1}/2)..."
                    )
                    kotak_auth.invalidate_session(expected_client=client)
                    fresh_client = kotak_auth.get_authenticated_client(force=True)
                    if fresh_client is not None and kotak_auth.is_client_trading_ready(fresh_client):
                        logger.info("[Kotak Neo] Fresh verified 2FA trading session established. Re-attempting order slice dispatch immediately...")
                        return self._place_single_order(
                            client=fresh_client,
                            canonical_symbol=canonical_symbol,
                            transaction_type=transaction_type,
                            quantity=quantity,
                            product=product,
                            order_type=order_type,
                            price=price,
                            trigger_price=trigger_price,
                            tag=tag,
                            segment=segment,
                            tick_size=tick_size,
                            retry_depth=retry_depth + 1,
                            symbol=symbol,
                            instrument_key=instrument_key,
                            mkt_max_buffer_inr=mkt_max_buffer_inr,
                        )

                # 1b. Rate-Limit Protection (Kotak 100025 / 429 / "rate limit exceeded"):
                is_rate_limit = (
                    (st_code in (100025, 429))
                    or any(k in err_msg.lower() for k in ("rate limit", "too many request", "100025", "429"))
                )
                if is_rate_limit and retry_depth < 3:
                    backoff_s = 0.25 * (retry_depth + 1)
                    logger.warning(
                        f"[Kotak Neo] Rate limit hit on order slice ({clean_qty} qty): '{err_msg}'. "
                        f"Pacing all threads for {backoff_s:.2f}s and retrying (attempt {retry_depth + 1}/3)..."
                    )
                    _KOTAK_ORDER_LIMITER.backoff(backoff_s)
                    time.sleep(backoff_s)
                    return self._place_single_order(
                        client=client,
                        canonical_symbol=canonical_symbol,
                        transaction_type=transaction_type,
                        quantity=quantity,
                        product=product,
                        order_type=order_type,
                        price=price,
                        trigger_price=trigger_price,
                        tag=None,
                        segment=segment,
                        tick_size=tick_size,
                        retry_depth=retry_depth + 1,
                        symbol=symbol,
                        instrument_key=instrument_key,
                        mkt_max_buffer_inr=mkt_max_buffer_inr,
                    )

                # 2. Specialized Transient Core / RMS Concurrency Lock Auto-Retry (keeps existing session intact):
                is_transient_core = any(k in err_msg.lower() for k in (
                    "error from core", "from core", "try again", "lock", "concurrency",
                    "gateway timeout", "internal server error", "503", "504"
                ))
                if is_transient_core and retry_depth < 3:
                    # Idempotency guard: verify with order book before retrying ambiguous core/timeout errors
                    existing = self._find_already_placed_order(
                        canonical_symbol=canonical_symbol,
                        transaction_type=transaction_type,
                        quantity=int(quantity),
                        unique_tag=unique_tag,
                        dispatch_epoch=dispatch_epoch,
                    )
                    if existing:
                        logger.warning(
                            f"[Kotak Neo] Ambiguous core error ('{err_msg}'), but order #{existing.get('order_id')} already exists on broker. Skipping duplicate retry."
                        )
                        return {
                            "success": True,
                            "status": existing.get("status", "OPEN"),
                            "order_id": str(existing.get("order_id")),
                            "price": float(existing.get("average_price") or existing.get("price") or 0.0),
                            "quantity": int(quantity),
                            "ack_ms": order_call_ack_ms,
                            "broker_sent_time": broker_sent_ist,
                            "recovered_from_ob": True,
                        }
                    backoff = 0.15 * (retry_depth + 1)
                    logger.warning(
                        f"[Kotak Neo] Transient broker core error: '{err_msg}'. "
                        f"Pausing {backoff:.2f}s and auto-retrying order slice with tag=None (attempt {retry_depth + 1}/3)..."
                    )
                    time.sleep(backoff)
                    retry_cli = client
                    if retry_depth == 2:
                        try:
                            fresh_client = kotak_auth.get_authenticated_client(force=False)
                            if fresh_client:
                                retry_cli = fresh_client
                        except Exception:
                            pass
                    return self._place_single_order(
                        client=retry_cli,
                        canonical_symbol=canonical_symbol,
                        transaction_type=transaction_type,
                        quantity=quantity,
                        product=product,
                        order_type=order_type,
                        price=price,
                        trigger_price=trigger_price,
                        tag=None,  # Force tag=None on retry to guarantee bypassing Issue #30 tag conflict!
                        segment=segment,
                        tick_size=tick_size,
                        retry_depth=retry_depth + 1,
                        symbol=symbol,
                        instrument_key=instrument_key,
                        mkt_max_buffer_inr=mkt_max_buffer_inr,
                    )

                # 2. Specialized LPP (Limit Price Protection / Circuit Limit) auto-clamp & instant retry:
                high_lpp_m = re.search(r"HIGH\s+LPP\s*:\s*(\d+(?:\.\d+)?)", err_msg, re.IGNORECASE)
                low_lpp_m = re.search(r"LOW\s+LPP\s*:\s*(\d+(?:\.\d+)?)", err_msg, re.IGNORECASE)
                if high_lpp_m and clean_tt == "B" and retry_depth < 2:
                    high_lpp = float(high_lpp_m.group(1))
                    clamped_p = round_to_tick(max(tick_size, high_lpp - tick_size), tick_size=tick_size)
                    logger.warning(
                        f"[Kotak Neo] RMS LPP breach on BUY: OrderPrice {clean_price} exceeded HIGH LPP {high_lpp}. "
                        f"Auto-clamping price to safe exchange limit ₹{clamped_p:.2f} and retrying immediately..."
                    )
                    return self._place_single_order(
                        client=client,
                        canonical_symbol=canonical_symbol,
                        transaction_type=transaction_type,
                        quantity=quantity,
                        product=product,
                        order_type="LIMIT",
                        price=clamped_p,
                        trigger_price=trigger_price,
                        tag=tag,
                        segment=segment,
                        tick_size=tick_size,
                        retry_depth=retry_depth + 1,
                        symbol=symbol,
                        instrument_key=instrument_key,
                        mkt_max_buffer_inr=mkt_max_buffer_inr,
                    )
                elif low_lpp_m and clean_tt == "S" and retry_depth < 2:
                    low_lpp = float(low_lpp_m.group(1))
                    clamped_p = round_to_tick(low_lpp + tick_size, tick_size=tick_size)
                    logger.warning(
                        f"[Kotak Neo] RMS LPP breach on SELL: OrderPrice {clean_price} breached LOW LPP {low_lpp}. "
                        f"Auto-clamping price to safe exchange limit ₹{clamped_p:.2f} and retrying immediately..."
                    )
                    return self._place_single_order(
                        client=client,
                        canonical_symbol=canonical_symbol,
                        transaction_type=transaction_type,
                        quantity=quantity,
                        product=product,
                        order_type="LIMIT",
                        price=clamped_p,
                        trigger_price=trigger_price,
                        tag=tag,
                        segment=segment,
                        tick_size=tick_size,
                        retry_depth=retry_depth + 1,
                        symbol=symbol,
                        instrument_key=instrument_key,
                        mkt_max_buffer_inr=mkt_max_buffer_inr,
                    )

                # 3. General market order disallowance fallback (e.g. error from core on pure MKT):
                is_adv_resting = str(tag or "").startswith("adv_") or clean_ot in ("SL", "SL-M")
                if not is_adv_resting and retry_depth < 2 and any(k in err_msg.lower() for k in (
                    "market order not allowed", "mkt not allowed", "price protection",
                    "order type not allowed", "not allowed for option"
                )):
                    logger.info(f"[Kotak Neo] Order rejected with '{err_msg}'. Auto-retrying as tight Marketable Limit...")
                    mkt_price = float(price or 0.0)
                    if mkt_price <= 0:
                        mkt_price = _fast_ltp_lookup()
                    if mkt_price <= 0:
                        mkt_price = 5.0 if clean_tt == "B" else tick_size
                    buf = max(tick_size * 4, min(mkt_max_buffer_inr or 15.0, mkt_price * 0.035))
                    limit_alt_price = round_to_tick(mkt_price + buf, tick_size=tick_size) if clean_tt == "B" else round_to_tick(max(tick_size, mkt_price - buf), tick_size=tick_size)
                    return self._place_single_order(
                        client=client,
                        canonical_symbol=canonical_symbol,
                        transaction_type=transaction_type,
                        quantity=quantity,
                        product=product,
                        order_type="LIMIT",
                        price=limit_alt_price,
                        trigger_price=trigger_price,
                        tag=tag,
                        segment=segment,
                        tick_size=tick_size,
                        retry_depth=retry_depth + 1,
                        symbol=symbol,
                        instrument_key=instrument_key,
                        mkt_max_buffer_inr=mkt_max_buffer_inr,
                    )

                logger.warning(f"[Kotak Neo] Order slice rejected: {err_msg} (res: {res})")
                return {"success": False, "error": err_msg, "data": res}

            return {
                "success": True,
                "status": "OPEN",
                "order_id": str(order_id),
                "data": res,
                "quantity": int(quantity),
                "ack_ms": order_call_ack_ms,
                "broker_sent_time": broker_sent_ist,
            }
        except Exception as e:
            err_str = str(e)
            logger.error(f"[Kotak Neo] Exception placing order slice: {err_str}")
            is_auth_err = kotak_auth.is_auth_error_text(err_str)
            if is_auth_err and retry_depth < 2:
                logger.warning(f"[Kotak Neo] Exception indicates session/2FA auth error: '{err_str}'. Auto-reauthenticating and retrying...")
                kotak_auth.invalidate_session(expected_client=client)
                fresh_client = kotak_auth.get_authenticated_client(force=True)
                if fresh_client is not None and kotak_auth.is_client_trading_ready(fresh_client):
                    return self._place_single_order(
                        client=fresh_client,
                        canonical_symbol=canonical_symbol,
                        transaction_type=transaction_type,
                        quantity=quantity,
                        product=product,
                        order_type=order_type,
                        price=price,
                        trigger_price=trigger_price,
                        tag=None,
                        segment=segment,
                        tick_size=tick_size,
                        retry_depth=retry_depth + 1,
                        symbol=symbol,
                        instrument_key=instrument_key,
                        mkt_max_buffer_inr=mkt_max_buffer_inr,
                    )
            elif any(k in err_str.lower() for k in (
                "error from core", "from core", "timeout", "timed out",
                "connection reset", "broken pipe", "connectionterminated",
                "goaway", "last_stream_id", "remoteprotocolerror", "rate limit", "429"
            )) and retry_depth < 3:
                # Idempotency guard: if the HTTP response timed out/dropped after the exchange accepted the order,
                # recover the existing order from the order book instead of placing a duplicate order!
                existing = self._find_already_placed_order(
                    canonical_symbol=canonical_symbol,
                    transaction_type=transaction_type,
                    quantity=int(quantity),
                    unique_tag=unique_tag,
                    dispatch_epoch=dispatch_epoch,
                )
                if existing:
                    logger.warning(
                        f"[Kotak Neo] Exception ('{err_str}') occurred after order #{existing.get('order_id')} was accepted by broker. Recovering order instead of retrying duplicate."
                    )
                    return {
                        "success": True,
                        "status": existing.get("status", "OPEN"),
                        "order_id": str(existing.get("order_id")),
                        "price": float(existing.get("average_price") or existing.get("price") or 0.0),
                        "quantity": int(quantity),
                        "ack_ms": round((time.perf_counter() - t_order_call_start) * 1000.0, 1),
                        "broker_sent_time": _now_ist_ms_str(),
                        "recovered_from_ob": True,
                    }
                is_conn_drop = any(k in err_str.lower() for k in ("connectionterminated", "goaway", "last_stream_id", "remoteprotocolerror", "connection reset", "broken pipe"))
                backoff = 0.20 * (retry_depth + 1)
                _KOTAK_ORDER_LIMITER.backoff(backoff)
                time.sleep(backoff)
                retry_cli = client
                if is_conn_drop or retry_depth == 2:
                    try:
                        kotak_auth.warm_up_connection(client, force=True)
                        fresh_client = kotak_auth.get_authenticated_client(force=False)
                        if fresh_client:
                            retry_cli = fresh_client
                    except Exception:
                        pass
                return self._place_single_order(
                    client=retry_cli,
                    canonical_symbol=canonical_symbol,
                    transaction_type=transaction_type,
                    quantity=quantity,
                    product=product,
                    order_type=order_type,
                    price=price,
                    trigger_price=trigger_price,
                    tag=None,
                    segment=segment,
                    tick_size=tick_size,
                    retry_depth=retry_depth + 1,
                    symbol=symbol,
                    instrument_key=instrument_key,
                    mkt_max_buffer_inr=mkt_max_buffer_inr,
                )
            return {"success": False, "error": err_str}

    def _find_already_placed_order(
        self,
        canonical_symbol: str,
        transaction_type: str,
        quantity: int,
        unique_tag: Optional[str] = None,
        dispatch_epoch: float = 0.0,
    ) -> Optional[Dict[str, Any]]:
        """Check live broker order book to see if an ambiguous/timed-out order was already accepted."""
        try:
            ob = self.get_order_book(force=True) or []
            if not ob:
                return None
            target_tt = "BUY" if str(transaction_type).upper().startswith("B") else "SELL"
            target_sym = str(canonical_symbol or "").strip().upper()
            target_qty = int(quantity or 0)

            # 1. Exact tag match (strongest possible idempotency key)
            if unique_tag:
                for o in ob:
                    if str(o.get("tag") or "").strip() == str(unique_tag).strip():
                        if o.get("status") in ("COMPLETE", "OPEN", "TRIGGER PENDING"):
                            return o

            # 2. Match by symbol + side + quantity + recent timestamp (within 15s of dispatch)
            now_ist_dt = datetime.fromtimestamp(dispatch_epoch or time.time())
            for o in ob:
                if o.get("status") not in ("COMPLETE", "OPEN", "TRIGGER PENDING"):
                    continue
                if str(o.get("trading_symbol") or "").strip().upper() != target_sym:
                    continue
                if str(o.get("transaction_type") or "").strip().upper() != target_tt:
                    continue
                if int(o.get("quantity") or 0) != target_qty:
                    continue
                ts_str = str(o.get("order_timestamp") or "").strip()
                # Extract HH:MM:SS from formats like "07-Dec-2026 09:16:57" or "09:16:57"
                m_hms = re.search(r"(\d{2}:\d{2}:\d{2})", ts_str)
                if m_hms and dispatch_epoch > 0:
                    try:
                        hh, mm, ss = map(int, m_hms.group(1).split(":"))
                        from datetime import timezone, timedelta
                        ist_tz = timezone(timedelta(hours=5, minutes=30))
                        ord_dt = datetime.now(ist_tz).replace(hour=hh, minute=mm, second=ss, microsecond=0)
                        if (ord_dt.timestamp() - dispatch_epoch) >= -8.0:
                            return o
                    except Exception:
                        pass
            return None
        except Exception as e_f:
            logger.debug(f"[Kotak Neo] _find_already_placed_order notice: {e_f}")
            return None

    def place_order(
        self,
        symbol: str,
        instrument_key: str,
        transaction_type: str,
        quantity: int,
        product: str = "MIS",
        order_type: str = "LIMIT",
        price: float = 0.0,
        trigger_price: float = 0.0,
        tag: str = "straddle_algo",
        mkt_max_buffer_inr: Optional[float] = None,
    ) -> Dict[str, Any]:
        if _is_kotak_disconnected():
            logger.warning(
                f"[KOTAK KILL-SWITCH BLOCKED] Blocked place_order for {symbol} ({transaction_type} {quantity}). Kotak Neo is DISCONNECTED by user in Settings."
            )
            return {
                "success": False,
                "order_id": "",
                "status": "DISCONNECTED_BLOCKED",
                "error": "Kotak Neo is DISCONNECTED in Settings. Live order blocked from transmission.",
                "status_code": 403,
            }

        client = self._get_client()
        if client is None or not kotak_auth.is_client_trading_ready(client):
            client = kotak_auth.get_authenticated_client(force=True)
        if client is None or not kotak_auth.is_client_trading_ready(client):
            auth_err = kotak_auth.get_last_auth_error() or "Kotak Neo not authenticated (2FA MPIN pending). Please check credentials in settings."
            return {
                "success": False,
                "error": auth_err,
                "status_code": 401
            }

        canonical_symbol = _resolve_kotak_trading_symbol(symbol, instrument_key)
        segment = get_exchange_segment_for_symbol(canonical_symbol, instrument_key)
        if segment == "nse_com":
            return {
                "success": False,
                "error": "Kotak Neo live API does not currently support the NSE_COM (NSE Commodity) segment. Use Paper Trading mode for CRUDEOIL (NSE) or select CRUDEOIL (MCX) for live trading."
            }
        tick_size = get_tick_size_for_symbol(canonical_symbol, instrument_key)
        freeze_limit_qty = get_freeze_limit_for_symbol(canonical_symbol, instrument_key)
        lot_size = get_lot_size_for_symbol(canonical_symbol, instrument_key)
        freeze_limit_lots = get_freeze_limit_lots_for_symbol(canonical_symbol, instrument_key)

        logger.info(f"[Kotak Neo] Order request: sym='{symbol}' -> canon='{canonical_symbol}', seg='{segment}', qty={quantity}, freeze_qty={freeze_limit_qty} ({freeze_limit_lots} lots @ {lot_size}/lot)")

        total_qty = int(quantity)
        if total_qty <= 0:
            return {"success": False, "error": "Invalid quantity <= 0"}

        # Calculate slices strictly in multiples of lot size and exchange freeze limit lots (e.g. 27 lots for NIFTY)
        slices = []
        if total_qty <= freeze_limit_qty:
            slices = [total_qty]
        else:
            total_lots = max(1, total_qty // lot_size)
            rem_lots = total_lots
            while rem_lots > freeze_limit_lots:
                slices.append(freeze_limit_lots * lot_size)
                rem_lots -= freeze_limit_lots
            if rem_lots > 0:
                slices.append(rem_lots * lot_size)
            # Ensure no residual remainder lost
            residual = total_qty - sum(slices)
            if residual > 0:
                slices[-1] += residual

        if len(slices) > 1:
            logger.info(f"[Kotak Neo] Order Slicing triggered: {total_qty} qty sliced into {len(slices)} orders: {slices}")

        def _dispatch_slice(item):
            s_idx, s_qty = item
            slice_tag = f"{tag}_{s_idx+1}" if len(slices) > 1 else tag
            return self._place_single_order(
                client=client,
                canonical_symbol=canonical_symbol,
                transaction_type=transaction_type,
                quantity=s_qty,
                product=product,
                order_type=order_type,
                price=price,
                trigger_price=trigger_price,
                tag=slice_tag,
                segment=segment,
                tick_size=tick_size,
                symbol=symbol,
                instrument_key=instrument_key,
                mkt_max_buffer_inr=mkt_max_buffer_inr,
            )

        # Execute multiple slices concurrently at sub-millisecond speed using pre-warmed worker pool
        t_dispatch_start = time.perf_counter()
        if len(slices) > 1:
            slice_results = list(_ORDER_THREAD_POOL.map(_dispatch_slice, enumerate(slices)))
        else:
            slice_results = [_dispatch_slice((0, slices[0]))]
        total_dispatch_ack_ms = round((time.perf_counter() - t_dispatch_start) * 1000.0, 1)
        fastest_slice_ack_ms = min((float(r.get("ack_ms")) for r in slice_results if r.get("ack_ms")), default=total_dispatch_ack_ms)

        order_ids = []
        filled_qty = 0
        failed_qty = 0
        failed_error = ""

        for s_idx, res in enumerate(slice_results):
            s_qty = slices[s_idx]
            if res.get("success"):
                order_ids.append(str(res.get("order_id")))
                filled_qty += s_qty
            else:
                failed_qty += s_qty
                if not failed_error:
                    failed_error = res.get("error", "Slice order failed")
                logger.error(f"[Kotak Neo] Slice {s_idx+1}/{len(slices)} failed: {failed_error}")

        all_succeeded = (len(order_ids) == len(slices)) and (failed_qty == 0)

        if order_ids:
            self._positions_cache = None
            self._positions_cache_ts = 0.0
            self._order_book_cache = None
            self._order_book_cache_ts = 0.0
            primary_id = order_ids[0] if len(order_ids) == 1 else ",".join(order_ids)
            # Calculate volume-weighted average price across successful slices
            weighted_prc_sum = 0.0
            total_f_qty = 0
            for s_idx, res in enumerate(slice_results):
                if res.get("success"):
                    q = slices[s_idx]
                    p = float(res.get("price") or price or 0.0)
                    weighted_prc_sum += (q * p)
                    total_f_qty += q
            slice_avg_p = round(weighted_prc_sum / max(1, total_f_qty), 2) if total_f_qty > 0 else float(price or 0.0)
            first_sent_time = next((r.get("broker_sent_time") for r in slice_results if r.get("broker_sent_time")), _now_ist_ms_str())
            return {
                "success": all_succeeded,
                "order_id": primary_id,
                "child_order_ids": order_ids,
                "status": "COMPLETE" if all_succeeded else "PARTIAL",
                "slices": slice_results,
                "sliced": len(slices) > 1,
                "filled_qty": filled_qty,
                "remaining_qty": failed_qty,
                "price": slice_avg_p,
                "ack_ms": fastest_slice_ack_ms,
                "broker_sent_time": first_sent_time,
                "error": failed_error if not all_succeeded else None,
                "data": slice_results[0].get("data") if slice_results else {}
            }

        return {"success": False, "error": failed_error or "All order slices rejected"}

    def modify_order(
        self,
        order_id: str,
        quantity: Optional[int] = None,
        price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        order_type: Optional[str] = None,
        symbol: str = "",
        instrument_key: str = "",
        retry_depth: int = 0,
    ) -> Dict[str, Any]:
        if "," in str(order_id):
            oids = [o.strip() for o in str(order_id).split(",") if o.strip()]
            if not oids:
                return {"success": True, "all_success": True, "order_id": str(order_id), "child_results": [], "failed_order_ids": []}
            # Skip slices already known to be COMPLETE/CANCELLED/REJECTED in orderbook cache to save OMS rate-limiter tokens
            ob_cache_map = {str(it.get("order_id") or "").strip(): it for it in (getattr(self, "_order_book_cache", None) or []) if it.get("order_id")}
            active_oids = []
            skipped_results = []
            for o in oids:
                cached_o = ob_cache_map.get(o)
                c_st = str((cached_o or {}).get("status") or "").upper()
                if cached_o and any(w in c_st for w in ("COMP", "TRAD", "CANC", "REJ")):
                    skipped_results.append({"success": False, "order_id": o, "skipped_terminal": True, "status": c_st, "error": f"Order already {c_st}"})
                else:
                    active_oids.append(o)
            if not active_oids:
                return {
                    "success": False,
                    "all_success": False,
                    "order_id": str(order_id),
                    "child_results": skipped_results,
                    "failed_order_ids": oids,
                }
            # Concurrent parallel modification for all active slices (e.g. 200 lots with 8 slices)
            child_res = list(skipped_results)
            futs = {
                _ORDER_THREAD_POOL.submit(self.modify_order, o, None, price, trigger_price, order_type, symbol, instrument_key): o
                for o in active_oids
            }
            failed_oids = []
            for fut, o in futs.items():
                try:
                    r = fut.result()
                except Exception as e_m:
                    r = {"success": False, "order_id": o, "error": str(e_m)}
                if not r.get("success"):
                    err_l = str(r.get("error") or "").lower()
                    if any(k in err_l for k in ("rate limit", "100025", "429", "from core", "timeout", "lock")):
                        failed_oids.append(o)
                    else:
                        child_res.append(r)
                else:
                    child_res.append(r)
            # Single fast retry for transient rate-limit / core failures on individual slices
            if failed_oids:
                time.sleep(0.18)
                retry_futs = {
                    _ORDER_THREAD_POOL.submit(self.modify_order, o, None, price, trigger_price, order_type, symbol, instrument_key): o
                    for o in failed_oids
                }
                for fut, o in retry_futs.items():
                    try:
                        child_res.append(fut.result())
                    except Exception as e_m2:
                        child_res.append({"success": False, "order_id": o, "error": str(e_m2)})
            still_failed = [str(r.get("order_id")) for r in child_res if not r.get("success") and r.get("order_id")]
            return {
                "success": any(r.get("success") for r in child_res),
                "all_success": len(still_failed) == 0 and all(r.get("success") for r in child_res),
                "order_id": str(order_id),
                "child_results": child_res,
                "failed_order_ids": still_failed,
            }

        if _is_kotak_disconnected():
            logger.warning(f"[KOTAK KILL-SWITCH BLOCKED] Blocked modify_order for {order_id}. Kotak Neo is DISCONNECTED by user in Settings.")
            return {
                "success": False,
                "order_id": str(order_id),
                "status": "DISCONNECTED_BLOCKED",
                "error": "Kotak Neo is DISCONNECTED in Settings. Order modification blocked.",
            }

        client = self._get_client()
        if client is None:
            return {"success": False, "error": "Kotak Neo client not authenticated."}

        try:
            ot_raw = (order_type or "").upper()
            if "SL-M" in ot_raw or "SLM" in ot_raw:
                clean_ot = "SL-M"
            elif "SL" in ot_raw:
                clean_ot = "SL"
            elif "MKT" in ot_raw or "MARKET" in ot_raw:
                clean_ot = "MKT"
            elif not order_type and trigger_price is not None and float(trigger_price) > 0:
                clean_ot = "SL"
            else:
                clean_ot = "L"

            inferred_sym = symbol
            inferred_ikey = instrument_key
            if (not inferred_sym and not inferred_ikey) or (not quantity or int(quantity) <= 0):
                for ob_it in (getattr(self, "_order_book_cache", None) or []):
                    if str(ob_it.get("order_id") or "").strip() == str(order_id).strip():
                        inferred_sym = inferred_sym or str(ob_it.get("trading_symbol") or "")
                        inferred_ikey = inferred_ikey or str(ob_it.get("instrument_token") or "")
                        if (not quantity or int(quantity) <= 0) and int(ob_it.get("quantity") or 0) > 0:
                            quantity = int(ob_it.get("quantity"))
                        break

            # If quantity or symbol still missing, fetch from order history so Kotak RMS doesn't reject with Invalid Quantity or Tick
            if not quantity or int(quantity) <= 0 or (not inferred_sym and not inferred_ikey):
                try:
                    hist = client.order_history(order_id=str(order_id))
                    items = hist.get("data") if isinstance(hist, dict) else hist
                    if isinstance(items, dict):
                        items = items.get("data")
                    if isinstance(items, list) and items:
                        if not quantity or int(quantity) <= 0:
                            quantity = int(items[0].get("qty") or items[0].get("fldQty") or 0) or None
                        inferred_sym = inferred_sym or str(items[0].get("trdSym") or items[0].get("sym") or "")
                        inferred_ikey = inferred_ikey or str(items[0].get("tok") or "")
                except Exception:
                    pass

            eff_tick = get_tick_size_for_symbol(inferred_sym, inferred_ikey) if (inferred_sym or inferred_ikey) else 0.05
            clean_price = str(round_to_tick(price, tick_size=eff_tick)) if (price is not None and clean_ot != "MKT") else "0"
            clean_trig = str(round_to_tick(trigger_price, tick_size=eff_tick)) if (trigger_price is not None and clean_ot in ("SL", "SL-M")) else "0"
            fallback_lot = get_lot_size_for_symbol(inferred_sym, inferred_ikey) if (inferred_sym or inferred_ikey) else 65
            clean_qty = str(int(quantity or fallback_lot))

            self._positions_cache = None
            self._positions_cache_ts = 0.0
            _KOTAK_ORDER_LIMITER.acquire()
            res = client.modify_order(
                order_id=str(order_id),
                price=clean_price,
                order_type=clean_ot,
                quantity=clean_qty,
                validity="DAY",
                trigger_price=clean_trig
            )
            st = str(res.get("stat", "")).lower() if isinstance(res, dict) else ""
            if st in ("not_ok", "error", "failed") or kotak_auth.is_auth_error_response(res):
                e_msg = (res.get("errMsg") or res.get("emsg") or res.get("message") or "Order modification rejected by broker") if isinstance(res, dict) else str(res)
                if (kotak_auth.is_auth_error_text(e_msg) or kotak_auth.is_auth_error_response(res)) and retry_depth < 2:
                    logger.warning(f"[Kotak Neo] modify_order({order_id}) auth error: '{e_msg}'. Re-authenticating and retrying...")
                    kotak_auth.invalidate_session(expected_client=client)
                    fresh_cli = kotak_auth.get_authenticated_client(force=True)
                    if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                        return self.modify_order(
                            order_id=order_id, quantity=quantity, price=price,
                            trigger_price=trigger_price, order_type=order_type,
                            symbol=symbol, instrument_key=instrument_key,
                            retry_depth=retry_depth + 1,
                        )
                return {"success": False, "order_id": str(order_id), "error": str(e_msg), "data": res}
            return {"success": True, "order_id": str(order_id), "data": res}
        except Exception as e:
            if kotak_auth.is_auth_error_text(str(e)) and retry_depth < 2:
                logger.warning(f"[Kotak Neo] modify_order({order_id}) exception auth error: '{e}'. Re-authenticating and retrying...")
                kotak_auth.invalidate_session(expected_client=client)
                fresh_cli = kotak_auth.get_authenticated_client(force=True)
                if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                    return self.modify_order(
                        order_id=order_id, quantity=quantity, price=price,
                        trigger_price=trigger_price, order_type=order_type,
                        symbol=symbol, instrument_key=instrument_key,
                        retry_depth=retry_depth + 1,
                    )
            logger.error(f"[Kotak Neo] Exception modifying order {order_id}: {e}")
            return {"success": False, "error": str(e)}

    def cancel_order(self, order_id: str, retry_depth: int = 0) -> Dict[str, Any]:
        if "," in str(order_id):
            oids = [o.strip() for o in str(order_id).split(",") if o.strip()]
            if not oids:
                return {"success": True, "all_success": True, "order_id": str(order_id), "child_results": [], "failed_order_ids": []}
            # Skip slices already known to be COMPLETE/CANCELLED/REJECTED in orderbook cache
            ob_cache_map = {str(it.get("order_id") or "").strip(): it for it in (getattr(self, "_order_book_cache", None) or []) if it.get("order_id")}
            active_oids = []
            child_res = []
            for o in oids:
                cached_o = ob_cache_map.get(o)
                c_st = str((cached_o or {}).get("status") or "").upper()
                if cached_o and any(w in c_st for w in ("COMP", "TRAD", "CANC", "REJ")):
                    child_res.append({"success": ("CANC" in c_st), "order_id": o, "skipped_terminal": True, "status": c_st})
                else:
                    active_oids.append(o)
            if active_oids:
                futs = {_ORDER_THREAD_POOL.submit(self.cancel_order, o): o for o in active_oids}
                retry_oids = []
                for fut, o in futs.items():
                    try:
                        r = fut.result()
                    except Exception as e_c:
                        r = {"success": False, "order_id": o, "error": str(e_c)}
                    if not r.get("success") and any(k in str(r.get("error") or "").lower() for k in ("rate limit", "100025", "429", "from core", "timeout", "lock")):
                        retry_oids.append(o)
                    else:
                        child_res.append(r)
                if retry_oids:
                    time.sleep(0.18)
                    for fut in [_ORDER_THREAD_POOL.submit(self.cancel_order, o) for o in retry_oids]:
                        try:
                            child_res.append(fut.result())
                        except Exception as e_c2:
                            child_res.append({"success": False, "error": str(e_c2)})
            failed_oids = [str(r.get("order_id")) for r in child_res if not r.get("success") and r.get("order_id")]
            return {
                "success": any(r.get("success") for r in child_res),
                "all_success": all(r.get("success") for r in child_res),
                "order_id": str(order_id),
                "child_results": child_res,
                "failed_order_ids": failed_oids,
            }

        if _is_kotak_disconnected():
            logger.warning(f"[KOTAK KILL-SWITCH BLOCKED] Blocked cancel_order for {order_id}. Kotak Neo is DISCONNECTED by user in Settings.")
            return {
                "success": False,
                "order_id": str(order_id),
                "status": "DISCONNECTED_BLOCKED",
                "error": "Kotak Neo is DISCONNECTED in Settings. Order cancellation blocked.",
            }

        client = self._get_client()
        if client is None:
            return {"success": False, "error": "Kotak Neo client not authenticated."}

        try:
            self._positions_cache = None
            self._positions_cache_ts = 0.0
            self._order_book_cache = None
            self._order_book_cache_ts = 0.0
            _KOTAK_ORDER_LIMITER.acquire()
            res = client.cancel_order(order_id=str(order_id))
            st = str(res.get("stat", "")).lower() if isinstance(res, dict) else ""
            if st in ("not_ok", "error", "failed") or kotak_auth.is_auth_error_response(res):
                e_msg = (res.get("errMsg") or res.get("emsg") or res.get("message") or "Order cancellation rejected by broker") if isinstance(res, dict) else str(res)
                if (kotak_auth.is_auth_error_text(e_msg) or kotak_auth.is_auth_error_response(res)) and retry_depth < 2:
                    logger.warning(f"[Kotak Neo] cancel_order({order_id}) auth error: '{e_msg}'. Re-authenticating and retrying...")
                    kotak_auth.invalidate_session(expected_client=client)
                    fresh_cli = kotak_auth.get_authenticated_client(force=True)
                    if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                        return self.cancel_order(order_id=order_id, retry_depth=retry_depth + 1)
                return {"success": False, "order_id": str(order_id), "error": str(e_msg), "data": res}
            return {"success": True, "order_id": str(order_id), "data": res}
        except Exception as e:
            if kotak_auth.is_auth_error_text(str(e)) and retry_depth < 2:
                logger.warning(f"[Kotak Neo] cancel_order({order_id}) exception auth error: '{e}'. Re-authenticating and retrying...")
                kotak_auth.invalidate_session(expected_client=client)
                fresh_cli = kotak_auth.get_authenticated_client(force=True)
                if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                    return self.cancel_order(order_id=order_id, retry_depth=retry_depth + 1)
            logger.error(f"[Kotak Neo] Exception cancelling order {order_id}: {e}")
            return {"success": False, "error": str(e)}

    def get_order_status(self, order_id: str) -> Dict[str, Any]:
        """Directly query Kotak Neo OMS/RMS for status of a specific order."""
        client = self._get_client()
        oid_str = str(order_id).strip()
        if not client or not oid_str:
            return {"status": "UNKNOWN", "order_id": oid_str}

        if "," in oid_str:
            oids = [o.strip() for o in oid_str.split(",") if o.strip()]
            # Single orderbook fetch first so N slices don't fire N REST calls
            ob_map = {}
            try:
                ob_map = {str(o.get("order_id") or "").strip(): o for o in (self.get_order_book(force=True, max_age_sec=0.15) or []) if o.get("order_id")}
            except Exception:
                ob_map = {}
            statuses = []
            filled_oids = []
            open_oids = []
            cancelled_oids = []
            rejected_oids = []
            total_val = 0.0
            total_f_qty = 0
            total_open_qty = 0
            for o in oids:
                ob_it = ob_map.get(o)
                if ob_it:
                    st_u = str(ob_it.get("status", "")).upper()
                    s_obj = {
                        "filled": st_u == "COMPLETE",
                        "status": st_u,
                        "price": float(ob_it.get("average_price") or ob_it.get("price") or 0.0),
                        "quantity": int(ob_it.get("filled_quantity") or ob_it.get("quantity") or 0),
                        "order_id": o,
                        "error": ob_it.get("status_message", ""),
                    }
                else:
                    s_obj = self.get_order_status(o)
                statuses.append(s_obj)
                st_s = str(s_obj.get("status", "")).upper()
                q_s = int(s_obj.get("quantity") or 0)
                p_s = float(s_obj.get("price") or 0.0)
                if s_obj.get("filled") or "COMP" in st_s or "TRAD" in st_s:
                    filled_oids.append(o)
                    total_f_qty += q_s
                    if p_s > 0:
                        total_val += (p_s * max(1, q_s))
                elif "CANCEL" in st_s:
                    cancelled_oids.append(o)
                elif "REJECT" in st_s:
                    rejected_oids.append(o)
                else:
                    open_oids.append(o)
                    total_open_qty += q_s

            all_filled = bool(statuses and len(filled_oids) == len(oids))
            if all_filled:
                agg_st = "COMPLETE"
            elif filled_oids and open_oids:
                agg_st = "PARTIAL_FILL"
            elif open_oids:
                agg_st = "OPEN"
            elif cancelled_oids and not rejected_oids:
                agg_st = "CANCELLED"
            elif rejected_oids:
                agg_st = "REJECTED"
            else:
                agg_st = "OPEN"

            vwap = round(total_val / max(1, total_f_qty), 2) if total_f_qty > 0 and total_val > 0 else 0.0
            if vwap <= 0:
                filled_prices = [float(s.get("price") or 0.0) for s in statuses if s.get("filled") and float(s.get("price") or 0.0) > 0]
                vwap = round(sum(filled_prices) / len(filled_prices), 2) if filled_prices else 0.0
            return {
                "filled": all_filled,
                "status": agg_st,
                "price": vwap,
                "average_price": vwap,
                "filled_quantity": total_f_qty,
                "open_quantity": total_open_qty,
                "filled_order_ids": filled_oids,
                "open_order_ids": open_oids,
                "cancelled_order_ids": cancelled_oids,
                "rejected_order_ids": rejected_oids,
                "order_id": oid_str,
                "child_statuses": statuses
            }

        # 1. First, check active order_book (which maps all current orders with exact IDs)
        try:
            ob = self.get_order_book()
            for o in ob:
                if str(o.get("order_id", "")).strip() == oid_str:
                    st = str(o.get("status", "")).upper()
                    return {
                        "filled": st == "COMPLETE",
                        "status": st,
                        "price": float(o.get("average_price") or o.get("price") or 0.0),
                        "order_id": oid_str,
                        "error": o.get("status_message", "")
                    }
        except Exception as e_ob:
            logger.debug(f"[Kotak Neo] order_book check for {oid_str} notice: {e_ob}")

        # 2. Check via order history strictly filtered by order_id
        try:
            hist = client.order_history(order_id=oid_str)
            d = hist.get("data") if isinstance(hist, dict) else hist
            items = d.get("data") if isinstance(d, dict) else (d if isinstance(d, list) else [d] if isinstance(d, dict) else [])
            if items and isinstance(items, list):
                # STRICT FILTER: Never match an item belonging to another order
                matched_items = [
                    it for it in items
                    if not (it.get("nOrdNo") or it.get("order_id") or it.get("ordNo"))
                    or str(it.get("nOrdNo") or it.get("order_id") or it.get("ordNo") or "").strip() == oid_str
                ]
                if matched_items:
                    traded_it = next((it for it in matched_items if any(w in str(it.get("ordSt") or it.get("status") or "").upper().strip() for w in ("TRAD", "COMP", "FILL"))), None)
                    if traded_it:
                        return {
                            "filled": True,
                            "status": "COMPLETE",
                            "price": float(traded_it.get("avgPrc") or traded_it.get("prc") or 0.0),
                            "order_id": oid_str
                        }
                    trig_it = next((it for it in matched_items if any(w in str(it.get("ordSt") or it.get("status") or "").upper().strip() for w in ("TRIG", "TRIGGER"))), None)
                    if trig_it:
                        return {"filled": False, "status": "TRIGGER PENDING", "order_id": oid_str}
                    open_it = next((it for it in matched_items if any(w in str(it.get("ordSt") or it.get("status") or "").upper().strip() for w in ("OPEN", "PENDING", "REQ", "SUBMIT", "MODIF"))), None)
                    if open_it:
                        return {"filled": False, "status": "OPEN", "order_id": oid_str}
                    canc_it = next((it for it in matched_items if any(w in str(it.get("ordSt") or it.get("status") or "").upper().strip() for w in ("CANC", "CANCELLED", "CANCELED"))), None)
                    if canc_it:
                        return {"filled": False, "status": "CANCELLED", "order_id": oid_str}
                    rej_it = next((it for it in matched_items if any(w in str(it.get("ordSt") or it.get("status") or "").upper().strip() for w in ("REJ", "REJECTED"))), None)
                    if rej_it:
                        return {"filled": False, "status": "REJECTED", "order_id": oid_str, "error": rej_it.get("rejRsn")}
        except Exception as e_h:
            logger.debug(f"[Kotak Neo] order_history for {oid_str} notice: {e_h}")

        return {"status": "UNKNOWN", "order_id": oid_str}

    def wait_for_order_fill(
        self,
        order_id: str,
        timeout_sec: float = 15.0,
        poll_interval_sec: float = 0.05,
    ) -> Dict[str, Any]:
        """
        Polls Kotak Neo OMS/RMS order history until the order status is confirmed
        'TRADED' / 'COMPLETE', or fails if 'REJECTED' / 'CANCELLED'.
        Guarantees that exit orders are completely filled before re-entries fire,
        eliminating concurrent position margin spikes.
        Default poll interval is 5ms (0.005s) for ultra-low latency execution.
        """
        client = self._get_client(allow_force=False)
        if client is None:
            return {"filled": False, "status": "NO_CLIENT", "error": "Kotak Neo client not authenticated."}

        oid_str = str(order_id).strip()
        if "," in oid_str:
            # Unified single-loop batch polling across all slices: zero redundant REST calls or thread pool exhaustion!
            child_ids = [c.strip() for c in oid_str.split(",") if c.strip()]
            self._ensure_order_feed_started(client)
            resolved: Dict[str, Dict[str, Any]] = {}
            start_b = time.time()
            base_poll = max(0.035, float(poll_interval_sec or 0.04))
            poll_b = 0
            while time.time() - start_b < timeout_sec:
                poll_b += 1
                # 1. Check WebSocket order push cache in memory (O(1))
                with self._ws_order_feed_lock:
                    for cid in child_ids:
                        if cid in resolved:
                            continue
                        wu = self._ws_order_updates.get(cid)
                        if not wu:
                            continue
                        st_u = str(wu.get("status") or "").lower()
                        if any(w in st_u for w in ("trad", "complete", "fill")) and "unfill" not in st_u:
                            resolved[cid] = {
                                "filled": True, "status": "COMPLETE", "order_id": cid,
                                "price": float(wu.get("avg_price") or 0.0),
                                "filled_quantity": int(wu.get("filled_quantity") or 0),
                                "exchange_filled_time": wu.get("exchange_filled_time") or _now_ist_ms_str(),
                            }
                        elif st_u in ("rejected", "cancelled"):
                            resolved[cid] = {
                                "filled": False, "status": st_u.upper(), "order_id": cid,
                                "error": wu.get("rej_reason") or f"Order {st_u}",
                            }
                if len(resolved) >= len(child_ids):
                    break

                # 2. Single-flight shared orderbook check for all remaining slices
                try:
                    ob = self.get_order_book(force=(poll_b > 1), max_age_sec=0.04) or []
                    ob_by_id = {str(o.get("order_id") or "").strip(): o for o in ob if o.get("order_id")}
                    for cid in child_ids:
                        if cid in resolved:
                            continue
                        o = ob_by_id.get(cid)
                        if not o:
                            continue
                        st = str(o.get("status", "")).upper()
                        if "COMP" in st or "TRAD" in st:
                            resolved[cid] = {
                                "filled": True, "status": "COMPLETE", "order_id": cid,
                                "price": float(o.get("average_price") or o.get("price") or 0.0),
                                "filled_quantity": int(o.get("filled_quantity") or o.get("quantity") or 0),
                                "exchange_filled_time": _format_fill_ts_ms(o.get("order_timestamp")),
                            }
                        elif "REJ" in st or "CAN" in st:
                            resolved[cid] = {
                                "filled": False, "status": st, "order_id": cid,
                                "error": o.get("status_message") or "Order rejected/cancelled",
                            }
                except Exception:
                    pass
                if len(resolved) >= len(child_ids):
                    break

                step_s = base_poll if poll_b <= 4 else (0.08 if poll_b <= 10 else 0.15)
                time.sleep(step_s)

            # Final authoritative snapshot check for any unresolved slices
            if len(resolved) < len(child_ids):
                try:
                    ob = self.get_order_book(force=True) or []
                    ob_by_id = {str(o.get("order_id") or "").strip(): o for o in ob if o.get("order_id")}
                    for cid in child_ids:
                        if cid in resolved:
                            continue
                        o = ob_by_id.get(cid)
                        if o:
                            st = str(o.get("status", "")).upper()
                            if "COMP" in st or "TRAD" in st:
                                resolved[cid] = {
                                    "filled": True, "status": "COMPLETE", "order_id": cid,
                                    "price": float(o.get("average_price") or o.get("price") or 0.0),
                                    "filled_quantity": int(o.get("filled_quantity") or o.get("quantity") or 0),
                                    "exchange_filled_time": _format_fill_ts_ms(o.get("order_timestamp")),
                                }
                            elif "REJ" in st or "CAN" in st:
                                resolved[cid] = {
                                    "filled": False, "status": st, "order_id": cid,
                                    "error": o.get("status_message") or "Order rejected/cancelled",
                                }
                            else:
                                resolved[cid] = {
                                    "filled": False, "status": "OPEN", "is_open": True, "timed_out": True,
                                    "order_id": cid, "price": float(o.get("price") or 0.0),
                                    "error": "Order resting open on exchange",
                                }
                except Exception:
                    pass

            child_f_qty = 0
            child_val = 0.0
            filled_ids = []
            open_ids = []
            failed_ids = []
            first_err = None
            first_fill_ts = None
            for cid in child_ids:
                r = resolved.get(cid) or {"filled": False, "status": "TIMEOUT", "timed_out": True, "order_id": cid, "error": f"Timed out after {timeout_sec}s"}
                if r.get("filled"):
                    filled_ids.append(cid)
                    q = int(r.get("filled_quantity") or 0)
                    p = float(r.get("price") or 0.0)
                    child_f_qty += q
                    child_val += (max(1, q) * p) if p > 0 else 0.0
                    if not first_fill_ts and r.get("exchange_filled_time"):
                        first_fill_ts = r.get("exchange_filled_time")
                elif r.get("is_open") or r.get("timed_out") or r.get("status") in ("OPEN", "TIMEOUT", "TRIGGER PENDING"):
                    open_ids.append(cid)
                    if not first_err:
                        first_err = r.get("error") or r.get("status")
                else:
                    failed_ids.append(cid)
                    if not first_err:
                        first_err = r.get("error") or r.get("status")

            all_filled = (len(filled_ids) == len(child_ids)) and len(child_ids) > 0
            vwap = round(child_val / max(1, child_f_qty), 2) if child_f_qty > 0 and child_val > 0 else 0.0
            if not all_filled and filled_ids and vwap <= 0:
                prcs = [float(resolved[c].get("price") or 0.0) for c in filled_ids if float(resolved[c].get("price") or 0.0) > 0]
                vwap = round(sum(prcs) / len(prcs), 2) if prcs else 0.0
            agg_status = "COMPLETE" if all_filled else ("OPEN" if open_ids and not failed_ids else ("PARTIAL" if filled_ids else (resolved.get(child_ids[0], {}).get("status") or "TIMEOUT")))
            return {
                "filled": all_filled,
                "partial_filled": (not all_filled and len(filled_ids) > 0),
                "is_open": bool(open_ids and not failed_ids),
                "timed_out": bool(open_ids and not failed_ids),
                "status": agg_status,
                "order_id": oid_str,
                "price": vwap,
                "filled_quantity": child_f_qty,
                "filled_order_ids": filled_ids,
                "open_order_ids": open_ids,
                "failed_order_ids": failed_ids,
                "child_results": resolved,
                "exchange_filled_time": first_fill_ts or _now_ist_ms_str(),
                "error": first_err if not all_filled else None,
            }

        start_t = time.time()
        # Fast-poll floor (35ms) with OrderFeed WebSocket push wakeup + single-flight orderbook fallback
        self._ensure_order_feed_started(client)
        with self._ws_order_feed_lock:
            ws_ev = self._ws_order_events.setdefault(oid_str, threading.Event())
        base_poll = max(0.035, float(poll_interval_sec or 0.05))
        poll_count = 0
        logger.debug(f"[Kotak Neo] Polling order {oid_str} until FILLED (timeout={timeout_sec}s, base_poll={base_poll}s)...")

        def _check_ws_push() -> Optional[Dict[str, Any]]:
            with self._ws_order_feed_lock:
                wu = self._ws_order_updates.get(oid_str)
            if not wu:
                return None
            st_u = str(wu.get("status") or "").lower()
            if any(w in st_u for w in ("trad", "complete", "fill")) and "unfill" not in st_u:
                return {
                    "filled": True,
                    "status": "COMPLETE",
                    "order_id": oid_str,
                    "price": float(wu.get("avg_price") or 0.0),
                    "filled_quantity": int(wu.get("filled_quantity") or 0),
                    "exchange_filled_time": wu.get("exchange_filled_time") or _now_ist_ms_str(),
                    "via_ws": True,
                }
            if st_u in ("rejected", "cancelled"):
                rej_m = wu.get("rej_reason") or f"Order {st_u}"
                rej_m_low = str(rej_m).lower()
                if any(k in rej_m_low for k in ("adapter has been logged off", "adapter is logged off", "adapter is down", "adapter down")):
                    rej_m = f"{rej_m} (Market Closed: Exchange Gateway is offline outside trading hours / on holidays)"
                return {
                    "filled": False,
                    "status": st_u.upper(),
                    "order_id": oid_str,
                    "error": rej_m,
                    "via_ws": True,
                }
            return None

        def _check_ob_for_oid(force_ob: bool, max_age: float = 0.20) -> Optional[Dict[str, Any]]:
            try:
                ob = self.get_order_book(force=force_ob, max_age_sec=max_age)
                for o in ob:
                    if str(o.get("order_id")) == oid_str:
                        st = str(o.get("status", "")).upper()
                        if "COMP" in st or "TRAD" in st:
                            return {
                                "filled": True,
                                "status": "COMPLETE",
                                "order_id": oid_str,
                                "price": float(o.get("average_price") or o.get("price") or 0.0),
                                "filled_quantity": int(o.get("filled_quantity") or o.get("quantity") or 0),
                                "exchange_filled_time": _format_fill_ts_ms(o.get("order_timestamp")),
                            }
                        elif "REJ" in st or "CAN" in st:
                            return {
                                "filled": False,
                                "status": st,
                                "order_id": oid_str,
                                "error": o.get("status_message") or "Order rejected/cancelled",
                            }
            except Exception:
                pass
            return None

        try:
            while time.time() - start_t < timeout_sec:
                poll_count += 1
                ws_hit = _check_ws_push()
                if ws_hit:
                    return ws_hit
                # Use single-flight shared orderbook first (40ms max age) so parallel leg fills never hit 100025 rate limits
                ob_fast = _check_ob_for_oid(force_ob=(poll_count > 1), max_age=0.04)
                if ob_fast:
                    return ob_fast
                rate_limited = time.time() < getattr(self, "_hist_rl_until", 0.0)
                if not rate_limited and poll_count % 3 == 0:
                    try:
                        hist = client.order_history(order_id=oid_str)
                        if isinstance(hist, dict) and (
                            hist.get("stCode") in (100025, 429)
                            or "rate limit" in str(hist).lower()
                            or "too many request" in str(hist).lower()
                        ):
                            rate_limited = True
                            self._hist_rl_until = time.time() + 0.45
                            items = []
                        else:
                            items = []
                            if isinstance(hist, dict):
                                d = hist.get("data")
                                if isinstance(d, list):
                                    items = d
                                elif isinstance(d, dict):
                                    items = d.get("data", []) if isinstance(d.get("data"), list) else [d]
                            elif isinstance(hist, list):
                                items = hist

                        if items and isinstance(items, list):
                            # Filter strictly by target order_id to prevent matching previous trades
                            matched_items = [
                                it for it in items
                                if not (it.get("nOrdNo") or it.get("order_id") or it.get("ordNo"))
                                or str(it.get("nOrdNo") or it.get("order_id") or it.get("ordNo") or "").strip() == oid_str
                            ]
                            traded_it = next((it for it in matched_items if any(w in str(it.get("ordSt", "")).lower() for w in ("trad", "complete", "fill")) and "unfill" not in str(it.get("ordSt", "")).lower()), None)
                            if traded_it:
                                avg_p = float(traded_it.get("avgPrc", traded_it.get("prc", 0.0)) or 0.0)
                                f_qty = int(traded_it.get("fldQty", traded_it.get("qty", 0)) or 0)
                                fill_ist = _format_fill_ts_ms(traded_it.get("exchTm") or traded_it.get("ordDtTm"))
                                logger.info(f"[Kotak Neo] Order {oid_str} confirmed FILLED: avg_price={avg_p}, qty={f_qty}")
                                return {
                                    "filled": True,
                                    "status": "COMPLETE",
                                    "order_id": oid_str,
                                    "price": avg_p,
                                    "filled_quantity": f_qty,
                                    "exchange_filled_time": fill_ist,
                                    "data": traded_it,
                                }
                            # If any item is open or trigger pending, order is alive
                            open_it = next((it for it in matched_items if any(w in str(it.get("ordSt", "")).upper() for w in ("TRIG", "TRIGGER", "OPEN", "PEND", "REQ", "SUBMIT", "MODIF"))), None)
                            if not open_it:
                                # Check rejected or cancelled only if no open or trigger status exists
                                canc_it = next((it for it in matched_items if str(it.get("ordSt", "")).lower() in ("rejected", "cancelled")), None)
                                if canc_it:
                                    st = str(canc_it.get("ordSt", "")).lower()
                                    rej_msg = canc_it.get("rejRsn") or canc_it.get("rejLongDesc") or canc_it.get("rejShortDesc") or f"Order {st}"
                                    logger.warning(f"[Kotak Neo] Order {oid_str} not filled: status='{st}', reason='{rej_msg}'")
                                    rej_low = str(rej_msg).lower()
                                    if any(k in rej_low for k in ("adapter has been logged off", "adapter is logged off", "adapter is down", "adapter down")):
                                        rej_msg = f"{rej_msg} (Market Closed: Exchange Gateway is offline outside trading hours / on holidays)"
                                    return {
                                        "filled": False,
                                        "status": st.upper(),
                                        "order_id": oid_str,
                                        "error": rej_msg,
                                        "data": canc_it,
                                    }
                    except Exception as e:
                        if "429" in str(e) or "rate limit" in str(e).lower():
                            rate_limited = True
                            self._hist_rl_until = time.time() + 0.45
                        logger.debug(f"[Kotak Neo] Exception checking order {oid_str} history: {e}")

                # Cross-check shared single-flight order book every 3rd poll or immediately if order_history was rate-limited
                if rate_limited or (poll_count % 3 == 0):
                    ob_hit = _check_ob_for_oid(force_ob=True, max_age=0.20)
                    if ob_hit:
                        return ob_hit

                # Fast adaptive polling with instant OrderFeed Event wakeup: 35-50ms -> 80ms -> 150ms -> 250ms
                if rate_limited:
                    step_sleep = 0.35
                else:
                    step_sleep = base_poll if poll_count <= 4 else (0.08 if poll_count <= 10 else (0.15 if poll_count <= 18 else 0.25))
                ws_ev.wait(timeout=max(base_poll, step_sleep))
                if ws_ev.is_set():
                    ws_ev.clear()
                    ws_hit_w = _check_ws_push()
                    if ws_hit_w:
                        return ws_hit_w
        finally:
            with self._ws_order_feed_lock:
                self._ws_order_events.pop(oid_str, None)

        # Fallback check against active broker order report (force=True to avoid stale cache)
        try:
            ob = self.get_order_book(force=True)
            for o in ob:
                if str(o.get("order_id")) == oid_str:
                    st = str(o.get("status", "")).upper()
                    if "COMP" in st or "TRAD" in st:
                        return {
                            "filled": True,
                            "status": "COMPLETE",
                            "order_id": oid_str,
                            "price": float(o.get("average_price") or o.get("price") or 0.0),
                            "filled_quantity": int(o.get("filled_quantity") or o.get("quantity") or 0),
                        }
                    elif "REJ" in st or "CAN" in st:
                        return {
                            "filled": False,
                            "status": st,
                            "order_id": oid_str,
                            "error": o.get("status_message") or "Order rejected/cancelled",
                        }
                    elif any(w in st for w in ("OPEN", "PEND", "TRIG", "TRIGGER", "VALID")):
                        return {
                            "filled": False,
                            "status": "OPEN",
                            "is_open": True,
                            "timed_out": True,
                            "order_id": oid_str,
                            "price": float(o.get("price") or 0.0),
                            "error": "Order resting open on exchange",
                        }
        except Exception:
            pass

        logger.warning(f"[Kotak Neo] Order {oid_str} wait_for_order_fill timed out after {timeout_sec}s")
        return {"filled": False, "status": "TIMEOUT", "order_id": oid_str, "error": f"Timed out after {timeout_sec}s"}

    def get_order_book(self, force: bool = False, max_age_sec: float = 1.5) -> List[Dict[str, Any]]:
        now_ts = time.time()
        cache_age = now_ts - getattr(self, "_order_book_cache_ts", 0.0)
        if not force and cache_age < max_age_sec:
            return list(self._order_book_cache) if getattr(self, "_order_book_cache", None) else []

        client = self._get_client(allow_force=False)
        if client is None:
            return []

        ob_lock = getattr(self, "_order_book_lock", None) or self._lock
        with ob_lock:
            now_ts = time.time()
            cache_age = now_ts - getattr(self, "_order_book_cache_ts", 0.0)
            # Single-flight coalescing: share a <40ms-fresh snapshot across concurrent threads on force=True
            if cache_age < (0.04 if force else max_age_sec):
                return list(self._order_book_cache) if getattr(self, "_order_book_cache", None) else []
            if now_ts < getattr(self, "_order_book_rl_until", 0.0):
                return list(self._order_book_cache) if getattr(self, "_order_book_cache", None) else []

            try:
                res = client.order_report()
                if kotak_auth.is_auth_error_response(res):
                    logger.warning("[Kotak Neo] order_report() returned auth/session error. Refreshing session and retrying...")
                    kotak_auth.invalidate_session(expected_client=client)
                    fresh_cli = kotak_auth.get_authenticated_client(force=True)
                    if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                        client = fresh_cli
                        res = client.order_report()
                if isinstance(res, dict) and (res.get("stCode") in (100025, 429) or "rate limit" in str(res).lower() or res.get("stat") == "too many request received"):
                    # Brief 0.45s rate-limit cooldown instead of freezing the orderbook cache for 5 seconds
                    self._order_book_rl_until = time.time() + 0.45
                    return list(self._order_book_cache) if getattr(self, "_order_book_cache", None) else []

                data = res.get("data") if isinstance(res, dict) else res
                if not isinstance(data, list):
                    return list(self._order_book_cache) if getattr(self, "_order_book_cache", None) else []

                standardized = []
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    # Map Kotak Neo order fields to unified schema
                    oid = str(item.get("nOrdNo") or item.get("order_id") or "")
                    tsym = item.get("trdSym") or item.get("trading_symbol") or ""
                    tt = "BUY" if str(item.get("trnsTp", "")).upper() in ("B", "BUY") else "SELL"
                    status_raw = str(item.get("ordSt", item.get("status", "OPEN"))).upper().strip()

                    if any(w in status_raw for w in ("TRAD", "FILL", "COMPLETE")):
                        status = "COMPLETE"
                    elif any(w in status_raw for w in ("TRIG", "TRIGGER")):
                        status = "TRIGGER PENDING"
                    elif any(w in status_raw for w in ("OPEN", "PENDING", "REQ", "SUBMIT", "MODIF")):
                        status = "OPEN"
                    elif any(w in status_raw for w in ("CANC", "CANCELLED", "CANCELED")):
                        status = "CANCELLED"
                    elif any(w in status_raw for w in ("REJ", "REJECTED")):
                        status = "REJECTED"
                    else:
                        status = "OPEN"

                    qty = int(item.get("qty", item.get("quantity", 0)) or 0)
                    f_qty = int(item.get("fldQty", item.get("filled_quantity", 0)) or 0)
                    prc = float(item.get("prc", item.get("price", 0.0)) or 0.0)
                    avg_prc = float(item.get("avgPrc", item.get("average_price", prc)) or prc)
                    trg_prc = float(item.get("trgPrc", item.get("trigger_price", 0.0)) or 0.0)
                    ot_raw = str(item.get("prcTp") or item.get("order_type") or "").upper().strip()

                    standardized.append({
                        "order_id": oid,
                        "trading_symbol": tsym,
                        "instrument_token": str(item.get("tok") or item.get("instrument_token") or ""),
                        "transaction_type": tt,
                        "status": status,
                        "quantity": qty,
                        "filled_quantity": f_qty,
                        "pending_quantity": max(0, qty - f_qty),
                        "price": prc,
                        "average_price": avg_prc,
                        "trigger_price": trg_prc,
                        "order_type": ot_raw,
                        "order_timestamp": item.get("ordDtTm") or item.get("order_timestamp") or time.strftime("%H:%M:%S"),
                        "status_message": item.get("rejRsn") or item.get("status_message") or "",
                        "product": item.get("prod", "MIS"),
                        "client_id": item.get("actId") or "Kotak Neo",
                        "tag": str(item.get("guiOrdId") or item.get("tag") or item.get("remarks") or item.get("tok") or ""),
                    })
                self._order_book_cache = standardized
                self._order_book_cache_ts = time.time()
                return standardized

            except Exception as e:
                if kotak_auth.is_auth_error_text(str(e)):
                    logger.warning(f"[Kotak Neo] order_report() auth exception ({e}). Refreshing session...")
                    try:
                        kotak_auth.invalidate_session(expected_client=client)
                        fresh_cli = kotak_auth.get_authenticated_client(force=True)
                        if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                            res2 = fresh_cli.order_report()
                            data2 = res2.get("data") if isinstance(res2, dict) else res2
                            if isinstance(data2, list):
                                res = res2
                    except Exception:
                        pass
                logger.error(f"[Kotak Neo] Exception reading order report: {e}")
                return list(self._order_book_cache) if getattr(self, "_order_book_cache", None) else []

    def get_positions(self, force: bool = False, _auth_retried: bool = False) -> List[Dict[str, Any]]:
        now_ts = time.time()
        if not force and (now_ts - getattr(self, "_positions_cache_ts", 0.0)) < 2.0:
            return list(self._positions_cache) if self._positions_cache else []

        client = self._get_client(allow_force=False)
        if client is None:
            return list(self._positions_cache) if self._positions_cache else []

        self._positions_cache_ts = now_ts
        try:
            res = client.positions()
            if kotak_auth.is_auth_error_response(res) and not _auth_retried:
                logger.warning("[Kotak Neo] positions() returned auth/session error. Refreshing session and retrying...")
                kotak_auth.invalidate_session(expected_client=client)
                fresh_cli = kotak_auth.get_authenticated_client(force=True)
                if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                    return self.get_positions(force=True, _auth_retried=True)
            if isinstance(res, dict) and (res.get("stCode") == 100025 or "rate limit" in str(res).lower() or res.get("stat") == "too many request received"):
                self._positions_cache_ts = now_ts + 3.5
                return list(self._positions_cache) if self._positions_cache else []

            data = res.get("data") if isinstance(res, dict) else res
            if not isinstance(data, list):
                return list(self._positions_cache) if self._positions_cache else []

            standardized = []
            for item in data:
                if not isinstance(item, dict):
                    continue

                def _safe_float(val, d=0.0):
                    try:
                        if val is None or val == "":
                            return d
                        f = float(val)
                        return f if not math.isnan(f) else d
                    except (ValueError, TypeError):
                        return d

                def _safe_int(val, d=0):
                    try:
                        if val is None or val == "":
                            return d
                        return int(float(val))
                    except (ValueError, TypeError):
                        return d

                # Kotak Neo positions provide:
                # 'flBuyQty' & 'flSellQty' (day filled) and 'cfBuyQty' & 'cfSellQty' (carry forward)
                fl_buy = _safe_int(item.get("flBuyQty"))
                fl_sell = _safe_int(item.get("flSellQty"))
                cf_buy = _safe_int(item.get("cfBuyQty"))
                cf_sell = _safe_int(item.get("cfSellQty"))

                tot_buy_qty = (fl_buy + cf_buy) if (fl_buy + cf_buy) > 0 else (_safe_int(item.get("buyQty")) or _safe_int(item.get("buy_quantity")))
                tot_sell_qty = (fl_sell + cf_sell) if (fl_sell + cf_sell) > 0 else (_safe_int(item.get("sellQty")) or _safe_int(item.get("sell_quantity")))

                if item.get("netQty") is not None:
                    net_qty = _safe_int(item.get("netQty"))
                elif item.get("quantity") is not None:
                    net_qty = _safe_int(item.get("quantity"))
                else:
                    net_qty = tot_buy_qty - tot_sell_qty

                tsym = str(item.get("trdSym", item.get("trading_symbol", "")) or "")

                fl_buy_amt = _safe_float(item.get("buyAmt"))
                cf_buy_amt = _safe_float(item.get("cfBuyAmt"))
                fl_sell_amt = _safe_float(item.get("sellAmt"))
                cf_sell_amt = _safe_float(item.get("cfSellAmt"))

                tot_buy_amt = (fl_buy_amt + cf_buy_amt) if (fl_buy_amt + cf_buy_amt) > 0 else _safe_float(item.get("buy_amt"))
                tot_sell_amt = (fl_sell_amt + cf_sell_amt) if (fl_sell_amt + cf_sell_amt) > 0 else _safe_float(item.get("sell_amt"))

                buy_avg = (tot_buy_amt / tot_buy_qty) if tot_buy_qty > 0 else (_safe_float(item.get("buyAvgPrc")) or _safe_float(item.get("buy_avg")))
                sell_avg = (tot_sell_amt / tot_sell_qty) if tot_sell_qty > 0 else (_safe_float(item.get("sellAvgPrc")) or _safe_float(item.get("sell_avg")))

                ltp = _safe_float(item.get("ltp") or item.get("last_price"))
                pnl = _safe_float(item.get("urmtom") or item.get("urMtom") or item.get("pnl"))
                rpnl = _safe_float(item.get("rpnl") or item.get("realizedPnl") or item.get("rPnl"))
                ikey = str(item.get("tok", item.get("instrument_token", item.get("instrument_key", ""))) or "")
                ex_seg = str(item.get("exSeg") or "nse_fo").strip()
                inferred_lot = get_lot_size_for_symbol(tsym, f"{ex_seg.upper()}|{ikey}")
                lot_size = _safe_int(item.get("lotSz") or item.get("brdLtQty") or inferred_lot)
                if lot_size <= 0:
                    lot_size = inferred_lot

                avg_price = buy_avg if net_qty > 0 else (sell_avg if net_qty < 0 else (((buy_avg + sell_avg) / 2.0) if (buy_avg > 0 and sell_avg > 0) else (buy_avg or sell_avg)))

                disp_sym = _KOTAK_TOKEN_MAP.get(ikey, tsym) or tsym

                standardized.append({
                    "symbol": disp_sym,
                    "trading_symbol": tsym,
                    "instrument_key": ikey,
                    "token": ikey,
                    "quantity": net_qty,
                    "net_qty": net_qty,
                    "lots": max(1, abs(net_qty) // lot_size) if abs(net_qty) > 0 else 0,
                    "lot_size": lot_size,
                    "buy_quantity": tot_buy_qty,
                    "sell_quantity": tot_sell_qty,
                    "buy_qty": tot_buy_qty,
                    "sell_qty": tot_sell_qty,
                    "buy_avg": round(buy_avg, 2),
                    "sell_avg": round(sell_avg, 2),
                    "average_price": round(avg_price, 2),
                    "avg_price": round(avg_price, 2),
                    "last_price": round(ltp, 2),
                    "ltp": round(ltp, 2),
                    "pnl": round(pnl, 2),
                    "realised_pnl": round(rpnl, 2),
                    "strike_price": _safe_float(item.get("stkPrc")),
                    "option_type": str(item.get("optTp") or "").upper(),
                    "expiry_date": str(item.get("expDt") or ""),
                    "product": item.get("prod", "NRML"),
                    "exchange_segment": ex_seg,
                    "client_id": item.get("actId") or "Kotak Neo Live"
                })

            # Backfill live LTP and Unrealized PnL if broker positions payload lacks real-time ticks
            open_tokens = [
                f"{str(p.get('exchange_segment') or 'nse_fo').upper()}|{p['token']}"
                for p in standardized if p["net_qty"] != 0 and p.get("token")
            ]
            if open_tokens:
                try:
                    quotes = self.get_live_quotes(open_tokens)
                    for p in standardized:
                        tok = p.get("token")
                        seg_u = str(p.get("exchange_segment") or "nse_fo").upper()
                        tsym_key = p.get("trading_symbol")
                        q = (
                            quotes.get(f"{seg_u}|{tok}")
                            or quotes.get(tok)
                            or quotes.get(f"MCX_FO|{tok}")
                            or quotes.get(f"NSE_FO|{tok}")
                            or quotes.get(f"BSE_FO|{tok}")
                            or quotes.get(f"NSE_COM|{tok}")
                            or quotes.get(tsym_key)
                        )
                        if q and _safe_float(q.get("ltp")) > 0:
                            live_p = _safe_float(q["ltp"])
                            p["ltp"] = round(live_p, 2)
                            p["last_price"] = round(live_p, 2)
                            und_k = config.canonical_symbol_underlying(tsym_key or p.get("symbol", ""), seg_u)
                            pnl_mult = float(getattr(config, "PNL_MULTIPLIERS", {}).get(und_k, 1.0))
                            if p["net_qty"] > 0 and p["avg_price"] > 0:
                                p["pnl"] = round((live_p - p["avg_price"]) * p["net_qty"] * pnl_mult, 2)
                            elif p["net_qty"] < 0 and p["avg_price"] > 0:
                                p["pnl"] = round((p["avg_price"] - live_p) * abs(p["net_qty"]) * pnl_mult, 2)
                except Exception as q_err:
                    logger.debug(f"[Kotak Neo] Backfill live quotes note: {q_err}")

            self._positions_cache = standardized
            self._positions_cache_ts = time.time()
            return standardized
        except Exception as e:
            if kotak_auth.is_auth_error_text(str(e)) and not _auth_retried:
                logger.warning(f"[Kotak Neo] positions() auth exception ({e}). Refreshing session and retrying...")
                kotak_auth.invalidate_session(expected_client=client)
                fresh_cli = kotak_auth.get_authenticated_client(force=True)
                if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                    return self.get_positions(force=True, _auth_retried=True)
            logger.error(f"[Kotak Neo] Exception fetching positions: {e}")
            return list(self._positions_cache) if self._positions_cache else []

    def get_funds(self, force_refresh: bool = False, _auth_retried: bool = False) -> Dict[str, Any]:
        now_ts = time.time()
        if not force_refresh and (now_ts - getattr(self, "_funds_cache_ts", 0.0)) < 2.5:
            return self._funds_cache if self._funds_cache else {"available_margin": 0.0, "used_margin": 0.0, "net_cash": 0.0}

        client = self._get_client(allow_force=False)
        if client is None:
            return self._funds_cache if self._funds_cache else {"available_margin": 0.0, "used_margin": 0.0, "net_cash": 0.0}

        self._funds_cache_ts = now_ts
        try:
            res = client.limits()
            if kotak_auth.is_auth_error_response(res) and not _auth_retried:
                logger.warning("[Kotak Neo] limits() returned auth/session error. Refreshing session and retrying...")
                kotak_auth.invalidate_session(expected_client=client)
                fresh_cli = kotak_auth.get_authenticated_client(force=True)
                if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                    return self.get_funds(force_refresh=True, _auth_retried=True)
            if isinstance(res, dict) and (res.get("stCode") == 100025 or "rate limit" in str(res).lower() or res.get("stat") == "too many request received"):
                self._funds_cache_ts = now_ts + 3.5
                return self._funds_cache if self._funds_cache else {"available_margin": 0.0, "used_margin": 0.0, "net_cash": 0.0}

            data = res.get("data") if (isinstance(res, dict) and "data" in res and isinstance(res["data"], dict)) else res
            if isinstance(data, list) and len(data) > 0 and isinstance(data[0], dict):
                data = data[0]

            if isinstance(data, dict):
                avail = float(data.get("Net") or data.get("net") or data.get("availableMargin") or data.get("available_margin") or 0.0)
                used = float(data.get("MarginUsed") or data.get("MarginUsedPrsnt") or data.get("utilizedMargin") or data.get("marginUsed") or 0.0)
                collateral = float(data.get("CollateralValue") or data.get("Collateral") or data.get("collateral") or 0.0)
                span = float(data.get("SpanMarginPrsnt") or data.get("FoSpanrgnNrmlPrsnt") or 0.0)
                exposure = float(data.get("ExposureMarginPrsnt") or data.get("FoExpMrgnNrmlPrsnt") or 0.0)
                payin = float(data.get("RmsPayInAmt") or data.get("payin") or 0.0)
                unavailable = float(data.get("DeliveryMarginPresent") or data.get("CncSellcrdPresent") or 0.0)
                total = round(avail + used, 2)

                res_dict = {
                    "available_margin": avail,
                    "available_cash": avail,
                    "used_margin": used,
                    "collateral_margin": collateral,
                    "span_margin": span,
                    "exposure_margin": exposure,
                    "payin_amount": payin,
                    "unavailable_to_trade": unavailable,
                    "net_cash": total,
                    "total_margin": total,
                    "raw": data
                }
                self._funds_cache = res_dict
                self._funds_cache_ts = now_ts
                return res_dict
            return {"available_margin": 0.0, "used_margin": 0.0, "net_cash": 0.0}
        except Exception as e:
            if kotak_auth.is_auth_error_text(str(e)) and not _auth_retried:
                logger.warning(f"[Kotak Neo] limits() auth exception ({e}). Refreshing session and retrying...")
                kotak_auth.invalidate_session(expected_client=client)
                fresh_cli = kotak_auth.get_authenticated_client(force=True)
                if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                    return self.get_funds(force_refresh=True, _auth_retried=True)
            logger.error(f"[Kotak Neo] Exception fetching funds: {e}")
            return self._funds_cache or {"available_margin": 0.0, "used_margin": 0.0, "net_cash": 0.0}

    def get_live_quotes(self, instrument_tokens: List[str]) -> Dict[str, Any]:
        client = self._get_client(allow_force=False)
        if client is None or not instrument_tokens:
            return {}

        try:
            import straddle_engine
            now_ts = time.time()
            remaining_tokens = list(instrument_tokens)

            # If Kotak recently returned 429 Too Many Requests, serve from cache to prevent API flooding
            if (now_ts - getattr(self, "_last_429_ts", 0.0)) < 2.0:
                cached_res = {}
                for tok in remaining_tokens:
                    raw_tok = str(tok).strip()
                    if raw_tok in self._quotes_cache:
                        cached_res[raw_tok] = self._quotes_cache[raw_tok]
                return cached_res

            quotes_data = {}
            # 0. Ultra-Fast Upstox Primary Data Feed (frees Kotak Neo 100% for order execution)
            try:
                from upstox_feed import get_upstox_quotes
                upx_res = get_upstox_quotes(remaining_tokens, ttl_sec=0.15)
                if upx_res:
                    now_u = time.time()
                    for uk, uq in upx_res.items():
                        quotes_data[uk] = uq
                        self._quotes_cache[uk] = uq
                        self._quotes_cache_ts[uk] = now_u
                    remaining_tokens = [t for t in remaining_tokens if str(t).strip() not in quotes_data]
                    if not remaining_tokens:
                        return quotes_data
            except Exception:
                pass

            req_tokens = []
            tokens_to_fetch = []

            # Mapping for index symbols to Kotak Neo cm tokens
            index_neo_tokens = {
                "NIFTY": ("Nifty 50", "nse_cm"),
                "BANKNIFTY": ("Nifty Bank", "nse_cm"),
                "FINNIFTY": ("Nifty Fin Service", "nse_cm"),
                "MIDCPNIFTY": ("NIFTY MID SELECT", "nse_cm"),
                "SENSEX": ("SENSEX", "bse_cm"),
                "BANKEX": ("BANKEX", "bse_cm"),
                "NSE_INDEX|NIFTY 50": ("Nifty 50", "nse_cm"),
                "NSE_INDEX|NIFTY BANK": ("Nifty Bank", "nse_cm"),
                "NSE_INDEX|NIFTY FIN SERVICE": ("Nifty Fin Service", "nse_cm"),
                "NSE_INDEX|NIFTY MID SELECT": ("NIFTY MID SELECT", "nse_cm"),
                "BSE_INDEX|SENSEX": ("SENSEX", "bse_cm"),
                "BSE_INDEX|BANKEX": ("BANKEX", "bse_cm"),
            }

            comm_fut_map = {
                "GOLD": ("495213", "mcx_fo"),
                "GOLDM": ("571445", "mcx_fo"),
                "SILVER": ("495214", "mcx_fo"),
                "SILVERM": ("483080", "mcx_fo"),
                "CRUDEOIL": ("573422", "mcx_fo"),
                "CRUDEOILM": ("573423", "mcx_fo"),
                "CRUDEOIL_NSE": ("573422", "mcx_fo"),
                "CRUDEOILM_NSE": ("573423", "mcx_fo"),
                "NATURALGAS": ("574319", "mcx_fo"),
                "NATGASMINI": ("574320", "mcx_fo"),
                "COPPER": ("578634", "mcx_fo"),
            }
            # Override static tokens dynamically from latest synced UNDERLYING_KEYS / _KOTAK_TOKEN_INFO_MAP
            dyn_und_map = getattr(straddle_engine, "UNDERLYING_KEYS", {}) or {}
            for c_sym_k in list(comm_fut_map.keys()):
                lookup_k = "CRUDEOIL" if c_sym_k == "CRUDEOIL_NSE" else ("CRUDEOILM" if c_sym_k == "CRUDEOILM_NSE" else c_sym_k)
                dk = dyn_und_map.get(lookup_k)
                if dk and "|" in str(dk):
                    d_seg, d_tok = str(dk).split("|", 1)
                    if d_tok.isdigit() and int(d_tok) > 100:
                        comm_fut_map[c_sym_k] = (d_tok, d_seg.lower())

            for tok in remaining_tokens:
                raw_tok = str(tok).strip()
                if not raw_tok:
                    continue

                # Check recent memory cache (0.25s TTL for ultra-fast tick-by-tick real-time updates)
                if raw_tok in self._quotes_cache and (now_ts - self._quotes_cache_ts.get(raw_tok, 0)) < 0.25:
                    quotes_data[raw_tok] = self._quotes_cache[raw_tok]
                    continue

                clean_sym = raw_tok.split("|")[-1].strip().upper()
                if raw_tok.upper() in index_neo_tokens or clean_sym in index_neo_tokens:
                    idx_pair = index_neo_tokens.get(raw_tok.upper()) or index_neo_tokens.get(clean_sym)
                    if idx_pair:
                        req_tokens.append({"instrument_token": idx_pair[0], "exchange_segment": idx_pair[1]})
                        tokens_to_fetch.append(clean_sym)
                elif clean_sym in comm_fut_map or raw_tok in comm_fut_map:
                    tok_id, comm_seg = comm_fut_map.get(clean_sym) or comm_fut_map.get(raw_tok)
                    dyn_key = getattr(straddle_engine, "UNDERLYING_KEYS", {}).get(clean_sym)
                    if dyn_key and "|" in dyn_key:
                        tok_id = dyn_key.split("|")[-1]
                    if tok_id:
                        req_tokens.append({"instrument_token": tok_id, "exchange_segment": comm_seg})
                        tokens_to_fetch.append(clean_sym)
                else:
                    token_id = raw_tok.split("|")[-1].strip()
                    if not token_id.isdigit():
                        continue
                    seg = get_exchange_segment_for_symbol(raw_tok, raw_tok)
                    req_tokens.append({"instrument_token": token_id, "exchange_segment": seg})
                    tokens_to_fetch.append(raw_tok)

            if req_tokens:
                # De-duplicate tokens by (instrument_token, exchange_segment) to avoid Kotak 400 Bad Request
                deduped_tokens = []
                seen_tok_keys = set()
                for rt in req_tokens:
                    t_key = (str(rt.get("instrument_token")), str(rt.get("exchange_segment")).lower())
                    if t_key not in seen_tok_keys:
                        seen_tok_keys.add(t_key)
                        deduped_tokens.append(rt)
                req_tokens = deduped_tokens

                reverse_index = {
                    "Nifty 50": "NIFTY",
                    "Nifty Bank": "BANKNIFTY",
                    "Nifty Fin Service": "FINNIFTY",
                    "NIFTY MID SELECT": "MIDCPNIFTY",
                    "SENSEX": "SENSEX",
                    "BANKEX": "BANKEX",
                }

                reverse_comm = {
                    "495213": "GOLD", "571445": "GOLDM",
                    "495214": "SILVER", "483080": "SILVERM",
                    "573422": "CRUDEOIL", "573423": "CRUDEOILM",
                    "574319": "NATURALGAS", "574320": "NATGASMINI",
                    "578634": "COPPER"
                }
                # Also include dynamically resolved futures tokens (prefer canonical MCX names over *_NSE aliases)
                for c_k, c_ik in getattr(straddle_engine, "UNDERLYING_KEYS", {}).items():
                    if "|" in c_ik and not c_k.endswith("_NSE"):
                        reverse_comm[c_ik.split("|")[-1]] = c_k

                def _fetch_single_batch(b_tokens):
                    try:
                        # Enforce 50ms minimum spacing between Kotak REST calls for sub-50ms latency
                        with self._lock:
                            elapsed = time.time() - getattr(self, "_last_api_request_ts", 0.0)
                            if elapsed < 0.05:
                                time.sleep(0.05 - elapsed)
                            self._last_api_request_ts = time.time()
                        return client.quotes(instrument_tokens=b_tokens, quote_type="all")
                    except Exception as eb:
                        eb_str = str(eb).lower()
                        if "429" in eb_str or "too many request" in eb_str:
                            self._last_429_ts = time.time()
                            logger.debug("[Kotak Neo] Rate limited (429) during quotes. Throttling.")
                        elif kotak_auth.is_auth_error_text(eb_str):
                            logger.warning("[Kotak Neo] Auth/session error during quotes. Triggering session refresh...")
                            try:
                                kotak_auth.invalidate_session(expected_client=client)
                                kotak_auth.get_authenticated_client(force=True)
                            except Exception:
                                pass
                        logger.debug(f"[Kotak Neo] Batch quotes error: {eb}")
                        return None

                batches = [req_tokens[i:i + 40] for i in range(0, len(req_tokens), 40)]
                batch_results = []
                for b in batches:
                    res = _fetch_single_batch(b)
                    if res:
                        batch_results.append(res)
                    if len(batches) > 1:
                        time.sleep(0.1)

                for res in batch_results:
                    if not res:
                        continue
                    if isinstance(res, dict):
                        sc = res.get("stCode") or res.get("status_code") or res.get("code")
                        res_err = str(res.get("errMsg") or res.get("error") or res.get("message") or "").lower()
                        if sc == 429 or "too many request" in res_err or "rate limit" in res_err:
                            self._last_429_ts = time.time()
                            continue
                        if kotak_auth.is_auth_error_response(res):
                            logger.warning(f"[Kotak Neo] Auth/session error in quotes response ({sc}: {res_err}). Refreshing session...")
                            try:
                                kotak_auth.invalidate_session(expected_client=client)
                                fresh_cli = kotak_auth.get_authenticated_client(force=True)
                                if fresh_cli is not None and batches:
                                    retry_res = fresh_cli.quotes(instrument_tokens=batches[0], quote_type="all")
                                    if isinstance(retry_res, dict) and isinstance(retry_res.get("data"), list):
                                        res = retry_res
                            except Exception:
                                pass
                    try:
                        raw_list = res.get("data") if isinstance(res, dict) else res
                        if isinstance(raw_list, list):
                            for q in raw_list:
                                if not isinstance(q, dict):
                                    continue
                                tok = str(q.get("exchange_token") or q.get("instrument_token") or q.get("tok", ""))
                                best_bid = float(q.get("bid", 0.0) or (q.get("depth", {}).get("buy", [{}])[0].get("price", 0.0) if isinstance(q.get("depth"), dict) and q.get("depth", {}).get("buy") else 0.0))
                                best_ask = float(q.get("ask", 0.0) or (q.get("depth", {}).get("sell", [{}])[0].get("price", 0.0) if isinstance(q.get("depth"), dict) and q.get("depth", {}).get("sell") else 0.0))
                                q_ltp = float(q.get("ltp") or q.get("last_traded_price") or q.get("lp") or 0.0)
                                q_ohlc = q.get("ohlc") if isinstance(q.get("ohlc"), dict) else {}
                                q_prev_close = float(q_ohlc.get("close") or q.get("close") or q.get("pClose") or q.get("prev_close") or 0.0)
                                q_net_chg = float(q.get("change") or q.get("net_change") or 0.0)
                                if q_net_chg == 0.0 and q_prev_close > 0.0 and q_ltp > 0.0:
                                    q_net_chg = round(q_ltp - q_prev_close, 2)
                                q_high_rng = float(q.get("high_price_range") or q.get("upper_circuit_limit") or q.get("upper_ckt") or 0.0)
                                q_low_rng = float(q.get("low_price_range") or q.get("lower_circuit_limit") or q.get("lower_ckt") or 0.0)
                                entry = {
                                    "ltp": q_ltp,
                                    "bid": best_bid,
                                    "ask": best_ask,
                                    "close": q_prev_close,
                                    "prev_close": q_prev_close,
                                    "net_change": q_net_chg,
                                    "high_price_range": q_high_rng,
                                    "low_price_range": q_low_rng,
                                    "oi": int(q.get("open_int", q.get("oi", 0)) or 0),
                                    "volume": int(q.get("last_volume", q.get("vol", 0)) or 0)
                                }
                                if tok:
                                    quotes_data[tok] = entry
                                    quotes_data[f"NSE_FO|{tok}"] = entry
                                    quotes_data[f"BSE_FO|{tok}"] = entry
                                    quotes_data[f"MCX_FO|{tok}"] = entry
                                    quotes_data[f"NSE_COM|{tok}"] = entry
                                    self._quotes_cache[tok] = entry
                                    self._quotes_cache[f"NSE_FO|{tok}"] = entry
                                    self._quotes_cache[f"BSE_FO|{tok}"] = entry
                                    self._quotes_cache[f"MCX_FO|{tok}"] = entry
                                    self._quotes_cache[f"NSE_COM|{tok}"] = entry
                                    self._quotes_cache_ts[tok] = now_ts
                                    self._quotes_cache_ts[f"NSE_FO|{tok}"] = now_ts
                                    self._quotes_cache_ts[f"BSE_FO|{tok}"] = now_ts
                                    self._quotes_cache_ts[f"MCX_FO|{tok}"] = now_ts
                                    self._quotes_cache_ts[f"NSE_COM|{tok}"] = now_ts

                                    if tok in reverse_index:
                                        idx_sym = reverse_index[tok]
                                        quotes_data[idx_sym] = entry
                                        quotes_data[f"NSE_INDEX|{tok}"] = entry
                                        quotes_data[f"BSE_INDEX|{tok}"] = entry
                                        self._quotes_cache[idx_sym] = entry
                                        self._quotes_cache[f"NSE_INDEX|{tok}"] = entry
                                        self._quotes_cache[f"BSE_INDEX|{tok}"] = entry
                                        self._quotes_cache_ts[idx_sym] = now_ts
                                        if entry["ltp"] > 0:
                                            with straddle_engine._SPOT_FETCH_LOCK:
                                                straddle_engine._SPOT_CACHE[idx_sym] = entry["ltp"]
                                                straddle_engine._LAST_SPOT_FETCH_TS[idx_sym] = now_ts

                                    if tok in reverse_comm:
                                        c_sym = reverse_comm[tok]
                                        quotes_data[c_sym] = entry
                                        quotes_data[f"MCX|{c_sym}"] = entry
                                        self._quotes_cache[c_sym] = entry
                                        self._quotes_cache[f"MCX|{c_sym}"] = entry
                                        self._quotes_cache_ts[c_sym] = now_ts
                                        self._quotes_cache_ts[f"MCX|{c_sym}"] = now_ts
                                        if entry["ltp"] > 0:
                                            with straddle_engine._SPOT_FETCH_LOCK:
                                                straddle_engine._SPOT_CACHE[c_sym] = entry["ltp"]
                                                straddle_engine._LAST_SPOT_FETCH_TS[c_sym] = now_ts

                                sym = q.get("display_symbol")
                                if sym:
                                    quotes_data[sym] = entry
                                    self._quotes_cache[sym] = entry
                                    self._quotes_cache_ts[sym] = now_ts
                                tsym = q.get("trdSym") or q.get("trading_symbol") or q.get("symbol")
                                if tsym:
                                    quotes_data[tsym] = entry
                                    self._quotes_cache[tsym] = entry
                                    self._quotes_cache_ts[tsym] = now_ts
                    except Exception as ex_b:
                        logger.debug(f"[Kotak Neo] Batch quotes note: {ex_b}")

            # Fallback for equity indices if broker quote didn't arrive or returned zero
            for idx_cand in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"):
                if any(idx_cand in str(t).upper() for t in instrument_tokens) and (idx_cand not in quotes_data or float(quotes_data[idx_cand].get("ltp", 0.0)) <= 0):
                    try:
                        spot_p = straddle_engine._fetch_live_index_spot_network(idx_cand)
                        if spot_p > 0:
                            entry = {"ltp": spot_p, "bid": spot_p, "ask": spot_p, "oi": 0, "volume": 0}
                            quotes_data[idx_cand] = entry
                            quotes_data[f"NSE_INDEX|{idx_cand}"] = entry
                            self._quotes_cache[idx_cand] = entry
                            self._quotes_cache_ts[idx_cand] = now_ts
                            with straddle_engine._SPOT_FETCH_LOCK:
                                straddle_engine._SPOT_CACHE[idx_cand] = spot_p
                                straddle_engine._LAST_SPOT_FETCH_TS[idx_cand] = now_ts
                    except Exception:
                        pass
            return quotes_data
        except Exception as e:
            logger.warning(f"[Kotak Neo] Exception fetching quotes: {e}")
            return {}

    def get_historical_candles(
        self,
        instrument_key: str,
        interval: str = "1min",
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve authentic 1-minute (or other interval) historical candle bars directly from Kotak Neo."""
        client = self._get_client(allow_force=False)
        if not client:
            return []
        try:
            today_s = datetime.now().strftime("%Y-%m-%d")
            f_date = from_date or today_s
            t_date = to_date or today_s

            tok = instrument_key
            seg = "nse_fo"
            if "|" in instrument_key:
                parts = instrument_key.split("|")
                seg = parts[0].lower()
                tok = parts[1]
            elif "_" in instrument_key and not instrument_key.lower().startswith("nse_"):
                parts = instrument_key.split("_")
                seg = parts[0].lower()
                tok = parts[1]

            if not tok or tok in ("KEY", "CE", "PE") or seg == "opt" or not str(tok).strip().isdigit():
                return []

            neosymbol = f"{seg}|{tok}"
            res = client.historical_data(
                neosymbol=neosymbol,
                interval=interval,
                from_date=f_date,
                to_date=t_date,
            )
            if isinstance(res, dict) and res.get("status") == "ERROR":
                return []
            if isinstance(res, dict):
                data_block = res.get("data")
                raw_candles = []
                if isinstance(data_block, dict):
                    raw_candles = data_block.get("candles") or []
                elif isinstance(data_block, list):
                    raw_candles = data_block
                elif "candles" in res:
                    raw_candles = res.get("candles") or []

                candles = []
                for c in raw_candles:
                    if isinstance(c, (list, tuple)) and len(c) >= 5:
                        candles.append({
                            "time": str(c[0]),
                            "open": float(c[1]),
                            "high": float(c[2]),
                            "low": float(c[3]),
                            "close": float(c[4]),
                            "volume": int(c[5]) if len(c) > 5 and c[5] is not None else 0,
                        })
                    elif isinstance(c, dict):
                        candles.append({
                            "time": str(c.get("time") or c.get("timestamp") or ""),
                            "open": float(c.get("open") or c.get("op") or 0.0),
                            "high": float(c.get("high") or c.get("h") or 0.0),
                            "low": float(c.get("low") or c.get("lo") or 0.0),
                            "close": float(c.get("close") or c.get("c") or 0.0),
                            "volume": int(c.get("volume") or c.get("v") or 0),
                        })
                return candles
            return []
        except Exception as e:
            logger.warning(f"[Kotak Neo] Exception fetching historical candles for {instrument_key}: {e}")
            return []

    def get_margin_required(
        self,
        symbol: str,
        instrument_key: str,
        transaction_type: str,
        quantity: int,
        product: str = "NRML",
        order_type: str = "MKT",
        price: float = 0.0,
        trigger_price: float = 0.0,
    ) -> Dict[str, Any]:
        """Query Kotak Neo API for exact margin required for this order (30s in-memory cache)."""
        client = self._get_client(allow_force=False)
        if not client:
            return {"success": False, "margin_required": 0.0}
        try:
            if not _MAP_LOADED:
                _init_kotak_symbol_maps()
            canonical_symbol = _resolve_kotak_trading_symbol(symbol, instrument_key)
            seg = get_exchange_segment_for_symbol(canonical_symbol, instrument_key).lower()
            fallback_tok = instrument_key.split("|")[-1] if "|" in instrument_key else instrument_key
            tok = _KOTAK_SYM_TO_TOKEN.get(canonical_symbol.upper()) or fallback_tok
            tt = "B" if transaction_type.upper().startswith("B") else "S"
            ot = "MKT" if order_type.upper() in ("MARKET", "MKT") else "L"
            prc_str = str(price) if price > 0 else "0"
            clean_prod = "NRML" if product.upper() in ("NRML", "NORMAL", "C") else "MIS"

            cache_key = (str(tok or canonical_symbol), tt, int(quantity), clean_prod)
            cache = getattr(self, "_margin_req_cache", None)
            if cache is None:
                cache = {}
                self._margin_req_cache = cache
            cached_entry = cache.get(cache_key)
            if cached_entry and (time.time() - cached_entry[0]) < 30.0:
                return cached_entry[1]

            res = client.margin_required(
                exchange_segment=seg,
                price=prc_str,
                order_type=ot,
                product=clean_prod,
                quantity=str(int(quantity)),
                instrument_token=str(tok),
                transaction_type=tt,
            )
            if kotak_auth.is_auth_error_response(res):
                logger.warning("[Kotak Neo] margin_required() returned auth/session error. Refreshing session and retrying...")
                kotak_auth.invalidate_session(expected_client=client)
                fresh_cli = kotak_auth.get_authenticated_client(force=True)
                if fresh_cli is not None and kotak_auth.is_client_trading_ready(fresh_cli):
                    res = fresh_cli.margin_required(
                        exchange_segment=seg,
                        price=prc_str,
                        order_type=ot,
                        product=clean_prod,
                        quantity=str(int(quantity)),
                        instrument_token=str(tok),
                        transaction_type=tt,
                    )
            if isinstance(res, dict):
                d = res.get("data") if isinstance(res.get("data"), dict) else res
                stat = d.get("stat") or res.get("stat")
                st_code = d.get("stCode") or res.get("stCode")
                if stat == "Ok" or str(st_code) == "200":
                    ord_mrgn = float(
                        d.get("ordMrgn") or d.get("reqdMrgn") or d.get("mrgnReq") or d.get("totMrgn") or d.get("totMrgnUsd") or d.get("rmMrgn") or 0.0
                    )
                    if ord_mrgn > 0:
                        out = {"success": True, "margin_required": ord_mrgn, "data": d}
                        cache[cache_key] = (time.time(), out)
                        return out
        except Exception as e:
            logger.debug(f"[Kotak Neo] margin_required query note: {e}")
        return {"success": False, "margin_required": 0.0}


class PaperBrokerAdapter(BaseBrokerAdapter):
    """
    High-Fidelity Simulated Paper Trading Engine.
    Executes trades with zero monetary risk, maintains paper positions and order history.
    Fully supports Equities (NIFTY/BANKNIFTY) and all MCX Commodities with order slicing.
    """

    def __init__(self):
        super().__init__(name="Paper Trading")
        self._positions_file = config.DATA_DIR / "straddle_paper_positions.json"
        self._orderbook_file = config.DATA_DIR / "straddle_paper_orderbook.json"
        self._lock = threading.Lock()

    def get_status(self) -> Dict[str, Any]:
        return {
            "name": "Paper Trading",
            "connected": True,
            "mode": "PAPER",
            "ucc": "PAPER-SIMULATOR",
            "authenticated": True
        }

    def _read_json(self, path: Path) -> List[Dict[str, Any]]:
        if path.exists():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return data
            except Exception:
                pass
        return []

    def _write_json(self, path: Path, data: Any):
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def place_order(
        self,
        symbol: str,
        instrument_key: str,
        transaction_type: str,
        quantity: int,
        product: str = "MIS",
        order_type: str = "LIMIT",
        price: float = 0.0,
        trigger_price: float = 0.0,
        tag: str = "straddle_algo",
        mkt_max_buffer_inr: Optional[float] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        with self._lock:
            self._seq = getattr(self, "_seq", 0) + 1
            seq_num = self._seq
            canonical_symbol = _resolve_kotak_trading_symbol(symbol, instrument_key)
            tick_size = get_tick_size_for_symbol(canonical_symbol, instrument_key)
            freeze_limit_qty = get_freeze_limit_for_symbol(canonical_symbol, instrument_key)
            lot_size = get_lot_size_for_symbol(canonical_symbol, instrument_key)
            freeze_limit_lots = get_freeze_limit_lots_for_symbol(canonical_symbol, instrument_key)
            total_qty = int(quantity)

            # Order slicing in simulation strictly in multiples of lot size and freeze limit lots
            slices = []
            if total_qty <= freeze_limit_qty:
                slices = [total_qty]
            else:
                total_lots = max(1, total_qty // lot_size)
                rem_lots = total_lots
                while rem_lots > freeze_limit_lots:
                    slices.append(freeze_limit_lots * lot_size)
                    rem_lots -= freeze_limit_lots
                if rem_lots > 0:
                    slices.append(rem_lots * lot_size)
                residual = total_qty - sum(slices)
                if residual > 0:
                    slices[-1] += residual

            exec_price = price if price and float(price) > 0 else 0.0
            if exec_price <= 0:
                q = self.get_live_quotes([canonical_symbol, symbol, instrument_key])
                for k in (canonical_symbol, symbol, instrument_key):
                    if k in q and float(q[k].get("ltp", 0.0)) > 0:
                        exec_price = float(q[k]["ltp"])
                        break
            quote_missing = False
            if exec_price <= 0:
                if str(tag or "").startswith("paper_bench_"):
                    # Never fabricate ₹100.0 or write disk records for live shadow benchmarks
                    return {
                        "success": False,
                        "price": 0.0,
                        "quote_missing": True,
                        "error": "No live quote available for shadow benchmark",
                    }
                exec_price = 100.0
                quote_missing = True
            exec_price = round_to_tick(exec_price, tick_size=tick_size)

            order_ids = []
            orders = self._read_json(self._orderbook_file)
            now_str = time.strftime("%H:%M:%S")

            is_adv = tag in ("adv_tgt", "adv_sl") or ("SL" in order_type.upper())
            init_status = ("TRIGGER PENDING" if "SL" in order_type.upper() else "OPEN") if is_adv else "COMPLETE"

            for s_idx, slice_qty in enumerate(slices):
                order_id = f"PAPER_{int(time.time()*1000)}_{seq_num}_{s_idx+1}"
                order_ids.append(order_id)
                slice_label = f" [Slice {s_idx+1}/{len(slices)}]" if len(slices) > 1 else ""
                init_msg = f"Resting on Paper Orderbook ({slice_qty} qty{slice_label})" if is_adv else f"Filled in Paper Simulation ({slice_qty} qty{slice_label})"
                order_entry = {
                    "order_id": order_id,
                    "trading_symbol": symbol,
                    "canonical_symbol": canonical_symbol,
                    "instrument_key": instrument_key,
                    "transaction_type": transaction_type.upper(),
                    "quantity": int(slice_qty),
                    "filled_quantity": 0 if is_adv else int(slice_qty),
                    "price": exec_price,
                    "trigger_price": trigger_price or 0.0,
                    "average_price": 0.0 if is_adv else exec_price,
                    "status": init_status,
                    "order_timestamp": now_str,
                    "product": product,
                    "tag": f"{tag}_{s_idx+1}" if len(slices) > 1 else tag,
                    "client_id": "PAPER TRADING",
                    "status_message": init_msg
                }
                orders.insert(0, order_entry)

            self._write_json(self._orderbook_file, orders[:500])

            # Update paper positions ONLY for non-advance orders (entry/exit)
            if not is_adv:
                positions = self._read_json(self._positions_file)
                found = False
                for p in positions:
                    if p.get("trading_symbol") == symbol:
                        curr_qty = int(p.get("quantity", 0))
                        change_qty = total_qty if transaction_type.upper() == "BUY" else -total_qty
                        new_qty = curr_qty + change_qty
                        p["quantity"] = new_qty
                        p["last_price"] = exec_price
                        found = True
                        break

                if not found:
                    positions.append({
                        "trading_symbol": symbol,
                        "quantity": total_qty if transaction_type.upper() == "BUY" else -total_qty,
                        "average_price": exec_price,
                        "last_price": exec_price,
                        "pnl": 0.0,
                        "product": product,
                        "client_id": "PAPER TRADING"
                    })

                self._write_json(self._positions_file, positions)

            return {
                "success": True,
                "order_id": order_ids[0] if len(order_ids) == 1 else ",".join(order_ids),
                "sliced": len(slices) > 1,
                "status": init_status,
                "price": exec_price,
                "ack_ms": 1.0,
                "data": {"order_id": order_ids[0], "filled_quantity": 0 if is_adv else total_qty, "price": exec_price}
            }

    def modify_order(
        self,
        order_id: str,
        quantity: Optional[int] = None,
        price: Optional[float] = None,
        trigger_price: Optional[float] = None,
        order_type: Optional[str] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        if "," in str(order_id):
            oids = [o.strip() for o in str(order_id).split(",") if o.strip()]
            child_res = [self.modify_order(o, quantity=None, price=price, trigger_price=trigger_price, order_type=order_type) for o in oids]
            return {
                "success": any(r.get("success") for r in child_res),
                "all_success": all(r.get("success") for r in child_res),
                "order_id": str(order_id),
                "child_results": child_res
            }
        with self._lock:
            orders = self._read_json(self._orderbook_file)
            for o in orders:
                if str(o.get("order_id")) == str(order_id):
                    if price is not None:
                        o["price"] = float(price)
                    if trigger_price is not None:
                        o["trigger_price"] = float(trigger_price)
                    if quantity is not None and int(quantity) > 0:
                        o["quantity"] = int(quantity)
                    break
            self._write_json(self._orderbook_file, orders)
            return {"success": True, "all_success": True, "order_id": order_id, "message": "Paper order updated"}

    def cancel_order(self, order_id: str, **kwargs) -> Dict[str, Any]:
        if "," in str(order_id):
            oids = [o.strip() for o in str(order_id).split(",") if o.strip()]
            child_res = [self.cancel_order(o) for o in oids]
            return {
                "success": any(r.get("success") for r in child_res),
                "all_success": all(r.get("success") for r in child_res),
                "order_id": str(order_id),
                "child_results": child_res
            }
        with self._lock:
            orders = self._read_json(self._orderbook_file)
            for o in orders:
                if str(o.get("order_id")) == str(order_id):
                    o["status"] = "CANCELLED"
                    o["status_message"] = "Cancelled by client/algo in Paper simulation"
                    break
            self._write_json(self._orderbook_file, orders)
            return {"success": True, "order_id": order_id, "message": "Paper order cancelled"}

    def get_order_status(self, order_id: str) -> Dict[str, Any]:
        oid_str = str(order_id).strip()
        if "," in oid_str:
            child_ids = [c.strip() for c in oid_str.split(",") if c.strip()]
            statuses = [self.get_order_status(c) for c in child_ids]
            filled_ids = [s["order_id"] for s in statuses if s.get("filled")]
            open_ids = [s["order_id"] for s in statuses if not s.get("filled") and "CANC" not in str(s.get("status", "")) and "REJ" not in str(s.get("status", ""))]
            canc_ids = [s["order_id"] for s in statuses if "CANC" in str(s.get("status", ""))]
            all_filled = bool(statuses and len(filled_ids) == len(child_ids))
            tot_q = sum(int(s.get("quantity") or 0) for s in statuses if s.get("filled"))
            tot_v = sum(int(s.get("quantity") or 0) * float(s.get("price") or 0.0) for s in statuses if s.get("filled") and float(s.get("price") or 0.0) > 0)
            vwap = round(tot_v / max(1, tot_q), 2) if tot_q > 0 and tot_v > 0 else 0.0
            agg_st = "COMPLETE" if all_filled else ("PARTIAL_FILL" if filled_ids and open_ids else ("CANCELLED" if canc_ids and not open_ids else "OPEN"))
            return {
                "status": agg_st,
                "filled": all_filled,
                "price": vwap,
                "average_price": vwap,
                "filled_quantity": tot_q,
                "filled_order_ids": filled_ids,
                "open_order_ids": open_ids,
                "cancelled_order_ids": canc_ids,
                "order_id": oid_str,
                "child_statuses": statuses,
            }
        with self._lock:
            orders = self._read_json(self._orderbook_file)
            for o in orders:
                if str(o.get("order_id")) == oid_str:
                    st = str(o.get("status", "OPEN")).upper()
                    return {
                        "status": st,
                        "filled": "COMP" in st or "TRAD" in st,
                        "price": float(o.get("average_price") or o.get("price") or 0.0),
                        "trigger_price": float(o.get("trigger_price") or 0.0),
                        "quantity": int(o.get("quantity") or 0),
                        "order_id": oid_str
                    }
            return {"status": "UNKNOWN", "order_id": oid_str}

    def get_order_book(self, force: bool = False) -> List[Dict[str, Any]]:
        return self._read_json(self._orderbook_file)

    def get_positions(self, force: bool = False) -> List[Dict[str, Any]]:
        return self._read_json(self._positions_file)

    def get_funds(self) -> Dict[str, Any]:
        return {
            "available_margin": 1000000.0,
            "used_margin": 150000.0,
            "net_cash": 1150000.0
        }

    def get_live_quotes(self, instrument_tokens: List[str]) -> Dict[str, Any]:
        quotes = {}
        now_ts = time.time()
        import straddle_engine
        for tok in instrument_tokens:
            raw_tok = str(tok).strip()
            if not raw_tok:
                continue
            if raw_tok in _LIVE_ADAPTER._quotes_cache:
                quotes[raw_tok] = _LIVE_ADAPTER._quotes_cache[raw_tok]
                continue
            clean_sym = raw_tok.split("|")[-1].strip().upper()
            if clean_sym in straddle_engine._SPOT_CACHE and straddle_engine._SPOT_CACHE[clean_sym] > 0:
                p = straddle_engine._SPOT_CACHE[clean_sym]
                quotes[raw_tok] = {"ltp": p, "bid": p, "ask": p, "oi": 0, "volume": 0}
                continue
            if clean_sym in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"):
                try:
                    p = straddle_engine._fetch_live_index_spot_network(clean_sym)
                    if p > 0:
                        quotes[raw_tok] = {"ltp": p, "bid": p, "ask": p, "oi": 0, "volume": 0}
                except Exception:
                    pass
        return quotes

    def get_historical_candles(
        self,
        instrument_key: str,
        interval: str = "1min",
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Paper trading delegates to live adapter for genuine historical candlestick parity."""
        if _LIVE_ADAPTER:
            return _LIVE_ADAPTER.get_historical_candles(instrument_key, interval, from_date, to_date)
        return []

    def wait_for_order_fill(
        self,
        order_id: str,
        timeout_sec: float = 15.0,
        poll_interval_sec: float = 0.05,
    ) -> Dict[str, Any]:
        oid_str = str(order_id).strip()
        orders = self._read_json(self._orderbook_file)
        if "," in oid_str:
            child_ids = [c.strip() for c in oid_str.split(",") if c.strip()]
            ob_map = {str(o.get("order_id")): o for o in orders if o.get("order_id")}
            filled_ids = []
            open_ids = []
            failed_ids = []
            tot_q = 0
            tot_v = 0.0
            for cid in child_ids:
                m = ob_map.get(cid)
                if not m:
                    filled_ids.append(cid)
                    continue
                st = str(m.get("status", "COMPLETE")).upper()
                if any(x in st for x in ("TRAD", "COMP", "FILL")):
                    filled_ids.append(cid)
                    q = int(m.get("filled_quantity") or m.get("quantity") or 0)
                    p = float(m.get("average_price") or m.get("price") or 0.0)
                    tot_q += q
                    tot_v += (q * p) if p > 0 else 0.0
                elif "CANC" in st or "REJ" in st:
                    failed_ids.append(cid)
                else:
                    open_ids.append(cid)
            all_filled = len(filled_ids) == len(child_ids) and len(child_ids) > 0
            vwap = round(tot_v / max(1, tot_q), 2) if tot_q > 0 and tot_v > 0 else 0.0
            agg_st = "COMPLETE" if all_filled else ("PARTIAL" if filled_ids else ("CANCELLED" if failed_ids else "OPEN"))
            return {
                "filled": all_filled,
                "partial_filled": (not all_filled and len(filled_ids) > 0),
                "status": agg_st,
                "order_id": oid_str,
                "price": vwap,
                "filled_quantity": tot_q,
                "filled_order_ids": filled_ids,
                "open_order_ids": open_ids,
                "failed_order_ids": failed_ids,
            }
        matching = next((o for o in orders if str(o.get("order_id")) == oid_str), None)
        if matching:
            st = str(matching.get("status", "COMPLETE")).upper()
            is_filled = any(x in st for x in ("TRAD", "COMP", "FILL"))
            p = float(matching.get("average_price") or matching.get("price") or 0.0)
            return {
                "filled": is_filled,
                "status": st,
                "order_id": oid_str,
                "price": p,
                "filled_quantity": int(matching.get("filled_quantity") or matching.get("quantity") or 0),
                "data": matching,
            }
        return {"filled": True, "status": "COMPLETE", "order_id": oid_str, "price": 0.0}

    def check_order_triggers(self, quotes_map: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Evaluates simulated resting Stoploss and Target orders against live market ticks.
        Transitions filled orders to COMPLETE and updates simulated paper positions.
        """
        with self._lock:
            orders = self._read_json(self._orderbook_file)
            triggered = []
            positions = self._read_json(self._positions_file)
            changed = False

            for o in orders:
                st = str(o.get("status", "")).upper()
                if st not in ("TRIGGER PENDING", "OPEN"):
                    continue

                tok = str(o.get("canonical_symbol") or o.get("trading_symbol") or o.get("instrument_key") or "")
                q = quotes_map.get(tok) or quotes_map.get(o.get("trading_symbol")) or quotes_map.get(o.get("instrument_key")) or {}
                ltp = float(q.get("ltp") or q.get("last_price") or 0.0) if isinstance(q, dict) else float(q or 0.0)
                if ltp <= 0:
                    continue

                tt = str(o.get("transaction_type", "BUY")).upper()
                trig_p = float(o.get("trigger_price") or 0.0)
                lmt_p = float(o.get("price") or 0.0)
                tag = str(o.get("tag") or "")

                is_hit = False
                hit_reason = ""
                # Stoploss Trigger Check
                if "SL" in tag or st == "TRIGGER PENDING":
                    if tt == "BUY" and ltp >= trig_p and trig_p > 0:
                        is_hit = True
                        hit_reason = f"Simulated SL Trigger Hit @ ₹{ltp:.2f} (Trigger was ₹{trig_p:.2f})"
                    elif tt == "SELL" and ltp <= trig_p and trig_p > 0:
                        is_hit = True
                        hit_reason = f"Simulated SL Trigger Hit @ ₹{ltp:.2f} (Trigger was ₹{trig_p:.2f})"
                # Target Limit Order Check
                elif "TGT" in tag or "adv_tgt" in tag:
                    if tt == "BUY" and ltp <= lmt_p and lmt_p > 0:
                        is_hit = True
                        hit_reason = f"Simulated Target Hit @ ₹{ltp:.2f} (Limit was ₹{lmt_p:.2f})"
                    elif tt == "SELL" and ltp >= lmt_p and lmt_p > 0:
                        is_hit = True
                        hit_reason = f"Simulated Target Hit @ ₹{ltp:.2f} (Limit was ₹{lmt_p:.2f})"

                if is_hit:
                    o["status"] = "COMPLETE"
                    o["average_price"] = ltp
                    o["filled_quantity"] = int(o.get("quantity") or 0)
                    o["status_message"] = hit_reason
                    triggered.append(dict(o))
                    changed = True

                    # Update position
                    sym = o.get("trading_symbol")
                    total_qty = int(o.get("quantity") or 0)
                    for p in positions:
                        if p.get("trading_symbol") == sym:
                            curr_qty = int(p.get("quantity", 0))
                            change_qty = total_qty if tt == "BUY" else -total_qty
                            p["quantity"] = curr_qty + change_qty
                            p["last_price"] = ltp
                            break

            if changed:
                self._write_json(self._orderbook_file, orders)
                self._write_json(self._positions_file, positions)

            return triggered

    def reset_account(self):
        """Reset simulated paper trading state."""
        with self._lock:
            self._write_json(self._positions_file, [])
            self._write_json(self._orderbook_file, [])
            logger.info("[Paper Broker] Paper trading positions and orderbook reset cleanly.")

    def get_margin_required(
        self,
        symbol: str,
        instrument_key: str,
        transaction_type: str,
        quantity: int,
        product: str = "NRML",
        order_type: str = "MKT",
        price: float = 0.0,
        trigger_price: float = 0.0,
    ) -> Dict[str, Any]:
        """Compute realistic simulated margin for paper trading across all NSE, BSE, and MCX underlyings."""
        tt = str(transaction_type).upper()
        s = f"{symbol} {instrument_key}".upper()
        und = "NIFTY"
        if "NSE_COM" in s or "CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or "CRUDEOIL_NSE" in s or "CRUDEOILNSE" in s:
            is_mini_nse = ("CRUDEOILM_NSE" in s or "CRUDEOILMNSE" in s or ("CRUDEOILM" in s and "NSE_COM" in s))
            und = "CRUDEOILM_NSE" if is_mini_nse else "CRUDEOIL_NSE"
        else:
            for cand in (
                "NATGASMINI", "NATURALGAS", "CRUDEOILM", "CRUDEOIL",
                "SILVERM", "SILVER", "GOLDM", "GOLD", "COPPER",
                "MIDCPNIFTY", "BANKNIFTY", "FINNIFTY", "BANKEX", "SENSEX", "NIFTY"
            ):
                if cand in s:
                    und = cand
                    break

        pnl_mult = float(getattr(config, "PNL_MULTIPLIERS", {}).get(und, 1.0))
        if tt.startswith("B"):
            # Buy option margin is just premium: price * quantity * pnl_multiplier
            prem = float(price or 100.0) * int(quantity or 65) * pnl_mult
            return {"success": True, "margin_required": round(prem, 2)}
        else:
            lot_size = get_lot_size_for_symbol(symbol, instrument_key) or 65
            lots = max(1, int(quantity or lot_size) // lot_size)
            base_margin_per_lot = float(getattr(config, "DEFAULT_MARGIN_PER_LOT", {}).get(und, 125000.0))
            prod_mult = 0.75 if str(product or "").upper() in ("MIS", "I", "INTRADAY") else 1.0
            mrgn = lots * base_margin_per_lot * prod_mult
            return {"success": True, "margin_required": round(mrgn, 2)}


_LIVE_ADAPTER = KotakNeoBrokerAdapter()
_PAPER_ADAPTER = PaperBrokerAdapter()


def get_broker_adapter(mode: str = "AUTO") -> BaseBrokerAdapter:
    """Return appropriate adapter based on requested mode or active engine settings."""
    m = (mode or "").strip().upper()
    if m in ("PAPER", "PAPER_TRADING", "SIMULATION", "VIRTUAL"):
        return _PAPER_ADAPTER
    elif m in ("LIVE", "LIVE_BROKER", "KOTAK", "KOTAK_NEO"):
        return _LIVE_ADAPTER

    # Auto mode: check state or session
    auth_status = kotak_auth.get_auth_status()
    if auth_status.get("is_authenticated"):
        return _LIVE_ADAPTER
    return _PAPER_ADAPTER
