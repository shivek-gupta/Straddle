/**
 * Full-Screen Multi-Chart Grid for Straddle Pro (Upstox Live Feed)
 * Supports 1x1, 1x2, 2x2 layouts, Spot/Futures, ATM Straddle, OTM Strangles,
 * Custom Strikes (CE/PE), and International Commodity Benchmarks (Gold/Crude/Silver).
 */
(function () {
    "use strict";

    const INTL_MAP = {
        GOLD: { mode: "INTL:GC=F", label: "🌍 Gold International (COMEX USD)" },
        GOLDM: { mode: "INTL:GC=F", label: "🌍 Gold International (COMEX USD)" },
        CRUDEOIL: { mode: "INTL:CL=F", label: "🌍 WTI Crude International (USD)" },
        CRUDEOILM: { mode: "INTL:CL=F", label: "🌍 WTI Crude International (USD)" },
        CRUDEOIL_NSE: { mode: "INTL:CL=F", label: "🌍 WTI Crude International (USD)" },
        CRUDEOILM_NSE: { mode: "INTL:CL=F", label: "🌍 WTI Crude International (USD)" },
        SILVER: { mode: "INTL:SI=F", label: "🌍 Silver International (COMEX USD)" },
        SILVERM: { mode: "INTL:SI=F", label: "🌍 Silver International (COMEX USD)" },
        NATURALGAS: { mode: "INTL:NG=F", label: "🌍 NatGas International (Henry Hub USD)" },
        NATGASMINI: { mode: "INTL:NG=F", label: "🌍 NatGas International (Henry Hub USD)" },
        COPPER: { mode: "INTL:HG=F", label: "🌍 Copper International (COMEX USD)" },
    };

    const LAYOUT_COUNTS = { "1x1": 1, "1x2": 2, "2x2": 4 };
    let _layout = localStorage.getItem("straddle_mc_layout") || "2x2";
    if (!LAYOUT_COUNTS[_layout]) _layout = "2x2";
    let _globalUnd = "NIFTY";
    let _tf = localStorage.getItem("straddle_mc_tf") || "5m";
    let _timer = null;

    const _panes = [0, 1, 2, 3].map((i) => ({
        index: i,
        mode: ["SPOT", "ATM_STRADDLE", "OTM1_STRANGLE", "INTL:GC=F"][i] || "ATM_STRADDLE",
        customLegs: [{ offset: 0, type: "CE" }, { offset: 0, type: "PE" }],
        vwap: false,
        candles: [],
        legs: [],
        instrumentKey: "",
        availableStrikes: [],
        atmStrike: 0,
        currentPrice: 0,
        currency: "INR",
        zoomCount: 75,
        hoverIdx: -1,
    }));

    function fmtP(v, curr, modeStr) {
        if (!v || isNaN(v)) return "--";
        const prefix = curr === "USD" ? "$" : "₹";
        const symU = String(modeStr || "").toUpperCase();
        const maxDec = (curr === "USD" && (symU.includes("NG=F") || symU.includes("HG=F"))) ? 4 : (curr === "USD" && symU.includes("SI=F") ? 3 : 2);
        return prefix + Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: maxDec });
    }

    function openMultiStraddleChartModal(und) {
        const modal = document.getElementById("modalMultiStraddleChart");
        if (!modal) return;
        const chartSel = document.getElementById("chartAssetSelect");
        _globalUnd = (und || (chartSel && chartSel.value) || window._activeGlobalUnderlying || "NIFTY").toUpperCase();
        const mcSel = document.getElementById("mcAssetSelect");
        if (mcSel) mcSel.value = _globalUnd;
        const tfSel = document.getElementById("mcTfSelect");
        if (tfSel) tfSel.value = _tf;

        // Default pane 3 to International counterpart if commodity, else OTM2_STRANGLE
        if (INTL_MAP[_globalUnd]) {
            _panes[3].mode = INTL_MAP[_globalUnd].mode;
        } else if (String(_panes[3].mode).startsWith("INTL:")) {
            _panes[3].mode = "OTM2_STRANGLE";
        }

        modal.style.setProperty("display", "flex", "important");
        modal.classList.remove("hidden");
        renderMcGrid();
        loadAllMcPanes();
        if (_timer) clearInterval(_timer);
        _timer = setInterval(refreshMcLiveTicks, 2000);
    }

    function closeMultiStraddleChartModal() {
        const modal = document.getElementById("modalMultiStraddleChart");
        if (modal) {
            modal.style.setProperty("display", "none", "important");
            modal.classList.add("hidden");
        }
        if (_timer) {
            clearInterval(_timer);
            _timer = null;
        }
    }

    function setMcLayout(layout) {
        if (!LAYOUT_COUNTS[layout]) return;
        _layout = layout;
        localStorage.setItem("straddle_mc_layout", layout);
        renderMcGrid();
        loadAllMcPanes();
    }

    function onMcAssetChange(und) {
        _globalUnd = String(und || "NIFTY").toUpperCase();
        if (INTL_MAP[_globalUnd]) {
            _panes[3].mode = INTL_MAP[_globalUnd].mode;
        } else if (String(_panes[3].mode).startsWith("INTL:")) {
            _panes[3].mode = "OTM2_STRANGLE";
        }
        renderMcGrid();
        loadAllMcPanes();
    }

    function onMcTfChange(tf) {
        _tf = tf || "5m";
        localStorage.setItem("straddle_mc_tf", _tf);
        loadAllMcPanes();
    }

    function onMcPaneModeChange(idx, val) {
        const p = _panes[idx];
        if (!p) return;
        p.mode = val;
        if (val === "CUSTOM") {
            const strikeStr = prompt(
                `Enter custom strike(s) for ${_globalUnd} (e.g., "25900 CE", "25900 CE + 25900 PE", or "ATM"):`,
                p.atmStrike ? `${p.atmStrike} CE` : "ATM CE"
            );
            if (strikeStr) {
                const parts = strikeStr.split("+").map((s) => s.trim()).filter(Boolean);
                const parsed = [];
                parts.forEach((pt) => {
                    const m = pt.match(/(\d+(?:\.\d+)?)\s*(CE|PE)/i);
                    if (m) parsed.push({ strike: Number(m[1]), type: m[2].toUpperCase() });
                    else if (/CE/i.test(pt)) parsed.push({ offset: 0, type: "CE" });
                    else if (/PE/i.test(pt)) parsed.push({ offset: 0, type: "PE" });
                });
                if (parsed.length > 0) p.customLegs = parsed;
            }
        }
        loadMcPane(idx);
    }

    function toggleMcVwap(idx) {
        const p = _panes[idx];
        if (!p) return;
        p.vwap = !p.vwap;
        const btn = document.getElementById(`mcVwapBtn_${idx}`);
        if (btn) btn.style.background = p.vwap ? "#0284c7" : "#111827";
        drawMcPane(idx);
    }

    function renderMcGrid() {
        const grid = document.getElementById("mcGridContainer");
        if (!grid) return;
        const cnt = LAYOUT_COUNTS[_layout] || 4;
        grid.style.gridTemplateColumns = _layout === "1x1" ? "1fr" : "1fr 1fr";
        grid.style.gridTemplateRows = _layout === "2x2" ? "1fr 1fr" : "1fr";

        ["1x1", "1x2", "2x2"].forEach((l) => {
            const b = document.getElementById(`mcLayoutBtn_${l}`);
            if (b) {
                b.style.background = l === _layout ? "#2563eb" : "#111827";
                b.style.color = l === _layout ? "#fff" : "#94a3b8";
            }
        });

        let html = "";
        for (let i = 0; i < cnt; i++) {
            const p = _panes[i];
            const intl = INTL_MAP[_globalUnd];
            const opts = [
                { v: "SPOT", l: `${_globalUnd} Spot / Fut` },
                { v: "ATM_STRADDLE", l: "ATM Straddle (CE+PE)" },
                { v: "OTM1_STRANGLE", l: "OTM1 Strangle" },
                { v: "OTM2_STRANGLE", l: "OTM2 Strangle" },
                { v: "OTM3_STRANGLE", l: "OTM3 Strangle" },
                { v: "CUSTOM", l: "Custom Strike(s)..." },
            ];
            if (intl) opts.push({ v: intl.mode, l: intl.label });
            const optsHtml = opts.map((o) => `<option value="${o.v}" ${o.v === p.mode ? "selected" : ""}>${o.l}</option>`).join("");

            html += `
            <div style="display:flex; flex-direction:column; background:#070a12; border:1px solid #1e293b; border-radius:8px; overflow:hidden; min-height:0;">
                <div style="display:flex; justify-content:space-between; align-items:center; padding:6px 10px; background:#0b101d; border-bottom:1px solid #1e293b; gap:6px; flex-wrap:wrap;">
                    <div style="display:flex; align-items:center; gap:6px;">
                        <span style="font-size:10px; font-weight:800; color:#64748b;">#${i + 1}</span>
                        <select id="mcPaneMode_${i}" class="straddle-select" style="padding:2px 6px; font-size:11px; font-weight:700; background:#111827; color:#7dd3fc; border:1px solid rgba(56,189,248,0.35);" onchange="window._mcOnPaneModeChange(${i}, this.value)">${optsHtml}</select>
                    </div>
                    <div style="display:flex; align-items:center; gap:8px;">
                        <span id="mcPaneOhlc_${i}" style="font-size:10.5px; font-family:var(--font-mono); color:#94a3b8;">--</span>
                        <button type="button" id="mcVwapBtn_${i}" onclick="window._mcToggleVwap(${i})" style="padding:2px 6px; font-size:10px; font-weight:700; background:${p.vwap ? "#0284c7" : "#111827"}; color:#e2e8f0; border:1px solid #334155; border-radius:4px; cursor:pointer;">VWAP</button>
                        <span id="mcPaneLtp_${i}" style="font-size:11.5px; font-weight:800; font-family:var(--font-mono); color:#38bdf8; background:rgba(56,189,248,0.12); padding:2px 7px; border-radius:4px;">--</span>
                    </div>
                </div>
                <div style="position:relative; flex:1; min-height:0;">
                    <canvas id="mcCanvas_${i}" style="width:100%; height:100%; display:block;"></canvas>
                </div>
            </div>`;
        }
        grid.innerHTML = html;

        for (let i = 0; i < cnt; i++) {
            const cvs = document.getElementById(`mcCanvas_${i}`);
            if (cvs) {
                cvs.onmousemove = (ev) => {
                    const rect = cvs.getBoundingClientRect();
                    const p = _panes[i];
                    const visible = p.candles.slice(-p.zoomCount);
                    if (!visible.length) return;
                    const chartW = rect.width - 62;
                    const relX = Math.max(0, Math.min(chartW, ev.clientX - rect.left - 8));
                    p.hoverIdx = Math.min(visible.length - 1, Math.max(0, Math.floor((relX / Math.max(1, chartW)) * visible.length)));
                    drawMcPane(i);
                };
                cvs.onmouseleave = () => {
                    _panes[i].hoverIdx = -1;
                    drawMcPane(i);
                };
                cvs.onwheel = (ev) => {
                    ev.preventDefault();
                    const p = _panes[i];
                    p.zoomCount = Math.max(20, Math.min(250, p.zoomCount + (ev.deltaY > 0 ? 12 : -12)));
                    drawMcPane(i);
                };
            }
        }
    }

    async function loadMcPane(idx) {
        const p = _panes[idx];
        if (!p) return;
        try {
            let data = null;
            if (p.mode === "SPOT") {
                const r = await fetch(`/api/straddle/chart_candles?underlying=${encodeURIComponent(_globalUnd)}&timeframe=${encodeURIComponent(_tf)}&range=1d`);
                data = await r.json();
                p.currency = "INR";
                p.currentPrice = Number(data.current_price || 0);
                p.instrumentKey = String((data && data.instrument_key) || "");
                p.legs = [];
            } else {
                const legsPayload = p.mode === "CUSTOM" ? p.customLegs : p.mode;
                const r = await fetch("/api/straddle/combined_chart_candles", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ underlying: _globalUnd, timeframe: _tf, range: "1d", legs: legsPayload }),
                });
                data = await r.json();
                p.currency = data.currency || (String(p.mode).startsWith("INTL:") ? "USD" : "INR");
                p.currentPrice = Number(data.combined_ltp || 0);
                p.legs = data.legs || [];
                p.instrumentKey = "";
                p.atmStrike = Number(data.atm_strike || 0);
                p.availableStrikes = data.available_strikes || [];
            }
            p.candles = Array.isArray(data && data.candles) ? data.candles : [];
            const ltpEl = document.getElementById(`mcPaneLtp_${idx}`);
            if (ltpEl) ltpEl.textContent = fmtP(p.currentPrice, p.currency, p.mode);
            drawMcPane(idx);
        } catch (e) {
            console.warn("Multi-chart pane load error:", e);
        }
    }

    function loadAllMcPanes() {
        const cnt = LAYOUT_COUNTS[_layout] || 4;
        for (let i = 0; i < cnt; i++) loadMcPane(i);
    }

    const TF_SEC_MAP = { "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "60m": 3600 };

    function applyLivePriceToPane(idx, rawPrice) {
        const p = _panes[idx];
        if (!p || !p.candles.length || !(rawPrice > 0)) return;
        const m = String(p.mode || "");
        const dec = (m.startsWith("INTL:") && (m.includes("NG=F") || m.includes("HG=F"))) ? 4 : (m.includes("SI=F") ? 3 : 2);
        const tp = Number(rawPrice.toFixed(dec));
        p.currentPrice = tp;

        const tfSec = TF_SEC_MAP[_tf] || 0;
        const last = p.candles[p.candles.length - 1];
        const nowB = tfSec > 0 ? (Math.floor(Date.now() / 1000 / tfSec) * tfSec) : 0;
        const lastT = Number(last.time || 0);
        if (nowB > lastT && (nowB - lastT) <= (4 * tfSec) && tp !== Number(Number(last.close || 0).toFixed(dec))) {
            p.candles.push({ time: nowB, open: tp, high: tp, low: tp, close: tp, volume: 0 });
            if (p.candles.length > 350) p.candles.shift();
        } else {
            last.close = tp;
            last.high = Number(Math.max(Number(last.high || tp), tp).toFixed(dec));
            last.low = Number(Math.min(Number(last.low || tp), tp).toFixed(dec));
        }
        const ltpEl = document.getElementById(`mcPaneLtp_${idx}`);
        if (ltpEl) ltpEl.textContent = fmtP(p.currentPrice, p.currency, p.mode);
        drawMcPane(idx);
    }

    async function refreshMcLiveTicks() {
        const cnt = LAYOUT_COUNTS[_layout] || 4;
        const keys = [];
        const intlSyms = [];
        for (let i = 0; i < cnt; i++) {
            const p = _panes[i];
            if (String(p.mode || "").startsWith("INTL:")) {
                intlSyms.push(String(p.mode).slice(5));
            } else if (p.mode === "SPOT" && p.instrumentKey) {
                keys.push(p.instrumentKey);
            } else if (p.legs && p.legs.length) {
                p.legs.forEach((l) => l.instrument_key && keys.push(l.instrument_key));
            }
        }
        if (keys.length) {
            try {
                const r = await fetch("/api/straddle/live_ticks", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ instrument_keys: [...new Set(keys)] }),
                });
                const d = await r.json();
                const ticks = (d && d.ticks) || {};
                for (let i = 0; i < cnt; i++) {
                    const p = _panes[i];
                    if (!p.candles.length) continue;
                    if (p.mode === "SPOT" && p.instrumentKey) {
                        const tp = Number((ticks[p.instrumentKey] || {}).ltp || 0);
                        if (tp > 0) applyLivePriceToPane(i, tp);
                        continue;
                    }
                    if (!p.legs || !p.legs.length) continue;
                    let sum = 0;
                    let ok = true;
                    p.legs.forEach((l) => {
                        const tp = Number((ticks[l.instrument_key] || {}).ltp || 0);
                        if (tp > 0) sum += tp;
                        else ok = false;
                    });
                    if (ok && sum > 0) {
                        applyLivePriceToPane(i, sum);
                    }
                }
            } catch (_) {}
        }
        if (intlSyms.length) {
            try {
                const rI = await fetch("/api/straddle/intl_live_ticks", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ symbols: [...new Set(intlSyms)] }),
                });
                const dI = await rI.json();
                const iTicks = (dI && dI.ticks) || {};
                for (let i = 0; i < cnt; i++) {
                    const p = _panes[i];
                    if (!String(p.mode || "").startsWith("INTL:") || !p.candles.length) continue;
                    const sym = String(p.mode).slice(5);
                    const tp = Number(((iTicks[p.mode] || iTicks[sym]) || {}).ltp || 0);
                    if (tp > 0) applyLivePriceToPane(i, tp);
                }
            } catch (_) {}
        }
    }

    function drawMcPane(idx) {
        const cvs = document.getElementById(`mcCanvas_${idx}`);
        const p = _panes[idx];
        if (!cvs || !p) return;
        const rect = cvs.parentElement.getBoundingClientRect();
        if (rect.width < 20 || rect.height < 20) return;
        const dpr = window.devicePixelRatio || 1;
        cvs.width = rect.width * dpr;
        cvs.height = rect.height * dpr;
        const ctx = cvs.getContext("2d");
        ctx.scale(dpr, dpr);
        const w = rect.width;
        const h = rect.height;
        ctx.clearRect(0, 0, w, h);

        const bars = p.candles.slice(-p.zoomCount);
        if (!bars.length) {
            ctx.fillStyle = "#64748b";
            ctx.font = "12px monospace";
            ctx.textAlign = "center";
            ctx.fillText("No candle data available for this selection", w / 2, h / 2);
            return;
        }

        const padL = 8, padR = 56, padT = 10, padB = 22;
        const cw = w - padL - padR;
        const ch = h - padT - padB;
        let minP = Infinity, maxP = -Infinity;
        bars.forEach((b) => {
            if (b.low < minP) minP = b.low;
            if (b.high > maxP) maxP = b.high;
        });
        if (minP === maxP) { minP -= 1; maxP += 1; }
        const margin = (maxP - minP) * 0.08;
        minP -= margin; maxP += margin;
        const yOf = (val) => padT + ((maxP - val) / (maxP - minP)) * ch;

        // Grid + right price labels
        ctx.strokeStyle = "rgba(148,163,184,0.08)";
        ctx.fillStyle = "#64748b";
        ctx.font = "10px monospace";
        ctx.textAlign = "left";
        const axisDec = (p.currency === "USD" && (String(p.mode).includes("NG=F") || String(p.mode).includes("HG=F"))) ? 4 : (p.currency === "USD" && String(p.mode).includes("SI=F") ? 3 : 2);
        for (let g = 0; g <= 4; g++) {
            const pv = minP + ((maxP - minP) * g) / 4;
            const gy = yOf(pv);
            ctx.beginPath(); ctx.moveTo(padL, gy); ctx.lineTo(w - padR, gy); ctx.stroke();
            ctx.fillText(pv.toFixed(axisDec), w - padR + 4, gy + 3);
        }

        const stepX = cw / bars.length;
        const barW = Math.max(2, Math.min(10, stepX * 0.68));
        bars.forEach((b, k) => {
            const cx = padL + k * stepX + stepX / 2;
            const isUp = b.close >= b.open;
            const col = isUp ? "#10b981" : "#f43f5e";
            ctx.strokeStyle = col;
            ctx.fillStyle = col;
            ctx.beginPath();
            ctx.moveTo(cx, yOf(b.high));
            ctx.lineTo(cx, yOf(b.low));
            ctx.stroke();
            const topY = yOf(Math.max(b.open, b.close));
            const botY = yOf(Math.min(b.open, b.close));
            ctx.fillRect(cx - barW / 2, topY, barW, Math.max(1.5, botY - topY));
        });

        // VWAP overlay
        if (p.vwap) {
            let cumPV = 0, cumV = 0;
            ctx.strokeStyle = "#f59e0b";
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            bars.forEach((b, k) => {
                const tp = (b.high + b.low + b.close) / 3;
                const vol = Math.max(1, Number(b.volume || 1));
                cumPV += tp * vol; cumV += vol;
                const vx = padL + k * stepX + stepX / 2;
                const vy = yOf(cumPV / cumV);
                if (k === 0) ctx.moveTo(vx, vy);
                else ctx.lineTo(vx, vy);
            });
            ctx.stroke();
            ctx.lineWidth = 1;
        }

        // Hover OHLC
        const hBar = p.hoverIdx >= 0 && bars[p.hoverIdx] ? bars[p.hoverIdx] : bars[bars.length - 1];
        const ohlcEl = document.getElementById(`mcPaneOhlc_${idx}`);
        if (ohlcEl && hBar) {
            ohlcEl.textContent = `O:${hBar.open} H:${hBar.high} L:${hBar.low} C:${hBar.close}`;
        }
    }

    window.openMultiStraddleChartModal = openMultiStraddleChartModal;
    window.closeMultiStraddleChartModal = closeMultiStraddleChartModal;
    window.setMcLayout = setMcLayout;
    window.onMcAssetChange = onMcAssetChange;
    window.onMcTfChange = onMcTfChange;
    window._mcOnPaneModeChange = onMcPaneModeChange;
    window._mcToggleVwap = toggleMcVwap;
})();
