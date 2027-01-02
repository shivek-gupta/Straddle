"""
Configuration for Standalone Straddle & Strangle Algorithmic Trading Platform.
Supports Kotak Neo API and Paper Trading Engine.
Runs on Port 5001 by default to operate in parallel with Swing Scanner.
"""

import os
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
LOGS_DIR = PROJECT_ROOT / "logs"

DATA_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# Web Server Settings
WEB_HOST = os.environ.get("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.environ.get("PORT", os.environ.get("WEB_PORT", "5001")))
SECRET_KEY = os.environ.get("SECRET_KEY", "kotak-straddle-secret-key-2026")

# Ultra-Low Latency Execution Cycle Interval (seconds)
# Tuned down from 0.3s (300ms) to 0.025s (25ms) for 12x faster trigger evaluation and exit execution
EXECUTION_CYCLE_INTERVAL_SEC = float(os.environ.get("EXECUTION_CYCLE_INTERVAL_SEC", "0.025"))

# Straddle File Paths
STRADDLE_DIR = DATA_DIR
STRADDLE_STRATEGIES_FILE = STRADDLE_DIR / "straddle_strategies.json"
STRADDLE_STATE_FILE = STRADDLE_DIR / "straddle_state.json"
STRADDLE_LOGS_FILE = STRADDLE_DIR / "straddle_logs.json"
STRADDLE_PNL_HISTORY_FILE = STRADDLE_DIR / "straddle_pnl_history.json"
STRADDLE_ORDERBOOK_FILE = STRADDLE_DIR / "straddle_orderbook.json"
STRADDLE_BACKUPS_DIR = STRADDLE_DIR / "straddle_backups"
STRADDLE_BACKUPS_DIR.mkdir(parents=True, exist_ok=True)

# Kotak Neo Credentials & Session Files
KOTAK_CREDENTIALS_FILE = DATA_DIR / "kotak_credentials.json"
KOTAK_SESSION_FILE = DATA_DIR / "kotak_session.json"

# Default strike steps per underlying (Equities + MCX Commodities)
DEFAULT_HEDGE_CONFIG = {
    "enabled": True,
    "initial_otm": 20,              # Initial strike distance in OTM steps (e.g. OTM 20 = 1000 pts for Nifty)
    "max_distance_threshold": 22,   # Max allowed distance before shifting hedge (e.g. 22 strikes = 1100 pts)
    "reset_otm": 20,                # Target OTM distance to shift hedge when threshold exceeded
    "exit_with_parent": True        # Automatically square off hedge when parent short leg has no re-entries left
}

STRIKE_STEPS = {
    "NIFTY": 50,
    "BANKNIFTY": 100,
    "FINNIFTY": 50,
    "MIDCPNIFTY": 25,
    "SENSEX": 100,
    "BANKEX": 100,
    "CRUDEOIL": 50,
    "CRUDEOILM": 50,
    "CRUDEOIL_NSE": 50,
    "CRUDEOILM_NSE": 50,
    "NATURALGAS": 5,
    "NATGASMINI": 5,
    "GOLD": 500,
    "GOLDM": 500,
    "SILVER": 1000,
    "SILVERM": 1000,
    "COPPER": 10,
}

# Default lot sizes per underlying
DEFAULT_LOT_SIZES = {
    "NIFTY": 65,
    "BANKNIFTY": 30,
    "FINNIFTY": 60,
    "MIDCPNIFTY": 120,
    "SENSEX": 20,
    "BANKEX": 30,
    "CRUDEOIL": 100,
    "CRUDEOILM": 10,
    "CRUDEOIL_NSE": 1,
    "CRUDEOILM_NSE": 1,
    "NATURALGAS": 1250,
    "NATGASMINI": 250,
    "GOLD": 1,
    "GOLDM": 100,
    "SILVER": 30,
    "SILVERM": 5,
    "COPPER": 2500,
}

# P&L / Contract Value Multiplier per unit of lot_size
# Used when exchange lot_size unit differs from quote unit (e.g. GOLD 1kg lot quoted per 10g = 100x; GOLDM 100g lot quoted per 10g = 0.1x; CRUDEOIL_NSE 1 lot = 100 bbl)
PNL_MULTIPLIERS = {
    "GOLD": 100.0,
    "GOLDM": 0.1,
    "CRUDEOIL_NSE": 100.0,
    "CRUDEOILM_NSE": 10.0,
}

# Exchange Freeze Limits in Lots (synchronized with live Kotak Neo Scrip Master)
FREEZE_LIMIT_LOTS = {
    "NIFTY": 27,        # NSE NIFTY Freeze: 27 lots (1,755 qty <= 1,800 freeze limit @ 65 lot size)
    "BANKNIFTY": 20,    # NSE BANKNIFTY Freeze: 20 lots (600 qty <= 600 freeze limit @ 30 lot size)
    "FINNIFTY": 20,     # NSE FINNIFTY Freeze: 20 lots (1,200 qty <= 1,200 freeze limit @ 60 lot size)
    "MIDCPNIFTY": 23,   # NSE MIDCPNIFTY Freeze: 23 lots (2,760 qty <= 2,800 freeze limit @ 120 lot size)
    "SENSEX": 50,       # BSE SENSEX Freeze: 50 lots (1,000 qty @ 20 lot size)
    "BANKEX": 30,       # BSE BANKEX Freeze: 30 lots (900 qty @ 30 lot size)
    "CRUDEOIL": 100,    # MCX CRUDEOIL: 100 lots (10,000 qty @ 100)
    "CRUDEOILM": 1000,  # MCX CRUDEOILM: 1000 lots (10,000 qty @ 10)
    "CRUDEOIL_NSE": 100,# NSE_COM CRUDEOIL: 100 lots (100 qty @ 1 lot = 100 bbl)
    "CRUDEOILM_NSE": 1000, # NSE_COM CRUDEOILM: 1000 lots (1000 qty @ 1 lot = 10 bbl)
    "NATURALGAS": 48,   # MCX NATURALGAS: 48 lots (60,000 qty @ 1250)
    "NATGASMINI": 240,  # MCX NATGASMINI: 240 lots (60,000 qty @ 250)
    "GOLD": 100,        # MCX GOLD Options: 100 lots (100 qty @ 1)
    "GOLDM": 100,       # MCX GOLDM: 100 lots (10,000 qty @ 100)
    "SILVER": 20,       # MCX SILVER: 20 lots (600 qty @ 30)
    "SILVERM": 120,     # MCX SILVERM: 120 lots (600 qty @ 5)
    "COPPER": 28,       # MCX COPPER: 28 lots (70,000 qty @ 2500)
}

# Quantity Freeze Limits for Order Slicing (Quantity = Freeze Lots * Lot Size)
FREEZE_LIMITS = {
    "NIFTY": 1800,       # Max order limit: 1800 qty (27 lots * 65 = 1755)
    "BANKNIFTY": 600,    # Max order limit: 600 qty (20 lots * 30 = 600)
    "FINNIFTY": 1200,    # Max order limit: 1200 qty (20 lots * 60 = 1200)
    "MIDCPNIFTY": 2800,  # Max order limit: 2800 qty (23 lots * 120 = 2760)
    "SENSEX": 1000,      # 50 lots * 20 (Options)
    "BANKEX": 900,       # 30 lots * 30 (Options)
    "CRUDEOIL": 10000,   # 100 lots * 100
    "CRUDEOILM": 10000,  # 1000 lots * 10
    "CRUDEOIL_NSE": 100, # 100 lots * 1
    "CRUDEOILM_NSE": 1000, # 1000 lots * 1
    "NATURALGAS": 60000, # 48 lots * 1250
    "NATGASMINI": 60000, # 240 lots * 250
    "GOLD": 100,         # 100 lots * 1 (Options; Futures = 10 lots)
    "GOLDM": 10000,      # 100 lots * 100
    "SILVER": 600,       # 20 lots * 30
    "SILVERM": 600,      # 120 lots * 5
    "COPPER": 70000,     # 28 lots * 2500
}

# Futures-specific freeze limits (in lots) where Exchange differs from Options
FUTURES_FREEZE_LIMIT_LOTS = {
    "GOLD": 10,
    "SENSEX": 25,
    "BANKEX": 20,
}

# Minimum Price Tick Size per Underlying (Futures / Default)
TICK_SIZES = {
    "NIFTY": 0.05,
    "BANKNIFTY": 0.05,
    "FINNIFTY": 0.05,
    "MIDCPNIFTY": 0.05,
    "SENSEX": 0.05,
    "BANKEX": 0.05,
    "CRUDEOIL": 1.00,
    "CRUDEOILM": 1.00,
    "CRUDEOIL_NSE": 1.00,
    "CRUDEOILM_NSE": 1.00,
    "NATURALGAS": 0.10,
    "NATGASMINI": 0.10,
    "GOLD": 1.00,
    "GOLDM": 1.00,
    "SILVER": 1.00,
    "SILVERM": 1.00,
    "COPPER": 0.05,
}

# Minimum Price Tick Size for Options (CE/PE) — MCX/NSE_COM options have finer ticks than Futures
OPTION_TICK_SIZES = {
    "NIFTY": 0.05,
    "BANKNIFTY": 0.05,
    "FINNIFTY": 0.05,
    "MIDCPNIFTY": 0.05,
    "SENSEX": 0.05,
    "BANKEX": 0.05,
    "CRUDEOIL": 0.10,
    "CRUDEOILM": 0.05,
    "CRUDEOIL_NSE": 0.05,
    "CRUDEOILM_NSE": 0.05,
    "NATURALGAS": 0.05,
    "NATGASMINI": 0.05,
    "GOLD": 0.50,
    "GOLDM": 0.50,
    "SILVER": 0.50,
    "SILVERM": 0.50,
    "COPPER": 0.01,
}

# Approximate Margin per Short Lot (SPAN + Exposure) for Baskets & Leverage Multipliers
DEFAULT_MARGIN_PER_LOT = {
    "NIFTY": 124746.08,
    "BANKNIFTY": 117500.0,
    "FINNIFTY": 108000.0,
    "MIDCPNIFTY": 102000.0,
    "SENSEX": 122000.0,
    "BANKEX": 114000.0,
    "CRUDEOIL": 210000.0,
    "CRUDEOILM": 21000.0,
    "CRUDEOIL_NSE": 210000.0,
    "CRUDEOILM_NSE": 21000.0,
    "NATURALGAS": 140000.0,
    "NATGASMINI": 28000.0,
    "GOLD": 1815574.25,
    "GOLDM": 181557.42,
    "SILVER": 625000.0,
    "SILVERM": 104500.0,
    "COPPER": 285000.0,
}

# Accurate Exchange SPAN Margin per Short Lot for Equity Indices & MCX Commodities
BASE_SPAN_PER_LOT = {
    "NIFTY": 104000.0,
    "BANKNIFTY": 98000.0,
    "FINNIFTY": 90000.0,
    "MIDCPNIFTY": 85000.0,
    "SENSEX": 102000.0,
    "BANKEX": 95000.0,
    "CRUDEOIL": 165000.0,
    "CRUDEOILM": 16500.0,
    "CRUDEOIL_NSE": 165000.0,
    "CRUDEOILM_NSE": 16500.0,
    "NATURALGAS": 110000.0,
    "NATGASMINI": 22000.0,
    "GOLD": 1450000.0,
    "GOLDM": 145000.0,
    "SILVER": 520000.0,
    "SILVERM": 87000.0,
    "COPPER": 220000.0,
}

# Accurate Exchange Exposure Margin per Short Lot for Equity Indices & MCX Commodities
BASE_EXP_PER_LOT = {
    "NIFTY": 41492.16,
    "BANKNIFTY": 39000.0,
    "FINNIFTY": 36000.0,
    "MIDCPNIFTY": 34000.0,
    "SENSEX": 40000.0,
    "BANKEX": 38000.0,
    "CRUDEOIL": 90000.0,
    "CRUDEOILM": 9000.0,
    "CRUDEOIL_NSE": 90000.0,
    "CRUDEOILM_NSE": 9000.0,
    "NATURALGAS": 60000.0,
    "NATGASMINI": 12000.0,
    "GOLD": 731148.50,
    "GOLDM": 73114.85,
    "SILVER": 210000.0,
    "SILVERM": 35000.0,
    "COPPER": 130000.0,
}

# Comprehensive Underlying / Commodity Metadata (Order, Labels, Color Codes, Segments)
ALL_UNDERLYINGS_LIST = [
    {
        "id": "NIFTY",
        "symbol": "NIFTY",
        "label": "Nifty",
        "display_name": "Nifty 50",
        "segment": "NSE_FO",
        "exchange": "NSE",
        "is_commodity": False,
        "color": "#3b82f6",
        "bg_color": "rgba(59, 130, 246, 0.15)",
        "border_color": "#3b82f6",
        "lot_size": 65,
        "strike_step": 50,
        "tick_size": 0.05,
        "freeze_limit": 1800,
        "market_hours": "09:15 - 15:30",
        "quote_unit": "₹"
    },
    {
        "id": "CRUDEOIL",
        "symbol": "CRUDEOIL",
        "label": "Crude Oil",
        "display_name": "Crude Oil (MCX)",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#f59e0b",
        "bg_color": "rgba(245, 158, 11, 0.15)",
        "border_color": "#f59e0b",
        "lot_size": 100,
        "strike_step": 50,
        "tick_size": 1.00,
        "freeze_limit": 10000,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/bbl"
    },
    {
        "id": "CRUDEOIL_NSE",
        "symbol": "CRUDEOIL_NSE",
        "label": "Crude Oil (NSE)",
        "display_name": "Crude Oil (NSE)",
        "segment": "NSE_COM",
        "exchange": "NSE",
        "is_commodity": True,
        "color": "#06b6d4",
        "bg_color": "rgba(6, 182, 212, 0.15)",
        "border_color": "#06b6d4",
        "lot_size": 1,
        "qty_multiplier": 100.0,
        "strike_step": 50,
        "tick_size": 1.00,
        "freeze_limit": 100,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/bbl"
    },
    {
        "id": "CRUDEOILM_NSE",
        "symbol": "CRUDEOILM_NSE",
        "label": "Crude Oil Mini (NSE)",
        "display_name": "Crude Oil Mini (NSE)",
        "segment": "NSE_COM",
        "exchange": "NSE",
        "is_commodity": True,
        "color": "#38bdf8",
        "bg_color": "rgba(56, 189, 248, 0.15)",
        "border_color": "#38bdf8",
        "lot_size": 1,
        "qty_multiplier": 10.0,
        "strike_step": 50,
        "tick_size": 1.00,
        "freeze_limit": 1000,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/bbl"
    },
    {
        "id": "NATURALGAS",
        "symbol": "NATURALGAS",
        "label": "Natural Gas",
        "display_name": "Natural Gas",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#8b5cf6",
        "bg_color": "rgba(139, 92, 246, 0.15)",
        "border_color": "#8b5cf6",
        "lot_size": 1250,
        "strike_step": 5,
        "tick_size": 0.10,
        "freeze_limit": 60000,
        "market_hours": "09:00 - 23:30/23:55",
        "quote_unit": "₹/mmBtu"
    },
    {
        "id": "GOLD",
        "symbol": "GOLD",
        "label": "Gold",
        "display_name": "Gold (1kg)",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#eab308",
        "bg_color": "rgba(234, 179, 8, 0.15)",
        "border_color": "#eab308",
        "lot_size": 1,
        "strike_step": 500,
        "tick_size": 1.00,
        "freeze_limit": 100,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/10g"
    },
    {
        "id": "SILVER",
        "symbol": "SILVER",
        "label": "Silver",
        "display_name": "Silver (30kg)",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#94a3b8",
        "bg_color": "rgba(148, 163, 184, 0.15)",
        "border_color": "#94a3b8",
        "lot_size": 30,
        "strike_step": 1000,
        "tick_size": 1.00,
        "freeze_limit": 600,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/kg"
    },
    {
        "id": "CRUDEOILM",
        "symbol": "CRUDEOILM",
        "label": "Crude Oil Mini",
        "display_name": "Crude Oil Mini",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#f97316",
        "bg_color": "rgba(249, 115, 22, 0.15)",
        "border_color": "#f97316",
        "lot_size": 10,
        "strike_step": 50,
        "tick_size": 1.00,
        "freeze_limit": 10000,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/bbl"
    },
    {
        "id": "NATGASMINI",
        "symbol": "NATGASMINI",
        "label": "Natural Gas Mini",
        "display_name": "Natural Gas Mini",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#d946ef",
        "bg_color": "rgba(217, 70, 239, 0.15)",
        "border_color": "#d946ef",
        "lot_size": 250,
        "strike_step": 5,
        "tick_size": 0.10,
        "freeze_limit": 60000,
        "market_hours": "09:00 - 23:30/23:55",
        "quote_unit": "₹/mmBtu"
    },
    {
        "id": "GOLDM",
        "symbol": "GOLDM",
        "label": "Gold Mini",
        "display_name": "Gold Mini (100g)",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#facc15",
        "bg_color": "rgba(250, 204, 21, 0.15)",
        "border_color": "#facc15",
        "lot_size": 100,
        "strike_step": 500,
        "tick_size": 1.00,
        "freeze_limit": 10000,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/10g"
    },
    {
        "id": "SILVERM",
        "symbol": "SILVERM",
        "label": "Silver Mini",
        "display_name": "Silver Mini (5kg)",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#38bdf8",
        "bg_color": "rgba(56, 189, 248, 0.15)",
        "border_color": "#38bdf8",
        "lot_size": 5,
        "strike_step": 1000,
        "tick_size": 1.00,
        "freeze_limit": 600,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/kg"
    },
    {
        "id": "COPPER",
        "symbol": "COPPER",
        "label": "Copper",
        "display_name": "Copper",
        "segment": "MCX_FO",
        "exchange": "MCX",
        "is_commodity": True,
        "color": "#ea580c",
        "bg_color": "rgba(234, 88, 12, 0.15)",
        "border_color": "#ea580c",
        "lot_size": 2500,
        "strike_step": 10,
        "tick_size": 0.05,
        "freeze_limit": 70000,
        "market_hours": "09:00 - 23:30",
        "quote_unit": "₹/kg"
    }
]

# Fast map by ID / Symbol
COMMODITY_METADATA = {item["id"]: item for item in ALL_UNDERLYINGS_LIST}

# Underlying spot / future symbols on Kotak Neo / NSE / MCX
UNDERLYING_SYMBOLS = {
    "NIFTY": "Nifty 50",
    "BANKNIFTY": "Nifty Bank",
    "FINNIFTY": "Nifty Fin Service",
    "MIDCPNIFTY": "NIFTY MID SELECT",
    "SENSEX": "SENSEX",
    "CRUDEOIL": "CRUDEOIL",
    "CRUDEOILM": "CRUDEOILM",
    "CRUDEOIL_NSE": "CRUDEOIL",
    "CRUDEOILM_NSE": "CRUDEOILM",
    "NATURALGAS": "NATURALGAS",
    "NATGASMINI": "NATGASMINI",
    "GOLD": "GOLD",
    "GOLDM": "GOLDM",
    "SILVER": "SILVER",
    "SILVERM": "SILVERM",
    "COPPER": "COPPER",
}

# Telegram Alerts Configuration
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "8742400395:AAGiPqmr0EqGFr2LSoYrL2d5b_Gh6GQJrOM")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "595111539")


# Centralized per-instrument safety & execution guardrails
# Covers NIFTY + MCX commodities + NSE commodities so no instrument runs unbounded.
BENCHMARK_DEVIATION_LIMITS_PCT = {
    "NIFTY": 8.0,
    "BANKNIFTY": 8.0,
    "FINNIFTY": 8.0,
    "MIDCPNIFTY": 10.0,
    "SENSEX": 8.0,
    "BANKEX": 8.0,
    "CRUDEOIL": 8.0,
    "CRUDEOILM": 8.0,
    "CRUDEOIL_NSE": 6.0,
    "CRUDEOILM_NSE": 6.0,
    "NATURALGAS": 8.0,
    "NATGASMINI": 8.0,
    "GOLD": 5.0,
    "GOLDM": 5.0,
    "SILVER": 6.0,
    "SILVERM": 6.0,
    "COPPER": 6.0,
}

# Slippage warning threshold (% of fill price) for audit log auto-promotion
MAX_ACCEPTABLE_SLIPPAGE_PCT = {
    "NIFTY": 1.5,
    "BANKNIFTY": 1.5,
    "FINNIFTY": 1.5,
    "MIDCPNIFTY": 2.0,
    "SENSEX": 1.5,
    "BANKEX": 1.5,
    "CRUDEOIL": 2.0,
    "CRUDEOILM": 2.0,
    "CRUDEOIL_NSE": 2.5,
    "CRUDEOILM_NSE": 2.5,
    "NATURALGAS": 2.5,
    "NATGASMINI": 2.5,
    "GOLD": 1.5,
    "GOLDM": 1.5,
    "SILVER": 2.0,
    "SILVERM": 2.0,
    "COPPER": 2.0,
}

# Max age (ms) for a signal-time LTP quote before marking shadow benchmark as stale
MAX_QUOTE_AGE_MS = {
    "NIFTY": 1500,
    "BANKNIFTY": 1500,
    "FINNIFTY": 1500,
    "MIDCPNIFTY": 2000,
    "SENSEX": 1500,
    "BANKEX": 1500,
    "CRUDEOIL": 2500,
    "CRUDEOILM": 2500,
    "CRUDEOIL_NSE": 3500,
    "CRUDEOILM_NSE": 3500,
    "NATURALGAS": 2500,
    "NATGASMINI": 2500,
    "GOLD": 3500,
    "GOLDM": 3500,
    "SILVER": 3000,
    "SILVERM": 3000,
    "COPPER": 3500,
}

# Debounce (ms) before firing a software fallback exit when a resting broker OCO order is active
OCO_RACE_DEBOUNCE_MS = {
    "NIFTY": 250,
    "BANKNIFTY": 250,
    "FINNIFTY": 260,
    "MIDCPNIFTY": 260,
    "SENSEX": 260,
    "BANKEX": 260,
    "CRUDEOIL": 280,
    "CRUDEOILM": 280,
    "CRUDEOIL_NSE": 350,
    "CRUDEOILM_NSE": 350,
    "NATURALGAS": 300,
    "NATGASMINI": 300,
    "GOLD": 350,
    "GOLDM": 350,
    "SILVER": 320,
    "SILVERM": 320,
    "COPPER": 350,
}

# Single-tick outlier jump threshold (% jump vs last known valid LTP/entry)
# Any jump exceeding this requires consecutive-tick confirmation before software SL/Target exit
# (prevents freak spikes like NIFTY 25850 CE ₹76.10 -> ₹133.80 in 109ms triggering false exits).
MAX_SINGLE_TICK_JUMP_PCT = {
    "NIFTY": 20.0,
    "BANKNIFTY": 20.0,
    "FINNIFTY": 20.0,
    "MIDCPNIFTY": 22.0,
    "SENSEX": 20.0,
    "BANKEX": 20.0,
    "CRUDEOIL": 15.0,
    "CRUDEOILM": 15.0,
    "CRUDEOIL_NSE": 12.0,
    "CRUDEOILM_NSE": 12.0,
    "NATURALGAS": 15.0,
    "NATGASMINI": 15.0,
    "GOLD": 12.0,
    "GOLDM": 12.0,
    "SILVER": 12.0,
    "SILVERM": 12.0,
    "COPPER": 12.0,
}

_UNDERLYING_ALIASES = {
    "NATGAS": "NATURALGAS",
    "NATURAL_GAS": "NATURALGAS",
    "CRUDE": "CRUDEOIL",
    "CRUDE_MINI": "CRUDEOILM",
    "CRUDEMINI": "CRUDEOILM",
    "CRUDE_NSE": "CRUDEOIL_NSE",
    "CRUDEOILNSE": "CRUDEOIL_NSE",
    "CRUDEMINI_NSE": "CRUDEOILM_NSE",
    "CRUDEOILMNSE": "CRUDEOILM_NSE",
    "GOLDMINI": "GOLDM",
    "SILVERMINI": "SILVERM",
}


def normalize_underlying_key(underlying: str) -> str:
    """Normalize any commodity/index alias to its canonical config.py key."""
    raw = str(underlying or "NIFTY").strip().upper().replace(" ", "")
    if raw in BENCHMARK_DEVIATION_LIMITS_PCT:
        return raw
    if raw in _UNDERLYING_ALIASES:
        return _UNDERLYING_ALIASES[raw]
    # Try longest-first prefix match (so CRUDEOILM_NSE matches before CRUDEOIL)
    for k in sorted(BENCHMARK_DEVIATION_LIMITS_PCT.keys(), key=len, reverse=True):
        if raw.startswith(k):
            return k
    return "NIFTY"


def get_max_benchmark_deviation_pct(underlying: str) -> float:
    return float(BENCHMARK_DEVIATION_LIMITS_PCT.get(normalize_underlying_key(underlying), 8.0))


def get_max_acceptable_slippage_pct(underlying: str) -> float:
    return float(MAX_ACCEPTABLE_SLIPPAGE_PCT.get(normalize_underlying_key(underlying), 2.0))


def get_max_quote_age_ms(underlying: str) -> int:
    return int(MAX_QUOTE_AGE_MS.get(normalize_underlying_key(underlying), 2500))


def get_oco_race_debounce_ms(underlying: str) -> int:
    return int(OCO_RACE_DEBOUNCE_MS.get(normalize_underlying_key(underlying), 250))


def get_max_single_tick_jump_pct(underlying: str) -> float:
    return float(MAX_SINGLE_TICK_JUMP_PCT.get(normalize_underlying_key(underlying), 15.0))


def canonical_symbol_underlying(symbol: str, exchange_segment: str = "") -> str:
    """
    Extract canonical underlying key from a broker trading symbol + segment without substring collisions
    (e.g. CRUDEOILM vs CRUDEOIL, GOLDM vs GOLD, SILVERM vs SILVER, NATGASMINI vs NATURALGAS,
    and NSE_COM CRUDEOIL/CRUDEOILM -> CRUDEOIL_NSE / CRUDEOILM_NSE).
    """
    s = str(symbol or "").strip().upper().replace(" ", "")
    seg = str(exchange_segment or "").strip().lower()
    is_nse_com = ("nse_com" in seg) or ("_nse" in s) or s.endswith("NSE")
    if is_nse_com:
        if "CRUDEOILM" in s or "CRUDEMINI" in s:
            return "CRUDEOILM_NSE"
        if "CRUDEOIL" in s or "CRUDE" in s:
            return "CRUDEOIL_NSE"
    for cand in (
        "NATGASMINI", "NATURALGAS", "CRUDEOILM", "CRUDEOIL",
        "SILVERM", "SILVER", "GOLDM", "GOLD", "COPPER",
        "MIDCPNIFTY", "BANKNIFTY", "FINNIFTY", "BANKEX", "SENSEX", "NIFTY",
    ):
        if s.startswith(cand) or cand in s:
            return cand
    return normalize_underlying_key(s)


def normalize_kotak_order_time(time_str: str, underlying: str = "NIFTY") -> str:
    """
    Normalize Kotak Neo 'Closed orders.csv' 12-hour timestamps without AM/PM (e.g. '7:13:59' -> '19:13:59').
    For MCX commodities (trading 09:00-23:55 IST), hours 1..8 are afternoon/evening (+12h).
    For NSE equities (09:15-15:30 IST), hours 1..3 are afternoon (+12h).
    """
    raw = str(time_str or "").strip()
    if not raw:
        return ""
    # Strip date prefix if present
    time_part = raw.split()[-1] if " " in raw else raw
    parts = time_part.split(":")
    if len(parts) != 3:
        return raw
    try:
        hh, mm, ss = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return raw
    key = normalize_underlying_key(underlying)
    is_mcx_or_com = key in (
        "CRUDEOIL", "CRUDEOILM", "CRUDEOIL_NSE", "CRUDEOILM_NSE",
        "NATURALGAS", "NATGASMINI", "GOLD", "GOLDM", "SILVER", "SILVERM", "COPPER",
    )
    if is_mcx_or_com and 1 <= hh <= 8:
        hh += 12
    elif not is_mcx_or_com and 1 <= hh <= 3:
        hh += 12
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


def get_mcx_close_hm(dt=None) -> tuple:
    """
    Return MCX non-agri commodity close (hour, minute) in IST.
    During US Daylight Saving Time (2nd Sunday of March to 1st Sunday of November), MCX closes at 23:30 IST.
    During US Standard Time (November to March), MCX closes at 23:55 IST.
    """
    import datetime as _dt
    if dt is None:
        dt = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=5, minutes=30)))
    y, m, d = dt.year, dt.month, dt.day
    # 2nd Sunday of March
    mar1_wd = _dt.date(y, 3, 1).weekday()  # Mon=0 .. Sun=6
    dst_start_day = 1 + ((6 - mar1_wd) % 7) + 7
    # 1st Sunday of November
    nov1_wd = _dt.date(y, 11, 1).weekday()
    dst_end_day = 1 + ((6 - nov1_wd) % 7)
    cur_date = _dt.date(y, m, d)
    if _dt.date(y, 3, dst_start_day) <= cur_date < _dt.date(y, 11, dst_end_day):
        return (23, 30)
    return (23, 55)


# Official Indian Exchange Market Holidays (YYYY-MM-DD -> Holiday Name)
# Covers full-day closures for NSE/BSE and MCX, plus optional override file data/market_holidays.json.
NSE_BSE_HOLIDAYS = {
    # 2025
    "2025-02-26": "Mahashivratri",
    "2025-03-14": "Holi",
    "2025-03-31": "Id-Ul-Fitr (Ramzan Id)",
    "2025-04-10": "Shri Mahavir Jayanti",
    "2025-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2025-04-18": "Good Friday",
    "2025-05-01": "Maharashtra Day",
    "2025-08-15": "Independence Day",
    "2025-08-27": "Ganesh Chaturthi",
    "2025-10-02": "Mahatma Gandhi Jayanti / Dussehra",
    "2025-10-21": "Diwali Laxmi Pujan (Muhurat Session Only)",
    "2025-10-22": "Diwali Balipratipada",
    "2025-11-05": "Prakash Gurpurb Sri Guru Nanak Dev",
    "2025-12-25": "Christmas",
    # 2026
    "2026-01-15": "Municipal Corporation Election (Maharashtra)",
    "2026-01-26": "Republic Day",
    "2026-03-03": "Holi",
    "2026-03-26": "Shri Ram Navami",
    "2026-03-31": "Shri Mahavir Jayanti",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-05-28": "Bakri Id",
    "2026-06-26": "Muharram",
    "2026-09-14": "Ganesh Chaturthi",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-11-10": "Diwali Balipratipada",
    "2026-11-24": "Prakash Gurpurb Sri Guru Nanak Dev",
    "2026-12-25": "Christmas",
    # 2027 (fixed national/major exchange holidays; extend via data/market_holidays.json)
    "2027-01-26": "Republic Day",
    "2027-03-26": "Good Friday",
    "2027-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2027-05-01": "Maharashtra Day",
    "2027-08-15": "Independence Day",
    "2027-10-02": "Mahatma Gandhi Jayanti",
    "2027-12-25": "Christmas",
}

# MCX full-day holidays (MCX stays open for evening session on some morning-only equity holidays)
MCX_FULL_DAY_HOLIDAYS = {
    "2025-02-26": "Mahashivratri",
    "2025-03-31": "Id-Ul-Fitr (Ramzan Id)",
    "2025-04-18": "Good Friday",
    "2025-08-15": "Independence Day",
    "2025-10-02": "Mahatma Gandhi Jayanti / Dussehra",
    "2025-12-25": "Christmas",
    "2026-01-26": "Republic Day",
    "2026-04-03": "Good Friday",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-12-25": "Christmas",
    "2027-01-26": "Republic Day",
    "2027-03-26": "Good Friday",
    "2027-08-15": "Independence Day",
    "2027-10-02": "Mahatma Gandhi Jayanti",
    "2027-12-25": "Christmas",
}

# MCX morning-closed holidays (evening session 17:00 - 23:30/23:55 IST is open)
MCX_MORNING_ONLY_HOLIDAYS = {
    "2026-03-03": "Holi (MCX Morning Closed, Evening Open)",
    "2026-03-26": "Shri Ram Navami (MCX Morning Closed, Evening Open)",
    "2026-03-31": "Shri Mahavir Jayanti (MCX Morning Closed, Evening Open)",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti (MCX Morning Closed, Evening Open)",
    "2026-05-01": "Maharashtra Day (MCX Morning Closed, Evening Open)",
    "2026-05-28": "Bakri Id (MCX Morning Closed, Evening Open)",
    "2026-06-26": "Muharram (MCX Morning Closed, Evening Open)",
    "2026-09-14": "Ganesh Chaturthi (MCX Morning Closed, Evening Open)",
    "2026-10-20": "Dussehra (MCX Morning Closed, Evening Open)",
    "2026-11-10": "Diwali Balipratipada (MCX Morning Closed, Evening Open)",
    "2026-11-24": "Guru Nanak Jayanti (MCX Morning Closed, Evening Open)",
}

MARKET_HOLIDAYS_FILE = DATA_DIR / "market_holidays.json"
_CUSTOM_HOLIDAYS_CACHE = {"mtime": 0.0, "data": {}}
_HOLIDAY_RESULT_CACHE: dict = {}


def _load_custom_market_holidays() -> dict:
    """Optionally load extra/overridden exchange holidays from data/market_holidays.json."""
    global _CUSTOM_HOLIDAYS_CACHE
    try:
        if MARKET_HOLIDAYS_FILE.exists():
            mt = MARKET_HOLIDAYS_FILE.stat().st_mtime
            if mt != _CUSTOM_HOLIDAYS_CACHE["mtime"]:
                with open(MARKET_HOLIDAYS_FILE, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    _CUSTOM_HOLIDAYS_CACHE = {"mtime": mt, "data": d}
                    _HOLIDAY_RESULT_CACHE.clear()
        return _CUSTOM_HOLIDAYS_CACHE["data"]
    except Exception:
        return {}


def get_market_holiday_name(dt=None, underlying: str = "NIFTY") -> str:
    """
    Return the exchange holiday name if the market for `underlying` is closed at `dt` (IST),
    or "" if the exchange session is open/normal.
    Respects weekend closures (Saturday/Sunday) and MCX morning-only vs full-day holidays.
    """
    import datetime as _dt
    if dt is None:
        dt = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=5, minutes=30)))
    date_s = dt.strftime("%Y-%m-%d")
    wd = dt.weekday()  # Mon=0 .. Sun=6
    if wd >= 5:
        return "Weekend (Exchange Closed)"

    key = normalize_underlying_key(underlying)
    is_morn = dt.hour < 17
    cache_key = (date_s, key, is_morn)
    if cache_key in _HOLIDAY_RESULT_CACHE and not MARKET_HOLIDAYS_FILE.exists():
        return _HOLIDAY_RESULT_CACHE[cache_key]

    is_mcx = key in (
        "CRUDEOIL", "CRUDEOILM", "NATURALGAS", "NATGASMINI",
        "GOLD", "GOLDM", "SILVER", "SILVERM", "COPPER",
    )
    is_nse_com = key in ("CRUDEOIL_NSE", "CRUDEOILM_NSE")
    custom = _load_custom_market_holidays()

    res = ""
    if is_mcx:
        custom_mcx = custom.get("mcx_full") if isinstance(custom.get("mcx_full"), dict) else {}
        if date_s in custom_mcx:
            res = str(custom_mcx[date_s])
        elif date_s in MCX_FULL_DAY_HOLIDAYS:
            res = MCX_FULL_DAY_HOLIDAYS[date_s]
        else:
            custom_mcx_morn = custom.get("mcx_morning") if isinstance(custom.get("mcx_morning"), dict) else {}
            morn_name = custom_mcx_morn.get(date_s) or MCX_MORNING_ONLY_HOLIDAYS.get(date_s)
            if morn_name and is_morn:
                res = str(morn_name)
    else:
        # NSE / BSE / NSE_COM
        custom_nse = custom.get("nse_bse") if isinstance(custom.get("nse_bse"), dict) else {}
        if date_s in custom_nse:
            res = str(custom_nse[date_s])
        elif date_s in NSE_BSE_HOLIDAYS:
            res = NSE_BSE_HOLIDAYS[date_s]
        elif is_nse_com and date_s in MCX_FULL_DAY_HOLIDAYS:
            res = MCX_FULL_DAY_HOLIDAYS[date_s]

    if len(_HOLIDAY_RESULT_CACHE) > 256:
        _HOLIDAY_RESULT_CACHE.clear()
    _HOLIDAY_RESULT_CACHE[cache_key] = res
    return res


def is_market_holiday(dt=None, underlying: str = "NIFTY") -> bool:
    """Return True if the exchange for `underlying` is closed due to a market holiday or weekend."""
    return bool(get_market_holiday_name(dt=dt, underlying=underlying))


def get_kotak_credentials() -> dict:
    """Retrieve Kotak Neo credentials from file or environment variables."""
    creds = {
        "consumer_key": os.environ.get("KOTAK_CONSUMER_KEY", ""),
        "consumer_secret": os.environ.get("KOTAK_CONSUMER_SECRET", ""),
        "mobile_number": os.environ.get("KOTAK_MOBILE_NUMBER", ""),
        "ucc": os.environ.get("KOTAK_UCC", ""),
        "mpin": os.environ.get("KOTAK_MPIN", ""),
        "totp_key": os.environ.get("KOTAK_TOTP_KEY", ""),
        "environment": os.environ.get("KOTAK_ENV", "prod")
    }
    if KOTAK_CREDENTIALS_FILE.exists():
        try:
            with open(KOTAK_CREDENTIALS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                if isinstance(saved, dict):
                    for k, v in saved.items():
                        if v and not creds.get(k):
                            creds[k] = v
                        elif v:
                            creds[k] = v
        except Exception:
            pass
    return creds


def save_kotak_credentials(creds: dict) -> bool:
    """Persist updated Kotak Neo credentials."""
    try:
        current = get_kotak_credentials()
        current.update(creds)
        with open(KOTAK_CREDENTIALS_FILE, "w", encoding="utf-8") as f:
            json.dump(current, f, indent=2)
        return True
    except Exception:
        return False
