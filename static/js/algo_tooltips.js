/**
 * Comprehensive Hover Help Dot (?) System for Straddle Pro Algo Builder.
 * Attaches a uniform (?) badge to every single option, toggle, dropdown, input, and table column,
 * displaying a detailed explanation, every dropdown option explained individually, and concrete trading examples.
 */
(function () {
    "use strict";

    const UNDERLYING_DROPDOWN_OPTIONS = [
        { name: "NIFTY 50 (NSE, Lot: 65, Freeze: 27 Lots / 1755 Qty)", desc: "India's benchmark equity index options on NSE with high weekly/monthly liquidity.", example: "200 lots NIFTY = automatically sliced into 8 orders per leg (27×7 + 11) in parallel." },
        { name: "BANKNIFTY (NSE, Lot: 30, Freeze: 20 Lots / 600 Qty)", desc: "NSE banking sector index options.", example: "100 lots BANKNIFTY = 5 parallel freeze slices of 20 lots per leg." },
        { name: "FINNIFTY (NSE, Lot: 60, Freeze: 30 Lots / 1800 Qty)", desc: "NSE financial services monthly options.", example: "60 lots FINNIFTY = 2 slices of 30 lots per leg." },
        { name: "MIDCPNIFTY (NSE, Lot: 120, Freeze: 23 Lots / 2760 Qty)", desc: "NSE midcap select index options.", example: "46 lots MIDCPNIFTY = 2 slices of 23 lots per leg." },
        { name: "SENSEX (BSE, Lot: 20, Freeze: 50 Lots / 1000 Qty)", desc: "BSE flagship 30-stock index options with weekly Thursday expiry.", example: "100 lots SENSEX = 2 slices of 50 lots per leg." },
        { name: "BANKEX (BSE, Lot: 30, Freeze: 30 Lots / 900 Qty)", desc: "BSE banking index options.", example: "60 lots BANKEX = 2 slices of 30 lots per leg." },
        { name: "GOLD / GOLD MINI (MCX, Freeze: 100 OPT / 10 FUT for GOLD)", desc: "MCX Gold & Gold Mini options and futures traded 09:00–23:30 IST.", example: "100 lots GOLDM = 1–2 slices on MCX Options with ₹1/10g multiplier properly scaled." },
        { name: "SILVER / SILVER MINI (MCX, Freeze: 60 / 150 Lots)", desc: "MCX Silver (30 kg) & Silver Mini (5 kg) commodity options.", example: "150 lots SILVERM = cleanly executed within MCX freeze limits." },
        { name: "CRUDE OIL / CRUDE OIL MINI (MCX, Freeze: 100 / 500 Lots)", desc: "MCX WTI Crude Oil (100 bbl) & Mini (10 bbl) options.", example: "500 lots CRUDEOILM = executed in ultra-low-latency MCX slices (tick ₹0.05)." },
        { name: "NATURAL GAS / NATGAS MINI (MCX, Freeze: 48 / 240 Lots)", desc: "MCX Natural Gas & Mini commodity options.", example: "Select NATGAS MINI for smaller step (₹5) intraday straddles." },
        { name: "COPPER (MCX, Freeze: 70 Lots, Tick: ₹0.05)", desc: "MCX Copper base metal options & futures.", example: "Trade 09:00–23:30 IST with full freeze & DPR protection." },
        { name: "CRUDE OIL (NSE) / CRUDE OIL MINI (NSE)", desc: "NSE Commodity segment contracts (Note: Paper Trading only for CRUDEOILM_NSE when absent in live Kotak nse_com master).", example: "Select Paper Trading to benchmark NSE Crude Mini without Kotak nse_com rejections." }
    ];

    const ALGO_TOOLTIPS = {
        // ==================== SECTION 0: STRATEGY HEADER BAR ====================
        "cfgStrategyName": {
            title: "Algo / Strategy Name",
            desc: "Unique display name for this strategy in the Algos list, live logs, orderbook attribution, and Telegram alerts.",
            example: "Name it 'NIFTY 09:16 Straddle 20%' so you can instantly distinguish it from 'SENSEX Expiry Strangle'."
        },
        "cfgStrategyUnderlying": {
            title: "Strategy Underlying Index / Commodity",
            desc: "Default underlying market (NSE/BSE Index or MCX Commodity) for this strategy's legs, spot feed, freeze slicing, and margin calibration.",
            options: UNDERLYING_DROPDOWN_OPTIONS,
            example: "Choose 'NIFTY 50' for NSE weekly options or 'CRUDE OIL MINI' for MCX evening sessions."
        },
        "cfgStrategyExecutionMode": {
            title: "Execution Mode (Live Broker / Paper Trading)",
            desc: "Selects whether this strategy dispatches real orders to Kotak Neo Live or simulates fills internally using live market quotes.",
            options: [
                { name: "🟢 Kotak Neo Live", desc: "Places actual live orders through Kotak Neo NeoAPI across all freeze slices, Advance SL/Target, and real margin checks.", example: "Use for production capital deployment (NSE/BSE/MCX)." },
                { name: "📄 Paper Trading", desc: "Simulates fills instantaneously against live feed quotes without sending orders to Kotak Neo.", example: "Test a new strategy tweak or NSE Crude Mini logic safely before going Live." }
            ],
            example: "Test a new configuration in 'Paper Trading' for 1 day, then switch to 'Kotak Neo Live' with one click."
        },
        "cfgStrategyShadowPaper": {
            title: "Benchmark Latency (Shadow Paper Tracking)",
            desc: "When enabled on a Live Broker strategy, runs a synchronized Shadow Paper leg in parallel to measure your exact broker execution latency and slippage.",
            example: "Shows whether your live fill at ₹150.40 had ₹0.40 slippage vs the theoretical ₹150.00 tick at trigger time."
        },
        "straddleStrategySelect": {
            title: "Strategy Switcher Dropdown",
            desc: "Quickly switch between any configured algorithm directly inside the Live Terminal without going back to the Algos list.",
            options: [
                { name: "<Strategy Name>", desc: "Saves any pending form changes on the current algo (unless untouched) and immediately loads the chosen strategy's settings and live legs.", example: "Switch from 'NIFTY Straddle' to 'CRUDEOILM 10:15' in one click." }
            ],
            example: "Monitors two running strategies side-by-side in one browser tab."
        },
        "algoPositionsSortSelect": {
            title: "Sort Open / Closed Positions Dropdown",
            desc: "Controls the display order of legs inside the Positions / Legs table without affecting execution.",
            options: [
                { name: "↕️ Default (Execution Order)", desc: "Shows legs in chronological execution order.", example: "Initial CE/PE first, then later re-entries below." },
                { name: "🟢 Open First, Closed Last", desc: "Pins currently active OPEN positions at the top and pushes exited trades to the bottom.", example: "Best when 10+ re-entries occurred today and you only want to watch live legs." },
                { name: "⚪ Closed First, Open Last", desc: "Displays completed exits at the top for post-trade audit review.", example: "Review why earlier legs exited." },
                { name: "⚡ Main Shorts First, Hedges Last", desc: "Groups all short main legs above protective OTM BUY hedges.", example: "Quickly scan SL/Target distances of main straddle legs." },
                { name: "🛡️ Hedges First, Main Shorts Last", desc: "Groups associated OTM hedges at the top.", example: "Inspect hedge shift strikes at a glance." },
                { name: "📈 Calls (CE) First / 📉 Puts (PE) First", desc: "Groups all CE legs together or all PE legs together.", example: "Compare net CE exposure vs PE exposure." },
                { name: "💰 MTM: Highest Profit First / 🔻 Highest Loss First", desc: "Sorts legs by unrealized/realized rupee P&L descending or ascending.", example: "Spot the biggest losing leg immediately." }
            ],
            example: "Select 'Open First, Closed Last' during heavy re-entry sessions."
        },

        // ==================== SECTION 1: POSITIONS / LEGS ====================
        "cfgSegment": {
            title: "Segment (Options / Futures)",
            desc: "Selects whether this strategy trades Option contracts (CE/PE) or Futures contracts for the chosen underlying.",
            options: [
                { name: "Options", desc: "Trades Call (CE) and Put (PE) option contracts with strike selection, premium matching, and optional OTM hedges.", example: "NIFTY Short Straddle or CRUDEOILM 25-delta Strangle." },
                { name: "Futures", desc: "Trades underlying Futures contracts directly (uses Future freeze limits, e.g., 10 lots for GOLD Futures).", example: "Directional ORB breakout on NIFTY Futures or GOLD Futures." }
            ],
            example: "Choose 'Options' for a NIFTY 9:20 Short Straddle, or 'Futures' for a directional breakout."
        },
        "mult_mode": {
            title: "Multiplier Mode (Unified Quantity Control)",
            desc: "Controls how leg quantities scale from one central setting (also respects Day-Lock Symmetry when enabled).",
            options: [
                { name: "Manual", desc: "Multiplies every leg's Lots by the fixed Lots Multiplier number you enter.", example: "Leg Lots = 1, Lots Multiplier = 200 -> trades 200 lots (automatically freeze-sliced into 8 parallel orders on NIFTY)." },
                { name: "Auto (Cushion)", desc: "Computes max lots = floor(Available Margin ÷ (Live Broker Margin/Lot + Cushion Margin/Lot)). Dynamically uses Profit-Released Cushion if enabled.", example: "Available Margin ₹2,15,00,000, Broker Margin ₹92,500 + Cushion ₹15,000 = ₹1,07,500/lot -> deploys 200 lots." },
                { name: "Per-Lot Capital", desc: "Divides live Available Margin by the fixed rupee margin per 1 lot you allocate: floor(Available Margin ÷ Margin Allocated per 1 Lot).", example: "Enter ₹1,50,000 per lot with ₹15,00,000 Available Margin -> automatically trades 10 lots (₹15L ÷ ₹1.5L = 10)." }
            ],
            example: "Use 'Per-Lot Capital' for predictable fixed capital allocation per lot, or 'Auto (Cushion)' when hedging varies broker margin daily."
        },
        "cfgMultiplier": {
            title: "Lots Multiplier",
            desc: "Global multiplier applied to the 'Lots' count of every leg in this strategy when Manual mode is active.",
            example: "If CE = 2 lots and PE = 2 lots, setting Multiplier = 100 executes 200 lots CE and 200 lots PE."
        },
        "cfgCushionMargin": {
            title: "Cushion Margin / Lot (₹)",
            desc: "Extra safety buffer per lot added on top of broker SPAN+Exposure margin in Auto (Cushion) mode.",
            example: "If broker margin is ₹90,000/lot and Cushion = ₹15,000, Auto mode reserves ₹1,05,000 per lot."
        },
        "cfgPerLotMargin": {
            title: "Margin Allocated per 1 Lot (₹)",
            desc: "Fixed rupee capital reserved per 1 lot when Multiplier Mode is set to 'Per-Lot Capital'. Platform calculates floor(Available Margin ÷ Margin Allocated per 1 Lot).",
            example: "Set ₹1,50,000 per lot: with ₹15,00,000 Available Margin -> 10 Lots; with ₹2,15,00,000 -> 143 Lots."
        },
        "cfgBulkEdit": {
            title: "Bulk Edit Dropdown",
            desc: "One-click batch action to update Target, Stoploss, Broker/Self placement, Lots, Expiry, Product, or Dynamic Hedge across all configured legs at once.",
            options: [
                { name: "⚡ Set Both Target & SL to With Broker 🏦", desc: "Switches every leg's Target AND SL placement to 'Place in advance' on Kotak Neo OMS.", example: "Best for ultra-low-latency exchange OCO protection on all legs." },
                { name: "⚡ Set Both Target & SL to With Platform 💻", desc: "Switches every leg's Target AND SL placement to software monitoring ('Keep with self').", example: "Use when trading contracts where broker Limit/SL DPR bands are restrictive." },
                { name: "Set All SL / All Targets (Broker vs Self)", desc: "Updates only SL or only Target placement across all legs.", example: "Keep SL with Broker (SL-L) and Target with Platform." },
                { name: "🛡️ Turn ON / OFF Dynamic Hedge (All Sell Legs)", desc: "Enables or disables automatic OTM hedge buying for every SELL leg.", example: "Turn ON before high-lot deployment for ~65% margin reduction." },
                { name: "Set All Legs to 1 / 2 / 5 Lots", desc: "Resets base leg lots uniformly (before Multiplier is applied).", example: "Set 1 Lot per leg and control total lots via Unified Sizing." },
                { name: "Set All Actions to Square off leg / Square off all", desc: "Controls whether a leg SL/Target closes only itself or exits the whole strategy.", example: "Set 'Square off leg' for independent CE/PE re-entries." },
                { name: "Set All Re-Execution to NONE / Default (TGT: 6, SL: 1)", desc: "Clears or restores default re-execution limits across all legs.", example: "Select NONE in the final hour to stop all re-entries." },
                { name: "Set All Targets to 45% / Set All Stoploss to 66%", desc: "Quick preset percentages applied uniformly.", example: "Instant setup for classic CRUDEOILM/NIFTY ratio configs." },
                { name: "Set All to Weekly / Next Weekly Expiry", desc: "Switches all non-commodity legs to current week or next week.", example: "Roll whole template to Next Weekly on expiry afternoon." },
                { name: "Set All to NRML / MIS (Intraday)", desc: "Switches product code across all legs simultaneously.", example: "Switch all legs to NRML for positional margin compatibility." }
            ],
            example: "Select 'Set Both Target & SL to With Broker 🏦' to switch all legs to exchange-side OCO orders at once."
        },
        "th_side": {
            title: "Side (BUY / SELL)",
            desc: "Direction of the leg order.",
            options: [
                { name: "Sell", desc: "Writes (shorts) the option/future. Profits when premium decays or price moves opposite; attracts SPAN + Exposure margin (slashed ~65% if hedged).", example: "Short Straddle: SELL 25850 CE + SELL 25850 PE." },
                { name: "Buy", desc: "Goes long the option/future. Fixed max risk equal to premium paid; reduces margin when paired as an OTM wing against a SELL leg.", example: "Iron Condor wings: BUY 26350 CE + BUY 25350 PE." }
            ],
            example: "Short Straddle uses SELL CE + SELL PE."
        },
        "th_prod": {
            title: "Product Type (NRML / MIS)",
            desc: "Order margin product code sent to Kotak Neo.",
            options: [
                { name: "NRML", desc: "Normal Carry-Forward product allowing overnight retention until contract expiry; also required for MCX/BSE/F&O strategies that hold beyond MIS cutoffs.", example: "Recommended default for both Intraday and Positional F&O straddles." },
                { name: "MIS", desc: "Margin Intraday Square-Off product auto-squared off by broker ~15:15–15:20 IST (subject to Kotak RMS intraday cutoffs).", example: "Use only for pure short-duration intraday strategies." }
            ],
            example: "Use NRML so broker RMS never prematurely force-squares off positions before your End Time."
        },
        "th_strike": {
            title: "Strike Selection",
            desc: "Determines which strike price is selected when this leg enters (and when RE-ENTRY picks a fresh strike).",
            options: [
                { name: "ATM STRIKE", desc: "Rounds live underlying price to the nearest exchange strike step.", example: "NIFTY Spot 25,840 -> picks 25850." },
                { name: "OTM 1 .. OTM 40", desc: "Selects N strike steps Out-of-the-Money (CE: ATM + N×step; PE: ATM − N×step).", example: "OTM 4 on NIFTY (step 50) at 25,850 picks 26050 CE / 25650 PE." },
                { name: "ITM 1 .. ITM 40", desc: "Selects N strike steps In-the-Money (CE: ATM − N×step; PE: ATM + N×step).", example: "ITM 2 on NIFTY picks 25750 CE / 25950 PE." },
                { name: "Exact Numeric Strike (e.g., 25900)", desc: "Trades a fixed hard-coded strike price.", example: "Always enter 25900 CE regardless of spot level." }
            ],
            example: "OTM 4 on NIFTY strangle adds 200 pts wing safety on each side."
        },
        "th_type": {
            title: "Option Type (CE / PE)",
            desc: "Option contract right for this leg.",
            options: [
                { name: "CE (Call Option)", desc: "Gains value if underlying rises above strike. For SELL CE, profit is maximized if spot stays at/below strike.", example: "SELL 25850 CE @ ₹180 decays toward ₹0 if NIFTY finishes below 25850." },
                { name: "PE (Put Option)", desc: "Gains value if underlying falls below strike. For SELL PE, profit is maximized if spot stays at/above strike.", example: "SELL 25850 PE @ ₹165 decays toward ₹0 if NIFTY finishes above 25850." }
            ],
            example: "Selling ATM CE + ATM PE creates a delta-neutral short straddle."
        },
        "th_lots": {
            title: "Lots (Per Leg)",
            desc: "Base number of lots for this specific leg before the global Lots Multiplier is applied.",
            example: "Lots = 1 with Multiplier = 200 trades 200 lots (sliced cleanly within exchange freeze limits)."
        },
        "th_hedge": {
            title: "Dynamic Associated Hedge",
            desc: "Automatically buys a deep OTM option before placing this SELL leg to slash exchange margin by ~60–70% and cap tail-risk.",
            example: "Selling 200 lots NIFTY 25850 CE with OTM 20 Hedge buys 200 lots 26850 CE FIRST across 8 parallel slices before selling 25850 CE."
        },
        "th_target": {
            title: "Leg Target & Placement",
            desc: "Profit target unit, value, and order routing for this leg.",
            options: [
                { name: "TGT: %", desc: "Target based on percentage gain from Reference Price (SELL: Ref × (1 − pct/100); BUY: Ref × (1 + pct/100)).", example: "SELL @ ₹100 with TGT: 50% -> exits when price hits ₹50." },
                { name: "TGT: pts", desc: "Target in absolute option points from Reference Price.", example: "SELL @ ₹180 with TGT: 60 pts -> exits at ₹120." },
                { name: "TGT: UL % / TGT: UL pts", desc: "Target triggered when Underlying Spot moves by X% or X points favorably.", example: "TGT: UL 100 pts on NIFTY." },
                { name: "None", desc: "Disables individual leg Target (leg closes only on SL, MTM exit, or End Time).", example: "Hold winners until 15:25 close." },
                { name: "💻 With Self vs 🏦 With Broker (Limit)", desc: "'With Self' monitors live LTP in engine; 'With Broker' rests an actual LIMIT order on Kotak Neo (with automatic DPR floor protection on MCX).", example: "Set 'With Broker' for instant exchange wick fills." }
            ],
            example: "SELL CE at ₹180 with Target 50% + 'With Broker' rests a BUY Limit at ₹90."
        },
        "th_tgt_reexec": {
            title: "Target Re-Execution (Re-Entry / Re-Cost)",
            desc: "Controls if and how this leg re-enters after hitting its Target.",
            options: [
                { name: "NONE", desc: "Does NOT re-enter after Target is hit.", example: "Book target once and close leg for the day." },
                { name: "RE ENTRY", desc: "Immediately evaluates and opens a NEW strike based on live spot (e.g., fresh ATM Strike at current spot).", example: "Sold 25850 CE @ ₹180 -> Target hit at 25600 spot -> RE ENTRY sells fresh 25600 CE." },
                { name: "RE COST", desc: "Watches the SAME original strike; re-enters only when its premium returns to your original Entry Reference price.", example: "Sold 25850 CE @ ₹180 -> exited at ₹90 -> waits and re-sells 25850 CE if it rebounds to ₹180." },
                { name: "RE EXECUTE", desc: "Immediately re-enters the leg up to Count times using live spot / configured strike rule.", example: "Active until count exhausted or No-ReEntry cutoff." },
                { name: "RE ENTRY REVERSE / RE COST REVERSE / RE EXECUTE REVERSE", desc: "Same trigger conditions as RE ENTRY / RE COST / RE EXECUTE, but FLIPS order side (SELL ↔ BUY).", example: "If a BUY breakout leg hits target/SL, REVERSE flips direction cleanly." }
            ],
            example: "TGT Re-Exec = RE ENTRY (6) shifts profit-booked legs back to live ATM up to 6 times."
        },
        "th_sl": {
            title: "Leg Stoploss (SL) & Placement",
            desc: "Maximum loss threshold unit, value, and order routing for this leg.",
            options: [
                { name: "SL: %", desc: "Stoploss percentage move against Reference Price (SELL: Ref × (1 + pct/100); BUY: Ref × (1 − pct/100)).", example: "SELL @ ₹100 with SL: 30% -> exits at ₹130." },
                { name: "SL: pts", desc: "Stoploss in absolute option points against Reference Price.", example: "SELL @ ₹100 with SL: 25 pts -> exits at ₹125." },
                { name: "SL: UL % / SL: UL pts", desc: "Stoploss triggered when Underlying Spot moves adversely by X% or X points.", example: "Exit if underlying rallies 1.0%." },
                { name: "None", desc: "Disables individual leg SL (rely on MTM SL / Hedge protection instead).", example: "Wide strangle using overall MTM SL only." },
                { name: "💻 With Self vs 🏦 With Broker (SL-L)", desc: "'With Self' exits from software; 'With Broker' places resting SL-Limit across all freeze slices for 0ms exchange trigger.", example: "Use 'With Broker' for instant spike protection." }
            ],
            example: "SELL PE at ₹150 with SL 66% + 'With Broker' rests an SL-L order at trigger ₹249."
        },
        "th_tsl": {
            title: "Trailing Stoploss (TSL)",
            desc: "Automatically ratchets the leg's Stoploss favorably (and auto-modifies broker SL slices asynchronously) as price moves in profit.",
            options: [
                { name: "None", desc: "Stoploss stays fixed at its initial price (or Move-to-Cost price).", example: "SL stays at ₹130." },
                { name: "TSL: %", desc: "Specifies Profit Step and Trail Step in Percentage (%) of entry price.", example: "SELL @ ₹200 (SL ₹260) with 10% / 10%: once profit hits +10% (LTP ₹180), SL trails down 10% (₹240)." },
                { name: "TSL: pts", desc: "Specifies Profit Step and Trail Step in exact option points.", example: "SELL @ ₹100 (SL ₹140) with 20 / 10 pts: at ₹80, SL moves to ₹130; at ₹70, SL moves to ₹120." }
            ],
            example: "Ratchets SL asynchronously across all 200-lot slices without slowing the tick loop."
        },
        "th_sl_reexec": {
            title: "SL Re-Execution (Re-Entry / Re-Cost)",
            desc: "Controls if and how this leg re-enters after hitting its Stoploss.",
            options: [
                { name: "NONE", desc: "Stays out once Stoploss is hit.", example: "Hard stop for that leg." },
                { name: "RE ENTRY", desc: "Re-enters a fresh strike (e.g., new ATM) up to Count times after SL exit (respecting Re-Execute Method like Candle Close).", example: "Stopped at 25850 PE -> re-enters at 25750 PE on next candle close." },
                { name: "RE COST", desc: "Waits for the exact stopped-out strike to come back to its original entry price, then re-enters.", example: "Sold 25850 PE @ ₹100 -> SL hit @ ₹130 -> if it drops back to ₹100, re-sells 25850 PE." },
                { name: "RE EXECUTE", desc: "Re-executes the leg rule up to Count times after SL hit.", example: "Classic continuous straddle defense." },
                { name: "RE ENTRY REVERSE / RE COST REVERSE / RE EXECUTE REVERSE", desc: "Same re-entry trigger but reverses BUY ↔ SELL side.", example: "Flip from short to long on momentum breakout." }
            ],
            example: "SL Re-Exec = RE COST (1) catches whipsaws when the market reverses back to entry cost."
        },
        "th_action": {
            title: "Leg Exit Action",
            desc: "Defines the blast radius when this leg hits SL or Target.",
            options: [
                { name: "Square off leg", desc: "Closes ONLY this leg (and its associated hedge if no longer needed), leaving the opposing leg open.", example: "If CE hits SL, CE closes & may re-enter while PE keeps decaying." },
                { name: "Square off all", desc: "Immediately closes ALL open legs (both CE & PE + hedges) in the entire strategy when this leg exits.", example: "Use if you want complete flat exit whenever either side stops out." }
            ],
            example: "Use 'Square off leg' for classic re-entry straddles."
        },
        "th_underlying": {
            title: "Leg Underlying Instrument",
            desc: "Market asset traded by this specific leg row (defaults to Strategy Underlying, or supports multi-asset custom baskets).",
            options: UNDERLYING_DROPDOWN_OPTIONS,
            example: "Match NIFTY CE & PE or set per-leg underlying."
        },
        "th_expiry": {
            title: "Contract Expiry Selector",
            desc: "Selects which expiry series the resolver picks from Kotak Neo's instrument master.",
            options: [
                { name: "Weekly (Indices)", desc: "Nearest upcoming weekly expiry (e.g. current Tuesday NIFTY / Thursday SENSEX).", example: "0DTE / current-week highest theta decay." },
                { name: "Next Weekly (Indices)", desc: "The following week's expiry series (+7 days).", example: "Switch here on expiry afternoon to avoid extreme gamma swings." },
                { name: "Monthly (Indices)", desc: "Current month's final monthly expiry contract.", example: "Lower gamma, slower time decay for positional spreads." },
                { name: "Current Month / Next Month / Far Month (MCX Commodities)", desc: "Selects front-month, next-month, or far-month MCX option/future series (with automatic DTE rollover buffer near expiry).", example: "MCX CRUDEOILM & GOLDM use 'Current Month' during active liquid weeks." }
            ],
            example: "Use 'Weekly' for NIFTY and 'Current Month' for MCX CRUDEOILM / GOLDM / SILVERM."
        },

        // ==================== SECTION 2: TIMINGS, UNDERLYING & TOGGLES ====================
        "cfgToggleMoveSlToCost": {
            title: "Move SL to Cost (Pair SL)",
            desc: "When one leg hits Stoploss or Target and finishes, the opposing open leg's Stoploss automatically moves to its Reference/Entry cost price (and modifies resting broker SL slices).",
            example: "CE & PE sold at ₹150 each. If CE hits SL, PE's SL shifts from ₹200 to ₹150 (breakeven)."
        },
        "cfgToggleWaitAndTrade": {
            title: "Wait & Trade (Momentum Entry)",
            desc: "Delays initial entry until option premium or underlying moves by a configured percentage/points from the start-time reference.",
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
            example: "Tracks 09:15–09:30 high/low and enters only when NIFTY breaks above high or below low."
        },
        "cfgToggleDynamicHedges": {
            title: "Dynamic Associated Hedges (Margin Saver)",
            desc: "Automatically buys deep OTM protective options before SELL legs and dynamically rolls/exits them with parent legs across all freeze slices.",
            example: "On 200 lots NIFTY, hedges buy first in 8 parallel slices, dropping margin from ~₹3 Cr to ~₹95L."
        },
        "grp_underlying_src": {
            title: "Underlying Price Source (Spot / Futures / Synthetic)",
            desc: "Chooses the reference price used to determine ATM strike.",
            options: [
                { name: "Spot", desc: "Cash Index spot price (NSE/BSE Index feed).", example: "NIFTY Spot 25,840 -> 25850 ATM." },
                { name: "Futures", desc: "Near-month Futures contract price (includes cost-of-carry premium, also default for MCX commodities).", example: "If NIFTY Futures = 25,910 while Spot = 25,840, selects 25900 ATM." },
                { name: "Synthetic Futures", desc: "Calculated from Strike + CE LTP − PE LTP (most accurate reflection of options implied forward).", example: "Useful when Futures premium diverges on dividend/expiry days." }
            ],
            example: "Use Spot for NSE Index straddles; Futures is auto-used for MCX commodities."
        },
        "grp_trade_type": {
            title: "Trade Type (Intraday / Positional)",
            desc: "Selects whether the algo auto-closes all positions at End Time or carries overnight.",
            options: [
                { name: "Intraday", desc: "Squares off all open main legs and hedges automatically at End Time.", example: "Enter 09:15, auto-exit 15:25 IST." },
                { name: "Positional", desc: "Skips End Time auto-square-off and holds NRML legs overnight until Target/SL/manual exit.", example: "Hold MCX/NSE NRML iron condor across multiple days." }
            ],
            example: "Use Intraday for daily straddles; Positional for multi-day Iron Flies."
        },
        "grp_active_days": {
            title: "Active Schedule Days",
            desc: "Selects which weekdays (Mon–Sun) the algo is permitted to automatically start and execute.",
            example: "Enable Mon–Fri for regular sessions, or only Tue/Thu for expiry-only deployment."
        },
        "cfgStartTime": {
            title: "Start Time (HH:MM:SS)",
            desc: "Exact IST time when the strategy wakes up and evaluates entry conditions (with sub-second precision trigger).",
            example: "Set 09:15:00 for open execution or 10:15:00 for MCX morning entries."
        },
        "cfgEndTime": {
            title: "End Time (HH:MM:SS)",
            desc: "Exact IST auto square-off time for Intraday strategies. Squares off SELL legs first across all slices, then BUY hedges.",
            example: "15:25:00 for NSE or 23:25:00 for MCX."
        },
        "cfgNoReEntryAfterTime": {
            title: "No Re-Entry After Cutoff",
            desc: "Optional cutoff time after which no new re-entries or re-executions are triggered, while existing open positions remain protected until End Time.",
            example: "Set 14:45:00 on NSE or 22:45:00 on MCX."
        },

        // ==================== SECTION 3: MTM TARGET & STOPLOSS ====================
        "grp_mtm_calc_mode": {
            title: "MTM Calculation Mode (Overall / Per Lot)",
            desc: "Determines whether MTM Target & SL ₹ thresholds are absolute portfolio amounts or scaled per lot.",
            options: [
                { name: "Overall", desc: "Compares total combined ₹ P&L directly against your entered MTM Target/SL.", example: "MTM SL = -₹50,000 exits when total strategy P&L reaches -₹50,000 regardless of lot count." },
                { name: "Per Lot", desc: "Multiplies entered ₹ Target/SL by total active multiplier lots.", example: "MTM SL ₹1,000/lot × 100 lots = -₹1,00,000 strategy MTM SL automatically." }
            ],
            example: "Use 'Per Lot' when Auto Sizing or Per-Lot Capital varies your lot count daily."
        },
        "cfgMtmTargetType": {
            title: "MTM Trailing / Target Type",
            desc: "Selects how overall strategy profit is booked or trailed across all options/options.",
            options: [
                { name: "Lock and Trail", desc: "Once profit reaches Threshold X, locks guaranteed floor Y; then for every Step S profit climbs higher, raises locked floor by Trail T.", example: "Reach ₹1,00,000 -> Lock ₹70,000 -> every +₹20,000 step lifts lock by +₹15,000." },
                { name: "Lock Profit", desc: "Static floor once activation threshold is reached: exits all legs if profit falls back to Locked Profit.", example: "Reach ₹50,000 -> Lock ₹30,000 (no further step-up)." },
                { name: "Trail Profit", desc: "Continuously trails peak MTM by a fixed drawdown distance from the high-water mark.", example: "Peak ₹80,000 with Trail ₹20,000 -> exits if MTM drops back to ₹60,000." },
                { name: "Fixed Target (Amount)", desc: "Hard rupee profit exit target across all open + closed strategy legs.", example: "Set ₹1,50,000 -> squares off everything immediately at +₹1,50,000 MTM." },
                { name: "Fixed Target (%)", desc: "Hard percentage profit target relative to total short entry premium value.", example: "Short credit ₹4,00,000 with Target 40% -> exits at +₹1,60,000." },
                { name: "None", desc: "No overall MTM Target (rely on individual leg targets or End Time).", example: "Let winning legs decay fully to 15:25 close." }
            ],
            example: "Choose 'Lock and Trail' on high-lot deployments to protect large intraday gains while allowing upside capture."
        },
        "cfgMtmTargetReach": {
            title: "If Profit Reaches (Activation Threshold)",
            desc: "The MTM profit level (in ₹) that must be reached before Lock Profit or Lock & Trail activates.",
            example: "If set to ₹1,00,000, profit locking activates only after strategy MTM touches +₹1,00,000."
        },
        "cfgMtmTargetLock": {
            title: "Lock Profit (Minimum Guaranteed Floor)",
            desc: "Once 'If profit reaches' is hit, this becomes your minimum locked profit floor. If MTM falls back to this level, all positions square off.",
            example: "Reach ₹1,00,000 and Lock ₹70,000 -> pullback to ₹70,000 exits all legs."
        },
        "cfgMtmTargetTrailStep": {
            title: "For Every Increase in Profit By (Trail Step)",
            desc: "Each time MTM rises by this increment above the activation threshold, the locked profit floor steps up.",
            example: "Step ₹20,000, Trail ₹15,000 -> at ₹1,20,000 MTM, lock steps from ₹70,000 to ₹85,000."
        },
        "cfgMtmTargetTrailVal": {
            title: "Trail Profit By (Step-Up Amount)",
            desc: "The amount (in ₹) added to your locked profit floor each time MTM advances by one Trail Step.",
            example: "Step = ₹20,000, Trail = ₹15,000 keeps 75% of every profit surge."
        },
        "cfgMtmTargetValue": {
            title: "Fixed Target Value (₹ / %)",
            desc: "Exact MTM profit amount (₹) or percentage (%) at which all open positions immediately square off.",
            example: "Fixed Target = ₹1,50,000 exits the entire strategy once combined MTM reaches +₹1,50,000."
        },
        "cfgMtmTargetReEntry": {
            title: "MTM Target Re-Entry",
            desc: "Determines what happens after overall MTM Target is hit.",
            options: [
                { name: "None", desc: "Exits and stays flat for the rest of the day.", example: "Recommended after booking full daily MTM target." },
                { name: "RE EXECUTE", desc: "Re-runs the strategy entry cycle using the configured leg settings.", example: "Take multiple portfolio profit cycles in one day." },
                { name: "RE ENTRY", desc: "Re-enters a fresh cycle at current live spot/ATM strikes.", example: "Fresh straddle at new spot after MTM target." }
            ],
            example: "Set 'None' to bank full portfolio profit without giving it back."
        },
        "cfgMtmTargetAction": {
            title: "MTM Target Action",
            desc: "Final state action when MTM Target or Trail floor hits.",
            options: [
                { name: "Square off all positions", desc: "Closes all open legs and hedges (leaves strategy enabled if MTM Target Re-Entry is configured).", example: "Closes all open trades cleanly." },
                { name: "Square off all positions & terminate algo", desc: "Closes all open legs/hedges AND marks the strategy TERMINATED for today so nothing else fires.", example: "Recommended when you want hard lock-out after target." }
            ],
            example: "Use 'Square off all positions & terminate algo' after target is booked."
        },
        "cfgMtmSlType": {
            title: "MTM Fixed Stoploss Type",
            desc: "Sets a hard strategy-wide maximum loss limit.",
            options: [
                { name: "None", desc: "Disables portfolio-level MTM SL (individual leg SLs still active).", example: "Use only leg-by-leg SLs." },
                { name: "Fixed Amount (₹)", desc: "Portfolio exits immediately if combined strategy MTM drops to or below -₹Value.", example: "Value = 100000 exits if net MTM touches -₹1,00,000." },
                { name: "Fixed %", desc: "Exits when MTM loss equals X% of initial total credit/debit value.", example: "50% MTM SL on ₹4,00,000 short premium = -₹2,00,000 max loss." }
            ],
            example: "Fixed Amount caps your worst-case daily rupee drawdown across all legs & slices."
        },
        "cfgMtmSlValue": {
            title: "MTM Stoploss Value (₹ / %)",
            desc: "The maximum loss magnitude. When combined MTM drops to or below -Value, all positions exit across all slices.",
            example: "Value 50000 -> squares off everything at -₹50,000 MTM."
        },
        "cfgMtmSlAction": {
            title: "MTM Stoploss Action",
            desc: "Final state action when overall MTM Stoploss is breached.",
            options: [
                { name: "Square off all positions", desc: "Squares off all open legs/hedges cleanly.", example: "Exits all legs while keeping strategy log visible." },
                { name: "Square off all positions & terminate algo", desc: "Squares off everything AND hard-terminates the strategy for the day to block any accidental re-entries.", example: "Recommended safety lock on max-loss days." }
            ],
            example: "Always terminate algo on max portfolio loss."
        },

        // ==================== SECTION 4: PREMIUM MATCHING & RANGE ====================
        "radPremNone": {
            title: "No Premium Matching (Immediate Entry)",
            desc: "Standard strike selection. Executes immediately at Start Time using your ATM/OTM/ITM strike rule.",
            example: "At 09:15:00, immediately sells ATM CE and ATM PE."
        },
        "radPremMaxDiff": {
            title: "Match Premiums with Maximum Difference",
            desc: "Waits or selects strikes such that |CE LTP − PE LTP| ≤ threshold (in Points or %).",
            example: "Max Diff ₹10 waits until CE & PE premiums differ by at most ₹10."
        },
        "radPremCloseTo": {
            title: "Premium Close To Target",
            desc: "Scans option chain and picks CE & PE strikes whose LTPs are closest to your target rupee premium.",
            example: "Target = ₹100 automatically finds nearest ~₹100 OTM strangle strikes."
        },
        "radPremRange": {
            title: "Premium Range (Min to Max)",
            desc: "Ensures both CE and PE leg premiums lie strictly within [Min ₹, Max ₹] before entry.",
            example: "Range 80 to 150 enters only when both premiums fall inside ₹80–₹150."
        },
        "cfgPremMaxDiffType": {
            title: "Max Difference Unit (Points vs Percent)",
            desc: "Selects whether the Maximum Difference threshold is measured in Rupees or Percentage.",
            options: [
                { name: "Points (₹)", desc: "Compares absolute rupee difference |CE LTP − PE LTP| ≤ Value.", example: "CE ₹180, PE ₹172 -> diff ₹8 ≤ ₹10 (matches)." },
                { name: "Percent (%)", desc: "Compares relative spread |CE − PE| / max(CE, PE) × 100 ≤ Value%.", example: "Max 10% allows ₹200 & ₹182, rejects ₹50 & ₹35 (30% diff)." }
            ],
            example: "Use Points (₹) for stable spreads or Percent (%) across varying expiries."
        },
        "cfgToggleCombinedPrem": {
            title: "Combined Premium Filter (Sum of Legs)",
            desc: "Adds a condition on (CE LTP + PE LTP) being Lower than (≤) or Higher than (≥) your ₹ threshold before entry.",
            example: "Higher than ₹200 avoids selling cheap dead-premium straddles on low-IV afternoons."
        },
        "cfgCombinedPremType": {
            title: "Combined Premium Comparator",
            desc: "Condition operator for combined CE + PE premium check.",
            options: [
                { name: "Lower than (≤)", desc: "Enters ONLY when (CE LTP + PE LTP) ≤ Threshold ₹.", example: "Lower than ₹250 avoids entering during extreme IV spikes." },
                { name: "Higher than (≥)", desc: "Enters ONLY when (CE LTP + PE LTP) ≥ Threshold ₹.", example: "Higher than ₹300 ensures sufficient premium cushion before selling." }
            ],
            example: "Use 'Higher than ≥ ₹220' to avoid low-VIX days."
        },
        "cfgPremFrequency": {
            title: "Condition Matching Frequency",
            desc: "How often live quotes are evaluated against your Premium Matching rules.",
            options: [
                { name: "LTP (Continuous Monitoring - <10ms)", desc: "Evaluates on every 25ms engine tick immediately.", example: "Fastest possible trigger once spread narrows." },
                { name: "1 sec (Quantiply Standard Cadence)", desc: "Evaluates once per second (1s snapshot).", example: "Matches standard Quantiply cadence." },
                { name: "5 sec (Wick & Noise Filter Cadence)", desc: "Evaluates every 5 seconds to ignore brief single-tick illiquid wicks.", example: "Good for thinly traded MCX contracts." }
            ],
            example: "Use 1 sec or Continuous for NIFTY, 5 sec for noisy far-month MCX options."
        },

        // ==================== SECTION 5: EXECUTION ORDER PARAMETERS ====================
        "cfgEntryOrderType": {
            title: "Entry Order Type",
            desc: "Determines how main leg entry orders are punched into Kotak Neo.",
            options: [
                { name: "Limit (L) / Stoploss Limit (SL-L)", desc: "Places a Limit order priced at Live Anchor ± Entry Buffer (safely inside exchange LPP/DPR bands) with Bid/Ask anchoring & optional Auto-Chase.", example: "Bid ₹140 with 3% buffer places SELL Limit @ ₹135.80 so it sweeps the book immediately without rogue spike fills." },
                { name: "Market (MKT)", desc: "Places a Market order (or ultra-tight Marketable Limit on NSE/MCX options where exchange disallows pure MKT).", example: "Fastest unconditional sweep when liquidity is deep." }
            ],
            example: "Use 'Limit (L) / SL-L' with Bid/Ask Anchoring + Auto-Chase for ultra-fast, slippage-protected fills on 200 lots."
        },
        "cfgHedgeOrderType": {
            title: "Hedge Order Type (Margin Saver)",
            desc: "Order pricing used specifically for Phase 1 BUY OTM Hedges so hedge margin activates instantaneously before Phase 2 SELL legs fire.",
            options: [
                { name: "Marketable Limit (Aggressive Buffer) [Quantiply Parity - Instant 0ms Fill]", desc: "Punches Limit BUY above Ask/LTP (up to Exchange Upper/LPP ceiling) across all parallel freeze slices simultaneously for zero-wait fill.", example: "8 slices of 25-27 lots NIFTY Hedge fill together inside 09:15:01." },
                { name: "Same as Main Legs", desc: "Uses the same Entry Order Type & Buffer configured for main legs.", example: "Conservative limit hedge entry if no urgency." }
            ],
            example: "Keep 'Marketable Limit' so main SELL legs fire within the exact same second without margin rejection."
        },
        "cfgEntryBufferType": {
            title: "Entry Buffer Type (Percentage / Points)",
            desc: "Unit used to calculate the limit-price protection buffer for entry Limit orders.",
            options: [
                { name: "Percentage", desc: "Buffer is a % of the anchor quote (BUY: Anchor × (1 + pct/100); SELL: Anchor × (1 − pct/100)).", example: "5% on ₹200 SELL = ₹190.00 limit; on ₹20 BUY = ₹21.00 limit." },
                { name: "Points", desc: "Buffer is a flat ₹/point offset regardless of option price (BUY: Anchor + pts; SELL: Anchor − pts).", example: "3 Points on ₹100 SELL = ₹97.00 limit." }
            ],
            example: "Use 3–5% Percentage buffer for balanced protection on both ₹300 ATM and ₹50 OTM strikes."
        },
        "cfgEntryBufferVal": {
            title: "Entry Buffer Value",
            desc: "Numeric buffer added to BUY limits or subtracted from SELL limits so orders cross the bid-ask spread immediately.",
            example: "Value = 5% on a ₹200 SELL sets limit ₹190.00 (fills immediately at best bid ~₹199.80)."
        },
        "cfgEntryMarketTimeoutSec": {
            title: "Entry Unfilled -> Market Timeout (secs)",
            desc: "If a Limit entry order remains unfilled on the exchange for N seconds across any freeze slice, automatically converts remaining qty to Marketable. Set 0 to disable.",
            example: "Set 3 secs so even 1 unfilled slice out of 8 chases and fills after 3s."
        },
        "cfgEntryDelaySide": {
            title: "Entry Delay Side (Hedge Sequencing)",
            desc: "Controls sequencing between Phase 1 (BUY hedges) and Phase 2 (SELL main legs).",
            options: [
                { name: "Delay entry of Sell positions (Buy Hedge first)", desc: "Executes ALL BUY hedge freeze slices in parallel first, confirms fill, waits Delay By seconds, then dispatches all SELL freeze slices.", example: "200 lots NIFTY: 8 Buy Hedge slices fill first (crediting ~₹2 Cr margin benefit) -> 8 Sell slices punch safely." },
                { name: "None (Buy Hedge first, 0s delay)", desc: "Still executes BUY hedges first for safety, then fires Phase 2 SELL legs with 0s extra sleep.", example: "Sub-second 09:15:01 total execution for both hedges and main straddle." }
            ],
            example: "Keep 0s delay (or 'None') for maximum speed once hedges confirm fill."
        },
        "cfgEntryDelaySec": {
            title: "Entry Delay By (seconds)",
            desc: "Extra wait time (in seconds) between BUY hedge fill confirmation and SELL leg placement. 0s fires SELL legs immediately.",
            example: "Keep 0s for same-second execution (09:15:01 hedges -> 09:15:01 sells)."
        },
        "cfgEntryBidAskAnchor": {
            title: "Anchor SELL/BUY Limit to Live Bid/Ask",
            desc: "Anchors SELL limit to min(LTP, Safe Bid) and BUY limit to max(LTP, Safe Ask), ignoring thin/stale depth >20% off LTP.",
            example: "At 09:15:01 open, prevents SELL limits from hanging behind a dropping Bid, while protecting against thin 1-lot dummy bids."
        },
        "cfgEntryChaseEnabled": {
            title: "Auto-Chase Unfilled Main Entry Orders",
            desc: "If any slice of a main entry order stays OPEN past Wait Before Chase (ms), modifies remaining open slices immediately to fresh Bid/Ask.",
            example: "Catches a lingering slice out of 8 slices within 450 ms instead of waiting 3–6 seconds."
        },
        "cfgEntryChaseWaitMs": {
            title: "Wait Before Chase (ms)",
            desc: "Milliseconds to wait after order ACK before first Bid/Ask price-chase modification (150–3000 ms).",
            example: "450 ms catches hung slices fast while letting normal instant fills settle."
        },
        "cfgEntryChaseMaxSteps": {
            title: "Max Chase Modify Attempts",
            desc: "Maximum number of modify_order price steps per chase cycle (1–6 attempts).",
            example: "3 attempts tracks fast price moves cleanly."
        },
        "cfgMktMaxBufferInr": {
            title: "Marketable Limit Max Buffer Cap (₹)",
            desc: "Maximum rupee slippage cap when converting Market orders into Exchange-Compliant Marketable Limits (clamped inside LPP/DPR).",
            example: "Default ₹15 guarantees fills on fast opening ticks while blocking extreme ₹50 freak spikes."
        },
        "cfgLegDispatchStaggerMs": {
            title: "Multi-Leg Dispatch Stagger (ms)",
            desc: "Tiny millisecond stagger between launching CE and PE slice groups (0–150 ms) to avoid Kotak API concurrency throttling.",
            example: "10–15 ms fires both legs almost simultaneously with zero RMS lock errors."
        },
        "cfgPrecisionEntryTrigger": {
            title: "Precision Pre-Scheduled Start Trigger",
            desc: "Arms a dedicated sub-second wake-up timer ~5s before Start Time and pre-warms broker auth/TLS for instant dispatch.",
            example: "Eliminates polling loop jitter at 09:15:00."
        },
        "cfgEntryStartOffsetMs": {
            title: "Start Time Execution Offset (ms)",
            desc: "Millisecond offset after exact Start Time (0–2000 ms) before firing entry orders so opening continuous depth ticks settle.",
            example: "200–250 ms fires at 09:15:00.250 and completes hedges + main legs inside 09:15:01."
        },
        "cfgExitOrderType": {
            title: "Exit Order Type",
            desc: "Order type used when squaring off legs on SL, Target, End Time, or manual Square-Off.",
            options: [
                { name: "Limit (L) / Stoploss Limit (SL-L)", desc: "Places Limit exit at Live Price ± Exit Buffer across all freeze slices, with optional Market Timeout.", example: "SELL leg exits via BUY Limit at LTP + 1% buffer." },
                { name: "Market (MKT)", desc: "Places Market / ultra-aggressive Marketable Limit across all slices for guaranteed instant exit.", example: "Best for rapid SL protection." }
            ],
            example: "Use Limit with 2–5% buffer or Market for reliable high-lot exits."
        },
        "cfgExitBufferType": {
            title: "Exit Buffer Type (Percentage / Points)",
            desc: "Unit for calculating the limit buffer on exit orders.",
            options: [
                { name: "Percentage", desc: "Exit limit moves by X% past live LTP/Bid/Ask so all exit slices cross spread immediately.", example: "5% on ₹200 BUY-to-close = ₹210.00 Limit." },
                { name: "Points", desc: "Exit limit shifts by flat ₹ Points past live quote.", example: "5 Points on ₹100 BUY-to-close = ₹105.00 Limit." }
            ],
            example: "Percentage 2–5% works uniformly across cheap and expensive strikes."
        },
        "cfgExitBufferVal": {
            title: "Exit Buffer Value",
            desc: "Buffer magnitude applied to Exit Limit and Advance Broker SL-L Limit prices (e.g. SL trigger ₹150 + 5% -> Limit ₹157.50).",
            example: "5% prevents SL-L orders from remaining unfilled ('OPEN') when price jumps past the trigger!"
        },
        "cfgExitMarketTimeoutSec": {
            title: "Exit Unfilled -> Market Timeout (secs)",
            desc: "If an exit Limit slice stays unfilled for N seconds, converts remaining qty to Marketable Limit. 0 = disabled.",
            example: "2 secs guarantees all 8 exit slices finish cleanly."
        },
        "cfgExitDelaySide": {
            title: "Exit Delay Side",
            desc: "Sequencing between Phase 1 (Exiting SELL main legs) and Phase 2 (Exiting BUY hedges).",
            options: [
                { name: "Delay exit of Buy positions (Exit Sell first)", desc: "Squares off ALL SELL main slices first, confirms fill, waits Delay By secs, then exits BUY hedges so you never incur naked short peak-margin penalty.", example: "CRITICAL for 200-lot deployments! Exits 8 Sell slices before closing 8 Hedge slices." },
                { name: "None (Exit Sell first, 0s delay)", desc: "Exits SELL slices first, then immediately exits BUY hedges with 0s pause.", example: "Fastest safe square-off sequence." }
            ],
            example: "Always exit SELL legs before BUY hedges to prevent peak-margin shortfall."
        },
        "cfgExitDelaySec": {
            title: "Exit Delay By (seconds)",
            desc: "Seconds to wait after all SELL legs exit before closing BUY hedges (when Delay Side is enabled).",
            example: "0–1s for speed; 2–3s if your broker RMS needs settlement time on huge lots."
        },
        "cfgSlOrderPlacement": {
            title: "SL Order Placement (Individual Leg)",
            desc: "Global default routing for individual leg Stoploss orders.",
            options: [
                { name: "Place in advance with broker (0ms Exchange SL - Fastest)", desc: "Punches resting SL-L order(s) directly onto Kotak Neo across every freeze slice immediately after entry fill.", example: "8 resting SL-L orders wait on NSE matching engine for instant spike trigger." },
                { name: "Keep with self (Software trigger)", desc: "Monitors live price continuously in platform engine and fires exit slices on SL breach.", example: "Avoids visible exchange SL orders / broker DPR checks." }
            ],
            example: "Use 'Place in advance with broker' for instant protection on large quantities."
        },
        "cfgTargetOrderPlacement": {
            title: "Target Order Placement (Individual Leg)",
            desc: "Global default routing for individual leg Target orders.",
            options: [
                { name: "Place in advance (Broker Limit - OCO)", desc: "Punches resting Target LIMIT order(s) onto Kotak Neo across all freeze slices (auto-clamped to MCX/NSE DPR floor/ceiling so exchange never rejects).", example: "Catches fast target spikes directly on exchange orderbook." },
                { name: "Keep with self (Send to broker upon trigger)", desc: "Monitors target in platform and fires Limit/Market exit once LTP crosses target.", example: "Useful when target is deep below exchange DPR lower circuit." }
            ],
            example: "Platform auto-clamps Advance Target inside DPR bounds for MCX & NSE."
        },
        "cfgSlPlacementDelaySec": {
            title: "SL Placement Delay (Individual Leg)",
            desc: "Seconds to wait after entry fill before submitting advance SL/Target orders to broker.",
            example: "0 secs places SL immediately upon entry fill."
        },
        "cfgMtmSlDelaySec": {
            title: "SL Placement Delay (MTM SL)",
            desc: "Seconds after entry before MTM Stoploss monitoring becomes active (ignores opening 1–2s spread noise).",
            example: "Set 3 secs to ignore wide 09:15:00 bid-ask spreads."
        },

        // ==================== SECTION 6: SL & TARGET PRICE BASIS ====================
        "cfgRefPriceMode": {
            title: "Initial Entry SL/Target Anchor",
            desc: "Reference price used to compute SL & Target ONLY for Initial Entry trades.",
            options: [
                { name: "Actual Broker Fill Price (Standard - No Wait)", desc: "Uses the weighted-average actual fill price across all freeze slices immediately upon fill.", example: "Filled 200 lots @ ₹142.35 avg -> 50% TGT = ₹71.18, 66% SL = ₹236.30." },
                { name: "Entry Minute Candle Close (e.g. 09:15:10 → 09:15 Close @ 09:16:00)", desc: "Protects immediately using fill price, then auto-modifies all resting SL/Target slices at the close of the entry minute candle (:00) to match AlgoTest/Stockmock backtests.", example: "Enter @ 09:15:01 -> locks finalized 09:15 1m exchange candle close at 09:16:00." },
                { name: "Previous 1-Min Candle Close (T-1 Close - 0ms Delay)", desc: "Immediately anchors to the ALREADY COMPLETED previous minute's close price with zero waiting.", example: "Enter at 10:15:00 -> uses finalized 10:14 1m close right away (zero double-modify!)." },
                { name: "Entry Minute Candle Open (e.g. 09:15:00 Open)", desc: "Anchors SL/Target to the Open price of the entry minute's 1m candle.", example: "09:15 Open = ₹145.00 anchors SL/TGT immediately." },
                { name: "Specific Benchmark Time Candle Close (AlgoTest Parity)", desc: "Locks to the exact 1-minute candle close at the Benchmark Time you specify.", example: "Enter 09:15:01 -> lock at 09:16:00 candle close." },
                { name: "Underlying Index Spot Close (AlgoTest Spot Parity)", desc: "Anchors UL% / UL pts rules to Underlying Spot's benchmark candle close.", example: "Spot 09:16 Close = 25,850." }
            ],
            example: "Use 'Previous 1-Min Candle Close' at 10:15:00 for instant settled candle close without a second modify."
        },
        "cfgBenchmarkTime": {
            title: "Benchmark Candle Time (HH:MM:SS)",
            desc: "When 'Specific Benchmark Time Candle Close' is selected, specifies the exact 1-minute candle whose close price locks SL & Target.",
            example: "Set 09:16:00 to anchor all SL/Target percentages to the 09:16 1-minute candle close."
        },
        "grp_benchmark_scope": {
            title: "Re-Entry SL/Target Anchor",
            desc: "Reference price used to compute SL & Target specifically for RE-ENTRY / RE-EXECUTE trades.",
            options: [
                { name: "Exit Minute Candle Close", desc: "Anchors re-entry leg's SL/TGT to the 1-min candle close of the minute the prior leg exited.", example: "Exit @ 12:10:14 -> re-entry @ 12:11:00 immediately locks 12:10 close." },
                { name: "Re-Entry Minute Candle Open", desc: "Anchors to the opening tick of the minute in which re-entry executes.", example: "Re-entry at 12:11:01 locks 12:11 Open." },
                { name: "Actual Broker Fill Price", desc: "Uses actual weighted-average fill price of the re-entry order.", example: "Always matches real traded fill across all slices." },
                { name: "Previous 1-Min Candle Close (T-1)", desc: "Locks immediately to the completed T-1 minute candle close.", example: "Re-entry at 12:11:00 -> uses finalized 12:10 close with 0ms delay." },
                { name: "Inherit Initial Entry Anchor", desc: "Reuses morning's locked initial reference price (e.g., for Re-Cost strategies).", example: "Keeps all re-entries aligned to morning cost." },
                { name: "Wait for Re-Entry Candle Close (+1 Min Wait)", desc: "Uses actual fill price during the first minute, then locks re-entry candle's close at the next :00.", example: "Enter 12:11:05 -> finalizes 12:11 close at 12:12:00." }
            ],
            example: "Pair Initial 'Entry Minute Candle Close' with Re-Entry 'Previous 1-Min Candle Close (T-1)' for zero-lag backtest parity."
        },
        "cfgBenchmarkInterimMode": {
            title: "Interim Protection (While Candle Forms)",
            desc: "Defines how a trade is protected during the seconds while the benchmark candle is still forming.",
            options: [
                { name: "Actual Traded Fill as Interim SL/Target (Zero Naked Risk) [Recommended]", desc: "Punches immediate protective SL/Target based on your actual fill price, then auto-modifies at candle close.", example: "Never leaves 200 lots naked for even 1 second." },
                { name: "Strict Pure Backtest (No SL/Target until Candle Completes)", desc: "Holds off SL/Target placement until the benchmark candle closes (higher risk during flash spikes).", example: "Pure historical backtest simulation." },
                { name: "Entry Candle Open as Interim SL/Target", desc: "Uses entry minute's Open price as interim anchor until Close is available.", example: "Consistent candle-based interim anchor." }
            ],
            example: "Always use 'Actual Traded Fill as Interim SL/Target' for live capital safety."
        },
        "cfgBenchmarkMaxDevPct": {
            title: "Max Candle-vs-Fill Deviation Cap (%)",
            desc: "Safety cap against freak illiquid candle-close spikes. If 1m candle close differs from actual fill by more than X%, reference is capped at Fill ± X% (0 = Off).",
            example: "Fill ₹150, freak candle close ₹210 (+40%). With Cap = 10%, ref is capped at ₹165."
        },
        "cfgBenchmarkBrokerAction": {
            title: "Broker Advance Orders Action",
            desc: "How resting Kotak Neo SL/Target slices are updated when the benchmark candle closes.",
            options: [
                { name: "Auto-Modify Resting Broker SL/Target on Candle Close (Zero-Latency)", desc: "Calls parallel modify_order across all open SL & Target slices in-place under per-position lock.", example: "Updates 8 SL slices + 8 Target slices simultaneously with zero margin re-block." },
                { name: "Cancel & Re-place Orders on Broker upon Candle Close", desc: "Cancels old SL/Target slices first and places fresh orders at new levels.", example: "Use only if broker rejects in-place modifications for a contract." }
            ],
            example: "'Auto-Modify' is fastest and prevents double margin locks."
        },

        // ==================== SECTION 7: RE-EXECUTION & MARGIN SAFETY GUARDS ====================
        "cfgReExecuteMethod": {
            title: "Re-Execute Method",
            desc: "Determines exact timing when a re-entry order fires after a leg hits SL or Target.",
            options: [
                { name: "Immediate (0ms - Instant on SL/Target Breach)", desc: "Fires re-entry immediately as soon as the exit fill settles.", example: "Best for rapid scalping or immediate hedge-aligned re-cost." },
                { name: "Candle Close (Stockmock) - Wait until next minute :00", desc: "Waits until the end of the exit minute (:00) so brief intra-minute wicks settle.", example: "Leg exits at 10:12:24 -> re-enters cleanly at 10:13:00." },
                { name: "Next Minute Open - Wait until next minute :01", desc: "Fires at :01 of the next minute after fresh opening quotes populate.", example: "Exit at 10:12:24 -> enters at 10:13:01." },
                { name: "Complete 1-Minute Bar - 60s Cooldown Delay", desc: "Waits 1 full 60-second bar after exit before re-entering.", example: "Avoids choppy same-minute stop-out & instant re-entry." }
            ],
            example: "Select 'Candle Close (Stockmock)' to match standard Stockmock / AlgoTest re-entry behavior."
        },
        "cfgReExecuteOrderDelaySec": {
            title: "Re-Execute Order Delay (secs)",
            desc: "Extra cooldown delay (in seconds) after exit fill before placing the re-entry order.",
            example: "Set 0s for immediate execution after trigger, or 3s for broker margin credit settlement on very large lots."
        },
        "cfgReExecuteTriggerFilter": {
            title: "Trigger Re-Execution On",
            desc: "Controls which exit type triggers automatic re-entries.",
            options: [
                { name: "Both Stoploss & Target Breaches", desc: "Triggers re-entry when a leg hits either its Stoploss or its Target (up to each side's count).", example: "Keeps both straddle legs active all day." },
                { name: "Stoploss Hits Only (Ignore Targets)", desc: "Re-enters only when stopped out; banked Target wins stay closed.", example: "Preserve winning exits without re-risking profit." },
                { name: "Target Hits Only (Ignore Stoploss)", desc: "Rolls/re-enters winning Target sides while keeping SL hits permanently out.", example: "Cut losing trend side once and re-sell decaying side." }
            ],
            example: "Use 'Both Stoploss & Target Breaches' for symmetric straddle re-centering."
        },
        "cfgMarginExitGraceSec": {
            title: "Margin Error Grace Countdown",
            desc: "Grace countdown shown on screen if Kotak RMS reports Insufficient Margin during entry or re-entry.",
            options: [
                { name: "15 Seconds Grace (Recommended - Allows Manual Choice)", desc: "Gives 15s banner countdown before auto-squaring off opposing naked legs.", example: "Enough time to cancel or let Auto-Trim resolve." },
                { name: "10 Seconds Grace Buffer / 30 Seconds Grace Buffer", desc: "Shorter or longer response window.", example: "Use 10s for tighter risk control." },
                { name: "0 Seconds (Immediate Square-Off on Margin Error)", desc: "Immediately squares off open legs with zero countdown if a margin rejection happens.", example: "Strictest automated protection." }
            ],
            example: "15 Seconds Grace gives manual visibility while protecting against naked exposure."
        },
        "cfgReEntryPlacement": {
            title: "Re-Cost / Re-Entry Order Placement",
            desc: "Controls how SL/Target orders are routed for newly created Re-Entry legs.",
            options: [
                { name: "Place in Advance with Broker (Kotak Neo OMS)", desc: "Automatically submits advance SL-L & Target Limit slices to Kotak Neo on every re-entered leg.", example: "Keeps re-entries protected by 0ms exchange stops." },
                { name: "Keep with Platform (Platform Trigger Monitoring)", desc: "Monitors SL/Target for re-entered legs continuously in platform software.", example: "Saves order modifications during rapid churning." }
            ],
            example: "Use 'Place in Advance with Broker' for full OCO protection on re-entries."
        },
        "grp_hedge_preshift": {
            title: "Hedge Pre-Shift & Margin Window",
            desc: "Automatically rolls/shifts the associated OTM hedge 2.5s before a re-entry fires so full margin benefit stays active.",
            example: "When spot moves 400 pts and a new strike re-enters, hedge pre-shifts first."
        },
        "cfgAutoReleaseMarginReEntry": {
            title: "Auto-Release Margin for Re-Execution",
            desc: "Temporarily cancels opposing legs' resting advance Target/SL orders during a re-entry to free blocked Kotak margin, then reinstates all slices immediately after.",
            example: "Prevents false 'Insufficient Margin' errors when Kotak Neo blocks extra margin for resting exit orders on 200 lots."
        },
        "cfgAutoHandlingSl": {
            title: "Auto-Handling of Unexpected SL Cancellations",
            desc: "Continuously monitors resting broker SL orders. If cancelled externally or rejected by broker, automatically takes over live SL monitoring on platform.",
            example: "Zero gap protection even if exchange/broker cancels a resting order."
        },
        "cfgAutoExitMargin": {
            title: "Auto Exit on Margin Error",
            desc: "If any leg fails due to RMS margin shortfall, starts the grace countdown and auto-squares off open positions to prevent naked exposure.",
            example: "Protects account equity automatically if hedge or short leg is rejected for funds."
        },

        // ==================== SECTION 8: UNIFIED QUANTITY SIZING & DAY-LOCK SYMMETRY ====================
        "cfgToggleDayLockSymmetry": {
            title: "Day-Lock Symmetry (Lock Initial Lots)",
            desc: "Computes Auto / Per-Lot Capital lots ONCE at initial entry and locks that exact lot count for all subsequent CE/PE re-entries today, keeping legs symmetric 1:1.",
            example: "If morning entry calculates 200 lots, all CE & PE re-entries stay locked at 200 lots even if intraday MTM fluctuates."
        },
        "cfgToggleAutoTrimSymmetric": {
            title: "Auto-Trim Opposing Legs if Margin Drops",
            desc: "If a re-entry occurs after a loss and Available Margin only affords fewer lots than locked_day_lots, trims excess lots from the running opposing leg first so both stay equal 1:1.",
            example: "CE running 200 lots, margin now supports 185 lots for PE -> trims 15 lots from CE and enters 185 lots PE (185 vs 185)."
        },
        "cfgToggleProfitCushion": {
            title: "Profit-Released Cushion",
            desc: "Starts with your protective Base Cushion/Lot in Auto mode, then drops it to Reduced Cushion/Lot once your profit or time trigger fires — unlocking capital for extra lots.",
            example: "₹15,000/lot cushion drops to ₹3,000/lot after +₹1,00,000 MTM."
        },
        "cfgReducedCushionMargin": {
            title: "Reduced Cushion Margin (₹/lot)",
            desc: "The lower cushion per lot applied once Profit-Released Cushion triggers.",
            example: "Set ₹3,000 once safely in profit."
        },
        "cfgCushionReleaseTrigger": {
            title: "Cushion Release Trigger Condition",
            desc: "Selects what condition unlocks the Reduced Cushion in Auto mode.",
            options: [
                { name: "MTM Reaches +₹X", desc: "Releases cushion once strategy MTM reaches or exceeds +MTM Threshold ₹.", example: "Drops cushion once strategy hits +₹1,00,000." },
                { name: "Move SL to Cost", desc: "Releases cushion automatically once one leg finishes and the surviving leg's SL moves to Cost.", example: "Risk is at breakeven -> capital efficiency unlocks." },
                { name: "Either MTM or SL-to-Cost", desc: "Triggers whichever happens first.", example: "Releases early on either +₹1L MTM or SL-to-Cost." },
                { name: "After Specific Time", desc: "Releases cushion at the configured IST Release Time regardless of MTM.", example: "Set 12:30:00 for afternoon theta window." }
            ],
            example: "Choose 'Either MTM or SL-to-Cost' for dynamic capital scaling."
        },
        "cfgCushionReleaseMtmThreshold": {
            title: "MTM Profit Threshold (₹)",
            desc: "Strategy MTM profit (in ₹) required to trigger Profit-Released Cushion.",
            example: "Set 100000 to unlock reduced cushion after +₹1,00,000 profit."
        },
        "cfgCushionReleaseTime": {
            title: "Cushion Release Time (IST)",
            desc: "IST time (HH:MM:SS) when cushion drops under 'After Specific Time'.",
            example: "12:30:00."
        },
        "cfgToggleCushionReleaseLatch": {
            title: "Latch Reduced Cushion for Rest of Day",
            desc: "Keeps the reduced cushion active for the remainder of the trading day once triggered.",
            example: "Prevents bouncing back if MTM fluctuates slightly around threshold."
        },
        "cfgTogglePreflightMarginSync": {
            title: "T-10s Pre-Flight Margin Sync",
            desc: "Refreshes live Kotak Neo basket margin and Available Margin N seconds before Start Time so Auto / Per-Lot Capital uses exact same-day numbers before entry fires.",
            example: "Calibrates at 09:14:50 for a 09:15:00 strategy."
        },
        "cfgPreflightLeadSec": {
            title: "Pre-Flight Lead Time (seconds)",
            desc: "Seconds before Start Time (3–60s) when Pre-Flight Margin Sync runs.",
            example: "10 secs syncs fresh margin at T-10s."
        },
        "cfgTogglePreflightLiveQuotes": {
            title: "Use Live Option Quotes for Margin Sync",
            desc: "Uses live ATM/OTM premiums during Pre-Flight Margin Sync for exact margin calculation.",
            example: "Reflects real expiry-day option premiums accurately."
        },
        "cfgToggleNoReEntryAfter": {
            title: "Enable No Re-Entry After Cutoff",
            desc: "Enables the time cutoff beyond which no fresh re-entries are punched.",
            example: "Enable and set 14:45:00 on NSE."
        },
        "cfgToggleMtmTarget": {
            title: "Enable MTM Target & Lock-and-Trail",
            desc: "Activates portfolio-level MTM Target and Lock & Trail engine.",
            example: "Turn OFF if using only leg-level targets."
        },
        "cfgToggleMtmSl": {
            title: "Enable MTM Stoploss",
            desc: "Activates portfolio-level maximum MTM loss circuit breaker.",
            example: "Protect overall capital with a hard -₹X portfolio stop."
        },
        "cfgCombinedPremVal": {
            title: "Combined Premium Threshold (₹)",
            desc: "Sum of CE + PE premium required to satisfy Combined Premium Filter.",
            example: "Value = 300."
        },
        "cfgPremMaxDiffVal": {
            title: "Max Premium Difference Value",
            desc: "Threshold for |CE − PE| premium matching.",
            example: "15 points or 10%."
        },
        "cfgPremCloseToVal": {
            title: "Close-To Premium Target (₹)",
            desc: "Target rupee premium when selecting OTM strikes closest to ₹X.",
            example: "₹100 picks ~₹100 CE & PE."
        },
        "cfgPremRangeMin": {
            title: "Premium Range Minimum (₹)",
            desc: "Minimum premium allowed per leg when Premium Range matching is active.",
            example: "₹80."
        },
        "cfgPremRangeMax": {
            title: "Premium Range Maximum (₹)",
            desc: "Maximum premium allowed per leg when Premium Range matching is active.",
            example: "₹150."
        },

        // ==================== SECTION 9: STRADDLE LATCHER ====================
        "cfgToggleStraddleLatcher": {
            title: "Straddle Latcher (0DTE Auto-Recenter)",
            desc: "Master toggle for dynamic Straddle Latcher. Automatically rolls legs back toward live ATM across all freeze slices when spot breaches your safe band.",
            example: "On CRUDEOILM at 7800, if spot drops to 7650 (>2 strikes), Latcher rolls open slices to 7650."
        },
        "cfgToggleLatcherSection": {
            title: "Enable Straddle Latcher Auto-Recenter",
            desc: "Activates or pauses the Straddle Latcher engine for this strategy.",
            example: "Enable on trending expiry days to keep straddles centered."
        },
        "cfgLatcherRollStyle": {
            title: "Which Leg(s) to Move (Roll Style)",
            desc: "Controls which leg(s) are squared off and re-entered during a Latcher shift.",
            options: [
                { name: "Move Both CE & PE (Full Straddle)", desc: "Exits both CE & PE (and realigns hedges) and re-enters centered straddle/strangle at new ATM.", example: "7800 CE+PE -> 7950 CE+PE." },
                { name: "Move Only CE", desc: "Rolls only Call leg(s) toward new ATM while leaving PE untouched.", example: "Market drops: roll profitable 7800 CE down to 7650 CE to collect fresh credit." },
                { name: "Move Only PE", desc: "Rolls only Put leg(s) toward new ATM while leaving CE untouched.", example: "Market rallies: roll 7800 PE up to 7950 PE." },
                { name: "Move Untested Leg Only (Winning Side)", desc: "Automatically detects whichever leg is OTM/profitable and rolls only that winning leg closer to spot.", example: "Spot rallies -> rolls OTM PE up; Spot falls -> rolls OTM CE down." },
                { name: "Move Tested Leg Only (ITM Side)", desc: "Rolls the challenged ITM leg to the new strike while leaving OTM leg alone.", example: "Defend the threatened side directly." }
            ],
            example: "'Move Both CE & PE' keeps a true delta-neutral straddle; 'Move Untested Leg Only' acts like an auto-inverting strangle."
        },
        "cfgLatcherCheckMode": {
            title: "Latcher Monitoring Mode",
            desc: "Defines the timing cadence for evaluating whether spot has left the safe band.",
            options: [
                { name: "Clock-Aligned (Minutes)", desc: "Evaluates cleanly at exact wall-clock minute boundaries (:00, :05, :15, :30...).", example: "Interval 15 checks at 10:15, 10:30, 10:45 IST." },
                { name: "Fast Interval (Seconds)", desc: "Evaluates every N seconds continuously from entry.", example: "Interval 30 checks every 30 seconds." },
                { name: "Continuous (Every Tick ~1s)", desc: "Evaluates continuously every ~1 second with zero interval wait.", example: "Fastest response for tight scalping." },
                { name: "Elapsed Timer (Minutes)", desc: "Evaluates N minutes after entry or after the previous Latcher shift.", example: "Shifted at 10:07 with Interval 10 -> next check at 10:17." }
            ],
            example: "Use Clock-Aligned 5m or 15m + Emergency Bypass for clean noise-free rolling."
        },
        "cfgLatcherIntervalVal": {
            title: "Check Interval (Minutes / Seconds)",
            desc: "Minutes (for Clock-Aligned / Elapsed) or Seconds (for Fast Interval) between distance checks.",
            example: "Interval = 5 under Clock-Aligned checks every 5 minutes."
        },
        "cfgLatcherComparator": {
            title: "Shift Trigger Rule (Comparator)",
            desc: "Threshold comparison against Safe Band Distance.",
            options: [
                { name: "More than (> N strikes)", desc: "Triggers strictly when distance exceeds N strikes (e.g., for N=2, shifts at ≥3 strikes away).", example: "7800 with >2: 7700–7900 safe; shifts at 7650 / 7950." },
                { name: "At least (>= N strikes)", desc: "Triggers as soon as distance hits N strikes (inclusive).", example: "7800 with >=2 shifts immediately at 7700 / 7900." }
            ],
            example: "'More than > 2' gives full 2-strike breathing room."
        },
        "cfgLatcherTriggerDist": {
            title: "Safe Band Distance (Strikes Away)",
            desc: "Allowed strike drift from straddle anchor before Latcher rolls (supports 0.5 increments).",
            example: "Distance = 2 on NIFTY (step 50) = ±100 pts safe zone."
        },
        "cfgLatcherTargetOffset": {
            title: "Move Offset (Strikes from ATM)",
            desc: "Number of strike steps away from live ATM for newly rolled strikes (0 = exact ATM).",
            example: "Offset 0 rolls right onto ATM; Offset 1 creates a 1-strike OTM strangle."
        },
        "cfgLatcherTargetOffsetMode": {
            title: "Target Offset Direction",
            desc: "How Move Offset is applied relative to live ATM when rolling.",
            options: [
                { name: "Behind ATM (Lagging)", desc: "Places new strikes N steps behind the direction spot moved from.", example: "Spot rallies 7200->7350, Offset 1 -> rolls to 7300 CE+PE." },
                { name: "OTM Strangle (CE+N / PE-N)", desc: "Always places CE at ATM+N and PE at ATM−N.", example: "ATM 7350, Offset 1 -> 7400 CE + 7300 PE." },
                { name: "Ahead of ATM (Leading)", desc: "Places new strikes N steps ahead in the trend direction.", example: "Spot rallies 7200->7350, Offset 1 -> rolls to 7400 CE+PE." }
            ],
            example: "'Behind ATM' avoids over-chasing reversals; 'OTM Strangle' gives wider range."
        },
        "cfgLatcherEmergencyBypass": {
            title: "Instant Emergency Bypass",
            desc: "Overrides clock/timer waits and rolls instantaneously if spot surges >= Emergency Strikes.",
            example: "Spot jumps 4 strikes mid-candle -> rolls immediately without waiting for 15m clock."
        },
        "cfgLatcherEmergencyDist": {
            title: "Emergency Bypass Threshold (Strikes >=)",
            desc: "Strike distance triggering immediate Emergency Bypass roll.",
            example: "Trigger 2, Emergency 4."
        },
        "cfgLatcherMaxShifts": {
            title: "Max Shifts Per Day (0 = Unlimited)",
            desc: "Daily cap on total Latcher rolls.",
            example: "Max Shifts = 5 stops endless whipsaw rolling."
        },
        "cfgLatcherCooldownSec": {
            title: "Cooldown After Shift (Seconds)",
            desc: "Mandatory pause after a roll completes before evaluating the next shift.",
            example: "15–30s lets Kotak margin & quotes settle cleanly."
        },
        "cfgLatcherConfirmSec": {
            title: "Wick Hold Confirmation (Seconds)",
            desc: "Requires ATM to remain outside Safe Band continuously for N seconds before rolling (ignored by Emergency Bypass).",
            example: "10s filters 2-second flash spikes."
        },
        "cfgLatcherNoShiftAfter": {
            title: "No-Latch After Time Cutoff (IST)",
            desc: "Stops opening new Latcher shifts after this IST time.",
            example: "15:10:00 (NSE) or 23:10:00 (MCX)."
        },
        "cfgLatcherPauseAboveMtm": {
            title: "Pause Latcher Above MTM (₹, 0 = Off)",
            desc: "Holds current straddle steady once strategy MTM exceeds +₹X to lock theta decay without roll slippage.",
            example: "Pause above +₹50,000 MTM."
        },
        "cfgLatcherMinRollCredit": {
            title: "Min Combined Roll Credit (₹, 0 = Off)",
            desc: "Skips rolling if combined target-strike CE+PE premium is below ₹X.",
            example: "Skip worthless ₹2 expiry rolls."
        },
        "cfgLatcherPauseReentry": {
            title: "Pause Latcher During Re-Entry",
            desc: "Pauses Latcher while any leg is in an active SL/Target re-entry cycle.",
            example: "Prevents race conditions between leg re-entry and latcher."
        },
        "cfgLatcherRealignHedges": {
            title: "Auto-Realign Hedges on Shift",
            desc: "Checks associated OTM hedges after every shift and widens/rolls them across all slices if too close or too far.",
            example: "Keeps all 200-lot hedges margin-valid after shifting 300+ pts."
        },
        "cfgLatcherMaxLoss": {
            title: "Max Roll Loss Stop (₹, 0 = Off)",
            desc: "Pauses Latcher rolling if total strategy MTM falls to -₹X.",
            example: "Stops choppy whipsaw rolls once loss reaches threshold."
        },
        "latcherQuickPresetsLabel": {
            title: "Quick Cadence Presets",
            desc: "One-click buttons setting Monitoring Mode + Check Interval and enabling Latcher.",
            example: "Click '5m' or '15m' for instant setup."
        },
        "latcherLiveRulePreview": {
            title: "Live Latcher Rule Summary",
            desc: "Plain-English summary of active Latcher configuration.",
            example: "Shows leg scope, cadence, trigger distance, shift cap & bypass."
        },
        "latcherSafeBandExample": {
            title: "Dynamic Safe Band Example",
            desc: "Live numeric strike band calculation for the chosen Underlying.",
            example: "Displays exact breakout strikes dynamically."
        },
        "straddleLatcherLiveBadge": {
            title: "Live Straddle Latcher Status",
            desc: "Telemetry pill showing current anchor, safe band, live ATM drift, shifts used, and next check countdown.",
            example: "'Straddle 7500 | ATM 7500 | Shifts 0/5'."
        },

        // ==================== OTHER MODALS, FILTERS & LIVE LEG DROPDOWNS ====================
        "newAlgoPreset": {
            title: "Strategy Template Preset",
            desc: "Pre-populates leg structure & default protections when creating a new strategy.",
            options: [
                { name: "Short Straddle (ATM CE + PE Sell)", desc: "Adds 1 SELL ATM CE + 1 SELL ATM PE with dynamic hedges & standard targets.", example: "Classic non-directional theta decay template." },
                { name: "Short Strangle (OTM CE + PE Sell)", desc: "Adds OTM CE + OTM PE sells for wider breakeven range.", example: "Sell 4-OTM CE + 4-OTM PE." },
                { name: "Iron Condor (OTM Sell + Far OTM Buy Hedges)", desc: "Explicit OTM Short legs + Far OTM Buy wings.", example: "Defined-risk range-bound strategy." },
                { name: "Iron Fly (ATM Sell + OTM Wings Buy)", desc: "ATM Short Straddle + OTM protective Buy wings.", example: "High premium collection with capped tail risk." },
                { name: "Blank / Custom Strategy", desc: "Starts empty so you can add custom multi-leg combinations manually.", example: "Calendar spread or ratio backspread." }
            ],
            example: "Choose 'Short Straddle' and pick NIFTY or CRUDEOILM."
        },
        "newAlgoUnderlying": {
            title: "New Strategy Underlying",
            desc: "Initial underlying instrument assigned to all template legs.",
            options: UNDERLYING_DROPDOWN_OPTIONS,
            example: "Defaults trading hours (09:15 for NSE/BSE, 09:00–23:30 for MCX) automatically."
        },
        "legSettingsMultipleSelect": {
            title: "Multiple Strike Filter",
            desc: "Rounds strike selection to broader multiples on high-step underlyings.",
            options: [
                { name: "None", desc: "Uses every available exchange strike step.", example: "NIFTY uses all 50-pt strikes (25800, 25850, 25900)." },
                { name: "500/100 multiple", desc: "Restricts strikes to round 100/500 multiples for maximum orderbook liquidity.", example: "NIFTY picks only 25800, 25900, 26000 (skips 25850)." }
            ],
            example: "Choose '500/100 multiple' if deploying huge lots needing deepest liquidity."
        },
        "legSettingsHedgeInitialOtm": {
            title: "Hedge Initial Distance (OTM Steps)",
            desc: "Sets how many strike steps Out-of-the-Money the protective BUY hedge is bought relative to the short strike at initial entry.",
            options: [
                { name: "OTM 5 .. OTM 10", desc: "Tighter protective wing: higher hedge cost, lowest margin & tightest tail cap.", example: "OTM 8 on NIFTY = 400 pts away." },
                { name: "OTM 12 .. OTM 20 (Recommended)", desc: "Balanced cheap OTM wing: pennies of theta decay while keeping full Kotak SPAN margin benefit (~65% off).", example: "OTM 20 on NIFTY = 1000 pts away (~₹4–₹8 premium)." },
                { name: "OTM 21 .. OTM 30", desc: "Deep cheap wing: ultra-low hedge cost (verify strike liquidity on MCX).", example: "OTM 25 on NIFTY = 1250 pts away." }
            ],
            example: "OTM 15–20 gives best margin-per-rupee efficiency on NIFTY."
        },
        "legSettingsHedgeResetOtm": {
            title: "Hedge Reset Distance on Re-Entry (OTM Steps)",
            desc: "Target OTM distance used if the hedge auto-rolls/resets during re-entries or Latcher shifts.",
            options: [
                { name: "OTM 5 .. OTM 30", desc: "Keeps hedge within liquid OTM distance from the new rolled short strike.", example: "Set OTM 15–20 matching Initial Distance." }
            ],
            example: "Prevents hedges from drifting too far out or crossing in-the-money after large spot moves."
        },
        "candleRefFieldSelect": {
            title: "Candle Reference OHLC Field",
            desc: "Selects which price component of a historical 1-minute candle anchors SL & Target inside the Candle Inspector.",
            options: [
                { name: "Close", desc: "Final closing price of that 1-minute candle (AlgoTest/Stockmock standard).", example: "09:15 Candle Close = ₹142.50." },
                { name: "Open", desc: "Opening tick of that minute.", example: "09:15 Candle Open." },
                { name: "High / Low", desc: "Extreme High or Low tick reached inside that minute.", example: "Anchor SL against 09:15 wick high." },
                { name: "Midpoint (H+L)/2", desc: "Midpoint average of High and Low.", example: "(150+140)/2 = ₹145." },
                { name: "Pivot (H+L+C)/3", desc: "Typical price average of High, Low, Close.", example: "(150+140+145)/3 = ₹145." }
            ],
            example: "Choose 'Close' for standard backtest parity."
        },
        "orderbookOptionTypeSelect": {
            title: "Orderbook Option Filter",
            desc: "Filters broker orderbook rows by option type.",
            options: [
                { name: "All (CE/PE)", desc: "Shows both Calls and Puts.", example: "Full audit view." },
                { name: "Call (CE) / Put (PE)", desc: "Isolates only CE or only PE orders.", example: "Check all 8 CE slices separately." }
            ],
            example: "Filter by PE when verifying PE hedge + sell slices."
        },
        "orderbookSideSelect": {
            title: "Orderbook Side Filter",
            desc: "Filters orderbook rows by transaction direction.",
            options: [
                { name: "All Sides", desc: "Shows both BUY and SELL orders.", example: "Full ledger." },
                { name: "Buy / Sell", desc: "Shows only BUY (entries/hedges/exits) or only SELL orders.", example: "Verify all BUY hedges filled before SELL legs." }
            ],
            example: "Compare Buy vs Sell timestamps in seconds."
        },
        "orderbookStatusSelect": {
            title: "Orderbook Status Filter",
            desc: "Filters orders by exchange/Kotak Neo execution status.",
            options: [
                { name: "All Status", desc: "Shows all orders.", example: "Complete day's audit." },
                { name: "Completed", desc: "Fully traded/filled orders.", example: "Confirm all freeze slices completed." },
                { name: "Rejected", desc: "Orders rejected by broker RMS or exchange DPR.", example: "Quickly spot any rejection reasons." },
                { name: "Cancelled", desc: "Cancelled resting SL/Target or OCO orders.", example: "Normal OCO auto-cancellations." },
                { name: "Open / Pending", desc: "Resting Limit or Trigger-Pending SL-L orders currently live on exchange.", example: "Verify all 8 advance SL/Target slices are resting." }
            ],
            example: "Filter 'Rejected' anytime an error badge appears."
        },
        "live_ref_select_help": {
            title: "Live Position SL/Target Reference Price Dropdown",
            desc: "Allows live mid-trade recalculation of Target & Stoploss prices for an open position (automatically syncs all resting broker SL/Target slices!).",
            options: [
                { name: "Avg Fill (₹)", desc: "Resets SL/Target anchor to your actual entry fill price.", example: "Return from candle close back to fill price." },
                { name: "Entry Candle Close / Open / High / Low / Mid", desc: "Anchors to the exact 1-minute candle OHLC bar of entry.", example: "Align manually to 09:15 Candle Close." },
                { name: "Prior Minute (T-1) Close", desc: "Anchors to the completed minute just before entry.", example: "10:14 Close for 10:15 trade." },
                { name: "🕯️ Candle Inspector / Pick Time...", desc: "Opens visual 1m candle picker for any minute today.", example: "Pick exact 09:29 candle OHLC." },
                { name: "Underlying Spot Close / Current LTP / ✏️ Custom Price...", desc: "Locks to spot reference, resets SL/TGT relative to current LTP, or applies an exact typed price.", example: "Type Custom ₹140.00 to shift SL/TGT instantly." }
            ],
            example: "Select 'Entry Candle Close' to sync resting broker orders on the fly."
        }
    };

    let portalEl = null;
    let hideTimer = null;
    let portalPinned = false;

    function ensurePortal() {
        if (portalEl) return portalEl;
        portalEl = document.createElement("div");
        portalEl.id = "algoHelpTooltipPortal";
        portalEl.setAttribute("role", "tooltip");
        portalEl.addEventListener("mouseenter", () => {
            if (hideTimer) {
                clearTimeout(hideTimer);
                hideTimer = null;
            }
        });
        portalEl.addEventListener("mouseleave", () => {
            portalPinned = false;
            hideTooltip();
        });
        document.addEventListener("click", (e) => {
            if (portalEl && !portalEl.contains(e.target) && !e.target.closest?.(".algo-help-dot")) {
                portalPinned = false;
                portalEl.classList.remove("visible");
            }
        });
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

    function showTooltip(dotEl, key, pinOnClick = false) {
        const info = ALGO_TOOLTIPS[key];
        if (!info) return;
        if (hideTimer) {
            clearTimeout(hideTimer);
            hideTimer = null;
        }
        if (pinOnClick) portalPinned = true;
        const portal = ensurePortal();
        const hasOpts = Array.isArray(info.options) && info.options.length > 0;
        portal.classList.toggle("has-options", hasOpts);

        let html =
            `<div class="aht-title">${escapeHtml(info.title)}</div>` +
            `<div class="aht-desc">${escapeHtml(info.desc)}</div>`;

        if (hasOpts) {
            html += `<div class="aht-options-hdr">Dropdown Options Explained (${info.options.length}) — Click ? to scroll</div>`;
            html += `<div class="aht-options">`;
            info.options.forEach(opt => {
                html +=
                    `<div class="aht-opt-item">` +
                        `<div class="aht-opt-name">▸ ${escapeHtml(opt.name)}</div>` +
                        `<div class="aht-opt-desc">${escapeHtml(opt.desc)}</div>` +
                        (opt.example ? `<div class="aht-opt-ex"><strong>Ex:</strong> ${escapeHtml(opt.example)}</div>` : "") +
                    `</div>`;
            });
            html += `</div>`;
        }

        html += `<div class="aht-example"><strong>Example:</strong> ${escapeHtml(info.example)}</div>`;
        portal.innerHTML = html;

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
        if (!portalEl || portalPinned) return;
        hideTimer = setTimeout(() => {
            if (portalEl && !portalPinned) portalEl.classList.remove("visible");
        }, 120);
    }

    function createDot(key) {
        const dot = document.createElement("span");
        dot.className = "algo-help-dot";
        dot.textContent = "?";
        dot.tabIndex = 0;
        dot.setAttribute("data-help-key", key);
        dot.setAttribute("aria-label", ALGO_TOOLTIPS[key]?.title || "Help");

        dot.addEventListener("mouseenter", () => showTooltip(dot, key, false));
        dot.addEventListener("mouseleave", hideTooltip);
        dot.addEventListener("focus", () => showTooltip(dot, key, false));
        dot.addEventListener("blur", () => { portalPinned = false; hideTooltip(); });
        dot.addEventListener("click", (e) => {
            e.preventDefault();
            e.stopPropagation();
            showTooltip(dot, key, true);
        });
        return dot;
    }

    function attachDotToLabel(el, key) {
        if (!el || !ALGO_TOOLTIPS[key]) return;
        if (el.querySelector(`.algo-help-dot[data-help-key="${key}"]`)) return;
        el.appendChild(createDot(key));
    }

    function attachDotAfterSelect(selEl, key) {
        if (!selEl || !ALGO_TOOLTIPS[key]) return;
        const parent = selEl.parentElement;
        if (!parent) return;
        if (parent.querySelector(`.algo-help-dot[data-help-key="${key}"]`)) return;
        const dot = createDot(key);
        dot.style.marginLeft = "4px";
        selEl.insertAdjacentElement("afterend", dot);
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
        const box = inp.closest("div[id^='box_mtm_']");
        if (box) {
            const lbl = box.querySelector("label");
            if (lbl) {
                attachDotToLabel(lbl, key);
                return;
            }
        }
        // Inline label / previous sibling span
        const prev = inp.previousElementSibling;
        if (prev && (prev.tagName === "SPAN" || prev.tagName === "LABEL")) {
            attachDotToLabel(prev, key);
            return;
        }
        if (inp.tagName === "SELECT") {
            attachDotAfterSelect(inp, key);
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
        const idMappings = [
            ["cfgSegment", "cfgSegment"],
            ["cfgMultiplier", "cfgMultiplier"],
            ["cfgCushionMargin", "cfgCushionMargin"],
            ["cfgPerLotMargin", "cfgPerLotMargin"],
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
            ["cfgPremMaxDiffType", "cfgPremMaxDiffType"],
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
            ["cfgLatcherMaxLoss", "cfgLatcherMaxLoss"],
            // Modal, Orderbook & Terminal Dropdowns
            ["algoPositionsSortSelect", "algoPositionsSortSelect"],
            ["straddleStrategySelect", "straddleStrategySelect"],
            ["orderbookOptionTypeSelect", "orderbookOptionTypeSelect"],
            ["orderbookSideSelect", "orderbookSideSelect"],
            ["orderbookStatusSelect", "orderbookStatusSelect"],
            ["newAlgoPreset", "newAlgoPreset"],
            ["newAlgoUnderlying", "newAlgoUnderlying"],
            ["legSettingsMultipleSelect", "legSettingsMultipleSelect"],
            ["legSettingsHedgeInitialOtm", "legSettingsHedgeInitialOtm"],
            ["legSettingsHedgeResetOtm", "legSettingsHedgeResetOtm"],
            ["candleRefFieldSelect", "candleRefFieldSelect"]
        ];
        idMappings.forEach(([id, key]) => attachByInputId(id, key));

        // Strategy Header Bar & Switch Controls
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

        // Unified Multiplier Mode label (works whether inside .straddle-form-group or unified bar span)
        const multBtn = document.getElementById("btnMultModeManual");
        const multLbl = multBtn?.closest(".straddle-form-group")?.querySelector("label") || multBtn?.parentElement?.previousElementSibling;
        if (multLbl) attachDotToLabel(multLbl, "mult_mode");

        // Other Button-group labels
        [
            ["btnUndSpot", "grp_underlying_src"],
            ["btnTradeIntraday", "grp_trade_type"]
        ].forEach(([btnId, key]) => {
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

        // Toggle chips & checkboxes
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

        const secLatcherSwitch = document.getElementById("cfgToggleLatcherSection");
        const secLatcherHeader = secLatcherSwitch?.closest(".straddle-collapsible-header")?.querySelector(".algo-section-title");
        if (secLatcherHeader) attachDotToLabel(secLatcherHeader, "cfgToggleLatcherSection");

        [
            ["latcherQuickPresetsLabel", "latcherQuickPresetsLabel"],
            ["latcherLiveRulePreview", "latcherLiveRulePreview"],
            ["latcherSafeBandExample", "latcherSafeBandExample"]
        ].forEach(([id, key]) => {
            const el = document.getElementById(id);
            if (el) attachDotToLabel(el, key);
        });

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

        window.addEventListener("scroll", () => {
            if (!portalPinned) hideTooltip();
        }, true);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initAlgoTooltips);
    } else {
        initAlgoTooltips();
    }
})();
