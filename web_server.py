"""
High-Speed Standalone Web Server for Straddle & Strangle Algorithmic Trading Platform.
Dedicated Flask application running on Port 5001.
Features:
- Complete Quantiply-grade Straddle API routes.
- Kotak Neo API authentication & credentials management endpoints.
- Zero-data-loss Git pull, auto-commit, and deferred restart.
- Background health & morning scheduler initialization.
"""

import os
import re
import sys
import time
import json
import logging
import subprocess
from datetime import datetime
from pathlib import Path
from threading import Thread

try:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

from flask import Flask, jsonify, request, render_template, send_from_directory, send_file, Response

import config
import kotak_auth
import kotak_broker_adapter
try:
    import web_push_service
except Exception as _wp_err:
    web_push_service = None
from straddle_engine import get_straddle_manager, now_ist

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("web_server")

app = Flask(
    __name__,
    template_folder=str(config.PROJECT_ROOT / "templates"),
    static_folder=str(config.PROJECT_ROOT / "static"),
    static_url_path="/static"
)
app.config["SECRET_KEY"] = config.SECRET_KEY


def _sanitize_persistence_files():
    PROTECTED = {"strat_nifty", "nifty", "strat_jkl", "jkl"}
    try:
        for p_f in [Path("/home/ubuntu/straddle_data_persist/straddle_deleted_strategies.json"), config.DATA_DIR / "straddle_deleted_strategies.json"]:
            if p_f.exists():
                try:
                    with open(p_f, "r", encoding="utf-8") as f:
                        d = json.load(f)
                    if isinstance(d, list):
                        clean = [x for x in d if str(x or "").strip().lower() not in PROTECTED]
                        with open(p_f, "w", encoding="utf-8") as f:
                            json.dump(clean, f, indent=2)
                except Exception:
                    pass
    except Exception:
        pass

_sanitize_persistence_files()

# ==========================================================
# PAGE ROUTES
# ==========================================================

@app.route("/")
def index():
    creds = config.get_kotak_credentials()
    auth_status = kotak_auth.get_auth_status()
    initial_strats = []
    try:
        mgr = get_straddle_manager()
        initial_strats = mgr.get_all_strategies()
    except Exception as e:
        logger.warning(f"Error fetching initial strategies for index template: {e}")
    return render_template(
        "index.html",
        creds=creds,
        auth_status=auth_status,
        initial_strategies_json=json.dumps(initial_strats)
    )


@app.route("/manifest.json")
def manifest():
    manifest_path = getattr(config, "PROJECT_ROOT", Path(".")) / "static" / "manifest.json"
    if manifest_path.exists():
        content = manifest_path.read_text(encoding="utf-8")
        resp = Response(content, mimetype="application/manifest+json")
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp
    return jsonify({"error": "manifest not found"}), 404


@app.route("/sw.js")
def service_worker():
    sw_path = getattr(config, "PROJECT_ROOT", Path(".")) / "static" / "sw.js"
    if sw_path.exists():
        content = sw_path.read_text(encoding="utf-8")
        resp = Response(content, mimetype="application/javascript")
        resp.headers["Service-Worker-Allowed"] = "/"
        resp.headers["Cache-Control"] = "no-cache"
        return resp
    return Response("// no-op sw", mimetype="application/javascript")


import gzip

_COMPRESSIBLE_PREFIXES = ("text/html", "text/css", "application/javascript", "text/javascript", "application/json")


@app.after_request
def add_cache_headers(response):
    path = getattr(request, "path", "") or ""
    if path == "/manifest.json" or path.startswith("/static/icons/"):
        response.headers["Cache-Control"] = "public, max-age=86400"
    elif path.startswith("/static/css/") or path.startswith("/static/js/"):
        response.headers["Cache-Control"] = "no-cache"
    elif path == "/sw.js":
        response.headers["Cache-Control"] = "no-cache"
        response.headers["Service-Worker-Allowed"] = "/"
        return response
    else:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"

    try:
        if (
            response.status_code == 200
            and "Content-Encoding" not in response.headers
            and "gzip" in (request.headers.get("Accept-Encoding", "") or "").lower()
        ):
            ctype = (response.headers.get("Content-Type", "") or "").lower()
            if any(ctype.startswith(p) for p in _COMPRESSIBLE_PREFIXES):
                if response.direct_passthrough:
                    response.direct_passthrough = False
                raw = response.get_data()
                if raw and len(raw) > 1024:
                    compressed = gzip.compress(raw, compresslevel=4)
                    if len(compressed) < len(raw):
                        response.set_data(compressed)
                        response.headers["Content-Encoding"] = "gzip"
                        response.headers["Content-Length"] = str(len(compressed))
                        vary = response.headers.get("Vary", "")
                        if "accept-encoding" not in vary.lower():
                            response.headers["Vary"] = f"{vary}, Accept-Encoding".strip(", ")
    except Exception:
        pass
    return response


# ==========================================================
# KOTAK NEO AUTHENTICATION ROUTES
# ==========================================================

@app.route("/api/straddle/telegram_settings", methods=["GET", "POST"])
def api_straddle_telegram_settings():
    try:
        mgr = get_straddle_manager()
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            return jsonify(mgr.update_telegram_settings(data))
        return jsonify({"success": True, "settings": mgr.get_telegram_settings()})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/telegram_test", methods=["POST"])
def api_straddle_telegram_test():
    try:
        mgr = get_straddle_manager()
        return jsonify(mgr.test_telegram_alert())
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ==========================================================
# WEB PUSH (PWA BACKGROUND NOTIFICATIONS) ROUTES
# ==========================================================

@app.route("/api/push/vapid_public_key", methods=["GET"])
def api_push_vapid_public_key():
    try:
        settings = web_push_service.get_push_settings()
        return jsonify({
            "success": True,
            "public_key": settings["vapid_public_key"],
            "enabled": settings["enabled"],
            "subscription_count": settings["subscription_count"],
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/push/subscribe", methods=["POST"])
def api_push_subscribe():
    try:
        data = request.get_json(silent=True) or {}
        ua = request.headers.get("User-Agent", "")
        res = web_push_service.save_subscription(data, user_agent=ua)
        status = 200 if res.get("success") else 400
        return jsonify(res), status
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/push/unsubscribe", methods=["POST"])
def api_push_unsubscribe():
    try:
        data = request.get_json(silent=True) or {}
        endpoint = str(data.get("endpoint") or "").strip()
        return jsonify(web_push_service.remove_subscription(endpoint))
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/push/settings", methods=["GET", "POST"])
def api_push_settings():
    try:
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            return jsonify(web_push_service.update_push_settings(data))
        return jsonify({"success": True, "settings": web_push_service.get_push_settings()})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/push/test", methods=["POST"])
def api_push_test():
    try:
        res = web_push_service.send_web_push_notification(
            title="⚡ Straddle Pro • Push Test",
            body="Background PWA notifications are active on this device!",
            category="system_events",
            url="/",
            tag="straddle-push-test",
            require_interaction=False,
            force=True,
        )
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/kotak/status", methods=["GET"])
def api_kotak_status():
    try:
        status = kotak_auth.get_auth_status()
        return jsonify({"success": True, "status": status})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/kotak/login", methods=["POST"])
def api_kotak_login():
    try:
        client = kotak_auth.get_authenticated_client(force=True, force_relogin=True, manual_trigger=True)
        if client:
            return jsonify({"success": True, "message": "Authenticated with Kotak Neo successfully!"})
        err = kotak_auth.get_last_auth_error() or "Login failed. Please verify credentials and whitelist IP."
        return jsonify({"success": False, "error": err}), 400
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/kotak/save_credentials", methods=["POST"])
def api_kotak_save_credentials():
    try:
        data = request.get_json(silent=True) or {}
        ok = config.save_kotak_credentials(data)
        if ok:
            kotak_auth.invalidate_session(clear_tokens=True)
            return jsonify({"success": True, "message": "Kotak Neo credentials saved successfully."})
        return jsonify({"success": False, "error": "Failed to save credentials."}), 500
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/kotak/credentials", methods=["GET"])
def api_kotak_credentials():
    try:
        creds = config.get_kotak_credentials()
        return jsonify({
            "success": True,
            "credentials": {
                "consumer_key": creds.get("consumer_key", ""),
                "consumer_secret": creds.get("consumer_secret", ""),
                "mobile_number": creds.get("mobile_number", ""),
                "ucc": creds.get("ucc", ""),
                "mpin": creds.get("mpin", ""),
                "totp_key": creds.get("totp_key", ""),
                "environment": creds.get("environment", "prod")
            }
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ==========================================================
# STRADDLE ENGINE API ROUTES
# ==========================================================

@app.route("/api/straddle/state", methods=["GET"])
def api_straddle_state():
    try:
        mgr = get_straddle_manager()
        state = mgr.get_full_state()
        if not state.get("all_strategies"):
            mgr._load_strategies()
            state = mgr.get_full_state()
        
        from flask import Response
        def _json_default(o):
            if isinstance(o, (set, frozenset, tuple)):
                return list(o)
            if hasattr(o, "isoformat"):
                return o.isoformat()
            if hasattr(o, "to_dict"):
                return o.to_dict()
            return str(o)
        
        body = json.dumps({"success": True, "state": state}, default=_json_default)
        resp = Response(body, status=200, mimetype="application/json")
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
        return resp
    except Exception as e:
        logger.error(f"Error in api_straddle_state: {e}", exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/spot", methods=["GET"])
def api_straddle_spot():
    try:
        und = request.args.get("underlying", "NIFTY").upper()
        mgr = get_straddle_manager()
        spot_info = mgr.get_cached_spot_info(und) if hasattr(mgr, "get_cached_spot_info") else {}
        spot = float(spot_info.get("spot") or mgr.get_cached_spot_price(und))
        prev_close = float(spot_info.get("prev_close") or 0.0)
        net_change = float(spot_info.get("net_change") or 0.0)
        net_change_pct = float(spot_info.get("net_change_pct") or 0.0)
        strike_steps = getattr(config, "STRIKE_STEPS", {})
        step = float(strike_steps.get(und, 50))
        atm = round(spot / step) * step if (spot > 0 and step > 0) else 0
        resp = jsonify({
            "success": True,
            "underlying": und,
            "spot": spot,
            "spot_price": spot,
            "prev_close": prev_close,
            "net_change": net_change,
            "net_change_pct": net_change_pct,
            "atm": atm,
            "timestamp": datetime.now().strftime("%H:%M:%S")
        })
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return resp
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/spots", methods=["GET"])
def api_straddle_spots():
    """Return cached live spot LTP for focused active underlying."""
    try:
        mgr = get_straddle_manager()
        active_und = mgr.get_active_underlying()
        spots = {active_und: mgr.get_cached_spot_price(active_und)}
        resp = jsonify({
            "success": True,
            "active_underlying": active_und,
            "spots": spots,
            "timestamp": datetime.now().strftime("%H:%M:%S")
        })
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return resp
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/set_active_underlying", methods=["POST"])
def api_straddle_set_active_underlying():
    """Set the focused active underlying across the entire platform."""
    try:
        data = request.get_json(silent=True) or {}
        und = data.get("underlying") or request.args.get("underlying") or "NIFTY"
        mgr = get_straddle_manager()
        clean = mgr.set_active_underlying(und)
        spot = mgr.get_cached_spot_price(clean)
        step = float(getattr(config, "STRIKE_STEPS", {}).get(clean, 50))
        atm = round(spot / step) * step if (spot > 0 and step > 0) else 0
        resp = jsonify({
            "success": True,
            "underlying": clean,
            "spot": spot,
            "atm": atm,
            "timestamp": datetime.now().strftime("%H:%M:%S")
        })
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return resp
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/logs", methods=["GET"])
def api_straddle_logs():
    try:
        mgr = get_straddle_manager()
        limit = int(request.args.get("limit", 1000))
        sort_order = request.args.get("sort", "desc").lower()
        logs = mgr.get_logs(limit=limit, sort_order=sort_order)
        # Ensure no focused underlying asset switch logs slip through
        logs = [l for l in logs if "focused underlying switched to" not in str(l.get("message") or "").lower()]
        resp = jsonify({"success": True, "logs": logs})
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return resp
    except Exception as e:
        logger.error(f"Error in api_straddle_logs: {e}")
        return jsonify({"success": False, "error": str(e), "logs": []}), 500


def _parse_audit_log_record(log: dict, active_strategy: str = "nifty", default_underlying: str = "NIFTY") -> dict:
    ts = str(log.get("timestamp") or "")
    dt = str(log.get("date") or "")
    lvl = str(log.get("level") or "INFO").upper()
    msg = str(log.get("message") or "")
    msg_u = msg.upper()
    det = log.get("details") if isinstance(log.get("details"), dict) else {}

    # 1. Trade Type (LIVE, PAPER, SYSTEM)
    tt = str(log.get("trade_type") or "").upper()
    if not tt or tt == "-":
        if "[PAPER" in msg_u or det.get("mode") == "PAPER":
            tt = "PAPER"
        elif any(k in msg_u for k in ("ENTERED", "EXITED", "FILLED", "STOPLOSS", "TARGET", "RE-EXECUTE", "RE-ENTRY", "HEDGE", "MARGIN AUTO-RELEASE")):
            tt = "LIVE"
        else:
            tt = "SYSTEM"

    # 2. Strategy Name
    strat_name = str(log.get("strategy_name") or "").strip()
    if not strat_name or strat_name == "-":
        strat_name = str(det.get("strategy_name") or det.get("algo_name") or det.get("strategy") or "").strip()
    if not strat_name or strat_name == "-":
        m_tag = re.search(r"^\[([a-zA-Z0-9_\- ]+)\]", msg)
        system_tags = {
            "algotest parity", "algotest parity guard", "candle finalized", "candle finalized guard",
            "hedge retained", "hedge shift", "hedge shifted", "hedge shift warning", "hedge auto square-off",
            "hedge exit", "hedge check", "orphan hedge cleanup",
            "re-entry #1", "re-entry #2", "re-entry #3", "re-entry #4", "re-entry #5", "re-entry #6", "re-entry",
            "margin auto-release", "margin guard", "auto-reconciled position", "auto freeze slicer",
            "fail-safe sweep", "order blocked", "lpp auto-clamp", "auto-heal", "startup auto-heal",
            "auto-heal lpp recovery", "outlier tick guard",
            "move sl to cost", "basket margin priority", "advance orders blocked", "pre-flight",
            "paper benchmark", "paper",
        }
        if m_tag and m_tag.group(1).lower() not in system_tags:
            strat_name = m_tag.group(1).strip()
    if not strat_name or strat_name == "-":
        m_txt = re.search(r"(?:strategy|algorithm|for|into strategy)\s+['\"]([^'\"]+)['\"]", msg, re.I)
        if m_txt:
            strat_name = m_txt.group(1).strip()
    if not strat_name or strat_name == "-":
        strat_name = "SYSTEM"

    # 3. Underlying Asset
    und = str(log.get("underlying") or "").strip()
    if not und or und == "-":
        und = str(det.get("underlying") or "").strip()
    if not und or und == "-":
        for cand in ("NATGASMINI", "NATURALGAS", "CRUDEOILM", "CRUDEOIL", "SILVERM", "SILVER", "GOLDM", "GOLD", "COPPER", "MIDCPNIFTY", "BANKNIFTY", "FINNIFTY", "BANKEX", "SENSEX", "NIFTY"):
            if cand in msg_u:
                und = cand
                break
    if not und or und == "-":
        und = "-"

    # 4. Leg Role (MAIN vs HEDGE)
    role = str(log.get("role") or "").upper().strip()
    if not role or role == "-":
        role = str(det.get("role") or "").upper().strip()
    if not role or role == "-":
        is_main_re_msg = any(k in msg_u for k in (
            "RE-EXECUTION EVALUATION", "RE-EXECUTION SCHEDULED", "TRIGGERING RE EXECUTE",
            "RE-ENTRIES EXHAUSTED", "CANDLE FINALIZED", "ALGOTEST PARITY"
        ))
        is_hedge = (
            not is_main_re_msg and (
                bool(log.get("is_associated_hedge"))
                or bool(det.get("is_associated_hedge"))
                or bool(det.get("is_hedge"))
                or any(k in msg_u for k in (
                    "HEDGE SHIFT", "HEDGE CHECK", "HEDGE AUTO", "ORPHAN HEDGE",
                    "BUY HEDGE", "BUY NEW HEDGE", "HEDGE RETAINED", "HEDGE AUTO-EXIT",
                    "HEDGE EXIT", "HEDGE REALIGNED", "ASSOCIATED HEDGE", "[HEDGE"
                ))
                or ("ENTERED BUY" in msg_u and ("TGT: 0" in msg_u or "TGT: 0.0" in msg_u or "SL: 0" in msg_u))
            )
        )
        is_main = (
            is_main_re_msg
            or any(k in msg_u for k in (
                "MAIN", "SHORT STRADDLE", "ENTERED SELL", "SHORT RE-ENTRY", "MAIN LEG",
                "TARGET ORDER", "STOPLOSS ORDER", "TARGET HIT", "STOPLOSS HIT", "TRAILING SL",
                "MOVE SL TO COST", "TARGET CANCELLED", "SL CANCELLED", "RE-EXECUTE", "RE-ENTRY"
            ))
            or "ENTERED SELL" in msg_u
        )
        if is_hedge:
            role = "HEDGE"
        elif is_main:
            role = "MAIN"
        else:
            role = "-"

    # 5. Side (BUY vs SELL)
    side = str(log.get("side") or "").upper().strip()
    if not side or side == "-":
        side = str(det.get("side") or "").upper().strip()
    if not side or side == "-":
        if any(k in msg_u for k in ("ENTERED BUY", "BUY NEW HEDGE", "BUY HEDGE", "BUYING", "BUY ", "(EXIT BUY)")):
            side = "BUY"
        elif any(k in msg_u for k in ("ENTERED SELL", "SELLING", "SHORT RE-ENTRY", "SELL ", "(EXIT SELL)")):
            side = "SELL"
        elif any(k in msg_u for k in ("SQUARING OFF ASSOCIATED HEDGE", "HEDGE AUTO SQUARE-OFF", "HEDGE AUTO-EXIT", "HEDGE EXIT", "ORPHAN HEDGE AUTO-EXIT")):
            side = "SELL"
        elif any(k in msg_u for k in ("TARGET ORDER", "STOPLOSS ORDER", "TARGET HIT", "STOPLOSS HIT")):
            side = "BUY" if role == "MAIN" else "SELL"
        elif "RE-EXECUTE" in msg_u or "RE EXECUTE" in msg_u:
            side = "SELL" if role == "MAIN" else "BUY"
        else:
            side = "-"

    # 6. Option Type (CE vs PE)
    opt_type = str(log.get("option_type") or "").upper().strip()
    if not opt_type or opt_type == "-":
        opt_type = str(det.get("option_type") or "").upper().strip()
    if not opt_type or opt_type == "-":
        if re.search(r"\bCE\b", msg_u) or " CALL " in msg_u or "CE]" in msg_u or "(CE)" in msg_u:
            opt_type = "CE"
        elif re.search(r"\bPE\b", msg_u) or " PUT " in msg_u or "PE]" in msg_u or "(PE)" in msg_u:
            opt_type = "PE"
        else:
            opt_type = "-"

    # 7. Trigger / Action (ENTRY, REENTRY, TARGET, STOPLOSS, EXIT)
    trigger = str(log.get("trigger") or "").upper().strip()
    if not trigger or trigger == "-":
        trigger = str(det.get("trigger") or det.get("action") or "").upper().strip()
    if not trigger or trigger == "-":
        is_re_entry = any(k in msg_u for k in (
            "RE-EXECUTE", "RE EXECUTE", "RE-ENTRY", "RE ENTRY", "RE COST", "RE-COST", "TRIGGERING RE"
        ))
        is_entry = (
            "ENTERED BUY" in msg_u or "ENTERED SELL" in msg_u or "ENTERED " in msg_u or "INITIAL STRATEGY ENTRY" in msg_u
        )
        is_target = any(k in msg_u for k in (
            "TARGET HIT", "TARGET REACHED", "PROFIT TARGET", "HIT TARGET", "(TARGET HIT)",
            "TARGET ORDER", "TARGET FILLED", "(TARGET)"
        )) and not is_entry
        is_stoploss = any(k in msg_u for k in (
            "STOPLOSS HIT", "SL HIT", "HIT SL", "STOP LOSS HIT", "SL TRIGGERED", "(STOPLOSS HIT)",
            "STOPLOSS ORDER", "STOPLOSS FILLED", "(STOPLOSS)"
        )) and not is_entry
        is_exit = any(k in msg_u for k in (
            "EXITED", "SQUARE OFF", "SQUARED OFF", "MANUAL EXIT", "EOD EXIT", "AUTO-RECONCILED POSITION",
            "HEDGE AUTO SQUARE-OFF", "HEDGE AUTO-EXIT", "ORPHAN HEDGE AUTO-EXIT", "HEDGE EXIT"
        )) and not is_entry and not is_target and not is_stoploss

        if is_re_entry:
            trigger = "REENTRY"
        elif is_entry:
            trigger = "ENTRY"
        elif is_target:
            trigger = "TARGET"
        elif is_stoploss:
            trigger = "STOPLOSS"
        elif is_exit:
            trigger = "EXIT"
        else:
            trigger = "-"

    # 8. Details Formatting
    det_str = "-"
    if det:
        chips = []
        if det.get("order_id"): chips.append(f"Order: {det['order_id']}")
        if det.get("price"): chips.append(f"Price: ₹{det['price']}")
        if det.get("qty"): chips.append(f"Qty: {det['qty']}")
        if det.get("symbol"): chips.append(f"Symbol: {det['symbol']}")
        if det.get("error"): chips.append(f"Error: {det['error']}")
        if det.get("reason"): chips.append(f"Reason: {det['reason']}")
        if chips:
            det_str = " | ".join(chips)
        else:
            det_str = json.dumps(det)

    return {
        "timestamp": ts,
        "date": dt,
        "level": lvl,
        "trade_type": tt,
        "strategy_name": strat_name,
        "underlying": und,
        "role": role,
        "side": side,
        "option_type": opt_type,
        "trigger": trigger,
        "message": msg,
        "details_str": det_str
    }


@app.route("/api/straddle/download_audit_logs", methods=["GET"])
def api_straddle_download_audit_logs():
    """Generates and downloads a beautifully styled Excel (.xlsx) file or UTF-8 BOM CSV containing all audit logs."""
    mgr = get_straddle_manager()
    sort_order = request.args.get("sort", "desc").lower()
    raw_logs = mgr.get_logs(limit=int(request.args.get("limit", 5000)), sort_order=sort_order)
    date_filter = str(request.args.get("date") or "today").strip().lower()
    if date_filter == "today":
        now_dt = now_ist()
        today_str = now_dt.strftime("%Y-%m-%d")
        target_date_str = today_str
        has_today_logs = any(str(l.get("date") or "").strip() == today_str for l in raw_logs)
        if not has_today_logs and now_dt.hour < 9:
            prev_dates = sorted({str(l.get("date") or "").strip() for l in raw_logs if str(l.get("date") or "").strip()})
            if prev_dates:
                target_date_str = prev_dates[-1]
        raw_logs = [l for l in raw_logs if str(l.get("date") or "").strip() == target_date_str]
    elif date_filter and date_filter != "all":
        raw_logs = [l for l in raw_logs if str(l.get("date") or "").strip() == date_filter]
    logs = [l for l in raw_logs if "focused underlying switched to" not in str(l.get("message") or "").lower()]
    req_format = request.args.get("format", "xlsx").lower()
    strat_filter = str(request.args.get("strategy") or "").strip()
    if strat_filter and strat_filter.upper() != "ALL":
        logs = [
            l for l in logs
            if str(l.get("strategy_name") or "").strip().lower() == strat_filter.lower()
        ]

    # Determine default active strategy name and underlying for context
    active_strat = mgr.get_strategy(mgr._active_strategy_id) if hasattr(mgr, "_active_strategy_id") else None
    active_strat_name = (active_strat.get("name") if active_strat else None) or "nifty"
    active_und = (active_strat.get("underlying") if active_strat else None) or "NIFTY"

    if req_format == "csv":
        try:
            import csv
            import io
            str_io = io.StringIO()
            writer = csv.writer(str_io, quoting=csv.QUOTE_MINIMAL)
            writer.writerow(["Timestamp", "Date", "Level", "Trade Type", "Strategy", "Underlying", "Role", "Side", "Option Type", "Trigger", "Message", "Details"])
            for log in logs:
                r = _parse_audit_log_record(log, active_strategy=active_strat_name, default_underlying=active_und)
                writer.writerow([r["timestamp"], r["date"], r["level"], r["trade_type"], r["strategy_name"], r["underlying"], r["role"], r["side"], r["option_type"], r["trigger"], r["message"], r["details_str"]])

            csv_bytes = str_io.getvalue().encode("utf-8-sig")
            bytes_io = io.BytesIO(csv_bytes)
            filename = f"straddle_audit_logs_{now_ist().strftime('%Y%m%d_%H%M%S')}.csv"
            return send_file(
                bytes_io,
                as_attachment=True,
                download_name=filename,
                mimetype="text/csv; charset=utf-8"
            )
        except Exception as e_csv:
            logger.error(f"Error generating audit logs CSV: {e_csv}")
            return jsonify({"success": False, "error": str(e_csv)}), 500

    try:
        import io
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Audit Logs"
        ws.views.sheetView[0].showGridLines = True

        headers = ["Timestamp", "Date", "Level", "Trade Type", "Strategy", "Underlying", "Role", "Side", "Option Type", "Trigger", "Message", "Details"]
        ws.append(headers)

        header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        thin_border = Border(
            left=Side(style="thin", color="E2E8F0"),
            right=Side(style="thin", color="E2E8F0"),
            top=Side(style="thin", color="E2E8F0"),
            bottom=Side(style="thin", color="E2E8F0")
        )

        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_num)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment
            cell.border = thin_border
        ws.row_dimensions[1].height = 28

        level_colors = {
            "INFO": ("0284C7", "F0F9FF"),
            "SUCCESS": ("10B981", "ECFDF5"),
            "WARNING": ("D97706", "FFFBEB"),
            "ERROR": ("EF4444", "FEF2F2")
        }

        row_idx = 2
        for log in logs:
            r = _parse_audit_log_record(log, active_strategy=active_strat_name, default_underlying=active_und)
            ws.append([r["timestamp"], r["date"], r["level"], r["trade_type"], r["strategy_name"], r["underlying"], r["role"], r["side"], r["option_type"], r["trigger"], r["message"], r["details_str"]])

            font_color, bg_color = level_colors.get(r["level"], ("334155", "FFFFFF"))

            ws.cell(row=row_idx, column=1).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=row_idx, column=2).alignment = Alignment(horizontal="center", vertical="center")

            # Level (Col 3)
            lvl_cell = ws.cell(row=row_idx, column=3)
            lvl_cell.font = Font(name="Segoe UI", size=10, bold=True, color=font_color)
            lvl_cell.fill = PatternFill(start_color=bg_color, end_color=bg_color, fill_type="solid")
            lvl_cell.alignment = Alignment(horizontal="center", vertical="center")

            # Trade Type (Col 4)
            tt_cell = ws.cell(row=row_idx, column=4)
            tt_cell.alignment = Alignment(horizontal="center", vertical="center")
            if r["trade_type"] == "LIVE":
                tt_cell.font = Font(name="Segoe UI", size=10, bold=True, color="10B981")
                tt_cell.fill = PatternFill(start_color="ECFDF5", end_color="ECFDF5", fill_type="solid")
            elif r["trade_type"] == "PAPER":
                tt_cell.font = Font(name="Segoe UI", size=10, bold=True, color="8B5CF6")
                tt_cell.fill = PatternFill(start_color="F5F3FF", end_color="F5F3FF", fill_type="solid")

            # Strategy (Col 5) & Underlying (Col 6)
            ws.cell(row=row_idx, column=5).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=row_idx, column=6).alignment = Alignment(horizontal="center", vertical="center")

            # Role (Col 7)
            role_cell = ws.cell(row=row_idx, column=7)
            role_cell.alignment = Alignment(horizontal="center", vertical="center")
            if r["role"] == "MAIN":
                role_cell.font = Font(name="Segoe UI", size=10, bold=True, color="6D28D9")
                role_cell.fill = PatternFill(start_color="EDE9FE", end_color="EDE9FE", fill_type="solid")
            elif r["role"] == "HEDGE":
                role_cell.font = Font(name="Segoe UI", size=10, bold=True, color="B45309")
                role_cell.fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

            # Side (Col 8)
            side_cell = ws.cell(row=row_idx, column=8)
            side_cell.alignment = Alignment(horizontal="center", vertical="center")
            if r["side"] == "BUY":
                side_cell.font = Font(name="Segoe UI", size=10, bold=True, color="16A34A")
                side_cell.fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
            elif r["side"] == "SELL":
                side_cell.font = Font(name="Segoe UI", size=10, bold=True, color="DC2626")
                side_cell.fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")

            # Option Type (Col 9)
            opt_cell = ws.cell(row=row_idx, column=9)
            opt_cell.alignment = Alignment(horizontal="center", vertical="center")
            if r["option_type"] == "CE":
                opt_cell.font = Font(name="Segoe UI", size=10, bold=True, color="0284C7")
                opt_cell.fill = PatternFill(start_color="E0F2FE", end_color="E0F2FE", fill_type="solid")
            elif r["option_type"] == "PE":
                opt_cell.font = Font(name="Segoe UI", size=10, bold=True, color="7E22CE")
                opt_cell.fill = PatternFill(start_color="F3E8FF", end_color="F3E8FF", fill_type="solid")

            # Trigger / Action (Col 10)
            trig_cell = ws.cell(row=row_idx, column=10)
            trig_cell.alignment = Alignment(horizontal="center", vertical="center")
            if r["trigger"] == "ENTRY":
                trig_cell.font = Font(name="Segoe UI", size=10, bold=True, color="0284C7")
                trig_cell.fill = PatternFill(start_color="E0F2FE", end_color="E0F2FE", fill_type="solid")
            elif r["trigger"] == "REENTRY":
                trig_cell.font = Font(name="Segoe UI", size=10, bold=True, color="0D9488")
                trig_cell.fill = PatternFill(start_color="CCFBF1", end_color="CCFBF1", fill_type="solid")
            elif r["trigger"] == "TARGET":
                trig_cell.font = Font(name="Segoe UI", size=10, bold=True, color="047857")
                trig_cell.fill = PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid")
            elif r["trigger"] == "STOPLOSS":
                trig_cell.font = Font(name="Segoe UI", size=10, bold=True, color="B91C1C")
                trig_cell.fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
            elif r["trigger"] == "EXIT":
                trig_cell.font = Font(name="Segoe UI", size=10, bold=True, color="E11D48")
                trig_cell.fill = PatternFill(start_color="FFE4E6", end_color="FFE4E6", fill_type="solid")

            msg_cell = ws.cell(row=row_idx, column=11)
            msg_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

            det_cell = ws.cell(row=row_idx, column=12)
            det_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

            for c in range(1, 13):
                cell = ws.cell(row=row_idx, column=c)
                cell.border = thin_border
                if c not in (3, 4, 7, 8, 9, 10):
                    cell.font = Font(name="Segoe UI", size=10)

            ws.row_dimensions[row_idx].height = 22
            row_idx += 1

        # Column widths
        ws.column_dimensions["A"].width = 20
        ws.column_dimensions["B"].width = 14
        ws.column_dimensions["C"].width = 12
        ws.column_dimensions["D"].width = 13
        ws.column_dimensions["E"].width = 18
        ws.column_dimensions["F"].width = 14
        ws.column_dimensions["G"].width = 12
        ws.column_dimensions["H"].width = 10
        ws.column_dimensions["I"].width = 13
        ws.column_dimensions["J"].width = 13
        ws.column_dimensions["K"].width = 80
        ws.column_dimensions["L"].width = 40

        buf = io.BytesIO()
        wb.save(buf)
        data_bytes = buf.getvalue()
        filename = f"straddle_audit_logs_{now_ist().strftime('%Y%m%d_%H%M%S')}.xlsx"
        resp = Response(
            data_bytes,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        resp.headers["Content-Length"] = str(len(data_bytes))
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store, max-age=0"
        return resp
    except Exception as e_excel:
        logger.warning(f"openpyxl unavailable or failed ({e_excel}). Falling back to UTF-8 BOM CSV spreadsheet: {e_excel}")
        try:
            import csv
            import io
            str_io = io.StringIO()
            writer = csv.writer(str_io, quoting=csv.QUOTE_MINIMAL)
            writer.writerow(["Timestamp", "Date", "Level", "Trade Type", "Strategy", "Underlying", "Role", "Side", "Option Type", "Trigger", "Message", "Details"])
            for log in logs:
                r = _parse_audit_log_record(log, active_strategy=active_strat_name, default_underlying=active_und)
                writer.writerow([r["timestamp"], r["date"], r["level"], r["trade_type"], r["strategy_name"], r["underlying"], r["role"], r["side"], r["option_type"], r["trigger"], r["message"], r["details_str"]])

            # UTF-8 with BOM (0xEF, 0xBB, 0xBF) guarantees Microsoft Excel opens it directly with correct columns
            csv_bytes = str_io.getvalue().encode("utf-8-sig")
            bytes_io = io.BytesIO(csv_bytes)
            filename = f"straddle_audit_logs_{now_ist().strftime('%Y%m%d_%H%M%S')}.csv"
            return send_file(
                bytes_io,
                as_attachment=True,
                download_name=filename,
                mimetype="text/csv; charset=utf-8"
            )
        except Exception as e_csv:
            logger.error(f"Error generating audit logs CSV fallback: {e_csv}")
            return jsonify({"success": False, "error": str(e_csv)}), 500


@app.route("/api/straddle/benchmark", methods=["GET"])
def api_straddle_benchmark():
    """Fetches real-time execution benchmark metrics comparing Kotak Neo vs Parallel Paper Simulation."""
    try:
        mgr = get_straddle_manager()
        sid = request.args.get("strategy_id")
        summary = mgr.get_shadow_benchmark_summary(strategy_id=sid)
        return jsonify({"success": True, "benchmark": summary})
    except Exception as e:
        logger.error(f"Error fetching benchmark: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/download_benchmark_report", methods=["GET"])
def api_straddle_download_benchmark_report():
    """Generates and downloads an executive-ready Excel report of execution latency & paper slippage."""
    try:
        import io
        import csv
        mgr = get_straddle_manager()
        sid = request.args.get("strategy_id")
        summary = mgr.get_shadow_benchmark_summary(strategy_id=sid)
        orders = summary.get("orders", [])

        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        except Exception as e_xl:
            logger.warning(f"openpyxl unavailable for benchmark report ({e_xl}). Falling back to UTF-8 BOM CSV.")
            csv_buf = io.StringIO()
            writer = csv.writer(csv_buf)
            writer.writerow(["Signal Time", "Strategy", "Symbol", "Side", "Action", "Qty", "Broker Sent", "Exchange Filled", "Latency (ms)", "Paper Fill", "Broker Fill", "Slippage (pts)", "Slippage (INR)", "Status", "Order ID"])
            for b in orders:
                writer.writerow([
                    b.get("signal_time") or b.get("dispatch_time") or "",
                    b.get("strategy_name", ""),
                    b.get("symbol", ""),
                    b.get("side", ""),
                    b.get("action", ""),
                    b.get("quantity", 0),
                    b.get("broker_sent_time", ""),
                    b.get("exchange_filled_time", ""),
                    b.get("broker_latency_ms", 0.0),
                    b.get("paper_price", 0.0),
                    b.get("broker_price", 0.0),
                    b.get("slippage_pts", 0.0),
                    b.get("slippage_inr", 0.0),
                    b.get("status", ""),
                    b.get("broker_order_id", ""),
                ])
            out_bytes = io.BytesIO(csv_buf.getvalue().encode("utf-8-sig"))
            out_bytes.seek(0)
            return send_file(
                out_bytes,
                mimetype="text/csv; charset=utf-8",
                as_attachment=True,
                download_name=f"straddle_benchmark_report_{now_ist().strftime('%Y%m%d_%H%M%S')}.csv"
            )

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Benchmark Report"
        ws.views.sheetView[0].showGridLines = True

        # Summary Title Block
        ws.merge_cells("A1:K1")
        title_cell = ws.cell(row=1, column=1)
        title_cell.value = "⚡ REAL-TIME EXECUTION BENCHMARK: KOTAK NEO LIVE BROKER vs PARALLEL PAPER SIMULATION"
        title_cell.font = Font(name="Segoe UI", size=13, bold=True, color="FFFFFF")
        title_cell.fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        title_cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 36

        # KPI Summary Cards Block
        kpi_headers = ["Total Orders", "Filled Orders", "Avg Latency (ms)", "Fastest (ms)", "Slowest (ms)", "Total Slippage (pts)", "Total Slippage (₹)", "Execution Health"]
        kpi_values = [
            summary.get("total_orders", 0),
            summary.get("filled_orders", 0),
            f"{summary.get('avg_latency_ms', 0):.1f} ms",
            f"{summary.get('fastest_latency_ms', 0):.1f} ms",
            f"{summary.get('slowest_latency_ms', 0):.1f} ms",
            f"{summary.get('total_slippage_pts', 0):+.2f} pts",
            f"₹{summary.get('total_slippage_inr', 0):+.2f}",
            summary.get("health_grade", "GOOD")
        ]

        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1")
        )

        for c_idx, (kh, kv) in enumerate(zip(kpi_headers, kpi_values), 1):
            h_c = ws.cell(row=3, column=c_idx)
            h_c.value = kh
            h_c.font = Font(name="Segoe UI", size=9, bold=True, color="475569")
            h_c.fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
            h_c.alignment = Alignment(horizontal="center", vertical="center")
            h_c.border = thin_border

            v_c = ws.cell(row=4, column=c_idx)
            v_c.value = str(kv)
            v_c.font = Font(name="Segoe UI", size=11, bold=True, color="0284C7" if "ms" in str(kv) else ("10B981" if "+" in str(kv) else "0F172A"))
            v_c.fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
            v_c.alignment = Alignment(horizontal="center", vertical="center")
            v_c.border = thin_border

        ws.row_dimensions[3].height = 20
        ws.row_dimensions[4].height = 26

        # Orders Table Headers
        table_headers = [
            "Order ID", "Strategy", "Symbol", "Side", "Action", "Qty",
            "Signal Sent IST", "Broker Sent IST (ms)", "Exchange Filled IST (ms)",
            "Paper Fill (₹)", "Broker Ack (ms)", "Broker Fill (₹)",
            "Broker E2E (ms)", "Slippage (pts)", "Slippage (₹)", "Status", "Broker Order ID / Error"
        ]

        start_row = 6
        for c_idx, th in enumerate(table_headers, 1):
            cell = ws.cell(row=start_row, column=c_idx)
            cell.value = th
            cell.font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
            cell.fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = thin_border
        ws.row_dimensions[start_row].height = 28

        curr_row = start_row + 1
        for o in reversed(orders):
            sig_t = str(o.get("signal_time") or o.get("dispatch_time") or "-")
            b_sent_t = str(o.get("broker_sent_time") or o.get("dispatch_time") or "-")
            is_oco_row = bool(o.get("is_passive_oco")) or str(o.get("action") or "").upper().startswith("OCO_")
            b_sent_ms = 0.0 if is_oco_row else float(o.get("broker_send_ms") if o.get("broker_send_ms") is not None else (o.get("broker_ack_ms") or o.get("broker_latency_ms") or 0.0))
            ex_fill_t = str(o.get("exchange_filled_time") or o.get("broker_fill_time") or "-")
            # Normalize mixed date-prefixed exchange timestamps (e.g. '14-Dec-2026 17:17:00' -> '17:17:00')
            if " " in ex_fill_t and len(ex_fill_t.split()[-1]) >= 8 and ":" in ex_fill_t.split()[-1]:
                ex_fill_t = ex_fill_t.split()[-1]
            ex_fill_ms = 0.0 if is_oco_row else o.get("exchange_fill_ms")
            ex_fill_str = f"{ex_fill_t} ({float(ex_fill_ms):.0f} ms)" if ex_fill_ms is not None else ex_fill_t
            status_val = str(o.get("status") or "FILLED")
            if o.get("paper_price_stale"):
                status_val = f"{status_val} (STALE_PAPER)"

            row_data = [
                str(o.get("id") or ""),
                str(o.get("strategy_name") or ""),
                str(o.get("symbol") or ""),
                str(o.get("side") or "").upper(),
                str(o.get("action") or "ENTRY").upper(),
                int(o.get("quantity") or 0),
                sig_t,
                f"{b_sent_t} ({b_sent_ms:.0f} ms)",
                ex_fill_str,
                float(o.get("paper_price") or 0.0),
                0.0 if is_oco_row else float(o.get("broker_ack_ms") or 0.0),
                float(o.get("broker_price") or 0.0),
                0.0 if is_oco_row else float(o.get("broker_latency_ms") or 0.0),
                float(o.get("slippage_pts") or 0.0),
                float(o.get("slippage_inr") or 0.0),
                status_val,
                str(o.get("error") or o.get("broker_order_id") or "-")
            ]
            ws.append(row_data)

            # Cell formatting & colors
            slip_pts = float(o.get("slippage_pts") or 0.0)
            slip_color = "10B981" if slip_pts >= 0 else "EF4444"
            status_color = "10B981" if o.get("status") == "FILLED" else "EF4444"

            ws.cell(row=curr_row, column=1).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=curr_row, column=2).alignment = Alignment(horizontal="left", vertical="center")
            ws.cell(row=curr_row, column=3).alignment = Alignment(horizontal="left", vertical="center")
            ws.cell(row=curr_row, column=4).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=curr_row, column=5).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=curr_row, column=6).alignment = Alignment(horizontal="right", vertical="center")
            ws.cell(row=curr_row, column=7).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=curr_row, column=8).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=curr_row, column=9).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(row=curr_row, column=10).alignment = Alignment(horizontal="right", vertical="center")
            ws.cell(row=curr_row, column=11).alignment = Alignment(horizontal="right", vertical="center")
            ws.cell(row=curr_row, column=12).alignment = Alignment(horizontal="right", vertical="center")
            ws.cell(row=curr_row, column=13).alignment = Alignment(horizontal="right", vertical="center")

            slip_pts_c = ws.cell(row=curr_row, column=14)
            slip_pts_c.font = Font(name="Segoe UI", size=10, bold=True, color=slip_color)
            slip_pts_c.alignment = Alignment(horizontal="right", vertical="center")

            slip_inr_c = ws.cell(row=curr_row, column=15)
            slip_inr_c.font = Font(name="Segoe UI", size=10, bold=True, color=slip_color)
            slip_inr_c.alignment = Alignment(horizontal="right", vertical="center")

            st_c = ws.cell(row=curr_row, column=16)
            st_c.font = Font(name="Segoe UI", size=10, bold=True, color=status_color)
            st_c.alignment = Alignment(horizontal="center", vertical="center")

            ws.cell(row=curr_row, column=17).alignment = Alignment(horizontal="left", vertical="center")

            for c in range(1, len(table_headers) + 1):
                ws.cell(row=curr_row, column=c).border = thin_border
            ws.row_dimensions[curr_row].height = 22
            curr_row += 1

        # Adjust widths
        col_widths = {"A": 16, "B": 20, "C": 26, "D": 10, "E": 12, "F": 10, "G": 16, "H": 24, "I": 24, "J": 16, "K": 16, "L": 16, "M": 18, "N": 14, "O": 14, "P": 12, "Q": 35}
        for col_letter, width in col_widths.items():
            ws.column_dimensions[col_letter].width = width

        buf = io.BytesIO()
        wb.save(buf)
        data_bytes = buf.getvalue()
        filename = f"straddle_benchmark_report_{now_ist().strftime('%Y%m%d_%H%M%S')}.xlsx"
        resp = Response(
            data_bytes,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        resp.headers["Content-Length"] = str(len(data_bytes))
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store, max-age=0"
        return resp
    except Exception as e:
        logger.error(f"Error generating benchmark report: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/benchmark_toggle", methods=["POST"])
def api_straddle_benchmark_toggle():
    """Toggles parallel shadow paper benchmarking for a strategy."""
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        enabled = bool(data.get("enabled", True))
        mgr = get_straddle_manager()
        if sid:
            strat = mgr.get_strategy(sid)
            if strat:
                strat["shadow_paper_trading"] = enabled
                mgr._save_strategies()
                return jsonify({"success": True, "enabled": enabled, "strategy_id": sid})
        return jsonify({"success": False, "error": "Strategy not found"}), 404
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/save", methods=["POST"])
def api_straddle_strategy_save():
    try:
        data = request.get_json(silent=True) or {}
        mgr = get_straddle_manager()
        res = mgr.save_strategy(data)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/update_multiplier", methods=["POST"])
def api_straddle_strategy_update_multiplier():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        if not sid:
            return jsonify({"success": False, "error": "No strategy ID provided"}), 400
        mult_type = data.get("multiplier_type")
        mult = data.get("multiplier")
        cushion = data.get("cushion_margin")
        per_lot_margin = data.get("per_lot_margin")
        capital = data.get("available_capital")
        mgr = get_straddle_manager()
        res = mgr.update_strategy_multiplier(
            strategy_id=sid,
            multiplier_type=mult_type,
            multiplier=mult,
            cushion_margin=cushion,
            per_lot_margin=per_lot_margin,
            available_capital=capital
        )
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/delete", methods=["POST"])
def api_straddle_strategy_delete():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id") or data.get("id") or data.get("name") or ""
        if not sid:
            return jsonify({"success": False, "error": "No strategy ID provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.delete_strategy(sid)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/set_active", methods=["POST"])
def api_straddle_strategy_set_active():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id", "")
        mgr = get_straddle_manager()
        res = mgr.set_active_strategy(sid)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/start", methods=["POST"])
def api_straddle_start():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        force_fresh = bool(data.get("force_fresh", True))
        mgr = get_straddle_manager()
        res = mgr.start_algo(sid, force_fresh=force_fresh)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/reset", methods=["POST"])
def api_straddle_strategy_reset():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id") or data.get("id") or data.get("strategy_name") or data.get("name") or data.get("algo_name")
        sname = data.get("name") or data.get("strategy_name") or data.get("algo_name")
        mgr = get_straddle_manager()
        res = mgr.reset_algo(strategy_id=sid, strategy_name=sname)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_strategy_reset: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/positions/clear_closed", methods=["POST"])
def api_straddle_positions_clear_closed():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        mgr = get_straddle_manager()
        res = mgr.clear_closed_positions(strategy_id=sid)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/terminate", methods=["POST"])
def api_straddle_terminate():
    try:
        mgr = get_straddle_manager()
        res = mgr.terminate_algo()
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/square_off_all", methods=["POST"])
def api_straddle_square_off_all():
    try:
        mgr = get_straddle_manager()
        res = mgr.square_off_all_and_terminate()
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/square_off_leg", methods=["POST"])
def api_straddle_square_off_leg():
    try:
        data = request.get_json(silent=True) or {}
        leg_idx = int(data.get("leg_index", -1))
        sid = data.get("strategy_id")
        mgr = get_straddle_manager()
        res = mgr.square_off_leg(leg_idx, strategy_id=sid)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/retry_legs", methods=["POST"])
def api_straddle_retry_legs():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        leg_ids = data.get("leg_ids")
        leg_indices = data.get("leg_indices")
        updated_legs = data.get("updated_legs")
        mgr = get_straddle_manager()
        res = mgr.retry_failed_legs(
            strategy_id=sid,
            leg_ids=leg_ids,
            leg_indices=leg_indices,
            updated_legs=updated_legs
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_retry_legs: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/dismiss_error_leg", methods=["POST"])
def api_straddle_dismiss_error_leg():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        leg_id = data.get("leg_id")
        leg_idx = data.get("leg_index")
        mgr = get_straddle_manager()
        res = mgr.dismiss_error_leg(
            strategy_id=sid,
            leg_id=leg_id,
            leg_index=leg_idx
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_dismiss_error_leg: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/update_running_position", methods=["POST"])
def api_straddle_update_running_position():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        leg_id = data.get("leg_id")
        leg_idx = data.get("leg_index")
        t_mode = data.get("target_mode", "%")
        t_val = data.get("target_val")
        sl_mode = data.get("sl_mode", "%")
        sl_val = data.get("sl_val")
        new_lots = data.get("new_lots")
        new_strike = data.get("new_strike")
        t_placement = data.get("target_order_placement")
        sl_placement = data.get("sl_order_placement")
        mgr = get_straddle_manager()
        res = mgr.update_running_position(
            strategy_id=sid,
            leg_id=leg_id,
            leg_index=leg_idx,
            target_mode=t_mode,
            target_val=t_val,
            sl_mode=sl_mode,
            sl_val=sl_val,
            new_lots=new_lots,
            new_strike=new_strike,
            target_order_placement=t_placement,
            sl_order_placement=sl_placement,
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_update_running_position: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/set_leg_placement", methods=["POST"])
def api_straddle_set_leg_placement():
    """Dynamically set order placement (With Broker vs With Platform) for a live running leg."""
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        leg_id = data.get("leg_id")
        leg_idx = data.get("leg_index")
        target_placement = data.get("target_order_placement")
        sl_placement = data.get("sl_order_placement")
        mgr = get_straddle_manager()
        res = mgr.set_leg_order_placement(
            strategy_id=sid,
            leg_id=leg_id,
            leg_index=leg_idx,
            target_order_placement=target_placement,
            sl_order_placement=sl_placement
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_set_leg_placement: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/set_leg_reference_price", methods=["POST"])
def api_straddle_set_leg_reference_price():
    """Dynamically set the reference price basis (Avg Entry, Current LTP, Custom, or Specific Time/OHLC) for a live leg."""
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        leg_id = data.get("leg_id")
        leg_idx = data.get("leg_index")
        ref_mode = data.get("reference_mode", "AVERAGE_ENTRY")
        custom_pr = data.get("custom_price")
        bm_time = data.get("benchmark_time")
        candle_field = data.get("candle_field", "close")
        mgr = get_straddle_manager()
        res = mgr.set_leg_reference_price(
            strategy_id=sid,
            leg_id=leg_id,
            leg_index=leg_idx,
            reference_mode=ref_mode,
            custom_price=custom_pr,
            benchmark_time=bm_time,
            candle_field=candle_field,
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_set_leg_reference_price: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/candle_inspector", methods=["POST", "GET"])
def api_straddle_candle_inspector():
    """Return 1-minute OHLC bars for a live leg so the Candle Reference Inspector UI can preview & select any candle."""
    try:
        data = request.get_json(silent=True) or {} if request.method == "POST" else request.args
        sid = data.get("strategy_id")
        leg_id = data.get("leg_id")
        leg_idx = data.get("leg_index")
        if leg_idx is not None and str(leg_idx).strip() != "":
            leg_idx = int(leg_idx)
        else:
            leg_idx = None
        mgr = get_straddle_manager()
        res = mgr.get_leg_candle_inspector(strategy_id=sid, leg_id=leg_id, leg_index=leg_idx)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_candle_inspector: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/position/resend_to_broker", methods=["POST"])
def api_straddle_position_resend_to_broker():
    """Re-send an advance order (SL, Target, or Both) to the broker matching engine."""
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        leg_id = data.get("leg_id")
        leg_idx = data.get("leg_index")
        order_type = data.get("order_type", "BOTH")
        sym = data.get("symbol")
        mgr = get_straddle_manager()
        res = mgr.resend_advance_order_to_broker(
            strategy_id=sid,
            leg_id=leg_id,
            leg_index=leg_idx,
            order_type=order_type,
            symbol=sym
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_position_resend_to_broker: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/rectify_leg", methods=["POST"])
def api_straddle_rectify_leg():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        leg_id = data.get("leg_id")
        leg_idx = data.get("leg_index")
        updated_cfg = data.get("updated_leg_config")
        retry_imm = bool(data.get("retry_immediately", True))
        mgr = get_straddle_manager()
        res = mgr.rectify_failed_leg(
            strategy_id=sid,
            leg_id=leg_id,
            leg_index=leg_idx,
            updated_leg_config=updated_cfg,
            retry_immediately=retry_imm
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_rectify_leg: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/adoptable_positions", methods=["GET"])
def api_straddle_adoptable_positions():
    try:
        sid = request.args.get("strategy_id")
        mgr = get_straddle_manager()
        positions = mgr.get_adoptable_broker_positions(strategy_id=sid)
        return jsonify({"success": True, "positions": positions})
    except Exception as e:
        logger.error(f"Error in api_straddle_adoptable_positions: {e}")
        return jsonify({"success": False, "error": str(e), "positions": []}), 500


@app.route("/api/straddle/adopt_position", methods=["POST"])
def api_straddle_adopt_position():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        pos_data = data.get("position_data") or data.get("position") or data
        mgr = get_straddle_manager()
        res = mgr.adopt_broker_position(strategy_id=sid, position_data=pos_data)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_adopt_position: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/detach_position", methods=["POST"])
def api_straddle_detach_position():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id")
        leg_id = data.get("leg_id")
        leg_idx = data.get("leg_index")
        mgr = get_straddle_manager()
        res = mgr.detach_position(strategy_id=sid, leg_id=leg_id, leg_index=leg_idx)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_detach_position: {e}")
        return jsonify({"success": False, "error": str(e)}), 500



@app.route("/api/straddle/reset_algo", methods=["POST"])
def api_straddle_reset_algo():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id") or data.get("id") or data.get("strategy_name") or data.get("name") or data.get("algo_name")
        sname = data.get("name") or data.get("strategy_name") or data.get("algo_name")
        mgr = get_straddle_manager()
        res = mgr.reset_algo(strategy_id=sid, strategy_name=sname)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_reset_algo: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/trigger_margin_auto_exit", methods=["POST"])
def api_straddle_trigger_margin_auto_exit():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id") or data.get("id")
        mgr = get_straddle_manager()
        res = mgr.trigger_immediate_margin_auto_exit(strategy_id=sid)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_trigger_margin_auto_exit: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/cancel_margin_auto_exit", methods=["POST"])
def api_straddle_cancel_margin_auto_exit():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id") or data.get("id")
        mgr = get_straddle_manager()
        res = mgr.cancel_margin_auto_exit(strategy_id=sid)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_cancel_margin_auto_exit: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/toggle_mode", methods=["POST"])
@app.route("/api/straddle/toggle_execution_mode", methods=["POST"])
@app.route("/api/straddle/execution_mode/toggle", methods=["POST"])
def api_straddle_toggle_mode():
    try:
        data = request.get_json(silent=True) or {}
        mode = data.get("mode", "LIVE_BROKER")
        mgr = get_straddle_manager()
        res = mgr.toggle_execution_mode(mode)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/paper/reset", methods=["POST"])
@app.route("/api/straddle/reset_paper_account", methods=["POST"])
def api_straddle_paper_reset():
    try:
        mgr = get_straddle_manager()
        res = mgr.reset_paper_account()
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/broker/connection", methods=["GET"])
def api_straddle_get_broker_connection():
    try:
        mgr = get_straddle_manager()
        return jsonify({"success": True, "connected": mgr.is_broker_connected()})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/broker/connection", methods=["POST"])
@app.route("/api/straddle/broker/toggle_connection", methods=["POST"])
def api_straddle_toggle_broker_connection():
    try:
        data = request.get_json(silent=True) or {}
        mgr = get_straddle_manager()
        if "connected" in data:
            connected = bool(data["connected"])
        else:
            connected = not mgr.is_broker_connected()
        res = mgr.set_broker_connected(connected)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/option_chain", methods=["GET"])
def api_straddle_option_chain():
    try:
        und = request.args.get("underlying") or request.args.get("index") or "NIFTY"
        exp_ms_raw = request.args.get("expiry_ms")
        exp_ms = int(exp_ms_raw) if exp_ms_raw and exp_ms_raw.isdigit() else None
        range_raw = request.args.get("strike_range")
        strike_range = int(range_raw) if range_raw and (range_raw.isdigit() or range_raw == "0") else 15
        mgr = get_straddle_manager()
        chain = mgr.get_option_chain_snapshot(underlying=und, expiry_ms=exp_ms, strike_range=strike_range)
        resp = jsonify({"success": True, "data": chain, "chain": chain})
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return resp
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/search_contracts", methods=["GET"])
def api_straddle_search_contracts():
    try:
        q = request.args.get("query") or request.args.get("q") or ""
        und = request.args.get("underlying") or ""
        exp = request.args.get("expiry") or request.args.get("expiry_date") or None
        limit = int(request.args.get("limit", 40))
        mgr = get_straddle_manager()
        results = mgr.search_contracts(query=q, underlying=und if und else None, limit=limit, expiry=exp)
        return jsonify({"success": True, "results": results, "count": len(results)})
    except Exception as e:
        return jsonify({"success": False, "error": str(e), "results": []}), 500


@app.route("/api/straddle/sync_instruments", methods=["POST"])
def api_straddle_sync_instruments():
    try:
        from instrument_sync import sync_instruments_from_kotak
        res = sync_instruments_from_kotak(force=True)
        mgr = get_straddle_manager()
        mgr._instruments_cache = None
        mgr._instruments_mtime = 0.0
        mgr._options_by_und.clear()
        mgr._exact_contract_index.clear()
        if hasattr(mgr, "_fast_resolved_contract_cache"):
            mgr._fast_resolved_contract_cache.clear()
        mgr._expiries_cache.clear()
        mgr._load_instruments_data()
        return jsonify({"success": True, "data": res})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/contract_quote", methods=["GET"])
def api_straddle_contract_quote():
    try:
        und = request.args.get("underlying") or "NIFTY"
        strike_raw = request.args.get("strike", "0")
        try:
            strike = float(strike_raw)
        except ValueError:
            strike = 0.0
        opt_type = request.args.get("opt_type") or request.args.get("type") or "CE"
        exp_date = request.args.get("expiry_date") or request.args.get("expiry")
        exp_ms_raw = request.args.get("expiry_ms")
        exp_ms = int(exp_ms_raw) if exp_ms_raw and exp_ms_raw.isdigit() else None

        mgr = get_straddle_manager()
        quote = mgr.get_contract_quote(
            underlying=und,
            strike=strike,
            opt_type=opt_type,
            expiry_ms=exp_ms,
            expiry_date=exp_date
        )
        return jsonify({"success": True, "data": quote})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/basket/quotes", methods=["POST"])
def api_straddle_basket_quotes():
    try:
        data = request.get_json(silent=True) or {}
        contracts = data.get("contracts") or data.get("orders") or []
        mgr = get_straddle_manager()
        results = mgr.get_batch_contract_quotes(contracts)
        return jsonify({"success": True, "quotes": results})
    except Exception as e:
        logger.error(f"Error in api_straddle_basket_quotes: {e}")
        return jsonify({"success": False, "error": str(e), "quotes": []}), 500



@app.route("/api/straddle/strategy/duplicate", methods=["POST"])
def api_straddle_strategy_duplicate():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id", "")
        mgr = get_straddle_manager()
        res = mgr.duplicate_strategy(sid)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/rename", methods=["POST"])
def api_straddle_strategy_rename():
    try:
        data = request.get_json(silent=True) or {}
        sid = (data.get("strategy_id") or data.get("id") or "").strip()
        new_name = (data.get("new_name") or data.get("name") or "").strip()
        if not sid:
            return jsonify({"success": False, "error": "strategy_id is required"}), 400
        if not new_name:
            return jsonify({"success": False, "error": "New strategy name cannot be empty"}), 400
        mgr = get_straddle_manager()
        res = mgr.rename_strategy(sid, new_name)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/toggle_enable", methods=["POST"])
@app.route("/api/straddle/strategy/enable", methods=["POST"])
def api_straddle_strategy_toggle_enable():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id") or data.get("id") or ""
        raw_en = data.get("enabled")
        if raw_en is None:
            enabled = True
        elif isinstance(raw_en, bool):
            enabled = raw_en
        elif str(raw_en).lower() in ("false", "0", "off", "no"):
            enabled = False
        else:
            enabled = bool(raw_en)
        if not sid:
            return jsonify({"success": False, "error": "No strategy ID provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.toggle_strategy_enable(sid, enabled)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/toggle_advance_sl", methods=["POST"])
def api_straddle_strategy_toggle_advance_sl():
    """Toggle Advance Stoploss order placement directly with broker (<1ms exchange fill)."""
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id") or data.get("id") or ""
        enabled = bool(data.get("enabled", True))
        if not sid:
            return jsonify({"success": False, "error": "No strategy ID provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.toggle_strategy_advance_sl(sid, enabled)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/toggle_advance_target", methods=["POST"])
def api_straddle_strategy_toggle_advance_target():
    """Toggle Advance Target order placement directly with broker (Limit order on exchange)."""
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id") or data.get("id") or ""
        enabled = bool(data.get("enabled", True))
        if not sid:
            return jsonify({"success": False, "error": "No strategy ID provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.toggle_strategy_advance_target(sid, enabled)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/create_preset", methods=["POST"])
def api_straddle_strategy_create_preset():
    try:
        data = request.get_json(silent=True) or {}
        ptype = data.get("preset_type", "SHORT_STRADDLE")
        und = data.get("underlying", "NIFTY")
        name = data.get("name")
        days = data.get("days")
        logger.info(f"Creating preset strategy: name='{name}', preset='{ptype}', underlying='{und}'")
        mgr = get_straddle_manager()
        res = mgr.create_preset_strategy(name=name, preset_type=ptype, underlying=und, days=days)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_strategy_create_preset: {e}", exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500




@app.route("/api/straddle/strategy/square_off", methods=["POST"])
def api_straddle_strategy_square_off():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id", "")
        if not sid:
            return jsonify({"success": False, "error": "No strategy ID provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.square_off_strategy(sid)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/batch_delete", methods=["POST"])
def api_straddle_strategy_batch_delete():
    try:
        data = request.get_json(silent=True) or {}
        ids = data.get("strategy_ids", [])
        if not ids:
            return jsonify({"success": False, "error": "No strategy IDs provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.batch_delete_strategies(ids)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/batch_duplicate", methods=["POST"])
def api_straddle_strategy_batch_duplicate():
    try:
        data = request.get_json(silent=True) or {}
        ids = data.get("strategy_ids", [])
        if not ids:
            return jsonify({"success": False, "error": "No strategy IDs provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.batch_duplicate_strategies(ids)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/batch_toggle_enable", methods=["POST"])
def api_straddle_strategy_batch_toggle_enable():
    try:
        data = request.get_json(silent=True) or {}
        ids = data.get("strategy_ids", [])
        raw_en = data.get("enabled")
        if raw_en is None:
            enabled = True
        elif isinstance(raw_en, bool):
            enabled = raw_en
        elif str(raw_en).lower() in ("false", "0", "off", "no"):
            enabled = False
        else:
            enabled = bool(raw_en)
        if not ids:
            return jsonify({"success": False, "error": "No strategy IDs provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.batch_toggle_strategies_enable(ids, enabled)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/batch_set_days", methods=["POST"])
def api_straddle_strategy_batch_set_days():
    try:
        data = request.get_json(silent=True) or {}
        ids = data.get("strategy_ids", [])
        days = data.get("days", ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
        if not ids:
            return jsonify({"success": False, "error": "No strategy IDs provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.batch_set_strategies_days(ids, days)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/batch_reset", methods=["POST"])
def api_straddle_strategy_batch_reset():
    try:
        data = request.get_json(silent=True) or {}
        ids = data.get("strategy_ids", [])
        if not ids:
            return jsonify({"success": False, "error": "No strategy IDs provided"}), 400
        mgr = get_straddle_manager()
        res = mgr.batch_reset_strategies(ids)
        return jsonify(res)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/orderbook", methods=["GET"])
def api_straddle_orderbook():
    try:
        client_id = request.args.get("client_id")
        algo_id = request.args.get("algo_id")
        source_filter = request.args.get("source_filter") or request.args.get("source")
        status_filter = request.args.get("status_filter") or request.args.get("status")
        mgr = get_straddle_manager()
        orders = mgr.get_orderbook(
            client_id=client_id,
            algo_id=algo_id,
            source_filter=source_filter,
            status_filter=status_filter
        )
        return jsonify({"success": True, "orders": orders})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/pnl_chart", methods=["GET"])
def api_straddle_pnl_chart():
    try:
        selector_type = request.args.get("selector_type", "client")
        entity_id = request.args.get("entity_id") or request.args.get("client_id") or request.args.get("strategy_id")
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")
        underlying = request.args.get("underlying")
        timeframe = request.args.get("timeframe", "5m")
        mgr = get_straddle_manager()
        chart_data = mgr.get_pnl_chart_data(
            selector_type=selector_type,
            entity_id=entity_id,
            start_date=start_date,
            end_date=end_date,
            underlying=underlying,
            timeframe=timeframe
        )
        return jsonify({"success": True, "data": chart_data})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/margin", methods=["GET"])
def api_straddle_margin():
    try:
        client_id = request.args.get("client_id")
        mgr = get_straddle_manager()
        margin_data = mgr.get_margin_overview(client_id=client_id)
        return jsonify({"success": True, "margin": margin_data})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/sync_broker", methods=["POST", "GET"])
def api_straddle_sync_broker():
    try:
        mgr = get_straddle_manager()
        res = mgr.sync_broker_data()
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_sync_broker: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/open_positions", methods=["GET"])
def api_straddle_open_positions():
    try:
        force = request.args.get("force", "false").lower() in ("true", "1")
        mgr = get_straddle_manager()
        res = mgr.get_all_open_positions(force=force)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_open_positions: {e}")
        return jsonify({"success": False, "error": str(e), "open_positions": [], "total_open_mtm": 0.0}), 500


@app.route("/api/straddle/square_off_open_position", methods=["POST"])
def api_straddle_square_off_open_position():
    try:
        data = request.get_json(silent=True) or {}
        symbol = data.get("symbol", "")
        instrument_key = data.get("instrument_key", "")
        product = data.get("product", "I")
        qty = int(data.get("quantity") or data.get("abs_qty") or 0)
        side = data.get("side", "BUY")
        mgr = get_straddle_manager()
        res = mgr.square_off_open_position(
            symbol=symbol,
            instrument_key=instrument_key,
            product=product,
            quantity=qty,
            side=side
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_square_off_open_position: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/place_direct_order", methods=["POST"])
def api_straddle_place_direct_order():
    try:
        data = request.get_json(silent=True) or {}
        symbol = data.get("symbol", "")
        instrument_key = data.get("instrument_key", "")
        transaction_type = data.get("transaction_type", "BUY")
        quantity = int(data.get("quantity", 0))
        product = data.get("product", "NRML")
        order_type = data.get("order_type", "LIMIT")
        price = float(data.get("price", 0.0))
        trigger_price = float(data.get("trigger_price", 0.0))
        tag = data.get("tag", "manual_direct_order")

        mgr = get_straddle_manager()
        res = mgr.place_direct_order(
            symbol=symbol,
            instrument_key=instrument_key,
            transaction_type=transaction_type,
            quantity=quantity,
            product=product,
            order_type=order_type,
            price=price,
            trigger_price=trigger_price,
            tag=tag
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_place_direct_order: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/order_margin", methods=["POST"])
def api_straddle_order_margin():
    try:
        data = request.get_json(silent=True) or {}
        symbol = data.get("symbol", "")
        instrument_key = data.get("instrument_key", "")
        transaction_type = data.get("transaction_type", "BUY")
        quantity = int(data.get("quantity", 65))
        product = data.get("product", "D")
        price = float(data.get("price", 0.0))
        underlying = data.get("underlying", "NIFTY")

        mgr = get_straddle_manager()
        res = mgr.calculate_order_margin(
            symbol=symbol,
            instrument_key=instrument_key,
            transaction_type=transaction_type,
            quantity=quantity,
            product=product,
            price=price,
            underlying=underlying
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_order_margin: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/basket/margin", methods=["POST"])
def api_straddle_basket_margin():
    try:
        data = request.get_json(silent=True) or {}
        orders = data.get("orders") or []
        multiplier = int(data.get("multiplier") or 1)
        mgr = get_straddle_manager()
        res = mgr.calculate_basket_margin(orders=orders, multiplier=multiplier)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_basket_margin: {e}")
        return jsonify({"success": False, "error": str(e), "required_margin": 0.0, "available_margin": 0.0}), 500


@app.route("/api/straddle/basket/execute", methods=["POST"])
def api_straddle_basket_execute():
    try:
        data = request.get_json(silent=True) or {}
        orders = data.get("orders") or []
        multiplier = int(data.get("multiplier") or 1)
        mgr = get_straddle_manager()
        res = mgr.execute_basket_orders(orders=orders, multiplier=multiplier)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_basket_execute: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/square_off_all_open_positions", methods=["POST"])
def api_straddle_square_off_all_open_positions():
    try:
        mgr = get_straddle_manager()
        res = mgr.square_off_all_open_positions()
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_square_off_all_open_positions: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/strategy/set_days", methods=["POST"])
def api_straddle_strategy_set_days():
    try:
        data = request.get_json(silent=True) or {}
        sid = data.get("strategy_id", "")
        days = data.get("days", [])
        mgr = get_straddle_manager()
        res = mgr.set_strategy_days(sid, days)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_strategy_set_days: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/expiries", methods=["GET"])
def api_straddle_expiries():
    try:
        und = request.args.get("underlying") or request.args.get("index") or "NIFTY"
        mgr = get_straddle_manager()
        expiries = mgr.get_expiries_for_underlying(und)
        return jsonify({"success": True, "expiries": expiries})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/commodities", methods=["GET"])
def api_straddle_commodities():
    try:
        commodities = getattr(config, "ALL_UNDERLYINGS_LIST", [])
        metadata = getattr(config, "COMMODITY_METADATA", {})
        strike_steps = getattr(config, "STRIKE_STEPS", {})
        lot_sizes = getattr(config, "DEFAULT_LOT_SIZES", {})
        freeze_limits = getattr(config, "FREEZE_LIMITS", {})
        tick_sizes = getattr(config, "TICK_SIZES", {})
        margins = getattr(config, "DEFAULT_MARGIN_PER_LOT", {})
        span_margins = getattr(config, "BASE_SPAN_PER_LOT", {})
        exp_margins = getattr(config, "BASE_EXP_PER_LOT", {})
        pnl_multipliers = getattr(config, "PNL_MULTIPLIERS", {})
        return jsonify({
            "success": True,
            "commodities": commodities,
            "metadata": metadata,
            "strike_steps": strike_steps,
            "lot_sizes": lot_sizes,
            "freeze_limits": freeze_limits,
            "tick_sizes": tick_sizes,
            "margins": margins,
            "span_margins": span_margins,
            "exp_margins": exp_margins,
            "pnl_multipliers": pnl_multipliers
        })
    except Exception as e:
        logger.error(f"Error in api_straddle_commodities: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/chart_candles", methods=["GET"])
def api_straddle_chart_candles():
    try:
        und = request.args.get("underlying") or request.args.get("symbol") or "NIFTY"
        tf = request.args.get("timeframe") or request.args.get("interval") or "5m"
        rng = request.args.get("range") or "1d"
        ikey = request.args.get("instrument_key") or None
        mgr = get_straddle_manager()
        candles_res = mgr.get_chart_candles(underlying=und, timeframe=tf, range_str=rng, instrument_key=ikey)
        return jsonify(candles_res)
    except Exception as e:
        logger.error(f"Error in api_straddle_chart_candles: {e}")
        return jsonify({"status": "error", "success": False, "error": str(e), "candles": []}), 500


@app.route("/api/straddle/combined_chart_candles", methods=["GET", "POST"])
def api_straddle_combined_chart_candles():
    try:
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            und = data.get("underlying") or "NIFTY"
            tf = data.get("timeframe") or "5m"
            rng = data.get("range") or "1d"
            exp_raw = data.get("expiry_ms")
            exp_ms = int(exp_raw) if exp_raw and str(exp_raw).isdigit() else None
            legs_spec = data.get("legs") or data.get("legs_spec") or "ATM_STRADDLE"
        else:
            und = request.args.get("underlying") or "NIFTY"
            tf = request.args.get("timeframe") or "5m"
            rng = request.args.get("range") or "1d"
            exp_raw = request.args.get("expiry_ms")
            exp_ms = int(exp_raw) if exp_raw and str(exp_raw).isdigit() else None
            legs_spec = request.args.get("legs") or request.args.get("legs_spec") or "ATM_STRADDLE"
        mgr = get_straddle_manager()
        res = mgr.get_combined_chart_candles(
            underlying=und,
            timeframe=tf,
            range_str=rng,
            expiry_ms=exp_ms,
            legs_spec=legs_spec,
        )
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_combined_chart_candles: {e}")
        return jsonify({"status": "error", "success": False, "error": str(e), "candles": []}), 500


@app.route("/api/straddle/live_ticks", methods=["GET", "POST"])
def api_straddle_live_ticks():
    try:
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            keys = data.get("instrument_keys") or data.get("keys") or []
        else:
            raw_k = request.args.get("keys") or request.args.get("instrument_keys") or ""
            keys = [k.strip() for k in raw_k.split(",") if k.strip()]
        mgr = get_straddle_manager()
        return jsonify(mgr.get_live_ticks(keys))
    except Exception as e:
        logger.error(f"Error in api_straddle_live_ticks: {e}")
        return jsonify({"status": "error", "ticks": {}}), 500


@app.route("/api/straddle/intl_live_ticks", methods=["GET", "POST"])
def api_straddle_intl_live_ticks():
    try:
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            syms = data.get("symbols") or []
        else:
            raw_s = request.args.get("symbols") or ""
            syms = [s.strip() for s in raw_s.split(",") if s.strip()]
        mgr = get_straddle_manager()
        return jsonify(mgr.get_intl_live_ticks(syms))
    except Exception as e:
        logger.error(f"Error in api_straddle_intl_live_ticks: {e}")
        return jsonify({"status": "error", "ticks": {}}), 500


@app.route("/api/straddle/kronos_forecast", methods=["GET"])
def api_straddle_kronos_forecast():
    """
    Returns Kronos foundation model future candlestick predictions,
    volatility envelope corridors, and Straddle strategy theta analytics.
    """
    try:
        und = request.args.get("underlying") or request.args.get("symbol") or "NIFTY"
        tf = request.args.get("timeframe") or request.args.get("interval") or "5m"
        horizon = int(request.args.get("horizon", 24) or 24)
        force = str(request.args.get("force", "")).lower() in ("true", "1", "yes") or str(request.args.get("refresh", "")).lower() in ("true", "1", "yes")
        mgr = get_straddle_manager()
        forecast_res = mgr.get_kronos_forecast(underlying=und, timeframe=tf, horizon=horizon, force=force)
        resp = jsonify(forecast_res)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        return resp
    except Exception as e:
        logger.error(f"Error in api_straddle_kronos_forecast: {e}", exc_info=True)
        from kronos_service import KronosService
        fallback = KronosService.get_instance().forecast(
            underlying=request.args.get("underlying") or "NIFTY",
            historical_candles=[],
            timeframe=request.args.get("timeframe") or "5m",
            horizon=24,
            force=True
        )
        fallback["error_notice"] = str(e)
        resp = jsonify(fallback)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp


@app.route("/api/straddle/kronos_status", methods=["GET"])
def api_straddle_kronos_status():
    """
    Returns current initialization, device, and runtime health status of Kronos service.
    """
    try:
        from kronos_service import KronosService
        return jsonify(KronosService.get_instance().get_status())
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/straddle/ai_strategist", methods=["GET"])
def api_straddle_ai_strategist():
    """
    Returns Institutional AI Market Strategist report synthesising
    GARCH volatility, Monte Carlo fan, Max Pain, OI Walls, and Straddle mispricing.
    """
    try:
        und = request.args.get("underlying") or request.args.get("symbol") or "NIFTY"
        tf = request.args.get("timeframe") or request.args.get("interval") or "5m"
        force = str(request.args.get("force", "")).lower() in ("true", "1", "yes") or str(request.args.get("refresh", "")).lower() in ("true", "1", "yes")
        mgr = get_straddle_manager()
        report = mgr.get_ai_market_strategist(underlying=und, timeframe=tf, force=force)
        resp = jsonify(report)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        return resp
    except Exception as e:
        logger.error(f"Error in api_straddle_ai_strategist: {e}", exc_info=True)
        fallback = {
            "success": True,
            "underlying": request.args.get("underlying") or "NIFTY",
            "spot_price": 0.0,
            "timestamp": int(time.time()),
            "derivatives": {},
            "report": {
                "source": "Institutional Quant Synthesis Engine",
                "market_regime": "Dynamic Market Volatility",
                "bias": "DELTA-NEUTRAL",
                "strategy_recommendation": "Balanced Straddle / Iron Butterfly",
                "execution_plan": [
                    {"title": "1. Execution & Strike Selection", "detail": "STRUCTURE: Deploy Delta-Neutral ATM Straddle / Strangle with defined risk wings."},
                    {"title": "2. Risk Management & Stop Triggers", "detail": "DEFENSE TRIGGER: Stop-loss at 25% premium expansion on either leg."},
                    {"title": "3. Profit Target & Theta Horizon", "detail": "THETA HARVEST: Target 40-50% theta capture within intraday boundaries."}
                ]
            },
            "error_notice": str(e)
        }
        resp = jsonify(fallback)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return resp


@app.route("/api/straddle/market_depth", methods=["GET"])
def api_straddle_market_depth():
    try:
        sym = request.args.get("symbol", "")
        key = request.args.get("instrument_key", "")
        und = request.args.get("underlying", "")
        strike = float(request.args.get("strike", 0) or 0)
        opt_type = request.args.get("opt_type", "").upper()
        ltp = float(request.args.get("ltp", 0) or 0)
        mgr = get_straddle_manager()
        res = mgr.get_market_depth(symbol=sym, instrument_key=key, underlying=und, strike=strike, opt_type=opt_type, ltp=ltp)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Error in api_straddle_market_depth: {e}")
        return jsonify({"status": "error", "error": str(e)}), 500




# ==========================================================
# SYSTEM, GIT UPDATES & ZERO DATA LOSS RESTORATION
# ==========================================================

_GIT_STATUS_CACHE: dict = {"ts": 0.0, "data": None}


def _read_git_head_fallback() -> dict:
    """Read local .git HEAD metadata without spawning subprocesses (fallback under FD pressure)."""
    git_dir = os.path.join(str(config.PROJECT_ROOT), ".git")
    head_path = os.path.join(git_dir, "HEAD")
    branch = "main"
    head_sha = ""
    if os.path.exists(head_path):
        with open(head_path, "r", encoding="utf-8", errors="ignore") as f:
            head_raw = f.read().strip()
        if head_raw.startswith("ref:"):
            ref_rel = head_raw.split(":", 1)[1].strip()
            branch = ref_rel.rsplit("/", 1)[-1] or "main"
            ref_file = os.path.join(git_dir, *ref_rel.split("/"))
            if os.path.exists(ref_file):
                with open(ref_file, "r", encoding="utf-8", errors="ignore") as rf:
                    head_sha = rf.read().strip()
            else:
                packed_refs = os.path.join(git_dir, "packed-refs")
                if os.path.exists(packed_refs):
                    with open(packed_refs, "r", encoding="utf-8", errors="ignore") as pf:
                        for line in pf:
                            if not line or line.startswith("#") or line.startswith("^"):
                                continue
                            parts = line.strip().split(" ")
                            if len(parts) == 2 and parts[1] == ref_rel:
                                head_sha = parts[0]
                                break
        else:
            head_sha = head_raw
    return {"branch": branch, "head": head_sha}


@app.route("/api/system/git_status", methods=["GET"])
def api_system_git_status():
    now_ts = time.time()
    cached = _GIT_STATUS_CACHE.get("data")
    if isinstance(cached, dict) and (now_ts - float(_GIT_STATUS_CACHE.get("ts", 0.0) or 0.0)) < 10.0:
        return jsonify(cached)

    try:
        branch_res = subprocess.run(["git", "branch", "--show-current"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=3.0)
        head_res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=3.0)
        log_res = subprocess.run(["git", "log", "-n", "3", "--oneline"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=3.0)
        status_res = subprocess.run(["git", "status", "-s"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=3.0)
        payload = {
            "branch": branch_res.stdout.strip() or "main",
            "head": head_res.stdout.strip(),
            "log": log_res.stdout.strip(),
            "status": status_res.stdout.strip(),
            "sdk_version": kotak_auth.get_kotak_sdk_version(),
        }
        _GIT_STATUS_CACHE["ts"] = now_ts
        _GIT_STATUS_CACHE["data"] = payload
        return jsonify(payload)
    except Exception as e:
        try:
            fb = _read_git_head_fallback()
            payload = {
                "branch": fb.get("branch") or "main",
                "head": fb.get("head") or "",
                "log": f"Commit {(fb.get('head') or '--')[:8]} (git CLI unavailable: {e})",
                "status": "",
                "sdk_version": kotak_auth.get_kotak_sdk_version(),
                "fallback": True,
                "warning": str(e),
            }
            return jsonify(payload)
        except Exception as e2:
            return jsonify({"branch": "unknown", "head": "", "log": f"Error: {e2}", "error": str(e2)}), 500


@app.route("/api/system/git_commit_push", methods=["POST"])
def api_system_git_commit_push():
    """Auto commit and push local changes to GitHub repository & Oracle Cloud."""
    try:
        data = request.get_json(silent=True) or {}
        msg = data.get("message") or f"Auto-update: Straddle Platform {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        # 1. Add all files except data/ (data is preserved independently)
        add_res = subprocess.run(["git", "add", "."], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
        # 2. Commit
        commit_res = subprocess.run(["git", "commit", "-m", msg], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
        # 3. Push
        push_res = subprocess.run(["git", "push", "origin", "main"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
        
        output = (add_res.stdout or "") + (commit_res.stdout or "") + (push_res.stdout or "") + (push_res.stderr or "")
        return jsonify({
            "success": push_res.returncode == 0,
            "output": output.strip(),
            "message": "Committed and pushed successfully to GitHub repository & Oracle Cloud!" if push_res.returncode == 0 else "Push encountered notice."
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


def _execute_safe_git_pull_operation():
    """
    Executes a comprehensive, zero-data-loss Git pull / reset to origin/main.
    Recursively snapshots all data files (strategies, state, credentials, sessions, orderbooks)
    before reset, and fully restores/reconciles them post-reset.
    """
    # 1. Snapshot ALL files in data/
    data_snapshots = {}
    data_dir_path = config.DATA_DIR
    if data_dir_path.exists():
        for root, _, files in os.walk(str(data_dir_path)):
            for f_name in files:
                full_p = Path(root) / f_name
                try:
                    rel_p = str(full_p.relative_to(config.PROJECT_ROOT)).replace("\\", "/")
                    # Never snapshot or restore master instrument definitions over git!
                    if "instruments.json.gz" in rel_p or rel_p.endswith(".tmp.gz"):
                        continue
                    if full_p.stat().st_size > 0:
                        with open(full_p, "rb") as f_snap:
                            data_snapshots[rel_p] = f_snap.read()
                except Exception:
                    pass

    # 2. Check and ensure git remote points to GitHub repository
    try:
        rem_get = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
        if rem_get.returncode != 0 or not rem_get.stdout.strip():
            subprocess.run(["git", "remote", "add", "origin", "https://github.com/shivek-gupta/Straddle.git"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
        elif "github.com/shivek-gupta/Straddle" not in rem_get.stdout:
            subprocess.run(["git", "remote", "set-url", "origin", "https://github.com/shivek-gupta/Straddle.git"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
    except Exception:
        pass

    rem_chk = subprocess.run(["git", "remote"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
    has_remote = bool(rem_chk.stdout.strip())

    if has_remote:
        subprocess.run(["git", "fetch", "--all"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=60)
        res = subprocess.run(["git", "reset", "--hard", "origin/main"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=30)
        if res.returncode != 0:
            res = subprocess.run(["git", "pull", "--rebase", "origin", "main"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=30)
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        success = (res.returncode == 0)
    else:
        out = "Standalone mode: Local files are up-to-date. Data snapshot reconciled. Reloading server..."
        success = True

    # 3. Restore snapshots with intelligent strategy reconciliation
    for rel, b_data in data_snapshots.items():
        dest_p = config.PROJECT_ROOT / rel
        try:
            if rel.endswith("straddle_strategies.json"):
                # Preset blacklist to prevent legacy git defaults from resurrecting
                PROTECTED_STRAT_IDS = {"strat_nifty", "nifty", "strat_jkl", "jkl"}
                preset_blacklist = {
                    'test_strat_update', 'test_strat_001',
                    'strat_preset_iron_condor_1791454639', 'strat_preset_custom_1791454643',
                    'strat_preset_short_straddle_1791454683', 'strat_preset_short_straddle_1791454643',
                    'test strategy', 'blank custom strategy'
                }
                del_ids = set(preset_blacklist) - PROTECTED_STRAT_IDS
                for df in [Path("/home/ubuntu/straddle_data_persist/straddle_deleted_strategies.json"), config.DATA_DIR / "straddle_deleted_strategies.json"]:
                    if df.exists():
                        try:
                            with open(df, "r", encoding="utf-8") as f_del:
                                d_del = json.load(f_del)
                            if isinstance(d_del, list):
                                for x in d_del:
                                    sx = str(x or "").strip().lower()
                                    if sx and sx not in PROTECTED_STRAT_IDS:
                                        del_ids.add(sx)
                        except Exception:
                            pass

                snap_strats = []
                try:
                    loaded = json.loads(b_data.decode("utf-8"))
                    if isinstance(loaded, list):
                        snap_strats = loaded
                except Exception:
                    snap_strats = []

                persist_strats = []
                persist_p = Path("/home/ubuntu/straddle_data_persist/straddle_strategies.json")
                if persist_p.exists():
                    try:
                        with open(persist_p, "r", encoding="utf-8") as f_per:
                            loaded_p = json.load(f_per)
                            if isinstance(loaded_p, list):
                                persist_strats = loaded_p
                    except Exception:
                        persist_strats = []

                backup_strats = []
                backup_p = config.DATA_DIR / "straddle_backups" / "straddle_strategies_latest.json"
                if backup_p.exists():
                    try:
                        with open(backup_p, "r", encoding="utf-8") as f_bk:
                            loaded_bk = json.load(f_bk)
                            if isinstance(loaded_bk, list):
                                backup_strats = loaded_bk
                    except Exception:
                        backup_strats = []

                git_strats = []
                if dest_p.exists():
                    try:
                        with open(dest_p, "r", encoding="utf-8") as f_g:
                            git_strats = json.load(f_g)
                        if not isinstance(git_strats, list): git_strats = []
                    except Exception:
                        git_strats = []

                # Merge intelligently: persist_strats -> snap_strats -> backup_strats -> git_strats
                merged_map = {}
                name_to_sid = {}
                for s in persist_strats + snap_strats + backup_strats + git_strats:
                    if not isinstance(s, dict): continue
                    sid = str(s.get("strategy_id", "")).strip().lower()
                    sname = str(s.get("name", "")).strip().lower()
                    if sid in PROTECTED_STRAT_IDS or sname in PROTECTED_STRAT_IDS:
                        pass
                    elif not sid or sid in del_ids or sname in del_ids:
                        continue
                    # Retain user's custom strategy; never let git repo defaults overwrite configured user settings
                    existing_by_name = name_to_sid.get(sname)
                    if sid in merged_map:
                        continue
                    if existing_by_name and existing_by_name in merged_map:
                        continue
                    merged_map[sid] = s
                    if sname:
                        name_to_sid[sname] = sid

                final_list = list(merged_map.values())
                dest_p.parent.mkdir(parents=True, exist_ok=True)
                with open(dest_p, "w", encoding="utf-8") as f_out:
                    json.dump(final_list, f_out, indent=2)

                if persist_p.parent.exists():
                    try:
                        with open(persist_p, "w", encoding="utf-8") as f_per_out:
                            json.dump(final_list, f_per_out, indent=2)
                    except Exception:
                        pass
            else:
                dest_p.parent.mkdir(parents=True, exist_ok=True)
                with open(dest_p, "wb") as f_out:
                    f_out.write(b_data)
        except Exception as e_rest:
            out += f"\nNote restoring {rel}: {e_rest}"

    # 4. Ensure Kotak Neo Python SDK (>= 3.0.13) & systemd service unit stay synced
    try:
        sdk_note = _ensure_kotak_sdk_and_service_updated()
        if sdk_note:
            out += f"\n{sdk_note}"
    except Exception as e_sdk:
        logger.warning(f"[GitPull] Kotak SDK sync notice: {e_sdk}")

    # 5. Trigger fresh instrument synchronization in background post-reset
    try:
        from instrument_sync import sync_instruments_from_kotak
        Thread(target=sync_instruments_from_kotak, kwargs={"force": False}, daemon=True).start()
    except Exception as e_sync:
        logger.warning(f"[GitPull] Post-reset instrument sync check: {e_sync}")

    return success, out


def _parse_version_tuple(ver: str) -> tuple:
    parts = []
    for seg in str(ver or "").split("."):
        num = ""
        for ch in seg:
            if ch.isdigit():
                num += ch
            else:
                break
        if num:
            parts.append(int(num))
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _ensure_kotak_sdk_and_service_updated() -> str:
    """Upgrade kotakneoapi to >=3.0.13 (removing legacy neo_api_client if found) and sync straddle.service on Linux."""
    notes = []
    import importlib.metadata
    need_upgrade = False
    try:
        cur_ver = importlib.metadata.version("kotakneoapi")
        if _parse_version_tuple(cur_ver) < (3, 0, 13):
            need_upgrade = True
    except Exception:
        need_upgrade = True

    for legacy_pkg in ("neo_api_client", "neo-api-client"):
        try:
            importlib.metadata.distribution(legacy_pkg)
            subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "neo_api_client"], capture_output=True, text=True, timeout=60)
            notes.append("Uninstalled legacy neo_api_client.")
            need_upgrade = True
        except Exception:
            pass

    if need_upgrade:
        cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "kotakneoapi>=3.0.13"]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0 and "externally-managed" in ((res.stderr or "") + (res.stdout or "")).lower():
            res = subprocess.run(cmd + ["--break-system-packages"], capture_output=True, text=True, timeout=120)
        if res.returncode == 0:
            kotak_auth._KOTAK_SDK_VERSION = None
            notes.append(f"Upgraded kotakneoapi to {kotak_auth.get_kotak_sdk_version()}.")
            logger.info(f"[SDK-Updater] Upgraded kotakneoapi cleanly to {kotak_auth.get_kotak_sdk_version()}")
        else:
            err = (res.stderr or res.stdout or "").strip()[-300:]
            notes.append(f"kotakneoapi upgrade warning: {err}")
            logger.warning(f"[SDK-Updater] Upgrade warning: {err}")

    if sys.platform.startswith("linux"):
        try:
            svc_src = config.PROJECT_ROOT / "straddle.service"
            if svc_src.exists():
                subprocess.run(["sudo", "-n", "cp", "-u", str(svc_src), "/etc/systemd/system/straddle.service"], capture_output=True, text=True, timeout=10)
                subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True, text=True, timeout=10)
        except Exception:
            pass

    return " ".join(notes)


@app.route("/api/system/git_pull", methods=["POST"])
def api_system_git_pull():
    try:
        success, out = _execute_safe_git_pull_operation()

        def _deferred_restart():
            time.sleep(1.5)
            restarted = False
            try:
                r_svc = subprocess.run(["sudo", "-n", "systemctl", "restart", "straddle"], timeout=10)
                restarted = (r_svc.returncode == 0)
            except Exception:
                pass
            if not restarted:
                try:
                    os.execv(sys.executable, [sys.executable] + sys.argv)
                except Exception:
                    try:
                        os._exit(0)
                    except Exception:
                        pass

        Thread(target=_deferred_restart, daemon=True).start()

        return jsonify({
            "success": success,
            "output": out,
            "message": "Git pull completed successfully with full data preservation. Server reloading..."
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/system/restart", methods=["POST"])
def api_system_restart():
    try:
        def _deferred_restart():
            time.sleep(1.2)
            restarted = False
            try:
                r_svc = subprocess.run(["sudo", "-n", "systemctl", "restart", "straddle"], timeout=10)
                restarted = (r_svc.returncode == 0)
            except Exception:
                pass
            if not restarted:
                try:
                    os.execv(sys.executable, [sys.executable] + sys.argv)
                except Exception:
                    os._exit(0)

        Thread(target=_deferred_restart, daemon=True).start()
        return jsonify({"success": True, "message": "Server restarting gracefully..."})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==========================================================
# SERVER INITIALIZATION
# ==========================================================

def _auto_git_sync_worker():
    """
    Periodically check remote GitHub repository and auto-pull if updates exist on origin/main.
    Runs primarily on Linux / Oracle Cloud production host to ensure seamless updates.
    """
    # Only run auto-updater daemon on Linux / Cloud or if explicitly enabled
    is_linux = sys.platform.startswith("linux")
    if not is_linux and os.environ.get("ENABLE_AUTO_GIT_SYNC", "0") != "1":
        logger.info("[Auto-Updater] Local development environment detected. Automatic background pull disabled.")
        return

    time.sleep(10)
    while True:
        try:
            rem_chk = subprocess.run(["git", "remote"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
            if rem_chk.stdout.strip():
                subprocess.run(["git", "fetch", "origin", "main"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=30)
                # Check how many commits remote origin/main is ahead of local HEAD
                rev_res = subprocess.run(["git", "rev-list", "HEAD..origin/main", "--count"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True)
                behind_count = 0
                if rev_res.returncode == 0:
                    try:
                        behind_count = int(rev_res.stdout.strip() or "0")
                    except ValueError:
                        behind_count = 0

                if behind_count > 0:
                    remote_h = subprocess.run(["git", "rev-parse", "origin/main"], cwd=str(config.PROJECT_ROOT), capture_output=True, text=True).stdout.strip()
                    logger.info(f"[Auto-Updater] {behind_count} new commit(s) detected on origin/main ({remote_h[:7]}). Pulling updates automatically...")
                    success, _ = _execute_safe_git_pull_operation()
                    if success:
                        logger.info("[Auto-Updater] Update applied cleanly. Reloading server process...")
                        time.sleep(2)
                        restarted = False
                        try:
                            r_svc = subprocess.run(["sudo", "-n", "systemctl", "restart", "straddle"], timeout=10)
                            restarted = (r_svc.returncode == 0)
                        except Exception:
                            pass
                        if not restarted:
                            os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception as e:
            logger.debug(f"[Auto-Updater] Check notice: {e}")
        time.sleep(45)


def init_services():
    """Start background schedulers and auto-authentication."""
    try:
        kotak_auth.start_morning_scheduler()
    except Exception as e:
        logger.warning(f"Could not start morning scheduler: {e}")

    try:
        # Start automatic background git updater
        Thread(target=_auto_git_sync_worker, daemon=True, name="AutoGitSyncWorker").start()
    except Exception as e:
        logger.warning(f"Could not start auto git sync worker: {e}")

    if sys.platform.startswith("linux") and _parse_version_tuple(kotak_auth.get_kotak_sdk_version()) < (3, 0, 13):
        def _bg_sdk_self_heal():
            try:
                note = _ensure_kotak_sdk_and_service_updated()
                if "Upgraded kotakneoapi" in note:
                    logger.info("[SDK-Updater] Restarting server so kotakneoapi>=3.0.13 takes effect...")
                    time.sleep(1.5)
                    try:
                        subprocess.run(["sudo", "-n", "systemctl", "restart", "straddle"], timeout=10)
                    except Exception:
                        pass
                    os.execv(sys.executable, [sys.executable] + sys.argv)
            except Exception as ex_sdk:
                logger.warning(f"[SDK-Updater] Background self-heal note: {ex_sdk}")
        Thread(target=_bg_sdk_self_heal, daemon=True, name="KotakSdkUpdater").start()

    if sys.platform.startswith("linux"):
        app.config["HTTPS_BOOTSTRAP_STATUS"] = {"state": "pending"}

        @app.route("/api/system/https_status", methods=["GET"])
        def api_system_https_status():
            return jsonify(app.config.get("HTTPS_BOOTSTRAP_STATUS", {"state": "unknown"}))

        def _ensure_cloud_https_proxy():
            try:
                import socket as _sock
                time.sleep(2)
                # Skip if port 443 is already listening locally
                try:
                    with _sock.create_connection(("127.0.0.1", 443), timeout=1.5):
                        app.config["HTTPS_BOOTSTRAP_STATUS"] = {"state": "active", "detail": "Port 443 already listening"}
                        return
                except Exception:
                    pass

                app.config["HTTPS_BOOTSTRAP_STATUS"] = {"state": "installing"}
                logger.info("[HTTPS Bootstrap] Port 443 not listening. Configuring Nginx + Certbot SSL for sslip.io...")
                setup_cmd = r"""
sudo -n systemctl stop caddy 2>/dev/null || true
sudo -n systemctl disable caddy 2>/dev/null || true
PUB_IP=$(curl -s --max-time 4 https://api.ipify.org || echo "140.238.255.30")
SSLIP_HOST="$(echo "$PUB_IP" | tr '.' '-').sslip.io"
sudo -n iptables -C INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null || sudo -n iptables -I INPUT 1 -p tcp --dport 80 -j ACCEPT 2>/dev/null || true
sudo -n iptables -C INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null || sudo -n iptables -I INPUT 1 -p tcp --dport 443 -j ACCEPT 2>/dev/null || true
sudo -n netfilter-persistent save 2>/dev/null || true
sudo -n ufw allow 80/tcp 2>/dev/null || true
sudo -n ufw allow 443/tcp 2>/dev/null || true

if command -v nginx >/dev/null 2>&1; then
  cat <<EOF | sudo -n tee /etc/nginx/conf.d/straddle-sslip.conf >/dev/null
server {
    listen 80;
    server_name ${SSLIP_HOST};

    location / {
        proxy_pass http://127.0.0.1:5001;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }
}
EOF
  sudo -n nginx -t || exit 1
  sudo -n systemctl reload nginx || sudo -n systemctl restart nginx || exit 1
  if ! command -v certbot >/dev/null 2>&1; then
    sudo -n apt-get update -qq && sudo -n apt-get install -y -qq certbot python3-certbot-nginx || exit 1
  fi
  sudo -n certbot --nginx -d "$SSLIP_HOST" --non-interactive --agree-tos --register-unsafely-without-email --redirect || exit 1
  sudo -n systemctl reload nginx || true
  echo "READY_NGINX:$SSLIP_HOST"
else
  echo "Nginx not found on port 80"
  exit 1
fi
"""
                res = subprocess.run(["bash", "-c", setup_cmd], capture_output=True, text=True, timeout=180)
                if res.returncode == 0:
                    app.config["HTTPS_BOOTSTRAP_STATUS"] = {"state": "active", "output": (res.stdout or "").strip()}
                    logger.info(f"[HTTPS Bootstrap] Caddy HTTPS proxy configured: {(res.stdout or '').strip()}")
                else:
                    app.config["HTTPS_BOOTSTRAP_STATUS"] = {
                        "state": "error",
                        "returncode": res.returncode,
                        "stderr": (res.stderr or "")[-500:],
                        "stdout": (res.stdout or "")[-300:],
                    }
                    logger.warning(f"[HTTPS Bootstrap] Setup exited {res.returncode}: {(res.stderr or res.stdout or '')[:300]}")
            except Exception as e_https:
                app.config["HTTPS_BOOTSTRAP_STATUS"] = {"state": "exception", "error": str(e_https)}
                logger.warning(f"[HTTPS Bootstrap] Error: {e_https}")
        Thread(target=_ensure_cloud_https_proxy, daemon=True, name="HttpsBootstrapWorker").start()

    try:
        # Pre-initialize Straddle Engine singleton on startup
        # to ensure background evaluation loop and auto square-off runner are active
        logger.info("Initializing Straddle Engine background runner...")
        get_straddle_manager()
    except Exception as e:
        logger.warning(f"Straddle Engine startup notice: {e}")

    try:
        # Check authentication on startup in background so web server starts immediately
        def _bg_auth_check():
            try:
                # 1. Restore today's existing verified session from disk (zero TOTP calls, works 24/7)
                if kotak_auth.is_session_active_for_today():
                    logger.info("[StartupAuth] Existing Kotak Neo session active/restored cleanly without re-login.")
                    return
                # 2. Only auto-login on active trading days (Mon-Fri, non-holiday) and outside rate-limit cooldown
                if kotak_auth._is_trading_day_today():
                    logger.info("Attempting startup authentication with Kotak Neo (automated TOTP + 2FA MPIN)...")
                    kotak_auth.get_authenticated_client(force=True)
                else:
                    logger.info("[StartupAuth] Weekend/holiday detected; skipping automatic TOTP login on startup.")
            except Exception as ex:
                logger.warning(f"Startup auth check notice: {ex}")
        Thread(target=_bg_auth_check, daemon=True, name="StartupAuthWorker").start()
    except Exception as e:
        logger.warning(f"Startup auth thread notice: {e}")


if __name__ == "__main__":
    init_services()
    print("=" * 70)
    print("[STRADDLE PRO] STRADDLE & STRANGLE ALGORITHMIC PLATFORM (KOTAK NEO)")
    print(f"Server URL: http://{config.WEB_HOST}:{config.WEB_PORT}")
    print("=" * 70)
    app.run(host=config.WEB_HOST, port=config.WEB_PORT, debug=False, threaded=True)
