"""
Native Web Push (VAPID + RFC 8291 aes128gcm) Notification Service for Straddle Pro.
Uses only `cryptography` and `requests` (zero extra pip dependencies required).
Persists VAPID keys and device push subscriptions under `data/`.
"""

import base64
import json
import logging
import os
import struct
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import requests

import config

logger = logging.getLogger("StraddleWebPush")

_PUSH_LOCK = threading.Lock()
VAPID_KEYS_FILE: Path = config.DATA_DIR / "vapid_keys.json"
PUSH_SUBS_FILE: Path = config.DATA_DIR / "push_subscriptions.json"

DEFAULT_PUSH_CATEGORIES = {
    "errors": True,
    "unexpected_cancellations": True,
    "margin_safety": True,
    "sl_target_hits": True,
    "order_fills": True,
    "auth_events": True,
    "system_events": False,
}


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _ensure_cryptography():
    """Import cryptography primitives lazily; auto-install if missing on host."""
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        return hashes, serialization, ec, decode_dss_signature, AESGCM, HKDF
    except ImportError:
        import subprocess
        import sys
        logger.warning("[WebPush] cryptography package missing; attempting auto-install...")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "cryptography>=41.0.0", "--quiet"],
            check=True,
            timeout=90,
        )
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        return hashes, serialization, ec, decode_dss_signature, AESGCM, HKDF


def _get_or_create_vapid_keys() -> Dict[str, Any]:
    """Load existing VAPID P-256 keypair or generate and persist a new one."""
    _, serialization, ec, _, _, _ = _ensure_cryptography()
    with _PUSH_LOCK:
        if VAPID_KEYS_FILE.exists():
            try:
                with open(VAPID_KEYS_FILE, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if saved.get("private_pem") and saved.get("public_b64"):
                    priv = serialization.load_pem_private_key(
                        saved["private_pem"].encode("utf-8"), password=None
                    )
                    return {
                        "private_key": priv,
                        "private_pem": saved["private_pem"],
                        "public_b64": saved["public_b64"],
                    }
            except Exception as e:
                logger.warning(f"[WebPush] Failed to load VAPID keys, regenerating: {e}")

        priv = ec.generate_private_key(ec.SECP256R1())
        priv_pem = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8")
        pub_bytes = priv.public_key().public_bytes(
            encoding=serialization.Encoding.X962,
            format=serialization.PublicFormat.UncompressedPoint,
        )
        pub_b64 = _b64url_encode(pub_bytes)

        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp_path = VAPID_KEYS_FILE.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump({"private_pem": priv_pem, "public_b64": pub_b64}, f, indent=2)
        os.replace(tmp_path, VAPID_KEYS_FILE)
        return {
            "private_key": priv,
            "private_pem": priv_pem,
            "public_b64": pub_b64,
        }


def _load_store() -> Dict[str, Any]:
    """Load push settings and device subscriptions from disk."""
    default_store = {
        "enabled": True,
        "categories": dict(DEFAULT_PUSH_CATEGORIES),
        "subscriptions": [],
    }
    if not PUSH_SUBS_FILE.exists():
        return default_store
    try:
        with open(PUSH_SUBS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return default_store
        cats = dict(DEFAULT_PUSH_CATEGORIES)
        if isinstance(data.get("categories"), dict):
            for k in cats:
                if k in data["categories"]:
                    cats[k] = bool(data["categories"][k])
        subs = data.get("subscriptions")
        if not isinstance(subs, list):
            subs = []
        return {
            "enabled": bool(data.get("enabled", True)),
            "categories": cats,
            "subscriptions": subs,
        }
    except Exception as e:
        logger.warning(f"[WebPush] Error reading subscriptions store: {e}")
        return default_store


def _save_store(store: Dict[str, Any]) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = PUSH_SUBS_FILE.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(store, f, indent=2)
    os.replace(tmp_path, PUSH_SUBS_FILE)


def get_vapid_public_key() -> str:
    """Return base64url-encoded VAPID applicationServerKey."""
    return _get_or_create_vapid_keys()["public_b64"]


def _detect_device_label(user_agent: str, custom_name: str = "") -> str:
    if custom_name and custom_name.strip():
        return custom_name.strip()[:60]
    ua = (user_agent or "").lower()
    os_name = "Unknown OS"
    if "android" in ua:
        os_name = "Android"
    elif "iphone" in ua or "ipad" in ua:
        os_name = "iOS"
    elif "windows" in ua:
        os_name = "Windows"
    elif "macintosh" in ua or "mac os" in ua:
        os_name = "macOS"
    elif "linux" in ua:
        os_name = "Linux"

    browser = "Browser"
    if "edg/" in ua:
        browser = "Edge"
    elif "chrome/" in ua or "crios/" in ua:
        browser = "Chrome"
    elif "firefox/" in ua:
        browser = "Firefox"
    elif "safari/" in ua:
        browser = "Safari"
    return f"{os_name} ({browser})"


def save_subscription(sub_payload: Dict[str, Any], user_agent: str = "") -> Dict[str, Any]:
    """Register or refresh a browser PushSubscription."""
    endpoint = str(sub_payload.get("endpoint") or "").strip()
    keys = sub_payload.get("keys") or {}
    p256dh = str(keys.get("p256dh") or "").strip()
    auth = str(keys.get("auth") or "").strip()
    if not endpoint or not p256dh or not auth:
        return {"success": False, "error": "Invalid push subscription payload (missing endpoint or keys)."}

    device_name = _detect_device_label(user_agent, str(sub_payload.get("device_name") or ""))
    now_ts = int(time.time())

    with _PUSH_LOCK:
        store = _load_store()
        subs: List[Dict[str, Any]] = store["subscriptions"]
        updated = False
        for item in subs:
            if item.get("endpoint") == endpoint:
                item["keys"] = {"p256dh": p256dh, "auth": auth}
                item["device_name"] = device_name
                item["user_agent"] = user_agent[:240]
                item["updated_at"] = now_ts
                updated = True
                break
        if not updated:
            subs.append({
                "endpoint": endpoint,
                "keys": {"p256dh": p256dh, "auth": auth},
                "device_name": device_name,
                "user_agent": user_agent[:240],
                "created_at": now_ts,
                "updated_at": now_ts,
            })
        store["subscriptions"] = subs[-25:]  # cap to 25 devices
        _save_store(store)
        count = len(store["subscriptions"])

    return {"success": True, "subscription_count": count, "device_name": device_name}


def remove_subscription(endpoint: str) -> Dict[str, Any]:
    """Remove a browser PushSubscription by endpoint."""
    endpoint = str(endpoint or "").strip()
    with _PUSH_LOCK:
        store = _load_store()
        before = len(store["subscriptions"])
        store["subscriptions"] = [s for s in store["subscriptions"] if s.get("endpoint") != endpoint]
        _save_store(store)
        after = len(store["subscriptions"])
    return {"success": True, "removed": before - after, "subscription_count": after}


def get_push_settings() -> Dict[str, Any]:
    """Return Web Push settings and sanitized device list."""
    with _PUSH_LOCK:
        store = _load_store()
    devices = []
    for idx, s in enumerate(store["subscriptions"]):
        ep = str(s.get("endpoint") or "")
        devices.append({
            "id": idx,
            "device_name": s.get("device_name") or "Chrome Device",
            "endpoint_tail": ep[-18:] if len(ep) > 18 else ep,
            "endpoint": ep,
            "updated_at": s.get("updated_at", 0),
        })
    return {
        "enabled": store["enabled"],
        "categories": store["categories"],
        "subscription_count": len(devices),
        "devices": devices,
        "vapid_public_key": get_vapid_public_key(),
    }


def update_push_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Update Web Push master toggle and category preferences."""
    with _PUSH_LOCK:
        store = _load_store()
        if "enabled" in payload:
            store["enabled"] = bool(payload["enabled"])
        if isinstance(payload.get("categories"), dict):
            for k in store["categories"]:
                if k in payload["categories"]:
                    store["categories"][k] = bool(payload["categories"][k])
        _save_store(store)
    return {"success": True, "settings": get_push_settings()}


def _build_vapid_jwt(endpoint: str, priv_key: Any) -> str:
    """Create an ES256 VAPID JWT per RFC 8292."""
    hashes, _, ec, decode_dss_signature, _, _ = _ensure_cryptography()
    parsed = urlparse(endpoint)
    aud = f"{parsed.scheme}://{parsed.netloc}"
    header = _b64url_encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode("utf-8"))
    claims = _b64url_encode(
        json.dumps(
            {
                "aud": aud,
                "exp": int(time.time()) + 43200,
                "sub": "mailto:alerts@straddlepro.local",
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{claims}".encode("ascii")
    der_sig = priv_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{header}.{claims}.{_b64url_encode(raw_sig)}"


def encrypt_web_push_payload(plaintext: bytes, p256dh_b64: str, auth_b64: str) -> bytes:
    """Encrypt payload using RFC 8291 (aes128gcm) content encoding."""
    hashes, serialization, ec, _, AESGCM, HKDF = _ensure_cryptography()
    ua_public_bytes = _b64url_decode(p256dh_b64)
    auth_secret = _b64url_decode(auth_b64)
    ua_public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public_bytes)

    as_private = ec.generate_private_key(ec.SECP256R1())
    as_public_bytes = as_private.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    ecdh_secret = as_private.exchange(ec.ECDH(), ua_public_key)

    key_info = b"WebPush: info\x00" + ua_public_bytes + as_public_bytes
    ikm = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=auth_secret,
        info=key_info,
    ).derive(ecdh_secret)

    salt = os.urandom(16)
    cek = HKDF(
        algorithm=hashes.SHA256(),
        length=16,
        salt=salt,
        info=b"Content-Encoding: aes128gcm\x00",
    ).derive(ikm)
    nonce = HKDF(
        algorithm=hashes.SHA256(),
        length=12,
        salt=salt,
        info=b"Content-Encoding: nonce\x00",
    ).derive(ikm)

    padded_plaintext = plaintext + b"\x02"
    ciphertext = AESGCM(cek).encrypt(nonce, padded_plaintext, None)
    header = salt + struct.pack("!IB", 4096, len(as_public_bytes)) + as_public_bytes
    return header + ciphertext


def _send_single_push(sub: Dict[str, Any], payload_bytes: bytes, vapid: Dict[str, Any], ttl: int = 86400) -> Dict[str, Any]:
    """Send an encrypted Web Push HTTP request to a single subscription."""
    endpoint = sub.get("endpoint", "")
    keys = sub.get("keys") or {}
    try:
        encrypted = encrypt_web_push_payload(payload_bytes, keys["p256dh"], keys["auth"])
        jwt_token = _build_vapid_jwt(endpoint, vapid["private_key"])
        headers = {
            "Authorization": f"vapid t={jwt_token}, k={vapid['public_b64']}",
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(ttl),
            "Urgency": "high",
        }
        resp = requests.post(endpoint, data=encrypted, headers=headers, timeout=8)
        return {
            "endpoint": endpoint,
            "device_name": sub.get("device_name", "Device"),
            "status_code": resp.status_code,
            "ok": 200 <= resp.status_code < 300,
            "expired": resp.status_code in (404, 410),
        }
    except Exception as e:
        return {
            "endpoint": endpoint,
            "device_name": sub.get("device_name", "Device"),
            "status_code": 0,
            "ok": False,
            "expired": False,
            "error": str(e),
        }


def send_web_push_notification(
    title: str,
    body: str,
    category: str = "errors",
    url: str = "/",
    tag: Optional[str] = None,
    require_interaction: Optional[bool] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """Send a Web Push notification to all subscribed devices (synchronous helper)."""
    with _PUSH_LOCK:
        store = _load_store()
        subs = list(store["subscriptions"])
        enabled = store["enabled"]
        cat_enabled = store["categories"].get(category, category == "errors")

    if not force and (not enabled or not cat_enabled):
        return {"success": True, "sent": 0, "skipped": True, "reason": "Category or Web Push disabled"}
    if not subs:
        return {"success": True, "sent": 0, "skipped": True, "reason": "No subscribed devices"}

    vapid = _get_or_create_vapid_keys()
    if require_interaction is None:
        require_interaction = category in ("errors", "unexpected_cancellations", "margin_safety")

    clean_body = (body or "").replace("*", "").replace("`", "")
    payload_obj = {
        "title": title[:120],
        "body": clean_body[:500],
        "icon": "/static/icons/icon-192.png",
        "badge": "/static/icons/icon-192.png",
        "tag": tag or f"straddle-{category}",
        "url": url or "/",
        "requireInteraction": bool(require_interaction),
        "category": category,
        "timestamp": int(time.time() * 1000),
    }
    payload_bytes = json.dumps(payload_obj, separators=(",", ":")).encode("utf-8")

    results = []
    expired_endpoints = set()
    sent_count = 0
    for sub in subs:
        res = _send_single_push(sub, payload_bytes, vapid)
        results.append(res)
        if res["ok"]:
            sent_count += 1
        elif res.get("expired"):
            expired_endpoints.add(res["endpoint"])

    if expired_endpoints:
        with _PUSH_LOCK:
            latest = _load_store()
            latest["subscriptions"] = [
                s for s in latest["subscriptions"] if s.get("endpoint") not in expired_endpoints
            ]
            _save_store(latest)

    return {
        "success": sent_count > 0 or len(subs) == 0,
        "sent": sent_count,
        "total": len(subs),
        "pruned": len(expired_endpoints),
        "results": results,
    }


_PUSH_DEDUP_LOCK = threading.Lock()
_PUSH_DEDUP_CACHE: Dict[str, float] = {}
_PUSH_BURST_TIMESTAMPS: List[float] = []


def _normalize_push_dedup_text(text: str) -> str:
    import re
    s = str(text or "")
    s = re.sub(r"\b\d{10,20}\b", "<OID>", s)
    s = re.sub(r"\((?:Attempt|attempt)\s*\d+(?:/\d+)?\)", "", s)
    s = re.sub(r"\b\d{2}:\d{2}:\d{2}(?:\.\d+)?\b", "<TIME>", s)
    s = re.sub(r"₹\s*\d+(?:\.\d+)?", "₹<PX>", s)
    return re.sub(r"\s+", " ", s).strip()[:160]


def dispatch_web_push_async(
    title: str,
    body: str,
    category: str = "errors",
    url: str = "/",
    tag: Optional[str] = None,
) -> None:
    """Fire-and-forget threaded Web Push dispatch with anti-blast deduplication & burst cap."""
    now_ts = time.time()
    is_err_cat = category in ("errors", "unexpected_cancellations")
    if is_err_cat:
        norm_key = f"{category}|{title}|{_normalize_push_dedup_text(body)}"
        with _PUSH_DEDUP_LOCK:
            last_sent = _PUSH_DEDUP_CACHE.get(norm_key, 0.0)
            if (now_ts - last_sent) < 120.0:
                return
            # Global error push burst cap: max 5 error pushes per 60s
            _PUSH_BURST_TIMESTAMPS[:] = [t for t in _PUSH_BURST_TIMESTAMPS if (now_ts - t) < 60.0]
            if len(_PUSH_BURST_TIMESTAMPS) >= 5:
                return
            _PUSH_DEDUP_CACHE[norm_key] = now_ts
            _PUSH_BURST_TIMESTAMPS.append(now_ts)
            if len(_PUSH_DEDUP_CACHE) > 250:
                for k_old in [k for k, v in _PUSH_DEDUP_CACHE.items() if (now_ts - v) >= 300.0]:
                    _PUSH_DEDUP_CACHE.pop(k_old, None)

    threading.Thread(
        target=send_web_push_notification,
        kwargs={"title": title, "body": body, "category": category, "url": url, "tag": tag},
        daemon=True,
        name="WebPushDispatch",
    ).start()
