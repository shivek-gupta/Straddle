"""
Lightweight Upstox Live Market Data Feed for Straddle Pro.
Offloads index & option/future quote polling from Kotak Neo REST API to Upstox API v2
so Kotak Neo's rate-limit budget is dedicated 100% to order placement, modification, and orderbook.
Degrades gracefully to empty dict if no Upstox token is configured.
"""

import os
import time
import logging
import threading
from pathlib import Path
from typing import Dict, Any, List, Optional

import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger("upstox_feed")

_SESSION = requests.Session()
_ADAPTER = HTTPAdapter(pool_connections=20, pool_maxsize=20, max_retries=0)
_SESSION.mount("https://", _ADAPTER)
_SESSION.mount("http://", _ADAPTER)

_CACHE_LOCK = threading.Lock()
_QUOTES_CACHE: Dict[str, Dict[str, Any]] = {}
_QUOTES_CACHE_TS: Dict[str, float] = {}
_TOKEN_CACHE: str = ""
_TOKEN_CHECK_TS: float = 0.0
_AUTH_FAILED_UNTIL: float = 0.0

UPSTOX_INDEX_KEYS = {
    "NIFTY": "NSE_INDEX|Nifty 50",
    "BANKNIFTY": "NSE_INDEX|Nifty Bank",
    "FINNIFTY": "NSE_INDEX|Nifty Fin Service",
    "MIDCPNIFTY": "NSE_INDEX|NIFTY MID SELECT",
    "SENSEX": "BSE_INDEX|SENSEX",
    "BANKEX": "BSE_INDEX|BANKEX",
    "NSE_INDEX|NIFTY 50": "NSE_INDEX|Nifty 50",
    "NSE_INDEX|NIFTY BANK": "NSE_INDEX|Nifty Bank",
    "NSE_INDEX|NIFTY FIN SERVICE": "NSE_INDEX|Nifty Fin Service",
    "NSE_INDEX|NIFTY MID SELECT": "NSE_INDEX|NIFTY MID SELECT",
    "BSE_INDEX|SENSEX": "BSE_INDEX|SENSEX",
    "BSE_INDEX|BANKEX": "BSE_INDEX|BANKEX",
}


def _get_upstox_token() -> str:
    global _TOKEN_CACHE, _TOKEN_CHECK_TS
    now = time.time()
    if _TOKEN_CACHE and (now - _TOKEN_CHECK_TS) < 30.0:
        return _TOKEN_CACHE

    _TOKEN_CHECK_TS = now
    env_tok = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
    if env_tok:
        _TOKEN_CACHE = env_tok
        return _TOKEN_CACHE

    base_dir = Path(__file__).resolve().parent
    candidates = [
        base_dir / "data" / "upstox_token.txt",
        base_dir.parent / "swingscanner" / "data" / "upstox_token.txt",
    ]
    for p in candidates:
        try:
            if p.exists():
                txt = p.read_text(encoding="utf-8").strip()
                if txt:
                    _TOKEN_CACHE = txt
                    return _TOKEN_CACHE
        except Exception:
            pass

    _TOKEN_CACHE = ""
    return ""


def get_upstox_quotes(instrument_tokens: List[str], ttl_sec: float = 0.15) -> Dict[str, Dict[str, Any]]:
    """
    Fetch live LTP + bid/ask/ohlc from Upstox API v2 for supported keys (Indices & NSE/BSE/MCX keys).
    Returns a dict keyed by the original requested token string so callers can merge directly.
    Any keys not returned by Upstox are omitted so Kotak Neo handles them as fallback.
    """
    global _AUTH_FAILED_UNTIL
    if not instrument_tokens:
        return {}
    now = time.time()
    if now < _AUTH_FAILED_UNTIL:
        return {}

    token = _get_upstox_token()
    if not token:
        return {}

    result: Dict[str, Dict[str, Any]] = {}
    upstox_to_orig: Dict[str, List[str]] = {}
    keys_to_fetch: List[str] = []

    with _CACHE_LOCK:
        for orig in instrument_tokens:
            raw = str(orig).strip()
            if not raw:
                continue
            cached = _QUOTES_CACHE.get(raw)
            if cached and (now - _QUOTES_CACHE_TS.get(raw, 0.0)) < ttl_sec:
                result[raw] = cached
                continue

            clean_u = raw.upper()
            u_key: Optional[str] = UPSTOX_INDEX_KEYS.get(clean_u) or UPSTOX_INDEX_KEYS.get(raw.split("|")[-1].strip().upper())
            if not u_key and "|" in raw:
                seg_p, tok_p = raw.split("|", 1)
                seg_u = seg_p.strip().upper()
                if seg_u in ("NSE_INDEX", "BSE_INDEX", "NSE_FO", "BSE_FO", "MCX_FO", "NSE_COM", "NSE_EQ"):
                    u_key = f"{seg_u}|{tok_p.strip()}"

            if u_key:
                upstox_to_orig.setdefault(u_key, []).append(raw)
                if u_key not in keys_to_fetch:
                    keys_to_fetch.append(u_key)

    if not keys_to_fetch:
        return result

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    for start in range(0, len(keys_to_fetch), 250):
        batch = keys_to_fetch[start:start + 250]
        try:
            resp = _SESSION.get(
                "https://api.upstox.com/v2/market-quote/quotes",
                headers=headers,
                params={"instrument_key": ",".join(batch)},
                timeout=(1.5, 3.0),
            )
            if resp.status_code == 401:
                _AUTH_FAILED_UNTIL = time.time() + 60.0
                logger.debug("[UpstoxFeed] 401 Unauthorized — pausing Upstox feed for 60s, Kotak fallback active.")
                break
            if resp.status_code != 200:
                continue

            payload = resp.json().get("data") or {}
            if not isinstance(payload, dict):
                continue

            ts_now = time.time()
            # Upstox keys in response may use ':' instead of '|' (e.g. 'NSE_INDEX:Nifty 50')
            norm_payload: Dict[str, Any] = {}
            for pk, pv in payload.items():
                if isinstance(pv, dict):
                    norm_payload[pk] = pv
                    norm_payload[pk.replace(":", "|")] = pv
                    if pv.get("instrument_token"):
                        norm_payload[str(pv["instrument_token"])] = pv

            with _CACHE_LOCK:
                for u_key in batch:
                    item = norm_payload.get(u_key) or norm_payload.get(u_key.replace("|", ":"))
                    if not isinstance(item, dict):
                        continue
                    ltp = float(item.get("last_price") or 0.0)
                    if ltp <= 0:
                        continue
                    depth = item.get("depth") or {}
                    bids = depth.get("buy") or []
                    asks = depth.get("sell") or []
                    ohlc = item.get("ohlc") or {}
                    prev_close = float(ohlc.get("close") or 0.0)
                    net_chg = float(item.get("net_change") or 0.0)
                    if net_chg == 0.0 and prev_close > 0.0:
                        net_chg = round(ltp - prev_close, 2)
                    q_obj = {
                        "ltp": ltp,
                        "bid": float(bids[0].get("price") or 0.0) if bids else 0.0,
                        "ask": float(asks[0].get("price") or 0.0) if asks else 0.0,
                        "volume": int(item.get("volume") or 0),
                        "oi": int(item.get("oi") or 0),
                        "open": float(ohlc.get("open") or 0.0),
                        "high": float(ohlc.get("high") or 0.0),
                        "low": float(ohlc.get("low") or 0.0),
                        "close": prev_close,
                        "prev_close": prev_close,
                        "net_change": net_chg,
                        "high_price_range": float(item.get("upper_circuit_limit") or 0.0),
                        "low_price_range": float(item.get("lower_circuit_limit") or 0.0),
                        "source": "upstox_v2",
                    }
                    for orig_k in upstox_to_orig.get(u_key, []):
                        _QUOTES_CACHE[orig_k] = q_obj
                        _QUOTES_CACHE_TS[orig_k] = ts_now
                        result[orig_k] = q_obj
        except Exception as e_upx:
            logger.debug(f"[UpstoxFeed] Batch error: {e_upx}")

    return result
