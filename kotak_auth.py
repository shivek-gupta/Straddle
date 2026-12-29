"""
Automated Headless Kotak Neo Authentication & Session Manager via TOTP.
Provides:
- Automatic TOTP generation using pyotp (Zero manual OTP entry).
- Headless login via NeoAPI: totp_login -> totp_validate(mpin).
- Session caching in data/kotak_session.json.
- Morning automated scheduler daemon (08:45 AM IST).
- Telegram alert notifications on login success/failure.
"""

import os
import sys
import time
import json
import base64
import hashlib
import logging
import threading
import datetime
import importlib.metadata
from pathlib import Path
from typing import Dict, Any, Optional

import requests
import httpx
import pyotp
from neo_api_client import NeoAPI

import config

logger = logging.getLogger("kotak_auth")
logger.setLevel(logging.INFO)

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def now_ist() -> datetime.datetime:
    return datetime.datetime.now(IST)


def today_ist_str() -> str:
    return now_ist().strftime("%Y-%m-%d")


_AUTH_LOCK = threading.RLock()
_LIVE_VERIFY_LOCK = threading.Lock()
_ACTIVE_CLIENT: Optional[NeoAPI] = None
_ACTIVE_SESSION_DATE: str = ""
_LAST_LIVE_VERIFY_TS: float = 0.0
_LAST_LOGIN_ATTEMPT: float = 0.0
_LAST_LOGIN_SUCCESS_TS: float = 0.0
_LAST_USED_TOTP_STEP: int = 0
_LAST_AUTH_ERROR_ALERT_TS: float = 0.0
_COOLDOWN_SECONDS: float = 10.0
_LAST_AUTH_ERROR: str = ""
_CONSECUTIVE_AUTH_FAILURES: int = 0
_NEXT_RETRY_ALLOWED_TS: float = 0.0
_LAST_RESTORE_ATTEMPT_TS: float = 0.0
_CACHED_CLOCK_DRIFT: float = 0.0
_CACHED_CLOCK_DRIFT_TS: float = 0.0

KOTAK_AUTH_ERROR_PATTERNS = (
    "2fa",
    "complete the 2fa",
    "two factor",
    "two-factor",
    "accessing this application",
    "unauthorized",
    "session expired",
    "token expired",
    "invalid token",
    "invalid jwt",
    "invalid session",
    "invalid session token",
    "session token",
    "jwt expired",
    "session invalid",
    "session not found",
    "100008",
    "not authenticated",
    "auth failed",
    "authentication failed",
    "please login",
    "login again",
    "view token",
    "edit token",
    "trade token",
)


def is_auth_error_text(err_msg: Any) -> bool:
    """Return True if an error string indicates an expired, invalid, or unauthenticated Kotak session."""
    if not err_msg:
        return False
    low = str(err_msg).lower()
    if any(p in low for p in KOTAK_AUTH_ERROR_PATTERNS):
        return True
    if "session" in low and any(w in low for w in ("invalid", "expired", "not found", "missing", "unauthorized", "token")):
        return True
    return False


def is_auth_error_response(res: Any) -> bool:
    """Return True if a Kotak Neo API response dict/object indicates an auth or session token error."""
    if res is None:
        return False
    if isinstance(res, dict):
        for code_k in ("stCode", "status_code", "code"):
            sc = res.get(code_k)
            try:
                if sc is not None and int(sc) in (401, 403, 100008):
                    return True
            except Exception:
                pass
        err_txt = _extract_neo_error(res)
        if is_auth_error_text(err_txt):
            return True
        if "fault" in res and is_auth_error_text(str(res.get("fault"))):
            return True
        return False
    return is_auth_error_text(str(res))


def _close_neo_client(client: Optional[NeoAPI]) -> None:
    """Safely close underlying httpx.Client connection pool to prevent socket/FD leaks."""
    if client is None:
        return
    try:
        rest_cli = getattr(getattr(client, "api_client", None), "rest_client", None)
        sess = getattr(rest_cli, "session", None)
        if sess is not None and hasattr(sess, "close"):
            sess.close()
    except Exception:
        pass

_WARMUP_THREAD_STARTED = False
_WARMUP_LOCK = threading.Lock()
_LAST_WARMUP_TS: float = 0.0


def warm_up_connection(client: Optional[NeoAPI] = None, force: bool = False) -> bool:
    """
    Pre-warms the HTTP/2 TCP connection and TLS session to Kotak Neo OMS gateway.
    Eliminates cold-start connection penalties (DNS + TCP SYN/ACK + TLS 1.3 handshake),
    reducing subsequent order dispatch latency down to the physical RTT minimum (<25ms).
    Skips redundant network HEAD calls if already warmed within the last 2.5 seconds.
    """
    global _LAST_WARMUP_TS
    now_ts = time.time()
    if not force and (now_ts - _LAST_WARMUP_TS) < 2.5:
        return True
    try:
        c = client or _ACTIVE_CLIENT
        if c is None or not hasattr(c, "api_client") or not hasattr(c.api_client, "rest_client"):
            return False
        session = getattr(c.api_client.rest_client, "session", None)
        if session and isinstance(session, httpx.Client):
            urls = ["https://mis.kotaksecurities.com/"]
            for cfg_obj in (getattr(c, "configuration", None), getattr(c.api_client, "configuration", None)):
                if cfg_obj is not None:
                    b_url = getattr(cfg_obj, "base_url", None) or getattr(cfg_obj, "host", None)
                    if b_url and str(b_url).startswith("http"):
                        clean_u = str(b_url).rstrip("/") + "/"
                        if clean_u not in urls:
                            urls.append(clean_u)
            for u in urls:
                try:
                    session.head(u, timeout=httpx.Timeout(0.6))
                except Exception:
                    pass
            _LAST_WARMUP_TS = time.time()
            return True
    except Exception as e:
        logger.debug(f"[Kotak Auth] Connection warm-up notice: {e}")
    return False


def _start_connection_warmup_daemon():
    global _WARMUP_THREAD_STARTED
    with _WARMUP_LOCK:
        if _WARMUP_THREAD_STARTED:
            return
        _WARMUP_THREAD_STARTED = True

    def _warmup_loop():
        # High-frequency keep-alive ping loop (every 3s) so connection NEVER drops or goes idle
        while True:
            try:
                time.sleep(3.0)
                c = _ACTIVE_CLIENT
                if c is not None:
                    warm_up_connection(c)
            except Exception:
                time.sleep(3.0)

    th = threading.Thread(target=_warmup_loop, daemon=True, name="KotakWarmupDaemon")
    th.start()


def get_network_time_offset() -> float:
    """Calculate time drift (in seconds) between system clock and Kotak Neo / NTP server (cached 1h)."""
    global _CACHED_CLOCK_DRIFT, _CACHED_CLOCK_DRIFT_TS
    now_ts = time.time()
    if _CACHED_CLOCK_DRIFT_TS > 0 and (now_ts - _CACHED_CLOCK_DRIFT_TS) < 3600.0:
        return _CACHED_CLOCK_DRIFT
    for probe_url in ("https://mis.kotaksecurities.com", "https://www.google.com"):
        try:
            r = requests.head(probe_url, timeout=1.2)
            server_date = r.headers.get("Date")
            if server_date:
                import email.utils
                server_ts = email.utils.parsedate_to_datetime(server_date).timestamp()
                _CACHED_CLOCK_DRIFT = server_ts - time.time()
                _CACHED_CLOCK_DRIFT_TS = time.time()
                return _CACHED_CLOCK_DRIFT
        except Exception:
            pass
    return _CACHED_CLOCK_DRIFT


def get_last_auth_error() -> str:
    """Return the last authentication error message."""
    global _LAST_AUTH_ERROR
    return _LAST_AUTH_ERROR


def _read_telegram_state() -> Dict[str, Any]:
    """Read persisted Telegram settings & credentials from straddle_state.json."""
    try:
        state_file = getattr(config, "STRADDLE_STATE_FILE", None)
        if state_file and state_file.exists():
            with open(state_file, "r", encoding="utf-8") as f:
                st = json.load(f)
            if isinstance(st, dict):
                return st
    except Exception:
        pass
    return {}


def _get_telegram_pref(category: str, default: bool = False) -> bool:
    """Read Telegram notification category preference from straddle_state.json."""
    try:
        st = _read_telegram_state()
        tg = st.get("telegram_settings") or {}
        if not tg.get("enabled", True):
            return False
        cats = tg.get("categories") or {}
        if category in cats:
            return bool(cats[category])
    except Exception:
        pass
    return default


def send_telegram_notification(message: str, category: str = "auth_events") -> bool:
    """Send alert to user Telegram and Web Push (PWA) if enabled for the given category."""
    try:
        import web_push_service
        lines = [ln.strip() for ln in str(message or "").splitlines() if ln.strip()]
        push_title = (lines[0] if lines else "🔐 Straddle Pro Auth").replace("<b>", "").replace("</b>", "")
        push_body = "\n".join(lines[1:]) if len(lines) > 1 else push_title
        web_push_service.dispatch_web_push_async(
            title=push_title,
            body=push_body,
            category=category,
            url="/",
            tag=f"straddle-{category}",
        )
    except Exception:
        pass

    default_on = category in ("errors", "auth_events")
    if not _get_telegram_pref(category, default=default_on):
        return False
    st = _read_telegram_state()
    tg = st.get("telegram_settings") or {}
    token = str(tg.get("bot_token") or st.get("telegram_bot_token") or os.environ.get("TELEGRAM_BOT_TOKEN") or getattr(config, "TELEGRAM_BOT_TOKEN", "") or "").strip()
    chat_id = str(tg.get("chat_id") or st.get("telegram_chat_id") or os.environ.get("TELEGRAM_CHAT_ID") or getattr(config, "TELEGRAM_CHAT_ID", "") or "").strip()
    if not token or not chat_id:
        return False
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        }
        res = requests.post(url, json=payload, timeout=8)
        return res.status_code == 200
    except Exception as e:
        logger.warning(f"Failed to send Telegram alert: {e}")
        return False


def get_cached_session() -> Dict[str, Any]:
    """Read saved Kotak Neo session state."""
    if config.KOTAK_SESSION_FILE.exists():
        try:
            with open(config.KOTAK_SESSION_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_cached_session(data: Dict[str, Any]):
    """Save session state to disk."""
    try:
        with open(config.KOTAK_SESSION_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        logger.error(f"Failed to save session state: {e}")


def is_client_trading_ready(client: Optional[NeoAPI] = None) -> bool:
    """
    Inviolable verification: check if the NeoAPI client instance has completed
    both Step 1 (TOTP Login) and Step 2 (MPIN 2FA Validation), belongs to today's
    IST session date, has an unexpired JWT edit_token, and holds edit_sid.
    """
    c = client or _ACTIVE_CLIENT
    if c is None:
        return False
    cfg = getattr(c, "configuration", None)
    if cfg is None:
        return False
    edit_token = getattr(cfg, "edit_token", None)
    edit_sid = getattr(cfg, "edit_sid", None)
    if not (edit_token and edit_sid and str(edit_token).strip() and str(edit_sid).strip()):
        return False
    today_s = today_ist_str()
    sess_date = getattr(c, "_straddle_session_date", None)
    if sess_date and sess_date != today_s:
        return False
    if c is _ACTIVE_CLIENT and _ACTIVE_SESSION_DATE and _ACTIVE_SESSION_DATE != today_s:
        return False
    exp_ts = _extract_jwt_exp(edit_token)
    if exp_ts and time.time() >= (exp_ts - 60.0):
        return False
    return True


def _extract_neo_error(res: Any) -> str:
    """Extract human-readable error from any Kotak Neo response format."""
    if not isinstance(res, dict):
        return str(res) if res else ""
    for k in ("error", "Error", "Error Message", "message", "errMsg", "emsg", "rejectionReason", "rejRsn", "desc"):
        val = res.get(k)
        if val:
            if isinstance(val, list):
                msgs = [e.get("message", str(e)) if isinstance(e, dict) else str(e) for e in val]
                return "; ".join(msgs)
            if isinstance(val, dict):
                return val.get("message") or str(val)
            return str(val)
    if "fault" in res:
        f = res.get("fault")
        if isinstance(f, dict):
            return f.get("message") or str(f)
        return str(f)
    if isinstance(res.get("data"), dict):
        d = res["data"]
        for dk in ("errMsg", "emsg", "message", "error"):
            if d.get(dk):
                return str(d[dk])
    return ""


def _get_session_cipher():
    try:
        from cryptography.fernet import Fernet
        secret = str(getattr(config, "SECRET_KEY", "kotak-straddle-secret-key-2026")).encode("utf-8")
        key = base64.urlsafe_b64encode(hashlib.sha256(secret).digest())
        return Fernet(key)
    except Exception:
        return None


def _encrypt_session_tokens(tokens: Dict[str, Any]) -> str:
    raw = json.dumps(tokens).encode("utf-8")
    cipher = _get_session_cipher()
    if cipher is not None:
        return "fernet:" + cipher.encrypt(raw).decode("utf-8")
    return "b64:" + base64.urlsafe_b64encode(raw).decode("utf-8")


def _decrypt_session_tokens(blob: Any) -> Dict[str, Any]:
    if not isinstance(blob, str) or not blob:
        return {}
    try:
        if blob.startswith("fernet:"):
            cipher = _get_session_cipher()
            if cipher is None:
                return {}
            raw = cipher.decrypt(blob[len("fernet:"):].encode("utf-8"))
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        if blob.startswith("b64:"):
            raw = base64.urlsafe_b64decode(blob[len("b64:"):].encode("utf-8"))
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception:
        pass
    return {}


def _extract_jwt_exp(token: Any) -> float:
    try:
        parts = str(token or "").split(".")
        if len(parts) < 2:
            return 0.0
        b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(b64).decode("utf-8"))
        return float(payload.get("exp") or 0.0)
    except Exception:
        return 0.0


def _is_trading_day_today() -> bool:
    """True on Monday-Friday when at least one exchange (NSE or MCX) is open."""
    now = now_ist()
    if now.weekday() >= 5:
        return False
    try:
        return not (config.is_market_holiday(now, exchange="NSE") and config.is_market_holiday(now, exchange="MCX"))
    except Exception:
        return True


def _get_persisted_retry_until() -> float:
    sess = get_cached_session()
    try:
        val = float(sess.get("rate_limit_until") or 0.0)
    except Exception:
        val = 0.0
    return max(_NEXT_RETRY_ALLOWED_TS, val)


def invalidate_session(expected_client: Optional[NeoAPI] = None, clear_tokens: bool = False):
    """Clear memory client and cached session state on genuine 401/2FA expiration without racing fresh logins."""
    global _ACTIVE_CLIENT, _ACTIVE_SESSION_DATE, _LAST_LIVE_VERIFY_TS, _LAST_AUTH_ERROR, _LAST_LOGIN_SUCCESS_TS
    with _AUTH_LOCK:
        if expected_client is not None and _ACTIVE_CLIENT is not None and _ACTIVE_CLIENT is not expected_client:
            logger.info("[Kotak Auth] Skipping invalidate_session: a newer active client is already established.")
            return
        if not clear_tokens and expected_client is None and _ACTIVE_CLIENT is not None and (time.time() - _LAST_LOGIN_SUCCESS_TS) < 20.0:
            logger.info("[Kotak Auth] Preserving newly created trading session during 20s grace window.")
            return
        old_cli = _ACTIVE_CLIENT
        _ACTIVE_CLIENT = None
        _ACTIVE_SESSION_DATE = ""
        _LAST_LIVE_VERIFY_TS = 0.0
        _LAST_LOGIN_SUCCESS_TS = 0.0
        _LAST_AUTH_ERROR = "Session expired or unauthorized (2FA required)"
        _close_neo_client(old_cli)
        session = get_cached_session()
        session["is_authenticated"] = False
        session["has_edit_token"] = False
        session["has_edit_sid"] = False
        session.pop("tokens_enc", None)
        if clear_tokens:
            session.pop("rate_limit_until", None)
        save_cached_session(session)
        logger.info("[Kotak Auth] Session invalidated. Ready for re-authentication.")


def verify_session_live(client: Optional[NeoAPI] = None, min_interval_sec: float = 20.0) -> bool:
    """
    Actively probe Kotak Neo gateway with a lightweight authenticated limits() call
    to confirm the server has not invalidated the session token (e.g. 'invalid session token').
    Never invalidates a healthy session on transient network timeouts or 429 rate limits.
    """
    global _LAST_LIVE_VERIFY_TS
    c = client or _ACTIVE_CLIENT
    if not is_client_trading_ready(c):
        return False
    now_ts = time.time()
    if min_interval_sec > 0 and c is _ACTIVE_CLIENT and (now_ts - _LAST_LIVE_VERIFY_TS) < min_interval_sec:
        return True

    with _LIVE_VERIFY_LOCK:
        c = client or _ACTIVE_CLIENT
        if not is_client_trading_ready(c):
            return False
        now_ts = time.time()
        if min_interval_sec > 0 and c is _ACTIVE_CLIENT and (now_ts - _LAST_LIVE_VERIFY_TS) < min_interval_sec:
            return True
        try:
            lim_res = c.limits()
            if is_auth_error_response(lim_res):
                err_txt = _extract_neo_error(lim_res) or str(lim_res)
                logger.warning(f"[Kotak Auth] Live session probe rejected by broker ({err_txt}). Invalidating stale session...")
                invalidate_session(expected_client=c)
                return False
            res_low = str(lim_res).lower()
            if "rate limit" not in res_low and "too many request" not in res_low and "100025" not in res_low:
                _LAST_LIVE_VERIFY_TS = time.time()
            return True
        except Exception as e:
            if is_auth_error_text(str(e)):
                logger.warning(f"[Kotak Auth] Live session probe exception ({e}). Invalidating stale session...")
                invalidate_session(expected_client=c)
                return False
            logger.debug(f"[Kotak Auth] Live session probe transient notice (preserving session): {e}")
            return is_client_trading_ready(c)


def ensure_live_trading_session(min_verify_interval_sec: float = 20.0, force_reauth: bool = False) -> Optional[NeoAPI]:
    """
    Ensure an active, date-valid, server-verified Kotak Neo trading client is available.
    If the current session fails live verification, invalidates it and re-authenticates via TOTP + MPIN.
    """
    if force_reauth:
        if _ACTIVE_CLIENT is not None:
            invalidate_session(expected_client=_ACTIVE_CLIENT)
        else:
            invalidate_session(clear_tokens=False)
        cli = get_authenticated_client(force=True, force_relogin=True)
        return cli if is_client_trading_ready(cli) else None

    cli = get_authenticated_client(force=False)
    if cli is None or not is_client_trading_ready(cli):
        cli = get_authenticated_client(force=True)
    if cli is not None and not verify_session_live(cli, min_interval_sec=min_verify_interval_sec):
        cli = get_authenticated_client(force=True)
    return cli if (cli is not None and is_client_trading_ready(cli)) else None


def restore_session_from_disk(verify_with_broker: bool = True) -> Optional[NeoAPI]:
    """Restore today's already-authenticated Kotak Neo session from disk across restarts without re-running TOTP."""
    global _ACTIVE_CLIENT, _ACTIVE_SESSION_DATE, _LAST_LIVE_VERIFY_TS, _LAST_AUTH_ERROR, _LAST_LOGIN_SUCCESS_TS, _CONSECUTIVE_AUTH_FAILURES, _NEXT_RETRY_ALLOWED_TS, _LAST_RESTORE_ATTEMPT_TS
    with _AUTH_LOCK:
        if _ACTIVE_CLIENT is not None and is_client_trading_ready(_ACTIVE_CLIENT):
            return _ACTIVE_CLIENT

        now_ts = time.time()
        if (now_ts - _LAST_RESTORE_ATTEMPT_TS) < 10.0:
            return None
        _LAST_RESTORE_ATTEMPT_TS = now_ts

        session = get_cached_session()
        if not session.get("is_authenticated") or session.get("date") != today_ist_str():
            return None
        tokens = _decrypt_session_tokens(session.get("tokens_enc"))
        if not tokens:
            return None

        creds = config.get_kotak_credentials()
        consumer_key = creds.get("consumer_key", "").strip()
        ucc = creds.get("ucc", "").strip()
        env = creds.get("environment", "prod").strip() or "prod"
        if not consumer_key or not ucc:
            return None
        if tokens.get("consumer_key") != consumer_key or str(tokens.get("ucc") or "").upper() != ucc.upper():
            return None

        edit_token = tokens.get("edit_token")
        edit_sid = tokens.get("edit_sid")
        base_url = tokens.get("base_url")
        if not (edit_token and edit_sid and base_url):
            return None

        exp_ts = float(tokens.get("exp_ts") or _extract_jwt_exp(edit_token) or 0.0)
        if exp_ts and now_ts >= (exp_ts - 120.0):
            logger.info("[Kotak Auth] Persisted session JWT expired; clearing cached tokens.")
            session["is_authenticated"] = False
            session.pop("tokens_enc", None)
            save_cached_session(session)
            return None

        client = None
        try:
            client = NeoAPI(
                consumer_key=consumer_key,
                environment=env,
                http2=True,
                timeout=httpx.Timeout(connect=2.0, read=5.0, write=3.0, pool=2.0),
                limits=httpx.Limits(max_connections=40, max_keepalive_connections=20, keepalive_expiry=300.0),
            )
            cfg = getattr(client, "configuration", None)
            if cfg is None:
                _close_neo_client(client)
                return None
            for field in (
                "consumer_key", "view_token", "sid", "ucc",
                "edit_token", "edit_sid", "edit_rid",
                "data_center", "base_url", "feed_url", "rt_url",
                "sfeed_websocket_url", "order_feed_url", "neo_fin_key",
            ):
                if tokens.get(field) is not None and hasattr(cfg, field):
                    setattr(cfg, field, tokens.get(field))

            if verify_with_broker:
                lim_res = client.limits()
                if is_auth_error_response(lim_res):
                    lim_err = _extract_neo_error(lim_res) or str(lim_res)
                    logger.info(f"[Kotak Auth] Persisted disk session rejected by broker ({lim_err}); will require fresh login.")
                    _close_neo_client(client)
                    session["is_authenticated"] = False
                    session.pop("tokens_enc", None)
                    save_cached_session(session)
                    return None

            setattr(client, "_straddle_session_date", today_ist_str())
            _ACTIVE_CLIENT = client
            _ACTIVE_SESSION_DATE = today_ist_str()
            _LAST_LIVE_VERIFY_TS = now_ts
            _LAST_AUTH_ERROR = ""
            _CONSECUTIVE_AUTH_FAILURES = 0
            _NEXT_RETRY_ALLOWED_TS = 0.0
            _LAST_LOGIN_SUCCESS_TS = float(session.get("last_success_ts") or now_ts)
            threading.Thread(target=warm_up_connection, args=(client,), daemon=True).start()
            _start_connection_warmup_daemon()
            logger.info(f"[Kotak Auth] Restored existing verified 2FA session for {ucc} from disk (zero TOTP calls).")
            return _ACTIVE_CLIENT
        except Exception as e:
            _close_neo_client(client)
            logger.debug(f"[Kotak Auth] Could not restore disk session: {e}")
            return None


def is_session_active_for_today() -> bool:
    """Check if we already have an active verified 2FA trading session for today (memory or disk)."""
    session = get_cached_session()
    if not session.get("is_authenticated"):
        return False
    session_date = session.get("date")
    if session_date != today_ist_str():
        return False
    global _ACTIVE_CLIENT
    if is_client_trading_ready(_ACTIVE_CLIENT):
        return True
    restored = restore_session_from_disk(verify_with_broker=True)
    return is_client_trading_ready(restored)


def get_authenticated_client(force: bool = False, force_relogin: bool = False, manual_trigger: bool = False) -> Optional[NeoAPI]:
    """
    Retrieve authenticated NeoAPI client instance with verified 2FA trading permissions.
    - force=False (default for polling/status/reads): returns active/disk-restored client ONLY; NEVER triggers network TOTP login.
    - force=True: restores from disk first, and only runs TOTP+MPIN login if no valid session exists and cooldown allows.
    - force_relogin=True: used when user explicitly clicks Login / Save Credentials.
    """
    global _ACTIVE_CLIENT, _ACTIVE_SESSION_DATE, _LAST_LIVE_VERIFY_TS, _LAST_LOGIN_ATTEMPT, _LAST_LOGIN_SUCCESS_TS, _LAST_USED_TOTP_STEP, _LAST_AUTH_ERROR_ALERT_TS, _LAST_AUTH_ERROR, _CONSECUTIVE_AUTH_FAILURES, _NEXT_RETRY_ALLOWED_TS

    # Fast path: Zero-lock atomic read for parallel sub-millisecond order dispatch
    if not force_relogin:
        cached = _ACTIVE_CLIENT
        if cached is not None and is_client_trading_ready(cached):
            if not _WARMUP_THREAD_STARTED:
                _start_connection_warmup_daemon()
            return cached

    # Polling / read-only callers (force=False) must ONLY restore from disk, never initiate TOTP logins!
    if not force and not force_relogin:
        # Avoid blocking read-only status/adapter checks if another thread is mid-login
        if not _AUTH_LOCK.acquire(blocking=False):
            return _ACTIVE_CLIENT if is_client_trading_ready(_ACTIVE_CLIENT) else None
        try:
            return restore_session_from_disk(verify_with_broker=True)
        finally:
            _AUTH_LOCK.release()

    with _AUTH_LOCK:
        # Even if force=True (e.g. concurrent startup threads or morning scheduler),
        # never burn the same TOTP window twice if an active trading-ready client already exists!
        if not force_relogin:
            if _ACTIVE_CLIENT is not None and is_client_trading_ready(_ACTIVE_CLIENT):
                return _ACTIVE_CLIENT
            if _ACTIVE_CLIENT is not None:
                logger.info("[Kotak Auth] Clearing stale/date-expired in-memory client before re-authenticating.")
                _close_neo_client(_ACTIVE_CLIENT)
                _ACTIVE_CLIENT = None
                _ACTIVE_SESSION_DATE = ""
                _LAST_LIVE_VERIFY_TS = 0.0
            restored = restore_session_from_disk(verify_with_broker=True)
            if restored is not None and is_client_trading_ready(restored):
                return restored

        creds = config.get_kotak_credentials()
        consumer_key = creds.get("consumer_key", "").strip()
        mobile = creds.get("mobile_number", "").strip()
        ucc = creds.get("ucc", "").strip()
        mpin = creds.get("mpin", "").strip()
        totp_key = creds.get("totp_key", "").strip()
        env = creds.get("environment", "prod").strip()

        if not consumer_key:
            _LAST_AUTH_ERROR = "Consumer Key is missing. Please enter your Kotak Neo Consumer Key."
            logger.warning(f"[Kotak Auth] {_LAST_AUTH_ERROR}")
            return None

        if not mobile:
            _LAST_AUTH_ERROR = "Registered Mobile Number is missing."
            logger.warning(f"[Kotak Auth] {_LAST_AUTH_ERROR}")
            return None

        if not ucc:
            _LAST_AUTH_ERROR = "UCC (Client Code) is missing."
            logger.warning(f"[Kotak Auth] {_LAST_AUTH_ERROR}")
            return None

        if not mpin:
            _LAST_AUTH_ERROR = "MPIN (6-digit) is missing."
            logger.warning(f"[Kotak Auth] {_LAST_AUTH_ERROR}")
            return None

        if not totp_key:
            _LAST_AUTH_ERROR = "TOTP Secret Key (Base32) is missing."
            logger.warning(f"[Kotak Auth] {_LAST_AUTH_ERROR}")
            return None

        # Check persisted & in-memory cooldown / rate-limit backoff before calling Kotak TOTP
        now_ts = time.time()
        retry_until = _get_persisted_retry_until()
        if not manual_trigger:
            if now_ts < retry_until:
                wait_rem = int(retry_until - now_ts)
                logger.info(f"[Kotak Auth] Skipping automatic login during cooldown ({wait_rem}s remaining).")
                return _ACTIVE_CLIENT if is_client_trading_ready(_ACTIVE_CLIENT) else None
        elif (now_ts - _LAST_LOGIN_ATTEMPT) < 15.0 and now_ts < retry_until:
            _LAST_AUTH_ERROR = f"Rate-limit cooldown active ({int(retry_until - now_ts)}s remaining); avoid rapid manual retries."
            return _ACTIVE_CLIENT if is_client_trading_ready(_ACTIVE_CLIENT) else None

        _LAST_LOGIN_ATTEMPT = now_ts
        _LAST_AUTH_ERROR = ""

        # Format mobile number to ensure +91 prefix
        clean_mobile = mobile.strip()
        if clean_mobile.startswith("+91"):
            pass
        elif clean_mobile.startswith("91") and len(clean_mobile) == 12:
            clean_mobile = "+" + clean_mobile
        elif len(clean_mobile) == 10:
            clean_mobile = "+91" + clean_mobile

        print(f"[{now_ist().strftime('%H:%M:%S')}] [KOTAK-AUTH] Initiating automated TOTP login for UCC: {ucc} (Mobile: {clean_mobile})...")

        last_exc: Optional[Exception] = None
        for attempt in range(1, 3):
            client = None
            try:
                # 1. Initialize NeoAPI with HTTP/2 pooling, ultra-responsive socket timeouts, and 3600s keepalive
                client = NeoAPI(
                    consumer_key=consumer_key,
                    environment=env,
                    http2=True,
                    timeout=httpx.Timeout(connect=2.0, read=5.0, write=3.0, pool=2.0),
                    limits=httpx.Limits(max_connections=40, max_keepalive_connections=20, keepalive_expiry=300.0)
                )

                # 2. Generate live TOTP code via pyotp with network time synchronization
                totp_clean = totp_key.replace(" ", "").upper()
                drift = get_network_time_offset()
                if abs(drift) > 3.0:
                    logger.info(f"[Kotak Auth] Clock skew detected ({drift:+.1f}s). Synchronizing TOTP generation with real server time.")
                synced_epoch = time.time() + drift
                cur_totp_step = int(synced_epoch // 30)
                # If the exact same 30s TOTP code was already consumed on a prior login in this window,
                # wait cleanly for the next 30s step when retrying so Kotak doesn't reject reused TOTP.
                if _LAST_USED_TOTP_STEP == cur_totp_step and attempt > 1:
                    rem_step_s = 30.3 - (synced_epoch % 30)
                    if 0 < rem_step_s <= 30.5:
                        logger.info(f"[Kotak Auth] Waiting {rem_step_s:.1f}s for fresh 30s TOTP window on retry...")
                        time.sleep(rem_step_s)
                        synced_epoch = time.time() + drift
                        cur_totp_step = int(synced_epoch // 30)
                synced_now = datetime.datetime.fromtimestamp(synced_epoch, tz=datetime.timezone.utc)
                totp_code = pyotp.TOTP(totp_clean).at(synced_now)

                # 3. Call totp_login (Step 1: View Access)
                login_res = client.totp_login(
                    mobile_number=clean_mobile,
                    ucc=ucc,
                    totp=totp_code
                )
                logger.info(f"[Kotak Auth] Step 1 totp_login response (attempt {attempt}): {login_res}")

                login_err = _extract_neo_error(login_res)
                view_token = getattr(client.configuration, "view_token", None)
                if login_err or not view_token:
                    raise RuntimeError(f"TOTP Login failed: {login_err or 'No view token received from Kotak Neo'}")

                _LAST_USED_TOTP_STEP = cur_totp_step

                # 4. Call totp_validate with MPIN (Step 2: Full Trading Access / 2FA Validation)
                val_res = client.totp_validate(mpin=mpin)
                logger.info(f"[Kotak Auth] Step 2 totp_validate response (attempt {attempt}): {val_res}")

                val_err = _extract_neo_error(val_res)
                edit_token = getattr(client.configuration, "edit_token", None)
                edit_sid = getattr(client.configuration, "edit_sid", None)
                if val_err or not edit_token or not edit_sid:
                    raise RuntimeError(f"MPIN 2FA Validation failed: {val_err or 'No trade authorization token received from Kotak Neo (2FA incomplete)'}")

                setattr(client, "_straddle_session_date", today_ist_str())
                old_cli_prev = _ACTIVE_CLIENT
                _ACTIVE_CLIENT = client
                _ACTIVE_SESSION_DATE = today_ist_str()
                _LAST_LIVE_VERIFY_TS = time.time()
                if old_cli_prev is not None and old_cli_prev is not client:
                    _close_neo_client(old_cli_prev)
                _LAST_AUTH_ERROR = ""
                _CONSECUTIVE_AUTH_FAILURES = 0
                _NEXT_RETRY_ALLOWED_TS = 0.0
                _LAST_LOGIN_SUCCESS_TS = time.time()
                threading.Thread(target=warm_up_connection, args=(client,), daemon=True).start()
                _start_connection_warmup_daemon()

                cfg_obj = getattr(client, "configuration", None)
                token_bundle = {
                    "consumer_key": consumer_key,
                    "environment": env,
                    "ucc": getattr(cfg_obj, "ucc", None) or ucc,
                    "view_token": getattr(cfg_obj, "view_token", None),
                    "sid": getattr(cfg_obj, "sid", None),
                    "edit_token": edit_token,
                    "edit_sid": edit_sid,
                    "edit_rid": getattr(cfg_obj, "edit_rid", None),
                    "data_center": getattr(cfg_obj, "data_center", None),
                    "base_url": getattr(cfg_obj, "base_url", None),
                    "feed_url": getattr(cfg_obj, "feed_url", None),
                    "rt_url": getattr(cfg_obj, "rt_url", None),
                    "sfeed_websocket_url": getattr(cfg_obj, "sfeed_websocket_url", None),
                    "order_feed_url": getattr(cfg_obj, "order_feed_url", None),
                    "neo_fin_key": getattr(cfg_obj, "neo_fin_key", None),
                    "exp_ts": _extract_jwt_exp(edit_token),
                }
                session_data = {
                    "is_authenticated": True,
                    "has_edit_token": bool(edit_token),
                    "has_edit_sid": bool(edit_sid),
                    "date": today_ist_str(),
                    "time": now_ist().strftime("%H:%M:%S"),
                    "ucc": ucc,
                    "mobile": mobile[-4:] if len(mobile) >= 4 else mobile,
                    "environment": env,
                    "last_success_ts": _LAST_LOGIN_SUCCESS_TS,
                    "tokens_enc": _encrypt_session_tokens(token_bundle),
                }
                save_cached_session(session_data)

                msg = "✅ Kotak Neo Auto-Login Successful\nUCC: " + str(ucc) + "\nTime: " + now_ist().strftime("%d-%b-%Y %H:%M:%S IST")
                send_telegram_notification(msg, category="auth_events")
                print(f"[{now_ist().strftime('%H:%M:%S')}] [KOTAK-AUTH] Login successful! Session established with verified 2FA trading permissions.")
                return _ACTIVE_CLIENT

            except Exception as e:
                _close_neo_client(client)
                last_exc = e
                _LAST_AUTH_ERROR = str(e)
                logger.warning(f"[Kotak Auth] Auto-login attempt {attempt}/2 failed: {e}")
                err_low = _LAST_AUTH_ERROR.lower()
                # Never hammer a 2nd attempt when Kotak rejected due to rate limits, invalid MPIN, or blocked account.
                # For TOTP errors near window boundaries or same-step reuse, allow attempt 2 to roll into the next 30s window.
                if any(k in err_low for k in ("too many request", "rate limit", "429", "invalid mpin", "blocked")):
                    break
                if "invalid totp" in err_low and attempt == 1:
                    synced_now_e = time.time() + drift
                    if _LAST_USED_TOTP_STEP == int(synced_now_e // 30) or (synced_now_e % 30) >= 20.0 or (synced_now_e % 30) <= 5.0:
                        rem_s = max(1.5, 30.3 - (synced_now_e % 30))
                        logger.info(f"[Kotak Auth] TOTP boundary/reuse notice; waiting {rem_s:.1f}s for next 30s TOTP step...")
                        time.sleep(min(rem_s, 30.5))
                        continue
                    break
                if attempt == 1:
                    time.sleep(1.5)

        # Only reach here if attempts failed; never emit false failure if another active client is already ready
        if _ACTIVE_CLIENT is not None and is_client_trading_ready(_ACTIVE_CLIENT):
            logger.info("[Kotak Auth] Existing trading-ready session preserved; suppressing transient re-auth failure alert.")
            return _ACTIVE_CLIENT

        _CONSECUTIVE_AUTH_FAILURES += 1
        err_lower = str(last_exc or "").lower()
        if any(k in err_lower for k in ("too many request", "rate limit", "429")):
            backoff_s = 900.0  # 15 minutes cooldown so Kotak's API gateway clears rate limiting cleanly
        else:
            backoff_s = min(300.0, 30.0 * (2 ** min(3, _CONSECUTIVE_AUTH_FAILURES - 1)))
        _NEXT_RETRY_ALLOWED_TS = time.time() + backoff_s
        try:
            sess_err = get_cached_session()
            sess_err["rate_limit_until"] = _NEXT_RETRY_ALLOWED_TS
            sess_err["last_error"] = str(last_exc or "")
            save_cached_session(sess_err)
        except Exception:
            pass
        logger.error(f"[Kotak Auth] Auto-login failed (backoff {backoff_s:.0f}s): {last_exc}")
        now_err_ts = time.time()
        alert_min_gap = 600.0 if any(k in err_lower for k in ("too many request", "rate limit", "429")) else 120.0
        if (now_err_ts - _LAST_AUTH_ERROR_ALERT_TS) >= alert_min_gap:
            _LAST_AUTH_ERROR_ALERT_TS = now_err_ts
            err_msg = "🚨 Kotak Neo Auto-Login Failed\nError: " + str(last_exc) + "\nTime: " + now_ist().strftime("%d-%b-%Y %H:%M:%S IST")
            send_telegram_notification(err_msg, category="errors")
        return None


_KOTAK_SDK_VERSION: Optional[str] = None


def get_kotak_sdk_version() -> str:
    """Return installed kotakneoapi package version cleanly."""
    global _KOTAK_SDK_VERSION
    if _KOTAK_SDK_VERSION is None:
        try:
            _KOTAK_SDK_VERSION = importlib.metadata.version("kotakneoapi")
        except Exception:
            try:
                _KOTAK_SDK_VERSION = f"legacy:{importlib.metadata.version('neo_api_client')}"
            except Exception:
                _KOTAK_SDK_VERSION = "unknown"
    return _KOTAK_SDK_VERSION


def get_auth_status() -> Dict[str, Any]:
    """Return comprehensive status for Web UI and health monitoring."""
    creds = config.get_kotak_credentials()
    session = get_cached_session()
    has_creds = bool(creds.get("consumer_key") and creds.get("mobile_number") and creds.get("ucc") and creds.get("totp_key") and creds.get("mpin"))
    is_active = is_client_trading_ready(_ACTIVE_CLIENT)
    if not is_active and has_creds:
        try:
            cli = get_authenticated_client(force=False)
            is_active = is_client_trading_ready(cli)
        except Exception:
            pass

    return {
        "configured": has_creds,
        "is_authenticated": is_active,
        "trading_ready": is_active,
        "date": session.get("date", "Not logged in today"),
        "time": session.get("time", "--"),
        "ucc": creds.get("ucc", session.get("ucc", "Not set")),
        "masked_mobile": (creds.get("mobile_number", "")[:2] + "****" + creds.get("mobile_number", "")[-4:]) if len(creds.get("mobile_number", "")) >= 6 else "Not set",
        "has_totp_key": bool(creds.get("totp_key")),
        "has_mpin": bool(creds.get("mpin")),
        "environment": creds.get("environment", "prod"),
        "sdk_version": get_kotak_sdk_version(),
        "rate_limit_remaining_sec": max(0, int(_get_persisted_retry_until() - time.time())),
        "last_error": _LAST_AUTH_ERROR or session.get("last_error", "")
    }


def start_morning_scheduler():
    """Background daemon thread for daily 08:15 AM token refresh and intraday session keeper."""
    def _loop():
        logger.info("[Scheduler] Kotak Neo morning auth scheduler and session keeper started.")
        while True:
            try:
                now = now_ist()
                if _is_trading_day_today():
                    # Active market window: 08:15 to 15:35 IST
                    start_window = now.replace(hour=8, minute=15, second=0, microsecond=0)
                    end_window = now.replace(hour=15, minute=35, second=0, microsecond=0)

                    if now < start_window:
                        sleep_seconds = max(10, min((start_window - now).total_seconds(), 300))
                    elif start_window <= now <= end_window:
                        # Intraday market hours: Ensure valid 2FA trading session is both active AND server-verified
                        session_ok = is_session_active_for_today()
                        if session_ok:
                            session_ok = verify_session_live(_ACTIVE_CLIENT, min_interval_sec=120.0)
                        if not session_ok:
                            if time.time() >= _get_persisted_retry_until():
                                logger.info("[Scheduler] Intraday session check: Kotak Neo session missing, stale, or invalidated. Re-authenticating...")
                                get_authenticated_client(force=True)
                        now_sec = now.hour * 3600 + now.minute * 60 + now.second
                        # Tighten probe cadence right before MCX (09:00) & NSE (09:15) market opens so auth is verified fresh
                        if (8 * 3600 + 57 * 60 <= now_sec < 9 * 3600) or (9 * 3600 + 11 * 60 <= now_sec < 9 * 3600 + 15 * 60):
                            sleep_seconds = 25
                        else:
                            sleep_seconds = 180  # Check session health every 3 minutes during market hours
                    else:
                        tomorrow = now + datetime.timedelta(days=1)
                        target_tomorrow = tomorrow.replace(hour=8, minute=15, second=0, microsecond=0)
                        sleep_seconds = max(60, min((target_tomorrow - now).total_seconds(), 3600))

                    time.sleep(sleep_seconds)
                else:
                    time.sleep(3600)  # Weekend / full market holiday check every hour
            except Exception as e:
                logger.error(f"[Scheduler] Exception in morning scheduler: {e}")
                time.sleep(60)

    t = threading.Thread(target=_loop, daemon=True, name="KotakMorningScheduler")
    t.start()


if __name__ == "__main__":
    print("=" * 65)
    print("KOTAK NEO AUTOMATED TOTP LOGIN CLI")
    print("=" * 65)
    cli_client = get_authenticated_client(force=True)
    if cli_client:
        print("\nSUCCESS: Authenticated successfully with Kotak Neo!")
        try:
            limits = cli_client.limits()
            print("Broker Limits / Funds Response:", limits)
        except Exception as ex:
            print("Note on limits check:", ex)
    else:
        print("\nNOTICE: Could not authenticate. Please verify credentials in config or UI.")
