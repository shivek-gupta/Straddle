/**
 * Comprehensive Hover Help Dot (?) System for Straddle Pro Algo Builder.
 * Attaches a uniform (?) badge to every single option, toggle, input, and table column,
 * displaying a detailed explanation and concrete trading example on hover/focus.
 */
(function () {
    "use strict";

    const ALGO_TOOLTIPS = {
        // ==================== SECTION 0: STRATEGY HEADER BAR ====================
        "cfgStrategyName": {
            title: "Algo / Strategy Name",
            desc: "Unique display name for this strategy in the Algos list, live logs, orderbook attribution, and Telegram alerts.",
            example: "Name it 'NIFTY 09:16 Straddle 20%' so you can instantly distinguish it from 'SENSEX Expiry Strangle'."
        },
        "cfgStrategyUnderlying": {
            title: "Strategy Underlying Index / Commodity",
            desc: "Default underlying market (NSE/BSE Index or MCX Commodity) for this strategy's legs, spot feed, and margin calibration.",
            example: "Choose 'NIFTY 50' for NSE weekly options or 'CRUDE OIL' for MCX evening sessions."
        },
        "cfgStrategyExecutionMode": {
            title: "Execution Mode (Live Broker / Paper Trading)",
            desc: "Selects whether this strategy dispatches real orders to Kotak Neo Live or simulates fills internally using live market quotes.",
            example: "Test a new configuration in 'Paper Trading' for 1 day, then switch to 'Kotak Neo Live' with one click."
        },
        "cfgStrategyShadowPaper": {
            title: "Benchmark Latency (Shadow Paper Tracking)",
            desc: "When enabled on a Live Broker strategy, runs a synchronized Shadow Paper leg in parallel to measure your exact broker execution latency and slippage.",
            example: "Shows whether your live fill at ₹150.40 had ₹0.40 slippage vs the theoretical ₹150.00 tick at trigger time."
        },

        // ==================== SECTION 1: POSITIONS / LEGS ====================
        "cfgSegment": {
            title: "Segment (Options / Futures)",
            desc: "Selects whether this strategy trades Option contracts (CE/PE) or Futures contracts for the chosen underlying.",
            example: "Choose 'Options' for a NIFTY 9:20 Short Straddle, or 'Futures' for a directional NIFTY/CRUDEOIL futures breakout."
        },
        "mult_mode": {
            title: "Multiplier Mode (Manual / Auto)",
            desc: "Manual multiplies each leg's lots by a fixed number. Auto dynamically calculates the maximum safe lots from your available broker margin and Cushion Margin/Lot.",
            example: "If Available Margin is ₹3,00,000 and Margin+Cushion per lot is ₹60,000, Auto mode automatically deploys 5 Lots."
        },
        "cfgMultiplier": {
            title: "Lots Multiplier",
            desc: "Global multiplier applied to the 'Lots' count of every leg in this strategy. Scales position size without editing individual rows.",
            example: "If CE = 2 lots and PE = 2 lots, setting Multiplier = 3 executes 6 lots CE and 6 lots PE."
        },
        "cfgCushionMargin": {
            title: "Cushion Margin / Lot (₹)",
            desc: "Extra safety buffer per lot added on top of broker span+exposure margin when Auto Multiplier is active, protecting against intraday MTM/VIX margin spikes.",
            example: "If broker margin is ₹45,000/lot and Cushion = ₹15,000, Auto mode reserves ₹60,000 per lot."
        },
        "cfgBulkEdit": {
            title: "Bulk Edit",
            desc: "One-click batch action to update Target, Stoploss, Broker/Self placement, Lots, Expiry, Product, or Dynamic Hedge across all legs simultaneously.",
            example: "Select 'Set Both Target & SL to With Broker' to switch all 4 legs to broker-side OCO orders at once."
        },
        "th_side": {
            title: "Side (BUY / SELL)",
            desc: "Direction of the leg. SELL collects option premium (benefits from theta decay/sideways market); BUY pays premium (used for directional trades or margin hedges).",
            example: "Short Straddle uses SELL CE + SELL PE. Iron Condor adds OTM BUY CE + BUY PE."
        },
        "th_prod": {
            title: "Product Type (NRML / MIS)",
            desc: "NRML allows overnight positional carry-forward until expiry. MIS is Intraday-only and auto-squares off before market close.",
            example: "Use MIS for 09:20–15:20 intraday straddles; use NRML for multi-day positional strangles."
        },
        "th_strike": {
            title: "Strike Selection",
            desc: "Determines how the strike price is picked at entry: ATM, ITM/OTM offsets (e.g., OTM 200), Closest Premium (e.g., ~₹100), or Straddle Width.",
            example: "With NIFTY Spot at 25,840, ATM selects 25850; OTM +200 selects 26050 CE / 25650 PE."
        },
        "th_type": {
            title: "Option Type (CE / PE)",
            desc: "CE (Call Option) profits when underlying rises (for BUY) or stays below strike (for SELL). PE (Put Option) profits when underlying falls (for BUY) or stays above strike (for SELL).",
            example: "Selling 25850 CE + 25850 PE creates a delta-neutral ATM Straddle."
        },
        "th_lots": {
            title: "Lots (Per Leg)",
            desc: "Base number of lots for this specific leg before the global Lots Multiplier is applied.",
            example: "For NIFTY (65 qty/lot), Lots = 2 with Multiplier = 1 trades 130 quantity."
        },
        "th_hedge": {
            title: "Dynamic Associated Hedge",
            desc: "Automatically buys a deep OTM option before placing this SELL leg to slash exchange margin by ~60–70% and cap tail-risk.",
            example: "Selling 25850 CE with a +500 OTM Hedge automatically buys 26350 CE first, reducing margin from ~₹1.4L to ~₹45K."
        },
        "th_target": {
            title: "Leg Target",
            desc: "Profit target for this individual leg, configurable in Percentage (%), Points (Pts), or None, and executed With Broker (Limit) or With Self.",
            example: "SELL CE at ₹180 with Target 50% exits when CE drops to ₹90."
        },
        "th_tgt_reexec": {
            title: "Target Re-Execution (Re-Entry / Re-Cost)",
            desc: "Controls how many times and how this leg re-enters after hitting its Target: RE-ENTRY (new ATM strike), RE-COST (same strike at original entry price), or RE-EXECUTE.",
            example: "TGT Re-Exec = RE-ENTRY (6) re-enters a fresh ATM leg up to 6 times whenever Target is hit."
        },
        "th_sl": {
            title: "Leg Stoploss (SL)",
            desc: "Maximum loss threshold for this individual leg in Percentage (%), Points (Pts), or None, placed either With Broker (SL-L) or With Self.",
            example: "SELL CE at ₹180 with SL 30% exits if CE rises to ₹234."
        },
        "th_tsl": {
            title: "Trailing Stoploss (TSL)",
            desc: "Automatically ratchets the leg's Stoploss favorably as price moves in your direction by every X% or X pts.",
            example: "SELL at ₹200 (SL ₹260) with TSL '10% / 10%': when price drops to ₹180, SL trails down from ₹260 to ₹240."
        },
        "th_sl_reexec": {
            title: "SL Re-Execution (Re-Entry / Re-Cost)",
            desc: "Controls how many times and how this leg re-enters after hitting its Stoploss: RE-ENTRY (new ATM strike), RE-COST (re-enters same strike at entry price), or RE-EXECUTE.",
            example: "SL Re-Exec = RE-COST (1) waits for the stopped-out strike to return to your original entry price and re-enters once."
        },
        "th_action": {
            title: "Leg Exit Action",
            desc: "Defines what happens to the rest of the strategy when this leg hits its SL/Target: 'Square off leg' (only this leg exits) or 'Square off all' (exits entire strategy).",
            example: "Set 'Square off all' on a protective leg if you want the whole straddle to close when one side breaches."
        },
        "th_underlying": {
            title: "Underlying Index / Commodity",
            desc: "The market instrument for this leg (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX, BANKEX, or MCX commodities).",
            example: "Select NIFTY for NSE weekly index options or SENSEX for BSE Friday/Tuesday options."
        },
        "th_expiry": {
            title: "Contract Expiry",
            desc: "Selects which expiry series to trade: Weekly (current week), Next Weekly (upcoming week), or Monthly.",
            example: "On expiry day afternoon, switch to 'Next Weekly' to avoid high gamma spikes."
        },

        // ==================== SECTION 2: TIMINGS, UNDERLYING & TOGGLES ====================
        "cfgToggleMoveSlToCost": {
            title: "Move SL to Cost (Pair SL)",
            desc: "When one leg hits Stoploss or Target and finishes, the opposing open leg's Stoploss is automatically moved to its entry cost price for risk-free riding.",
            example: "CE & PE sold at ₹150 each. If CE hits SL, PE's SL automatically shifts from ₹200 to ₹150 (breakeven)."
        },
        "cfgToggleWaitAndTrade": {
            title: "Wait & Trade (Momentum Entry)",
            desc: "Delays initial entry until option premium or underlying moves by a configured percentage/points from the start-time reference, avoiding premature entries.",
            example: "Wait for CE premium at 09:20 (₹180) to drop 5% (to ₹171) before selling."
        },
        "cfgToggleReEntry": {
            title: "Master Re-Entry / Re-Execute Toggle",
            desc: "Master switch enabling or disabling all leg-level Re-Entry, Re-Cost, and Re-Execute cycles across the entire strategy.",
            example: "Turn OFF mid-day to stop all further re-entries while keeping existing open legs protected."
        },
        "cfgToggleRangeBreakout": {
            title: "Range Breakout (ORB)",
            desc: "Opening Range Breakout: monitors the high/low range of the opening window before triggering entries only when price breaks out of that range.",
            example: "Tracks 09:15–09:30 high/low and enters only when NIFTY breaks above the 15-min high or below the 15-min low."
        },
        "cfgToggleDynamicHedges": {
            title: "Dynamic Associated Hedges (Margin Saver)",
            desc: "Automatically buys deep OTM protective options before SELL legs and dynamically rolls/exits them with parent legs to save ~60–70% margin.",
            example: "On a 10-lot NIFTY straddle, margin drops from ~₹14L to ~₹4.5L while protecting against gap/spike risk."
        },
        "grp_underlying_src": {
            title: "Underlying Price Source (Spot / Futures / Synthetic)",
            desc: "Chooses the reference price used to determine ATM strike: Spot (Cash Index), Futures (Near-Month Future), or Synthetic Futures (Strike + CE - PE).",
            example: "If NIFTY Spot is 25,820 and Futures is 25,880, 'Spot' picks 25800 ATM while 'Futures' picks 25900 ATM."
        },
        "grp_trade_type": {
            title: "Trade Type (Intraday / Positional)",
            desc: "Intraday auto-squares off all positions at End Time with zero overnight risk. Positional keeps positions open across days until SL, Target, or Expiry.",
            example: "Use Intraday for 09:20–15:25 daily straddles; use Positional for multi-day Iron Condors."
        },
        "grp_active_days": {
            title: "Active Schedule Days",
            desc: "Selects which weekdays (Mon–Fri) the algo is permitted to automatically start and execute.",
            example: "Enable only Tuesday & Thursday if you want this strategy to run exclusively on NIFTY/SENSEX expiry days."
        },
        "cfgStartTime": {
            title: "Start Time (HH:MM:SS)",
            desc: "Exact IST time when the strategy wakes up and evaluates entry conditions (or punches orders immediately).",
            example: "Set 09:20:00 to avoid opening 5-minute volatility and enter right at 9:20 AM."
        },
        "cfgEndTime": {
            title: "End Time (HH:MM:SS)",
            desc: "Exact IST auto square-off time for Intraday strategies. All open main legs and hedges are squared off cleanly.",
            example: "Set 15:25:00 (or 15:29:50) to exit before broker RMS auto-square-off penalties."
        },
        "cfgNoReEntryAfterTime": {
            title: "No Re-Entry After Cutoff",
            desc: "Optional cutoff time after which no new re-entries or re-executions are triggered, while existing open positions continue to be managed until End Time.",
            example: "Set 14:45:00 so a leg stopped out at 14:50 does not open a fresh trade in the final 35 minutes."
        },

        // ==================== SECTION 3: MTM TARGET & STOPLOSS ====================
        "grp_mtm_calc_mode": {
            title: "MTM Calculation Mode (Overall / Per Lot)",
            desc: "Overall applies your MTM Target & SL ₹ values to the entire strategy basket. Per Lot multiplies your ₹ values by total active lots.",
            example: "With Per Lot = ₹1,500 SL and 4 lots traded, total strategy MTM SL automatically scales to -₹6,000."
        },
        "cfgMtmTargetType": {
            title: "MTM Trailing / Target Type",
            desc: "Selects how overall strategy profit is booked or trailed: Lock & Trail (locks profit at threshold then trails), Lock Profit, Trail Profit, Fixed Target (₹ or %), or None.",
            example: "Choose 'Lock and Trail' to secure ₹8,000 once profit hits ₹10,000, and trail higher as profit grows."
        },
        "cfgMtmTargetReach": {
            title: "If Profit Reaches (Activation Threshold)",
            desc: "The MTM profit level (in ₹) that must be reached before Lock Profit or Lock & Trail activates.",
            example: "If set to ₹10,000, profit locking activates only after strategy MTM touches +₹10,000."
        },
        "cfgMtmTargetLock": {
            title: "Lock Profit (Minimum Guaranteed Floor)",
            desc: "Once 'If profit reaches' is hit, this becomes your minimum locked profit floor. If MTM falls back to this level, all positions square off.",
            example: "If profit reaches ₹10,000 and Lock Profit = ₹7,000, a pullback to ₹7,000 exits all legs with +₹7,000 locked."
        },
        "cfgMtmTargetTrailStep": {
            title: "For Every Increase in Profit By (Trail Step)",
            desc: "Each time MTM rises by this increment above the activation threshold, the locked profit floor steps up.",
            example: "Step = ₹2,000, Trail = ₹1,500: when profit rises from ₹10,000 to ₹12,000, locked profit rises from ₹7,000 to ₹8,500."
        },
        "cfgMtmTargetTrailVal": {
            title: "Trail Profit By (Step-Up Amount)",
            desc: "The amount (in ₹) added to your locked profit floor each time MTM advances by one Trail Step.",
            example: "With Step = ₹2,000 and Trail = ₹1,500, you retain 75% of every new profit surge."
        },
        "cfgMtmTargetValue": {
            title: "Fixed Target Value (₹ / %)",
            desc: "Exact MTM profit amount (₹) or percentage (%) at which all open positions immediately square off.",
            example: "Fixed Target = ₹15,000 exits the entire strategy the instant combined MTM reaches +₹15,000."
        },
        "cfgMtmTargetReEntry": {
            title: "MTM Target Re-Entry",
            desc: "Determines whether the whole strategy restarts (RE-ENTRY / RE-EXECUTE) after booking an MTM Target, or stops for the day (None).",
            example: "Set 'None' to bank the day's profit and stop; set 'RE ENTRY' to start a fresh cycle."
        },
        "cfgMtmTargetAction": {
            title: "MTM Target Action",
            desc: "Action taken when MTM Target or Trailing floor is hit: square off all open positions, or square off and permanently terminate the algo.",
            example: "Use 'Square off all positions & terminate algo' if you want no further activity after target is booked."
        },
        "cfgMtmSlType": {
            title: "MTM Fixed Stoploss Type",
            desc: "Sets a hard strategy-wide maximum loss limit in Fixed Amount (₹), Fixed Percentage (%), or None.",
            example: "Fixed Amount = -₹5,000 caps your worst-case daily loss across all legs combined."
        },
        "cfgMtmSlValue": {
            title: "MTM Stoploss Value (₹ / %)",
            desc: "The maximum loss threshold (e.g., -5000 for ₹5,000 loss). When combined MTM drops to or below this value, all positions exit.",
            example: "If CE + PE combined MTM hits -₹5,000, the engine immediately squares off all legs."
        },
        "cfgMtmSlAction": {
            title: "MTM Stoploss Action",
            desc: "Action triggered when MTM Stoploss is breached: square off all positions, or square off and terminate the strategy.",
            example: "Select 'Square off all positions & terminate algo' to prevent any re-entries after a max-loss day."
        },

        // ==================== SECTION 4: PREMIUM MATCHING & RANGE ====================
        "radPremNone": {
            title: "No Premium Matching (Immediate Entry)",
            desc: "Standard strike selection. Executes immediately at Start Time without waiting for CE/PE premiums to match any difference or range.",
            example: "At 09:20:00, immediately sells ATM CE (₹180) and ATM PE (₹165) regardless of the ₹15 difference."
        },
        "radPremMaxDiff": {
            title: "Match Premiums with Maximum Difference",
            desc: "Waits or selects strikes such that |CE LTP - PE LTP| is less than or equal to your threshold (in Points or %).",
            example: "With Max Diff = ₹10, if 25850 CE = ₹185 and 25850 PE = ₹168 (diff ₹17), entry waits until |CE - PE| ≤ ₹10."
        },
        "radPremCloseTo": {
            title: "Premium Close To Target",
            desc: "Selects or waits for CE & PE strikes whose premiums are closest to your target rupee value (±10%).",
            example: "Target = ₹100 automatically picks the OTM CE and PE strikes trading nearest to ₹100."
        },
        "radPremRange": {
            title: "Premium Range (Min to Max)",
            desc: "Ensures both CE and PE leg premiums lie strictly within [Min ₹, Max ₹] before entry is allowed.",
            example: "Range 80 TO 150 enters only when both CE and PE premiums are between ₹80 and ₹150."
        },
        "cfgToggleCombinedPrem": {
            title: "Combined Premium Filter (Sum of Legs)",
            desc: "Adds a condition on (CE LTP + PE LTP) being Lower than (≤) or Higher than (≥) your ₹ threshold before entry.",
            example: "Lower than ₹250 ensures you only enter the straddle when combined CE+PE premium is ≤ ₹250."
        },
        "cfgPremFrequency": {
            title: "Condition Matching Frequency",
            desc: "How frequently live quotes are evaluated against your premium matching rules: Continuous (<10ms LTP), 1 sec, or 5 sec (filters wicks).",
            example: "Use '1 sec' or '5 sec' to avoid triggering on a 50ms illiquid tick spike."
        },

        // ==================== SECTION 5: EXECUTION ORDER PARAMETERS ====================
        "cfgEntryOrderType": {
            title: "Entry Order Type",
            desc: "Limit (L) / SL-L sends limit orders with your configured buffer for slippage control. Market (MKT) converts to ultra-tight Marketable Limit for instant fills on Kotak Neo.",
            example: "LTP = ₹100 with 5% buffer places a SELL Limit at ₹95.00 so it fills immediately up to ₹95."
        },
        "cfgHedgeOrderType": {
            title: "Hedge Order Type (Margin Saver)",
            desc: "Marketable Limit uses a smart ask-crossing buffer so buy hedges fill instantaneously (<25ms) before SELL legs fire, avoiding naked margin rejection.",
            example: "Buy hedge LTP ₹5.50 places Limit @ ₹6.00 to guarantee immediate fill before selling the main leg."
        },
        "cfgEntryBufferType": {
            title: "Entry Buffer Type (Percentage / Points)",
            desc: "Unit used to calculate the limit-price protection buffer for entry orders: Percentage (%) of LTP or fixed Points (₹).",
            example: "Points = 2 on a ₹150 option sets SELL limit at ₹148 and BUY limit at ₹152."
        },
        "cfgEntryBufferVal": {
            title: "Entry Buffer Value",
            desc: "Numeric buffer added to BUY limits or subtracted from SELL limits so orders fill immediately while protecting against freak spikes.",
            example: "With 5% buffer on ₹200 SELL, limit order is sent at ₹190.00."
        },
        "cfgEntryMarketTimeoutSec": {
            title: "Entry Unfilled -> Market Timeout (secs)",
            desc: "If a Limit entry order remains unfilled on the exchange for N seconds, automatically converts/re-places it as a Marketable order. Set 0 to disable.",
            example: "Set 3 secs so an unfilled limit order automatically chases and fills after 3 seconds."
        },
        "cfgEntryDelaySide": {
            title: "Entry Delay Side (Hedge Sequencing)",
            desc: "Controls sequencing between BUY hedge legs and SELL main legs. Always executes BUY hedges first so exchange margin benefit is active before SELL orders punch.",
            example: "'Delay entry of Sell positions' confirms all BUY hedges are FILLED before dispatching SELL legs."
        },
        "cfgEntryDelaySec": {
            title: "Entry Delay By (seconds)",
            desc: "Optional extra wait (in seconds) after BUY hedges fill before punching SELL legs. 0s dispatches immediately upon fill confirmation.",
            example: "Keep 0s for fastest execution; use 1–2s only if your broker RMS takes extra time to credit hedge margin."
        },
        "cfgEntryBidAskAnchor": {
            title: "Anchor SELL/BUY Limit to Live Bid/Ask",
            desc: "Anchors SELL entry limit prices to min(LTP, Best Bid) and BUY entry limit prices to max(LTP, Best Ask) instead of LTP alone. Prevents orders from resting behind a widening spread at market open.",
            example: "At 09:15:01, if PE LTP is ₹190 but Best Bid has already dropped to ₹178, anchoring to Bid ensures your SELL limit crosses ₹178 immediately instead of sitting unfilled at ₹180.50."
        },
        "cfgEntryChaseEnabled": {
            title: "Auto-Chase Unfilled Main Entry Orders",
            desc: "If a main CE/PE entry order rests open on the exchange past the initial wait window, automatically fetches fresh Bid/Ask and modifies the limit price to sweep the book immediately.",
            example: "If 25950 PE SELL rests open for 450 ms, the engine modifies the limit price down to fresh Bid minus buffer so it fills by 09:15:01 instead of waiting 6+ seconds."
        },
        "cfgEntryChaseWaitMs": {
            title: "Wait Before Chase (ms)",
            desc: "Milliseconds to wait for the initial main entry order to fill before triggering the first automatic limit-price modification (150–3000 ms).",
            example: "450 ms gives normal instant fills time to confirm, while catching any resting order within half a second."
        },
        "cfgEntryChaseMaxSteps": {
            title: "Max Chase Modify Attempts",
            desc: "Maximum number of modify_order price steps the engine will attempt on an unfilled main entry order (1–6 attempts).",
            example: "With 3 steps at ~600 ms each, an order actively chases the live Bid/Ask for up to ~2.2 seconds."
        },
        "cfgMktMaxBufferInr": {
            title: "Marketable Limit Max Buffer Cap (₹)",
            desc: "Maximum rupee buffer (₹) applied when converting Market orders (or Marketable Limits) on Kotak Neo, clamped safely inside exchange LPP/circuit limits. Higher values prevent resting orders during 09:15:01 volatility.",
            example: "Default ₹15 lets a ₹200 option use a ~3.5% (₹7) buffer instead of the old ₹3 cap, ensuring instant fills even on fast opening ticks."
        },
        "cfgLegDispatchStaggerMs": {
            title: "Multi-Leg Dispatch Stagger (ms)",
            desc: "Micro-delay in milliseconds between dispatching simultaneous CE and PE legs (0–150 ms) to avoid Kotak Neo RMS concurrency locks while keeping execution sub-second.",
            example: "15 ms (default) fires CE and PE nearly simultaneously while avoiding session lock errors; 0 ms fires both in parallel."
        },
        "cfgPrecisionEntryTrigger": {
            title: "Precision Pre-Scheduled Start Trigger",
            desc: "Arms a dedicated sub-second timer ~5 seconds before Start Time that bypasses the main polling loop and pre-warms auth/TLS ahead of time for exact 09:15:00 execution.",
            example: "Eliminates the ~1.0s startup lag at 09:15:00 so hedges and straddle legs dispatch within milliseconds of market open."
        },
        "cfgEntryStartOffsetMs": {
            title: "Start Time Execution Offset (ms)",
            desc: "Millisecond delay after Start Time (0–2000 ms) before the Precision Trigger fires orders. A small offset lets NSE's first continuous-session bid/ask tick populate.",
            example: "250 ms fires at 09:15:00.250—fast enough to finish all 4 legs by 09:15:01, while avoiding stale 09:08 pre-open quotes at 09:15:00.000."
        },
        "cfgExitOrderType": {
            title: "Exit Order Type",
            desc: "Order type used when squaring off legs on SL, Target, or End Time: Limit (with exit buffer) or Market (Marketable Limit).",
            example: "Use Market or Limit with 0.5–1% buffer on exits to guarantee fast fill during sharp moves."
        },
        "cfgExitBufferType": {
            title: "Exit Buffer Type (Percentage / Points)",
            desc: "Unit (Percentage or Points) for calculating the limit price buffer on exit orders.",
            example: "Percentage 0.5% on a ₹200 BUY-to-close order places Limit at ₹201.00."
        },
        "cfgExitBufferVal": {
            title: "Exit Buffer Value",
            desc: "Buffer magnitude applied to exit Limit orders to ensure immediate execution without excessive slippage.",
            example: "Value = 0.5% on a ₹100 exit sets limit at ₹100.50 (BUY) or ₹99.50 (SELL)."
        },
        "cfgExitMarketTimeoutSec": {
            title: "Exit Unfilled -> Market Timeout (secs)",
            desc: "If a Limit exit order does not fill within N seconds, automatically converts to Marketable Limit to prevent unclosed risk. 0 = disabled.",
            example: "Set 2 secs so any resting exit limit force-closes after 2 seconds."
        },
        "cfgExitDelaySide": {
            title: "Exit Delay Side",
            desc: "Ensures SELL positions are exited before BUY hedge positions during square-off, preventing temporary naked short margin spikes.",
            example: "'Delay exit of Buy positions' closes short CE/PE first, then closes the OTM BUY hedges."
        },
        "cfgExitDelaySec": {
            title: "Exit Delay By (seconds)",
            desc: "Seconds to wait after SELL legs exit before squaring off BUY hedges (when Exit Delay Side is enabled).",
            example: "Set 0–1s for fast square-off, or 3s if you want extra broker RMS settlement buffer."
        },
        "cfgSlOrderPlacement": {
            title: "SL Order Placement (Individual Leg)",
            desc: "'Place in advance' rests the SL-Limit order directly on Kotak Neo/NSE for 0ms exchange trigger. 'Keep with self' monitors LTP in software and sends exit on breach.",
            example: "Choose 'Place in advance' for instant exchange-side protection against sudden spikes."
        },
        "cfgTargetOrderPlacement": {
            title: "Target Order Placement (Individual Leg)",
            desc: "'Place in advance' rests the Target Limit order on the broker OMS (OCO with SL). 'Keep with self' triggers from the platform when LTP hits target.",
            example: "Choose 'Place in advance' to catch fast target wicks directly on the exchange order book."
        },
        "cfgSlPlacementDelaySec": {
            title: "SL Placement Delay (Individual Leg)",
            desc: "Seconds to wait after entry fill before submitting the advance SL/Target orders to the broker.",
            example: "0 secs places SL immediately upon fill; 2 secs waits 2s after entry."
        },
        "cfgMtmSlDelaySec": {
            title: "SL Placement Delay (MTM SL)",
            desc: "Seconds after entry before MTM Stoploss monitoring becomes active, preventing false triggers from initial bid-ask spread noise.",
            example: "Set 3 secs to ignore first-3-second spread widening right at 09:15."
        },

        // ==================== SECTION 6: SL & TARGET PRICE BASIS ====================
        "cfgRefPriceMode": {
            title: "Initial Entry SL/Target Anchor",
            desc: "Independent reference price used to compute SL & Target levels ONLY for the Initial Entry trade(s): Entry Minute Candle Close, Actual Broker Fill, Previous Candle Close (T-1), Entry Candle Open, Specific Time Close, or Spot Close.",
            example: "If algo starts at 09:15:10 with 'Entry Minute Candle Close', SL & Target anchor to the 09:15 candle close (finalized at 09:16:00), NOT 09:16 close."
        },
        "cfgBenchmarkTime": {
            title: "Benchmark Candle Time (HH:MM:SS)",
            desc: "When 'Specific Benchmark Time Candle Close' is selected, specifies the exact 1-minute candle whose close price locks SL & Target.",
            example: "Set 09:16:00 to anchor all SL/Target percentages to the 09:16 1-minute candle close."
        },
        "grp_benchmark_scope": {
            title: "Re-Entry SL/Target Anchor",
            desc: "Independent reference price used to compute SL & Target for all follow-up / re-entry trades (separate from Initial Entry): Exit Minute Candle Close, Re-Entry Minute Candle Open, Actual Broker Fill, Previous 1-Min Close (T-1), Inherit Initial Anchor, or Wait +1 Min for Re-Entry Close.",
            example: "Set Initial Entry to 'Entry Minute Candle Close' (09:15 Close @ 09:16:00) and Re-Entry to 'Exit Minute Candle Close' (exit @ 12:10:14 -> re-entry @ 12:11:00 locks 12:10 Close immediately)."
        },
        "cfgBenchmarkInterimMode": {
            title: "Interim Protection (While Candle Forms)",
            desc: "Defines how your position is protected during the <60 seconds while the initial entry 1-min candle is still forming: Actual Fill, Candle Open, or Wait for Close.",
            example: "'Actual Traded Fill' places an immediate protective SL right after fill, then auto-modifies it to the exact candle close at MM:00."
        },
        "cfgBenchmarkMaxDevPct": {
            title: "Max Candle-vs-Fill Deviation Cap (%)",
            desc: "Safety cap against freak illiquid candle-close spikes. If the 1-min candle close differs from your actual traded fill price by more than X%, the reference price is capped at Fill ± X% (0 = Off, always use exact candle close).",
            example: "You sell at ₹150, but a freak 1-tick wick closes the candle at ₹210 (+40%). With Cap = 10%, reference is capped at ₹165 (₹150 + 10%) instead of ₹210."
        },
        "cfgBenchmarkBrokerAction": {
            title: "Broker Advance Orders Action",
            desc: "Once the benchmark candle closes, chooses whether to Auto-Modify resting broker SL/Target orders in-place (fastest) or Cancel & Re-place.",
            example: "'Auto-Modify' updates the existing Kotak Neo SL-L trigger price in one API call without losing queue priority."
        },

        // ==================== SECTION 7: RE-EXECUTION & MARGIN SAFETY GUARDS ====================
        "cfgReExecuteMethod": {
            title: "Re-Execute Method",
            desc: "Determines when a re-entry order fires after a leg hits SL/Target: Immediate (0ms), Candle Close (:00 of next min), Next Minute Open (:01), or 60s Cooldown.",
            example: "Select 'Candle Close (Stockmock)' to wait for the current 1-minute candle to finish before re-entering."
        },
        "cfgReExecuteOrderDelaySec": {
            title: "Re-Execute Order Delay (secs)",
            desc: "Additional cooldown delay (in seconds) after a leg exits before dispatching its re-entry order.",
            example: "Set 5s to let volatile post-SL price action settle before re-entering."
        },
        "cfgReExecuteTriggerFilter": {
            title: "Trigger Re-Execution On",
            desc: "Filters whether automated re-entry runs on Both SL & Target exits, Stoploss hits only, or Target hits only.",
            example: "Choose 'Stoploss Hits Only' if you want to re-enter stopped legs but keep Target wins banked."
        },
        "cfgMarginExitGraceSec": {
            title: "Margin Error Grace Countdown",
            desc: "Countdown window (in seconds) shown when a broker margin shortfall occurs, giving you time to add funds or manually choose before auto-square-off.",
            example: "15 Seconds Grace lets you cancel auto-exit or square off immediately from the alert banner."
        },
        "cfgReEntryPlacement": {
            title: "Re-Cost / Re-Entry Order Placement",
            desc: "Specifies whether newly re-entered legs place their SL/Target orders in advance with Kotak Neo OMS or track them in platform software.",
            example: "'Place in Advance with Broker' keeps re-entered legs protected by exchange-side SL orders."
        },
        "grp_hedge_preshift": {
            title: "Hedge Pre-Shift & Margin Window",
            desc: "Automatically rolls/shifts the associated OTM hedge 2.5s before a re-entry fires so full margin benefit is unlocked with zero RMS rejection.",
            example: "When spot moves 400 pts and a new strike re-enters, the hedge pre-shifts first so margin stays locked."
        },
        "cfgAutoReleaseMarginReEntry": {
            title: "Auto-Release Margin for Re-Execution",
            desc: "Temporarily cancels opposing legs' resting advance Target/SL orders for a split second during re-entry to free blocked broker margin, then instantly reinstates them.",
            example: "Prevents 'Insufficient Margin' rejections when Kotak Neo blocks extra margin for resting exit orders."
        },
        "cfgAutoHandlingSl": {
            title: "Auto-Handling of Unexpected SL Cancellations",
            desc: "Continuously monitors resting broker SL orders. If cancelled externally or by broker OMS, the platform immediately takes over live SL monitoring.",
            example: "If a resting SL-L order is cancelled in the broker app, the algo watches LTP and market-exits on SL breach."
        },
        "cfgAutoExitMargin": {
            title: "Auto Exit on Margin Error",
            desc: "If any leg fails due to RMS margin shortfall during entry or re-entry, triggers the grace countdown and automatically squares off all open positions to avoid naked exposure.",
            example: "Protects your account from holding an unhedged short leg if the hedge or opposing leg is rejected for margin."
        },

        // ==================== SECTION 8: AUTO SIZING & DAY-LOCK SYMMETRY ====================
        "cfgToggleDayLockSymmetry": {
            title: "Day-Lock Symmetry (Lock Initial Auto Lots)",
            desc: "Computes Auto lots once at initial entry and locks that exact lot count for all subsequent CE/PE re-entries today, preventing asymmetric leg sizes after a loss.",
            example: "If 09:16 entry calculates 142 lots, all CE and PE re-entries stay at 142 lots even if intraday margin fluctuates."
        },
        "cfgToggleAutoTrimSymmetric": {
            title: "Auto-Trim Opposing Legs if Margin Drops",
            desc: "If a re-entry occurs after a loss and available margin can only afford fewer lots than locked_day_lots, automatically trims excess lots from the opposing running leg first so both stay 1:1.",
            example: "CE is running 142 lots and PE can only afford 138 lots: trims 4 lots from CE and re-enters PE at 138 lots (138 vs 138)."
        },
        "cfgToggleProfitCushion": {
            title: "Profit-Released Cushion",
            desc: "Starts the day with your full protective Cushion Margin/Lot, then automatically drops it to Reduced Cushion/Lot once your trigger condition is met — freeing cash for extra lots.",
            example: "Base ₹10,000/lot cushion drops to ₹3,000/lot after +₹1,00,000 MTM, releasing ₹9.9L of cash for ~7 extra lots."
        },
        "cfgReducedCushionMargin": {
            title: "Reduced Cushion Margin (₹/lot)",
            desc: "The lower cushion per lot applied once the Profit-Released Cushion trigger fires.",
            example: "Set 3000 so each lot only reserves ₹3,000 buffer instead of ₹10,000 once you are safely in profit."
        },
        "cfgCushionReleaseTrigger": {
            title: "Cushion Release Trigger Condition",
            desc: "Condition that unlocks the reduced cushion: MTM Reaches +₹X, Move SL to Cost triggers, Either MTM or SL-to-Cost, or After Specific IST Time.",
            example: "Choose 'Either MTM or SL-to-Cost' so cushion releases as soon as risk is locked or profit target buffer is built."
        },
        "cfgCushionReleaseMtmThreshold": {
            title: "MTM Profit Threshold (₹)",
            desc: "Strategy MTM profit (in ₹) required to trigger Profit-Released Cushion when using MTM-based triggers.",
            example: "Set 100000 so the cushion drops only after the strategy is +₹1,00,000 in profit."
        },
        "cfgCushionReleaseTime": {
            title: "Cushion Release Time (IST)",
            desc: "IST time (HH:MM:SS) after which cushion drops to the reduced value when 'After Specific Time' trigger is selected.",
            example: "Set 12:30:00 to use full ₹10,000 cushion in the volatile morning and ₹3,000 in the afternoon."
        },
        "cfgToggleCushionReleaseLatch": {
            title: "Latch Reduced Cushion for Rest of Day",
            desc: "Keeps the reduced cushion active for the remainder of the trading day once triggered, rather than reverting if MTM dips slightly.",
            example: "Enabled: once +₹1,00,000 triggers release at 11:00 AM, reduced cushion stays active until market close."
        },
        "cfgTogglePreflightMarginSync": {
            title: "T-10s Pre-Flight Margin Sync",
            desc: "Automatically refreshes live Kotak Neo basket margin and available capital N seconds before Start Time so Auto Multiplier uses exact same-day VIX/expiry margins.",
            example: "At 09:15:50 (10s before 09:16:00), syncs exact live margin (e.g. ₹1,32,450/lot) and updates Auto lots before firing."
        },
        "cfgPreflightLeadSec": {
            title: "Pre-Flight Lead Time (seconds)",
            desc: "How many seconds before Start Time (3–60s) the Pre-Flight Margin Sync runs.",
            example: "10 secs runs the live margin calibration at 09:15:50 for a 09:16:00 strategy."
        },
        "cfgTogglePreflightLiveQuotes": {
            title: "Use Live Option Quotes for Margin Sync",
            desc: "Uses live ATM/OTM option premiums during the Pre-Flight Margin Sync for maximum margin accuracy.",
            example: "Enabled ensures expiry-day premium drops are reflected in the pre-flight margin calculation."
        },
        "cfgToggleNoReEntryAfter": {
            title: "Enable No Re-Entry After Cutoff",
            desc: "Master switch for the 'No Re-Entry After' time cutoff. When disabled, re-entries are allowed until strategy End Time.",
            example: "Enable and set 14:45:00 to prevent opening fresh re-entry positions in the final 45 minutes."
        },
        "cfgToggleMtmTarget": {
            title: "Enable MTM Target & Lock-and-Trail",
            desc: "Activates portfolio-level MTM profit target and Lock & Trail protection for this strategy.",
            example: "Turn off if you only want leg-by-leg targets and an overall MTM Stoploss."
        },
        "cfgToggleMtmSl": {
            title: "Enable MTM Stoploss",
            desc: "Activates portfolio-level maximum MTM loss protection across all legs of this strategy.",
            example: "Enable with ₹10,000 MTM SL so the whole basket exits if combined MTM hits -₹10,000."
        },
        "cfgCombinedPremType": {
            title: "Combined Premium Condition Type",
            desc: "Checks whether the sum of CE + PE premiums is Greater Than (>=) or Less Than (<=) your threshold before allowing entry.",
            example: "Set '>= ₹350' to enter a short straddle only when combined ATM premium is rich enough (>= ₹350)."
        },
        "cfgCombinedPremVal": {
            title: "Combined Premium Threshold (₹)",
            desc: "The combined CE + PE premium value in points/rupees required to satisfy the Combined Premium filter.",
            example: "Value = 300 with '>=' waits until ATM CE + ATM PE >= ₹300 before punching orders."
        },
        "cfgPremMaxDiffVal": {
            title: "Max Premium Difference Value",
            desc: "Maximum allowed difference between CE and PE premiums (in ₹ or %) when 'Max difference' premium matching is active.",
            example: "Set ₹15 so CE and PE only enter when |CE - PE| <= ₹15."
        },
        "cfgPremCloseToVal": {
            title: "Close-To Premium Target (₹)",
            desc: "Selects strikes whose option premiums are closest to this target rupee value when 'Close to' premium matching is active.",
            example: "Set ₹100 to automatically pick the CE and PE strikes trading nearest to ₹100."
        },
        "cfgPremRangeMin": {
            title: "Premium Range Minimum (₹)",
            desc: "Lower bound of acceptable option premium when 'Premium Range' matching is selected.",
            example: "Min = ₹80, Max = ₹120 only picks strikes trading between ₹80 and ₹120."
        },
        "cfgPremRangeMax": {
            title: "Premium Range Maximum (₹)",
            desc: "Upper bound of acceptable option premium when 'Premium Range' matching is selected.",
            example: "Min = ₹80, Max = ₹120 skips any strike trading above ₹120."
        },

        // ==================== SECTION 9: STRADDLE LATCHER (0DTE / EXPIRY AUTO-RECENTER) ====================
        "cfgToggleStraddleLatcher": {
            title: "Straddle Latcher (0DTE Auto-Recenter)",
            desc: "Master toggle for dynamic Straddle Latcher. Periodically checks how far live ATM has drifted from your open straddle and automatically rolls legs back to the live ATM zone when your safe band is breached.",
            example: "On CRUDEOILM at 7800 (step 50), if market drops to 7650 (3 strikes away > 2), Latcher exits 7800 CE/PE and opens 7650 CE/PE at the next scheduled check."
        },
        "cfgToggleLatcherSection": {
            title: "Enable Straddle Latcher Auto-Recenter",
            desc: "Activates or pauses the Straddle Latcher engine for this strategy. When disabled, open legs remain at their original strikes until manual exit, SL, or Target.",
            example: "Enable on expiry-day NIFTY or NATGASMINI/CRUDEOILM straddles to keep theta decay centered near ATM without manual intervention."
        },
        "cfgLatcherRollStyle": {
            title: "Which Leg(s) to Move (Roll Style)",
            desc: "Controls which legs Latcher rolls when distance breaches the safe band: Both CE & PE (full straddle recenter), CE Only, PE Only, Untested Leg Only (rolls the winning/OTM leg closer to ATM), or Tested Leg Only (rolls the ITM/pressured leg).",
            example: "Straddle at 7800 and market rallies to 7950: 'Both CE & PE' shifts both to 7950; 'Untested Only' rolls 7800 PE up to 7950 while keeping 7800 CE."
        },
        "cfgLatcherCheckMode": {
            title: "Latcher Monitoring Mode",
            desc: "Defines when distance checks trigger normal shifts: Clock-Aligned Minutes (e.g. 09:20, 09:25, 09:30), Fast Interval Seconds (every N seconds), Continuous (every ~1s tick), or Elapsed Minutes (N minutes since entry/last check).",
            example: "Choose 'Clock-Aligned (Minutes)' with Interval 15 on CRUDEOILM to check cleanly at 14:15, 14:30, 14:45—ignoring mid-candle noise until Emergency Bypass triggers."
        },
        "cfgLatcherIntervalVal": {
            title: "Check Interval (Minutes / Seconds)",
            desc: "Number of minutes (for Clock-Aligned / Elapsed) or seconds (for Fast Interval) between distance evaluations. Ignored when Monitoring Mode is Continuous.",
            example: "Mode = Clock-Aligned + Interval = 5 checks at :00, :05, :10, :15...; Mode = Fast Interval + Interval = 15 checks every 15 seconds."
        },
        "cfgLatcherComparator": {
            title: "Shift Trigger Rule (Comparator)",
            desc: "'More than (> N strikes)' keeps the straddle unchanged at distance = N and rolls only at N+1 strikes away. 'At least (>= N strikes)' rolls as soon as distance reaches N strikes.",
            example: "With Strikes Away = 2 on CRUDEOILM (step 50) centered at 7800: 'More than > 2' allows 7700–7900 and shifts at 7650/7950; 'At least >= 2' shifts immediately at 7700/7900."
        },
        "cfgLatcherTriggerDist": {
            title: "Safe Band Distance (Strikes Away)",
            desc: "Maximum distance in strike steps between live ATM and your straddle anchor before Latcher triggers a recenter roll. Supports 0.5-strike steps for midpoint triggers.",
            example: "NATGASMINI (step 5) straddle at 330 with Trigger = 2 (> 2 strikes): safe band is 320–340; rolling triggers when ATM reaches 315 or 345."
        },
        "cfgLatcherTargetOffset": {
            title: "Move Offset (Strikes from ATM)",
            desc: "How many strike steps away from live ATM to place the new rolled leg(s). Set 0 to roll directly onto exact live ATM.",
            example: "Value = 0 rolls 7800 straddle directly to 7650 ATM; Value = 1 with 'OTM Strangle' rolls to 7700 CE + 7600 PE when ATM is 7650."
        },
        "cfgLatcherTargetOffsetMode": {
            title: "Target Offset Direction",
            desc: "Determines where Offset strikes are applied relative to live ATM: Behind ATM (conservative lag against trend), OTM Strangle (CE = ATM+N, PE = ATM-N), or Ahead of ATM (leads the trend).",
            example: "Market rallies 7200 → 7350 with Offset = 1 (step 50): Behind ATM = 7300 CE/PE; OTM Strangle = 7400 CE + 7300 PE; Ahead of ATM = 7400 CE/PE."
        },
        "cfgLatcherEmergencyBypass": {
            title: "Instant Emergency Bypass",
            desc: "Overrides clock/minute timers and rolls immediately on any tick if spot surges beyond the Emergency Strikes threshold, protecting against sudden news/inventory spikes.",
            example: "Even with a 15-min Clock check (next check at 14:30), if CRUDEOILM spikes 4 strikes at 14:21, Emergency Bypass rolls immediately without waiting 9 minutes."
        },
        "cfgLatcherEmergencyDist": {
            title: "Emergency Bypass Threshold (Strikes >=)",
            desc: "Distance in strikes at or above which Instant Emergency Bypass fires immediately without waiting for the scheduled timer or Wick Hold.",
            example: "Set Normal Trigger = 2 and Emergency = 4: normal 3-strike drift waits for the 5-min clock, while a 4-strike flash move shifts instantaneously."
        },
        "cfgLatcherMaxShifts": {
            title: "Max Shifts Per Day (0 = Unlimited)",
            desc: "Hard cap on total Latcher rolls allowed today. Once reached, Latcher switches to 'Cap Reached' and only leg SL/Target/MTM protections remain active.",
            example: "Set Max Shifts = 5 to prevent over-trading in a whipsaw market; after the 5th shift, positions hold until SL, Target, or End Time."
        },
        "cfgLatcherCooldownSec": {
            title: "Cooldown After Shift (Seconds)",
            desc: "Minimum mandatory pause (in seconds) after completing a roll before another Latcher shift can trigger, preventing rapid ping-pong whipsaws.",
            example: "Set 15s (or 30s on volatile NATGASMINI/CRUDEOILM) so Kotak margin & quotes settle cleanly before evaluating the next move."
        },
        "cfgLatcherConfirmSec": {
            title: "Wick Hold Confirmation (Seconds)",
            desc: "Requires live ATM to stay outside the safe band continuously for N seconds before rolling (0 = immediate on check). Ignored by Emergency Bypass.",
            example: "Set 10s so a brief 2-second spike above 2 strikes that snaps right back inside doesn't trigger an unnecessary roll and brokerage/slippage."
        },
        "cfgLatcherNoShiftAfter": {
            title: "No-Latch After Time Cutoff (IST)",
            desc: "Optional IST time (HH:MM:SS) after which Latcher stops opening new shifts for the day while keeping existing SL, Target, and End-Time square-off active.",
            example: "Set 15:10:00 for NIFTY or 23:10:00 for MCX CRUDEOILM/NATGASMINI to avoid rolling into thin illiquid spreads near market close."
        },
        "cfgLatcherPauseAboveMtm": {
            title: "Pause Latcher Above MTM (₹, 0 = Off)",
            desc: "Optional strategy MTM profit threshold (in ₹) above which Latcher holds the current straddle steady to collect remaining theta decay without paying roll slippage.",
            example: "Set ₹2,500 on CRUDEOILM: once strategy MTM reaches +₹2,500, Latcher pauses new rolls while SL/Target and Lock & Trail protect the profit."
        },
        "cfgLatcherMinRollCredit": {
            title: "Min Combined Roll Credit (₹, 0 = Off)",
            desc: "Skips rolling if the combined live premium (CE + PE) of the target strikes is below this minimum rupee value—protecting against rolling into near-zero expiry premiums.",
            example: "Set ₹4.0 on NATGASMINI expiry evening so Latcher won't pay brokerage & slippage to roll into a 330 straddle worth only ₹2.50 combined."
        },
        "cfgLatcherPauseReentry": {
            title: "Pause Latcher During Re-Entry",
            desc: "Automatically pauses Latcher evaluations while any leg is in the middle of a Target/SL re-entry countdown or pending exit, preventing conflicting orders.",
            example: "Enabled (recommended): if CE hits SL and is waiting for a 1-min candle close re-entry, Latcher waits until the CE re-entry completes before evaluating shifts."
        },
        "cfgLatcherRealignHedges": {
            title: "Auto-Realign Hedges on Shift",
            desc: "After shifting short legs to a new strike, automatically checks associated OTM Buy hedges and widens/realigns them if they crossed the short strike or exceeded Max Distance.",
            example: "Enabled: if CE shifts from 7200 up to 7400 and your 8200 CE hedge is still valid, it stays; if CE shifted past the hedge or >22 strikes away, the hedge auto-realigns."
        },
        "cfgLatcherMaxLoss": {
            title: "Max Roll Loss Stop (₹, 0 = Off)",
            desc: "Pauses Latcher rolling for the day if total strategy P&L (Realised + Open MTM) drops to or below -₹X, stopping repeated whipsaw losses while leaving leg SL/Target active.",
            example: "Set ₹3,000 on NATGASMINI: if bumpy reversals accumulate -₹3,000 strategy drawdown, Latcher pauses new shifts ('Paused Max Loss Stop') until manual review or MTM recovery."
        },
        "latcherQuickPresetsLabel": {
            title: "Quick Cadence Presets",
            desc: "One-click buttons that automatically configure Monitoring Mode and Check Interval (e.g. Live Continuous, 5s/15s/30s fast scalping, or 1m–30m Clock-Aligned candle checks) and turn Latcher ON.",
            example: "Click '15m' for CRUDEOILM: sets Monitoring Mode = Clock-Aligned (Minutes), Interval = 15, and activates Straddle Latcher immediately."
        },
        "latcherLiveRulePreview": {
            title: "Live Latcher Rule Summary",
            desc: "Shows a live plain-English summary of your active Latcher configuration (which legs move, check cadence, distance trigger, daily shift cap, and emergency bypass).",
            example: "Reads 'Roll Both CE & PE | Every 5m (Clock) | Trigger > 2 strikes | Max 5 shifts | ⚡ Bypass >=4' and updates instantly whenever you change a control."
        },
        "latcherSafeBandExample": {
            title: "Dynamic Safe Band Example",
            desc: "Automatically calculates concrete strike numbers for the currently selected Underlying and strike step so you can verify your Trigger Distance & Offset math before deploying live.",
            example: "On CRUDEOILM (step 50) near 7500 with Trigger > 2: immediately displays Safe Band 7400–7600 and exact breakout shift strikes 7650 / 7350."
        },
        "straddleLatcherLiveBadge": {
            title: "Live Straddle Latcher Status",
            desc: "Real-time telemetry pill showing current straddle anchor strike, Safe Band range, Live ATM & distance in strikes, completed shifts vs cap, and countdown to next check.",
            example: "Shows 'Straddle 7500 (Band 7400–7600) | ATM 7500 (0.0 strk) | Shifts: 0/5 | Next: 04:12' while active."
        }
    };

    let portalEl = null;
    let hideTimer = null;

    function ensurePortal() {
        if (portalEl) return portalEl;
        portalEl = document.createElement("div");
        portalEl.id = "algoHelpTooltipPortal";
        portalEl.setAttribute("role", "tooltip");
        document.body.appendChild(portalEl);
        return portalEl;
    }

    function escapeHtml(str) {
        return String(str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function showTooltip(dotEl, key) {
        const info = ALGO_TOOLTIPS[key];
        if (!info) return;
        if (hideTimer) {
            clearTimeout(hideTimer);
            hideTimer = null;
        }
        const portal = ensurePortal();
        portal.innerHTML =
            `<div class="aht-title">${escapeHtml(info.title)}</div>` +
            `<div class="aht-desc">${escapeHtml(info.desc)}</div>` +
            `<div class="aht-example"><strong>Example:</strong> ${escapeHtml(info.example)}</div>`;

        portal.style.left = "-9999px";
        portal.style.top = "-9999px";
        portal.classList.add("visible");

        const rect = dotEl.getBoundingClientRect();
        const tipRect = portal.getBoundingClientRect();
        const vw = window.innerWidth;
        const vh = window.innerHeight;
        const pad = 10;

        let left = rect.left + rect.width / 2 - tipRect.width / 2;
        if (left < pad) left = pad;
        if (left + tipRect.width > vw - pad) left = vw - tipRect.width - pad;

        let top = rect.top - tipRect.height - 8;
        if (top < pad) {
            top = rect.bottom + 8;
        }
        if (top + tipRect.height > vh - pad) {
            top = Math.max(pad, vh - tipRect.height - pad);
        }

        portal.style.left = `${Math.round(left)}px`;
        portal.style.top = `${Math.round(top)}px`;
    }

    function hideTooltip() {
        if (!portalEl) return;
        hideTimer = setTimeout(() => {
            if (portalEl) portalEl.classList.remove("visible");
        }, 60);
    }

    function createDot(key) {
        const dot = document.createElement("span");
        dot.className = "algo-help-dot";
        dot.textContent = "?";
        dot.tabIndex = 0;
        dot.setAttribute("data-help-key", key);
        dot.setAttribute("aria-label", ALGO_TOOLTIPS[key]?.title || "Help");

        dot.addEventListener("mouseenter", () => showTooltip(dot, key));
        dot.addEventListener("mouseleave", hideTooltip);
        dot.addEventListener("focus", () => showTooltip(dot, key));
        dot.addEventListener("blur", hideTooltip);
        dot.addEventListener("click", (e) => {
            e.preventDefault();
            e.stopPropagation();
            showTooltip(dot, key);
        });
        return dot;
    }

    function attachDotToLabel(el, key) {
        if (!el || !ALGO_TOOLTIPS[key]) return;
        if (el.querySelector(`.algo-help-dot[data-help-key="${key}"]`)) return;
        el.appendChild(createDot(key));
    }

    function attachByInputId(inputId, key) {
        const inp = document.getElementById(inputId);
        if (!inp) return;
        const grp = inp.closest(".straddle-form-group");
        if (grp) {
            const lbl = grp.querySelector("label");
            if (lbl) {
                attachDotToLabel(lbl, key);
                return;
            }
        }
        // Fallback: direct parent or previous sibling label
        const box = inp.closest("div[id^='box_mtm_']");
        if (box) {
            const lbl = box.querySelector("label");
            if (lbl) attachDotToLabel(lbl, key);
        }
    }

    function attachByToggleId(inputId, key) {
        const inp = document.getElementById(inputId);
        if (!inp) return;
        const chip = inp.closest(".straddle-toggle-chip");
        if (chip) {
            attachDotToLabel(chip, key);
            return;
        }
        const lbl = inp.closest("label.straddle-checkbox-label");
        if (lbl) {
            const titleRow = lbl.querySelector("div > div:first-child");
            if (titleRow) {
                attachDotToLabel(titleRow, key);
            } else {
                attachDotToLabel(lbl, key);
            }
        }
    }

    function initAlgoTooltips() {
        // 1. Standard form-group inputs/selects
        const idMappings = [
            ["cfgSegment", "cfgSegment"],
            ["cfgMultiplier", "cfgMultiplier"],
            ["cfgCushionMargin", "cfgCushionMargin"],
            ["cfgBulkEdit", "cfgBulkEdit"],
            ["cfgStartTime", "cfgStartTime"],
            ["cfgEndTime", "cfgEndTime"],
            ["cfgNoReEntryAfterTime", "cfgNoReEntryAfterTime"],
            ["cfgMtmTargetType", "cfgMtmTargetType"],
            ["cfgMtmTargetReach", "cfgMtmTargetReach"],
            ["cfgMtmTargetLock", "cfgMtmTargetLock"],
            ["cfgMtmTargetTrailStep", "cfgMtmTargetTrailStep"],
            ["cfgMtmTargetTrailVal", "cfgMtmTargetTrailVal"],
            ["cfgMtmTargetValue", "cfgMtmTargetValue"],
            ["cfgMtmTargetReEntry", "cfgMtmTargetReEntry"],
            ["cfgMtmTargetAction", "cfgMtmTargetAction"],
            ["cfgMtmSlType", "cfgMtmSlType"],
            ["cfgMtmSlValue", "cfgMtmSlValue"],
            ["cfgMtmSlAction", "cfgMtmSlAction"],
            ["cfgPremFrequency", "cfgPremFrequency"],
            ["cfgEntryOrderType", "cfgEntryOrderType"],
            ["cfgHedgeOrderType", "cfgHedgeOrderType"],
            ["cfgEntryBufferType", "cfgEntryBufferType"],
            ["cfgEntryBufferVal", "cfgEntryBufferVal"],
            ["cfgEntryMarketTimeoutSec", "cfgEntryMarketTimeoutSec"],
            ["cfgEntryDelaySide", "cfgEntryDelaySide"],
            ["cfgEntryDelaySec", "cfgEntryDelaySec"],
            ["cfgEntryBidAskAnchor", "cfgEntryBidAskAnchor"],
            ["cfgEntryChaseEnabled", "cfgEntryChaseEnabled"],
            ["cfgEntryChaseWaitMs", "cfgEntryChaseWaitMs"],
            ["cfgEntryChaseMaxSteps", "cfgEntryChaseMaxSteps"],
            ["cfgMktMaxBufferInr", "cfgMktMaxBufferInr"],
            ["cfgLegDispatchStaggerMs", "cfgLegDispatchStaggerMs"],
            ["cfgPrecisionEntryTrigger", "cfgPrecisionEntryTrigger"],
            ["cfgEntryStartOffsetMs", "cfgEntryStartOffsetMs"],
            ["cfgExitOrderType", "cfgExitOrderType"],
            ["cfgExitBufferType", "cfgExitBufferType"],
            ["cfgExitBufferVal", "cfgExitBufferVal"],
            ["cfgExitMarketTimeoutSec", "cfgExitMarketTimeoutSec"],
            ["cfgExitDelaySide", "cfgExitDelaySide"],
            ["cfgExitDelaySec", "cfgExitDelaySec"],
            ["cfgSlOrderPlacement", "cfgSlOrderPlacement"],
            ["cfgTargetOrderPlacement", "cfgTargetOrderPlacement"],
            ["cfgSlPlacementDelaySec", "cfgSlPlacementDelaySec"],
            ["cfgMtmSlDelaySec", "cfgMtmSlDelaySec"],
            ["cfgRefPriceMode", "cfgRefPriceMode"],
            ["cfgBenchmarkTime", "cfgBenchmarkTime"],
            ["cfgBenchmarkScope", "grp_benchmark_scope"],
            ["cfgBenchmarkInterimMode", "cfgBenchmarkInterimMode"],
            ["cfgBenchmarkMaxDevPct", "cfgBenchmarkMaxDevPct"],
            ["cfgBenchmarkBrokerAction", "cfgBenchmarkBrokerAction"],
            ["cfgReExecuteMethod", "cfgReExecuteMethod"],
            ["cfgReExecuteOrderDelaySec", "cfgReExecuteOrderDelaySec"],
            ["cfgReExecuteTriggerFilter", "cfgReExecuteTriggerFilter"],
            ["cfgMarginExitGraceSec", "cfgMarginExitGraceSec"],
            ["cfgReEntryPlacement", "cfgReEntryPlacement"],
            ["cfgReducedCushionMargin", "cfgReducedCushionMargin"],
            ["cfgCushionReleaseTrigger", "cfgCushionReleaseTrigger"],
            ["cfgCushionReleaseMtmThreshold", "cfgCushionReleaseMtmThreshold"],
            ["cfgCushionReleaseTime", "cfgCushionReleaseTime"],
            ["cfgPreflightLeadSec", "cfgPreflightLeadSec"],
            ["cfgCombinedPremType", "cfgCombinedPremType"],
            ["cfgCombinedPremVal", "cfgCombinedPremVal"],
            ["cfgPremMaxDiffVal", "cfgPremMaxDiffVal"],
            ["cfgPremCloseToVal", "cfgPremCloseToVal"],
            ["cfgPremRangeMin", "cfgPremRangeMin"],
            ["cfgPremRangeMax", "cfgPremRangeMax"],
            ["cfgLatcherRollStyle", "cfgLatcherRollStyle"],
            ["cfgLatcherCheckMode", "cfgLatcherCheckMode"],
            ["cfgLatcherIntervalVal", "cfgLatcherIntervalVal"],
            ["cfgLatcherComparator", "cfgLatcherComparator"],
            ["cfgLatcherTriggerDist", "cfgLatcherTriggerDist"],
            ["cfgLatcherTargetOffset", "cfgLatcherTargetOffset"],
            ["cfgLatcherTargetOffsetMode", "cfgLatcherTargetOffsetMode"],
            ["cfgLatcherEmergencyDist", "cfgLatcherEmergencyDist"],
            ["cfgLatcherMaxShifts", "cfgLatcherMaxShifts"],
            ["cfgLatcherCooldownSec", "cfgLatcherCooldownSec"],
            ["cfgLatcherConfirmSec", "cfgLatcherConfirmSec"],
            ["cfgLatcherNoShiftAfter", "cfgLatcherNoShiftAfter"],
            ["cfgLatcherPauseAboveMtm", "cfgLatcherPauseAboveMtm"],
            ["cfgLatcherMinRollCredit", "cfgLatcherMinRollCredit"],
            ["cfgLatcherMaxLoss", "cfgLatcherMaxLoss"]
        ];
        idMappings.forEach(([id, key]) => attachByInputId(id, key));

        // 1b. Strategy Header Bar & Switch Controls (non-form-group layout)
        [
            ["cfgStrategyName", "cfgStrategyName"],
            ["cfgStrategyUnderlying", "cfgStrategyUnderlying"],
            ["cfgStrategyExecutionMode", "cfgStrategyExecutionMode"]
        ].forEach(([id, key]) => {
            const el = document.getElementById(id);
            const prev = el?.previousElementSibling;
            if (prev && prev.tagName === "SPAN") attachDotToLabel(prev, key);
        });
        const shadowInp = document.getElementById("cfgStrategyShadowPaper");
        const shadowText = shadowInp?.closest("label")?.nextElementSibling;
        if (shadowText && shadowText.tagName === "SPAN") attachDotToLabel(shadowText, "cfgStrategyShadowPaper");

        // MTM Sub-toggles (Target & SL card headers)
        [["cfgToggleMtmTarget", "cfgToggleMtmTarget"], ["cfgToggleMtmSl", "cfgToggleMtmSl"]].forEach(([id, key]) => {
            const inp = document.getElementById(id);
            const cardHeader = inp?.closest("div[style*='justify-content:space-between']")?.querySelector("div:first-child");
            if (cardHeader) attachDotToLabel(cardHeader, key);
        });
        const noReInp = document.getElementById("cfgToggleNoReEntryAfter");
        const noReLbl = noReInp?.closest(".straddle-form-group")?.querySelector("label");
        if (noReLbl) attachDotToLabel(noReLbl, "cfgToggleNoReEntryAfter");

        // 2. Button-group labels
        const btnGroupMap = [
            ["btnMultModeManual", "mult_mode"],
            ["btnUndSpot", "grp_underlying_src"],
            ["btnTradeIntraday", "grp_trade_type"]
        ];
        btnGroupMap.forEach(([btnId, key]) => {
            const btn = document.getElementById(btnId);
            const grp = btn?.closest(".straddle-form-group");
            const lbl = grp?.querySelector("label");
            if (lbl) attachDotToLabel(lbl, key);
        });

        // Active Days label
        const daysPill = document.querySelector(".straddle-days-pill-group");
        const daysLbl = daysPill?.closest(".straddle-form-group")?.querySelector("label");
        if (daysLbl) attachDotToLabel(daysLbl, "grp_active_days");

        // MTM Calculation Mode label
        const mtmOverall = document.getElementById("btnMtmModeOverall");
        const mtmBar = mtmOverall?.parentElement?.parentElement;
        const mtmLbl = mtmBar?.querySelector("span");
        if (mtmLbl) attachDotToLabel(mtmLbl, "grp_mtm_calc_mode");

        // Hedge Pre-Shift & Margin Window
        document.querySelectorAll("#sec_builder_reentry .straddle-form-group label").forEach(lbl => {
            if (lbl.textContent.includes("Hedge Pre-Shift")) {
                attachDotToLabel(lbl, "grp_hedge_preshift");
            }
        });

        // 3. Toggle chips & checkboxes
        const toggleIds = [
            ["cfgToggleMoveSlToCost", "cfgToggleMoveSlToCost"],
            ["cfgToggleWaitAndTrade", "cfgToggleWaitAndTrade"],
            ["cfgToggleReEntry", "cfgToggleReEntry"],
            ["cfgToggleRangeBreakout", "cfgToggleRangeBreakout"],
            ["cfgToggleDynamicHedges", "cfgToggleDynamicHedges"],
            ["cfgToggleCombinedPrem", "cfgToggleCombinedPrem"],
            ["cfgAutoReleaseMarginReEntry", "cfgAutoReleaseMarginReEntry"],
            ["cfgAutoHandlingSl", "cfgAutoHandlingSl"],
            ["cfgAutoExitMargin", "cfgAutoExitMargin"],
            ["cfgToggleDayLockSymmetry", "cfgToggleDayLockSymmetry"],
            ["cfgToggleAutoTrimSymmetric", "cfgToggleAutoTrimSymmetric"],
            ["cfgToggleProfitCushion", "cfgToggleProfitCushion"],
            ["cfgToggleCushionReleaseLatch", "cfgToggleCushionReleaseLatch"],
            ["cfgTogglePreflightMarginSync", "cfgTogglePreflightMarginSync"],
            ["cfgTogglePreflightLiveQuotes", "cfgTogglePreflightLiveQuotes"],
            ["cfgToggleStraddleLatcher", "cfgToggleStraddleLatcher"],
            ["cfgToggleLatcherSection", "cfgToggleLatcherSection"],
            ["cfgLatcherEmergencyBypass", "cfgLatcherEmergencyBypass"],
            ["cfgLatcherPauseReentry", "cfgLatcherPauseReentry"],
            ["cfgLatcherRealignHedges", "cfgLatcherRealignHedges"]
        ];
        toggleIds.forEach(([id, key]) => attachByToggleId(id, key));

        // Ensure Section 9 header switch attaches tooltip to the section title span cleanly
        const secLatcherSwitch = document.getElementById("cfgToggleLatcherSection");
        const secLatcherHeader = secLatcherSwitch?.closest(".straddle-collapsible-header")?.querySelector(".algo-section-title");
        if (secLatcherHeader) attachDotToLabel(secLatcherHeader, "cfgToggleLatcherSection");

        // Additional Section 9 helpers & live badge tooltips
        [
            ["latcherQuickPresetsLabel", "latcherQuickPresetsLabel"],
            ["latcherLiveRulePreview", "latcherLiveRulePreview"],
            ["latcherSafeBandExample", "latcherSafeBandExample"]
        ].forEach(([id, key]) => {
            const el = document.getElementById(id);
            if (el) attachDotToLabel(el, key);
        });

        // 4. Premium Matching Radio Cards
        [
            ["radPremNone", "radPremNone"],
            ["radPremMaxDiff", "radPremMaxDiff"],
            ["radPremCloseTo", "radPremCloseTo"],
            ["radPremRange", "radPremRange"]
        ].forEach(([id, key]) => {
            const rad = document.getElementById(id);
            const lbl = rad?.closest("label");
            if (lbl) attachDotToLabel(lbl, key);
        });

        // 5. Legs Builder Table Column Headers
        const thMap = [
            ["Side", "th_side"],
            ["Prod", "th_prod"],
            ["Strike Selection", "th_strike"],
            ["Type", "th_type"],
            ["Lots", "th_lots"],
            ["Hedge", "th_hedge"],
            ["Target", "th_target"],
            ["TGT Re-Exec", "th_tgt_reexec"],
            ["Stoploss", "th_sl"],
            ["Trailing SL", "th_tsl"],
            ["SL Re-Exec", "th_sl_reexec"],
            ["Action", "th_action"],
            ["Underlying", "th_underlying"],
            ["Expiry", "th_expiry"]
        ];
        document.querySelectorAll("#sec_builder_legs table thead th").forEach(th => {
            const txt = th.textContent.trim();
            const match = thMap.find(([prefix]) => txt.startsWith(prefix));
            if (match) attachDotToLabel(th, match[1]);
        });

        // Hide tooltip on scroll so it never floats detached
        window.addEventListener("scroll", hideTooltip, true);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initAlgoTooltips);
    } else {
        initAlgoTooltips();
    }
})();
