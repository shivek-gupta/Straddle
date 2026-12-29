import base64
import json
import os
import sys
import time
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import kotak_auth
import kotak_broker_adapter as kba
import straddle_engine as se


def _make_jwt(exp_epoch: float) -> str:
    hdr = base64.urlsafe_b64encode(json.dumps({"alg": "HS256"}).encode()).decode().rstrip("=")
    pld = base64.urlsafe_b64encode(json.dumps({"exp": exp_epoch}).encode()).decode().rstrip("=")
    return f"{hdr}.{pld}.sig"


def _make_fake_neo_client(session_date: str, exp_offset_sec: float = 36000.0):
    cli = MagicMock()
    cli.configuration = SimpleNamespace(
        edit_token=_make_jwt(time.time() + exp_offset_sec),
        edit_sid="sid_123",
        view_token="view_123",
        sid="s_1",
        ucc="TESTUCC",
        base_url="https://mis.kotaksecurities.com",
    )
    cli._straddle_session_date = session_date
    return cli


class TestKotakAuthHardening(unittest.TestCase):
    def setUp(self):
        self._orig_client = kotak_auth._ACTIVE_CLIENT
        self._orig_date = kotak_auth._ACTIVE_SESSION_DATE
        self._orig_verify_ts = kotak_auth._LAST_LIVE_VERIFY_TS

    def tearDown(self):
        kotak_auth._ACTIVE_CLIENT = self._orig_client
        kotak_auth._ACTIVE_SESSION_DATE = self._orig_date
        kotak_auth._LAST_LIVE_VERIFY_TS = self._orig_verify_ts

    def test_auth_error_detection_matches_invalid_session_token(self):
        self.assertTrue(kotak_auth.is_auth_error_text("invalid session token"))
        self.assertTrue(kotak_auth.is_auth_error_text("[HEDGE ORDER] invalid session token"))
        self.assertTrue(kotak_auth.is_auth_error_text("Session Expired - please login"))
        self.assertTrue(kotak_auth.is_auth_error_response({"stat": "Not_Ok", "errMsg": "invalid session token"}))
        self.assertTrue(kotak_auth.is_auth_error_response({"stCode": 401, "message": "Denied"}))
        self.assertTrue(kotak_auth.is_auth_error_response({"stCode": 100008, "message": "Auth"}))
        self.assertFalse(kotak_auth.is_auth_error_text("Insufficient margin: Required 150000 Available 50000"))
        self.assertFalse(kotak_auth.is_auth_error_text("Order price exceeds HIGH LPP: 45.20"))

    def test_is_client_trading_ready_rejects_yesterday_and_expired_jwt(self):
        yesterday = "2020-01-01"
        today = kotak_auth.today_ist_str()

        stale_cli = _make_fake_neo_client(session_date=yesterday, exp_offset_sec=36000)
        self.assertFalse(kotak_auth.is_client_trading_ready(stale_cli))

        expired_cli = _make_fake_neo_client(session_date=today, exp_offset_sec=-10)
        self.assertFalse(kotak_auth.is_client_trading_ready(expired_cli))

        valid_cli = _make_fake_neo_client(session_date=today, exp_offset_sec=36000)
        self.assertTrue(kotak_auth.is_client_trading_ready(valid_cli))

    def test_verify_session_live_invalidates_on_invalid_session_token_but_not_429(self):
        today = kotak_auth.today_ist_str()
        cli = _make_fake_neo_client(session_date=today)
        kotak_auth._ACTIVE_CLIENT = cli
        kotak_auth._ACTIVE_SESSION_DATE = today
        kotak_auth._LAST_LIVE_VERIFY_TS = 0.0

        cli.limits.return_value = {"stat": "Not_Ok", "stCode": 429, "errMsg": "Too many request received"}
        self.assertTrue(kotak_auth.verify_session_live(cli, min_interval_sec=0.0))
        self.assertIs(kotak_auth._ACTIVE_CLIENT, cli)

        cli.limits.return_value = {"stat": "Not_Ok", "errMsg": "invalid session token"}
        with patch.object(kotak_auth, "save_cached_session"):
            self.assertFalse(kotak_auth.verify_session_live(cli, min_interval_sec=0.0))
        self.assertIsNone(kotak_auth._ACTIVE_CLIENT)


class TestKotakAdapterAuthRecovery(unittest.TestCase):
    def setUp(self):
        self.adapter = kba.KotakNeoBrokerAdapter.__new__(kba.KotakNeoBrokerAdapter)
        self.adapter.name = "Kotak Neo"
        self.adapter._lock = threading.Lock()
        self.adapter._quotes_cache = {}
        self.adapter._quotes_cache_ts = {}
        self.adapter._funds_cache = {}
        self.adapter._funds_cache_ts = 0.0
        self.adapter._positions_cache = []
        self.adapter._positions_cache_ts = 0.0
        self.adapter._order_book_cache = []
        self.adapter._order_book_cache_ts = 0.0
        self.adapter._order_book_lock = threading.Lock()
        self.adapter._order_book_rl_until = 0.0
        self.adapter._hist_rl_until = 0.0
        self.adapter._last_429_ts = 0.0
        self.adapter._ws_order_updates = {}
        self.adapter._ws_order_events = {}
        self.adapter._ws_order_feed_lock = threading.Lock()
        self.adapter._ws_order_feed_started = False
        self.adapter._ws_order_feed_thread = None

    def test_place_single_order_recovers_from_invalid_session_token(self):
        today = kotak_auth.today_ist_str()
        stale_cli = _make_fake_neo_client(session_date=today)
        fresh_cli = _make_fake_neo_client(session_date=today)

        stale_cli.place_order.return_value = {"stat": "Not_Ok", "errMsg": "invalid session token"}
        fresh_cli.place_order.return_value = {"stat": "Ok", "stCode": 200, "nOrdNo": "261229000123"}

        with patch.object(kotak_auth, "invalidate_session") as mock_inv, \
             patch.object(kotak_auth, "get_authenticated_client", return_value=fresh_cli) as mock_get:
            res = self.adapter._place_single_order(
                client=stale_cli,
                canonical_symbol="NIFTY26D2926150CE",
                transaction_type="BUY",
                quantity=65,
                product="NRML",
                order_type="LIMIT",
                price=1.10,
                mkt_max_buffer_inr=25.0,
            )
        self.assertTrue(res.get("success"))
        self.assertEqual(res.get("order_id"), "261229000123")
        mock_inv.assert_called_once_with(expected_client=stale_cli)
        mock_get.assert_called_once_with(force=True)
        fresh_cli.place_order.assert_called_once()

    def test_modify_cancel_positions_funds_recover_from_invalid_session_token(self):
        today = kotak_auth.today_ist_str()
        stale_cli = _make_fake_neo_client(session_date=today)
        fresh_cli = _make_fake_neo_client(session_date=today)

        stale_cli.modify_order.return_value = {"stat": "Not_Ok", "errMsg": "invalid session token"}
        fresh_cli.modify_order.return_value = {"stat": "Ok", "stCode": 200, "nOrdNo": "111"}

        stale_cli.cancel_order.return_value = {"stat": "Not_Ok", "errMsg": "invalid session token"}
        fresh_cli.cancel_order.return_value = {"stat": "Ok", "stCode": 200}

        stale_cli.positions.return_value = {"stat": "Not_Ok", "errMsg": "invalid session token"}
        fresh_cli.positions.return_value = {"stat": "Ok", "data": []}

        stale_cli.limits.return_value = {"stat": "Not_Ok", "errMsg": "invalid session token"}
        fresh_cli.limits.return_value = {"stat": "Ok", "Net": "5000000.0", "MarginUsed": "100000.0"}

        cli_seq = [stale_cli, fresh_cli]
        with patch.object(self.adapter, "_get_client", side_effect=lambda allow_force=True: cli_seq[0]), \
             patch.object(kba, "_is_kotak_disconnected", return_value=False), \
             patch.object(kotak_auth, "invalidate_session") as mock_inv, \
             patch.object(kotak_auth, "get_authenticated_client", side_effect=lambda force=True: cli_seq.__setitem__(0, fresh_cli) or fresh_cli):

            m_res = self.adapter.modify_order("111", quantity=65, price=10.5, order_type="LIMIT", symbol="NIFTY26D2926150CE")
            self.assertTrue(m_res.get("success"))

            cli_seq[0] = stale_cli
            c_res = self.adapter.cancel_order("111")
            self.assertTrue(c_res.get("success"))

            cli_seq[0] = stale_cli
            p_res = self.adapter.get_positions(force=True)
            self.assertEqual(p_res, [])

            cli_seq[0] = stale_cli
            f_res = self.adapter.get_funds(force_refresh=True)
            self.assertEqual(f_res.get("available_margin"), 5000000.0)
            self.assertGreaterEqual(mock_inv.call_count, 4)


class TestStraddleEngineRetryAndResetGen(unittest.TestCase):
    def _build_mgr(self):
        with patch.object(se.StraddleManager, "__init__", lambda self: None):
            mgr = se.StraddleManager()
        mgr._strategies = []
        mgr._deleted_strategy_ids = set()
        mgr._cleared_closed_keys = set()
        mgr._orderbook = []
        mgr._order_registry = {}
        mgr._minute_candles = {}
        mgr._spot_minute_candles = {}
        mgr._shadow_benchmarks = []
        mgr._state = {"execution_mode": "LIVE_BROKER", "status": "RUNNING", "algo_running": True, "broker_connected": True, "positions": [], "closed_positions": []}
        mgr._active_strategy_id = "strat_nifty"
        mgr._save_strategies = MagicMock()
        mgr._save_state = MagicMock()
        mgr._save_orderbook = MagicMock()
        mgr._save_order_registry = MagicMock()
        mgr._log_event = MagicMock()
        mgr._send_telegram_alert = MagicMock()
        mgr._send_trade_telegram_alert = MagicMock()
        mgr._record_shadow_benchmark = MagicMock(return_value={})
        mgr._broker_exit_lock = threading.RLock()
        mgr._reconcile_lock = threading.RLock()
        mgr.is_broker_connected = MagicMock(return_value=True)
        return mgr

    def test_place_leg_entry_order_does_not_drop_error_when_reset_gen_nonzero(self):
        mgr = self._build_mgr()
        strat = {
            "strategy_id": "strat_nifty",
            "name": "nifty",
            "underlying": "NIFTY",
            "execution_mode": "LIVE_BROKER",
            "_reset_generation": 2,  # After 08:45 AM Daily Auto-Reset!
            "legs": [],
        }
        leg_cfg = {
            "id": "hedge_leg_1",
            "side": "Buy",
            "product": "NRML",
            "lots": 1,
            "option_type": "CE",
            "is_associated_hedge": True,
        }
        contract = {
            "trading_symbol": "NIFTY 26100 CE 29 DEC 2026",
            "instrument_key": "NSE_FO|99999",
            "underlying": "NIFTY",
            "strike_price": 26100.0,
            "option_type": "CE",
            "lot_size": 65,
        }
        broker = MagicMock()
        broker.place_order.return_value = {"success": False, "error": "invalid session token"}

        res = mgr._place_leg_entry_order(
            leg_cfg=leg_cfg,
            contract=contract,
            multiplier=1,
            broker=broker,
            adv={},
            strategy=strat,
            prefetched_quotes=({"NSE_FO|99999": 1.0}, {"NSE_FO|99999": {"ltp": 1.0, "ask": 1.0}}),
        )
        self.assertIsNotNone(res)
        self.assertEqual(res.get("status"), "ERROR")
        self.assertIn("invalid session token", res.get("error", ""))

    def test_retry_failed_legs_places_waiting_short_leg_only_once(self):
        mgr = self._build_mgr()
        ce_short_cfg = {
            "id": "leg_1",
            "side": "Sell",
            "option_type": "CE",
            "strike_selection": "ATM",
            "lots": 1,
            "product": "NRML",
            "expiry": "Weekly",
            "associated_hedge": {"enabled": True, "initial_otm": 20},
        }
        strat = {
            "strategy_id": "strat_nifty",
            "name": "nifty",
            "underlying": "NIFTY",
            "execution_mode": "LIVE_BROKER",
            "_reset_generation": 1,
            "multiplier": 1,
            "multiplier_type": "MANUAL",
            "dynamic_hedging": True,
            "legs": [ce_short_cfg],
            "positions": [
                {
                    "id": "hedge_leg_1",
                    "parent_leg_id": "leg_1",
                    "is_associated_hedge": True,
                    "hedge_parent_type": "CE",
                    "option_type": "CE",
                    "side": "BUY",
                    "symbol": "NIFTY 26150 CE 29 DEC 2026",
                    "instrument_key": "NSE_FO|10001",
                    "status": "ERROR",
                    "error": "invalid session token",
                    "error_message": "[HEDGE ORDER] invalid session token",
                },
                {
                    "id": "leg_1",
                    "option_type": "CE",
                    "side": "SELL",
                    "symbol": "NIFTY 25550 CE 29 DEC 2026",
                    "instrument_key": "NSE_FO|10002",
                    "status": "ERROR",
                    "error": "Sell leg held: prerequisite hedge order failed (invalid session token)",
                    "error_message": "Prerequisite hedge failed ([HEDGE ORDER] invalid session token)",
                },
            ],
        }
        mgr._strategies = [strat]

        placed_calls = []

        class MockRetryBroker:
            def get_positions(self, force=False):
                return []

            def wait_for_order_fill(self, oid, timeout_sec=6.0, poll_interval_sec=0.025):
                return {"filled": True, "status": "COMPLETE", "price": 50.0, "filled_quantity": 65}

            def place_order(self, **kwargs):
                placed_calls.append(kwargs)
                return {"success": True, "order_id": f"ORD_OK_{len(placed_calls)}", "status": "COMPLETE", "price": 50.0, "quantity": kwargs.get("quantity")}

        mock_broker = MockRetryBroker()

        def _fake_resolve(underlying="NIFTY", strike_selection="ATM", option_type="CE", **kwargs):
            return {
                "trading_symbol": f"{underlying} 25550 {option_type} 29 DEC 2026",
                "instrument_key": "NSE_FO|10002",
                "underlying": underlying,
                "strike_price": 25550.0,
                "option_type": option_type,
                "lot_size": 65,
            }

        def _fake_hedge(underlying="NIFTY", short_strike=25550.0, init_otm=20, option_type="CE", **kwargs):
            return {
                "trading_symbol": f"{underlying} 26100 {option_type} 29 DEC 2026",
                "instrument_key": "NSE_FO|10003",
                "underlying": underlying,
                "strike_price": 26100.0,
                "option_type": option_type,
                "lot_size": 65,
            }

        cli = _make_fake_neo_client(session_date=kotak_auth.today_ist_str())
        with patch.object(se, "get_broker_adapter", return_value=mock_broker), \
             patch.object(kotak_auth, "ensure_live_trading_session", return_value=cli), \
             patch.object(kotak_auth, "is_client_trading_ready", return_value=True), \
             patch.object(mgr, "resolve_strike_and_contract", side_effect=_fake_resolve), \
             patch.object(mgr, "_resolve_exact_hedge_contract", side_effect=_fake_hedge), \
             patch.object(mgr, "_fetch_live_quotes", return_value=({"NSE_FO|10002": 50.0, "NSE_FO|10003": 1.0}, {"NSE_FO|10002": {"ltp": 50.0}, "NSE_FO|10003": {"ltp": 1.0}})):
            res = mgr.retry_failed_legs(strategy_id="strat_nifty", leg_ids=["hedge_leg_1"], leg_indices=[0])

        self.assertTrue(res.get("success"))
        # Expect exactly 1 BUY (hedge) and 1 SELL (parent short leg) — NEVER 2x short!
        buy_orders = [c for c in placed_calls if c.get("transaction_type") == "BUY"]
        sell_orders = [c for c in placed_calls if c.get("transaction_type") == "SELL"]
        self.assertEqual(len(buy_orders), 1, f"Expected 1 BUY hedge, got {buy_orders}")
        self.assertEqual(len(sell_orders), 1, f"Expected 1 SELL short leg, got {sell_orders}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
