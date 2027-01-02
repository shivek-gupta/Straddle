import time
import unittest
from unittest.mock import MagicMock, patch

import config
import kotak_broker_adapter as kba
import straddle_engine as se


def _make_isolated_manager():
    mgr = se.StraddleManager.__new__(se.StraddleManager)
    mgr._strategies = []
    mgr._active_strategy_id = "strat_test_1"
    mgr._deleted_strategy_ids = set()
    mgr._state = {
        "status": "READY",
        "algo_running": True,
        "live_feed_running": True,
        "order_api_running": True,
        "execution_mode": "PAPER_TRADING",
        "positions": [],
        "closed_positions": [],
        "logs": [],
        "underlying_spot": 25200.0,
        "underlying_symbol": "NIFTY",
        "underlying_prev_close": 25000.0,
        "underlying_net_change": 200.0,
        "underlying_net_change_pct": 0.8,
        "underlying_atm_strike": 25200.0,
        "last_tick_time": "09:16:00",
    }
    mgr._orderbook = []
    mgr._shadow_benchmarks = []
    mgr._cleared_closed_keys = set()
    mgr._minute_candles = {}
    mgr._spot_minute_candles = {}
    mgr._latest_broker_ltp_map = {}
    mgr._last_full_state_snapshot = {"stale": True}
    mgr._save_strategies = lambda: None
    mgr._save_state = lambda force=False: None
    mgr._save_orderbook = lambda: None
    mgr._save_shadow_benchmarks = lambda: None
    mgr._save_deleted_strategies = lambda: None
    mgr._log_event = lambda *a, **kw: None
    mgr._send_telegram_alert = lambda *a, **kw: None
    mgr.is_broker_connected = lambda: True
    return mgr


class TestScaleAndFixes(unittest.TestCase):
    def test_freeze_slicing_200_lots_and_commodities(self):
        # 200 lots NIFTY -> 27-lot exchange freeze => 8 slices [27*7 + 11]
        nifty_slices = se.slice_lots_by_freeze(200, "NIFTY", symbol="NIFTY27JAN25200CE")
        self.assertEqual(sum(nifty_slices), 200)
        self.assertEqual(nifty_slices, [27, 27, 27, 27, 27, 27, 27, 11])
        self.assertEqual(len(nifty_slices), 8)

        # 150 lots SILVERM, 100 lots GOLDM, 500 lots CRUDEOILM
        self.assertEqual(sum(se.slice_lots_by_freeze(150, "SILVERM", symbol="SILVERM27FEB85000CE")), 150)
        self.assertEqual(sum(se.slice_lots_by_freeze(100, "GOLDM", symbol="GOLDM27FEB85000CE")), 100)
        self.assertEqual(sum(se.slice_lots_by_freeze(500, "CRUDEOILM", symbol="CRUDEOILM27FEB6500CE")), 500)

        # GOLD FUT vs GOLD OPT freeze limit separation
        gold_fut_lim = kba.get_freeze_limit_lots_for_symbol("GOLD05FEB27FUT", underlying="GOLD")
        gold_opt_lim = kba.get_freeze_limit_lots_for_symbol("GOLD27JAN85000CE", underlying="GOLD")
        self.assertEqual(gold_fut_lim, config.FUTURES_FREEZE_LIMIT_LOTS["GOLD"])
        self.assertGreaterEqual(gold_opt_lim, gold_fut_lim)

    def test_per_lot_capital_multiplier_and_state_serialization(self):
        mgr = _make_isolated_manager()
        strat = {
            "strategy_id": "strat_cap_div",
            "name": "Cap Div 200",
            "underlying": "NIFTY",
            "enabled": True,
            "multiplier_type": "PER_LOT_CAPITAL",
            "multiplier": 1,
            "per_lot_margin": 150000.0,
            "cushion_margin": 15000.0,
            "positions": [],
            "closed_positions": [],
            "legs": [],
            "config_updated_at": 100.0,
        }
        mgr._strategies = [strat]
        mgr._active_strategy_id = "strat_cap_div"
        mgr.get_margin_overview = lambda allow_cached_stale=True: {
            "available_margin": 1500000.0,
            "net_cash": 1500000.0,
        }
        self.assertEqual(mgr.get_effective_multiplier(strat), 10)

        # Update to Rs 2.15 Cr available margin -> 143 lots
        mgr.get_margin_overview = lambda allow_cached_stale=True: {
            "available_margin": 21500000.0,
            "net_cash": 21500000.0,
        }
        self.assertEqual(mgr.get_effective_multiplier(strat), 143)

        full_state = mgr.get_full_state()
        self.assertEqual(full_state["active_strategy"]["effective_multiplier"], 143)
        self.assertEqual(full_state["underlying_net_change_pct"], 0.8)
        self.assertEqual(full_state["underlying_prev_close"], 25000.0)

    def test_rename_strategy_cascades_and_clears_snapshot(self):
        mgr = _make_isolated_manager()
        strat = {
            "strategy_id": "strat_ren_1",
            "name": "Old Algo Name",
            "underlying": "NIFTY",
            "positions": [],
            "closed_positions": [{"id": "cp1", "strategy_name": "Old Algo Name"}],
            "config_updated_at": 10.0,
        }
        mgr._strategies = [strat]
        res = mgr.rename_strategy("strat_ren_1", "New Algo Name")
        self.assertTrue(res["success"])
        self.assertEqual(strat["name"], "New Algo Name")
        self.assertEqual(strat["closed_positions"][0]["strategy_name"], "New Algo Name")
        self.assertGreater(strat["config_updated_at"], 10.0)
        self.assertIsNone(mgr._last_full_state_snapshot)

    def test_shadow_benchmark_filters_stale_rows_and_preserves_fills_on_reset(self):
        mgr = _make_isolated_manager()
        today_str = se.today_ist_str()
        yymmdd = se.now_ist().strftime("%y%m%d")
        mgr._shadow_benchmarks = [
            # Stale short OID from Nov 2026 ("11111") -> MUST be excluded!
            {
                "timestamp": "2026-11-18T09:15:01",
                "strategy_id": "11111",
                "strategy_name": "Old Nov Strategy",
                "status": "REJECTED",
                "broker_order_id": "11111",
                "broker_ack_ms": 20000.0,
                "broker_latency_ms": 20000.0,
                "underlying": "NIFTY",
            },
            # Today's valid FILLED row
            {
                "timestamp": f"{today_str}T09:15:01",
                "date_ist": today_str,
                "strategy_id": "strat_today",
                "strategy_name": "NIFTY Today",
                "status": "FILLED",
                "broker_order_id": f"{yymmdd}0001234",
                "broker_ack_ms": 18.0,
                "exchange_fill_ms": 24.0,
                "broker_latency_ms": 42.0,
                "slippage_pts": 0.10,
                "slippage_inr": 6.50,
                "underlying": "NIFTY",
            },
            # Today's error row on strat_today -> should get purged on reset
            {
                "timestamp": f"{today_str}T09:16:00",
                "date_ist": today_str,
                "strategy_id": "strat_today",
                "strategy_name": "NIFTY Today",
                "status": "ERROR",
                "broker_order_id": "",
                "broker_ack_ms": 9999.0,
                "broker_latency_ms": 9999.0,
                "underlying": "NIFTY",
            },
        ]
        summary = mgr.get_shadow_benchmark_summary()
        self.assertEqual(summary["total_orders"], 2)
        self.assertEqual(summary["filled_orders"], 1)
        self.assertAlmostEqual(summary["avg_ack_latency_ms"], 18.0, places=2)
        self.assertEqual(summary["health_grade"], "ULTRA_FAST")

        # Reset strategy should keep today's FILLED benchmark row and clear the ERROR row
        strat_today = {
            "strategy_id": "strat_today",
            "name": "NIFTY Today",
            "underlying": "NIFTY",
            "positions": [],
            "closed_positions": [],
            "legs": [],
        }
        mgr._strategies = [strat_today]
        mgr._active_strategy_id = "strat_today"
        mgr.reset_algo(strategy_id="strat_today", force=True)
        strat_today_rows = [b for b in mgr._shadow_benchmarks if b.get("strategy_id") == "strat_today"]
        self.assertEqual(len(strat_today_rows), 1)
        self.assertEqual(strat_today_rows[0]["status"], "FILLED")

    def test_basket_margin_freeze_sliced_brokerage(self):
        mgr = _make_isolated_manager()
        mgr.get_margin_overview = lambda allow_cached_stale=True: {
            "available_margin": 21500000.0,
            "net_cash": 21500000.0,
        }
        # 200 lots NIFTY across 4 legs => 8 slices/leg = 32 orders * Rs 20 = Rs 640
        orders = [
            {"underlying": "NIFTY", "side": "BUY", "opt_type": "CE", "strike": 26200, "lots": 200, "lot_size": 65, "price": 5.0},
            {"underlying": "NIFTY", "side": "BUY", "opt_type": "PE", "strike": 24200, "lots": 200, "lot_size": 65, "price": 5.0},
            {"underlying": "NIFTY", "side": "SELL", "opt_type": "CE", "strike": 25200, "lots": 200, "lot_size": 65, "price": 150.0},
            {"underlying": "NIFTY", "side": "SELL", "opt_type": "PE", "strike": 25200, "lots": 200, "lot_size": 65, "price": 145.0},
        ]
        res = mgr.calculate_basket_margin(orders, multiplier=1)
        self.assertEqual(res["charges_breakdown"]["brokerage"], 640.0)

    def test_advance_target_dpr_clamp_and_multi_slice_placement(self):
        mgr = _make_isolated_manager()
        placed = []

        class DummyBroker:
            _quotes_cache = {
                "MCX_FO|99999": {"ltp": 65.0, "low_price_range": 60.0, "high_price_range": 120.0}
            }

            def get_order_book(self, force=True, max_age_sec=0.2):
                return []

            def place_order(self, **kwargs):
                placed.append(kwargs)
                return {"success": True, "order_id": f"OID_{len(placed)}"}

        pos = {
            "id": "leg_crudem_1",
            "status": "OPEN",
            "side": "SELL",
            "product": "NRML",
            "symbol": "CRUDEOILM27JAN6500PE",
            "trading_symbol": "CRUDEOILM27JAN6500PE",
            "instrument_key": "MCX_FO|99999",
            "underlying": "CRUDEOILM",
            "lot_size": 10,
            "lots": 500,
            "quantity": 5000,
            "target_price": 59.75,  # Below DPR floor 60.0!
            "strategy_id": "strat_test_1",
        }
        mgr._place_advance_target_order(DummyBroker(), pos, delay_sec=0, force=True)
        # Should be clamped to DPR floor 60.0 instead of failing exchange validation
        self.assertGreaterEqual(len(placed), 1)
        self.assertEqual(placed[0]["price"], 60.0)
        self.assertTrue(pos.get("target_all_slices_placed"))

    def test_kotak_nse_fo_freeze_plus_one_normalization(self):
        self.assertEqual(kba._normalize_kotak_freeze_qty(1801, 65, "NSE_FO"), 1800)
        self.assertEqual(kba._normalize_kotak_freeze_qty(601, 30, "NSE_FO"), 600)
        self.assertEqual(kba._normalize_kotak_freeze_qty(1201, 60, "NSE_FO"), 1200)
        self.assertEqual(kba._normalize_kotak_freeze_qty(2801, 120, "NSE_FO"), 2800)
        self.assertEqual(kba._normalize_kotak_freeze_qty(1755, 65, "NSE_FO"), 1755)


if __name__ == "__main__":
    unittest.main()
