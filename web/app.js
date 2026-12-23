const state = {
  status: null,
  catalog: [],
  signals: [],
  stats: null,
  symbol: null,
  filter: "ALL",
  busy: false,
  syncBusy: false,
};

let chart = null;
let indicatorLayers = { zones: true, structure: true, liquidity: true, signals: true, positions: true, events: true, dashboard: true, weekly: true, ema: true, extraEma: false, fallback: false };
let chartLoaded = { symbol: null, tf: null, lastEpoch: null };
let chartRequestId = 0;
  SL: "SL HIT",
  BE: "BE",
  CLOSED: "CLOSED",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => (
    {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[char]
  ));
}

function asNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function fmtPrice(value, symbol = state.symbol) {
  const number = asNumber(value);
  if (number === null) return "—";
  const decimals = String(symbol || "").includes("JPY") ? 3 : 5;
  return number.toFixed(decimals);
}

function fmtR(value, withSign = true) {
  const number = asNumber(value);
  if (number === null) return "—";
  const rounded = Math.abs(number) < 0.005 ? 0 : number;
  const sign = withSign && rounded > 0 ? "+" : "";
  return `${sign}${rounded.toFixed(2)}R`;
}

function fmtPips(value) {
  const number = asNumber(value);
  if (number === null) return "—";
  return `${number.toFixed(1)} pips`;
}

function fmtDate(iso, { short = false } = {}) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const datePart = new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    ...(short ? {} : { year: "numeric" }),
    timeZone: "UTC",
  }).format(date);
  const timePart = new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "UTC",
  }).format(date);
  return `${datePart} · ${timePart} UTC`;
}

function fmtRelative(iso) {
  if (!iso) return "not run yet";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "not run yet";
  const seconds = Math.max(0, Math.round((Date.now() - then) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return `${days} d ago`;
}

function fmtDuration(startIso, endIso) {
  if (!startIso || !endIso) return "—";
  const start = new Date(startIso).getTime();
  const end = new Date(endIso).getTime();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return "—";
  const minutes = Math.round((end - start) / 60000);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours < 24) return `${hours}h ${rest}m`;
  return `${Math.floor(hours / 24)}d ${hours % 24}h`;
}

function statusClass(status) {
  return `is-${String(status || "closed").toLowerCase()}`;
}

function statusLabel(status) {
  return STATUS_LABELS[status] || status || "—";
}

function resultClass(value) {
  const number = asNumber(value);
  if (number === null || Math.abs(number) < 0.005) return "neutral";
  return number > 0 ? "positive" : "negative";
}

function pairLabel(symbol) {
  const raw = String(symbol || "");
  if (raw.toLowerCase().startsWith("frx") && raw.length >= 9) {
    const code = raw.slice(3).toUpperCase();
    return `${code.slice(0, 3)}/${code.slice(3)}`;
  }
  return raw.toUpperCase();
}

async function api(path, options = {}) {
  const headers = { Accept: "application/json", ...(options.headers || {}) };
  const response = await fetch(path, { ...options, headers });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    // Non-JSON errors are handled below.
  }
  if (!response.ok) {
    const detail = payload && payload.detail ? payload.detail : `Request failed (${response.status})`;
    throw new Error(detail);
  }
  return payload;
}

function toast(message, isError = false) {
  const node = $("toast");
  node.textContent = message;
  node.classList.toggle("is-error", isError);
  node.hidden = false;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    node.hidden = true;
  }, 4500);
}

function showSkeletons() {
  $("signalsList").innerHTML = '<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>';
  $("statsGrid").innerHTML = '<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>';
}

function ensureChart() {
  if (chart) return chart;
  const container = $("chart");
  chart = LightweightCharts.createChart(container, {
    layout: {
      background: { color: "#0b1119" },
      textColor: "#a7b8cb",
      fontFamily: "SFMono-Regular, Consolas, monospace",
      fontSize: 10,
    },
    grid: {
      vertLines: { color: "rgba(143,170,199,0.08)" },
      horzLines: { color: "rgba(143,170,199,0.08)" },
    },
    rightPriceScale: { borderColor: "rgba(143,170,199,0.16)" },
    timeScale: {
      borderColor: "rgba(143,170,199,0.16)",
      timeVisible: true,
      secondsVisible: false,
    },
  });

  candleSeries = chart.addCandlestickSeries({
    upColor: "#2ecc8f",
    downColor: "#f15d74",
    wickUpColor: "#2ecc8f",
    wickDownColor: "#f15d74",
    borderVisible: false,
  });
  ema20Series = chart.addLineSeries({ color: "#65a9ff", lineWidth: 1, crosshairMarkerVisible: false });
  ema50Series = chart.addLineSeries({ color: "#8b9caf", lineWidth: 1, crosshairMarkerVisible: false, visible: true });
  dailyEmaSeries = chart.addLineSeries({ color: "#f3c65a", lineWidth: 2, crosshairMarkerVisible: false, priceLineVisible: false, lastValueVisible: true, title: "D1 EMA 200" });
  indicatorAnnotations = new SMCAnnotations();
  candleSeries.attachPrimitive(indicatorAnnotations);
  return chart;
}

function resetChart() {
  if (chart) chart.remove();
  chart = null;
  candleSeries = null;
  ema20Series = null;
  ema50Series = null;
  dailyEmaSeries = null;
  indicatorAnnotations = null;
  chartLoaded = { symbol: null, tf: null, lastEpoch: null };
}

function chartPoint(epoch, value) {
  if (epoch === null || epoch === undefined || value === null || value === undefined) return null;
  const time = Number(epoch), number = Number(value);
  return Number.isFinite(time) && Number.isFinite(number) ? { time, value: number } : null;
}

function chartCandles(rows) {
  let previous = -Infinity;
  return rows.map((row) => {
    const candle = { time: row.epoch, open: row.open, high: row.high, low: row.low, close: row.close };
    for (const key of Object.keys(candle)) {
      if (candle[key] === null || candle[key] === undefined || !Number.isFinite(Number(candle[key]))) {
        throw new Error(`Chart candle has invalid ${key}. Refresh pair data.`);
      }
      candle[key] = Number(candle[key]);
    }
    if (candle.time <= previous) throw new Error("Chart candle times must be unique and increasing. Refresh pair data.");
    previous = candle.time;
    return candle;
  });
}

function renderOverlays(payload, candles) {
  if (!candleSeries || !candles.length) return;
  const map = (values = []) => candles.map((candle, i) => chartPoint(candle.time, values[i])).filter(Boolean);
  ema20Series.setData(map(payload.overlays.ema20));
  ema50Series.setData(map(payload.overlays.ema50));
  dailyEmaSeries.setData(map(payload.overlays.d1_ema));
  [ema20Series, ema50Series].forEach((series) => series.applyOptions({ visible: indicatorLayers.extraEma }));
  dailyEmaSeries.applyOptions({ visible: indicatorLayers.ema });
  // M15 signals must be mapped to an existing candle when viewing H1/D1.
  const barTime = (epoch) => {
    if (epoch === null || epoch === undefined) return null;
    let lo = 0, hi = candles.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (candles[mid].time <= epoch) lo = mid + 1; else hi = mid;
    }
    return lo ? candles[lo - 1].time : null;
  };
  const markers = [], plans = [];
  if (indicatorLayers.signals) {
    for (const trade of payload.markers || []) {
      const start = barTime(trade.epoch);
      if (start === null) continue;
      const buy = trade.side === "BUY";
      markers.push({ time: start, position: buy ? "belowBar" : "aboveBar", color: buy ? "#2ecc8f" : "#f15d74",
        shape: buy ? "arrowUp" : "arrowDown", text: `${buy ? "LONG / BUY" : "SHORT / SELL"} ${trade.setup || ""} ${trade.grade || ""}`.trim() });
      const exit = barTime(trade.closed_epoch);
      if (exit !== null) {
        const won = Number(trade.raw_r) > 0;
        markers.push({ time: exit, position: buy ? "aboveBar" : "belowBar", color: won ? "#2ecc8f" : "#f15d74",
          shape: "circle", text: `${trade.status} ${fmtR(trade.raw_r)}` });
      }
      plans.push({ start, end: exit ?? candles[candles.length - 1].time, entry: trade.entry, sl: trade.sl, tp: trade.tp,
        side: trade.side, setup: trade.setup, grade: trade.grade, rr: trade.rr, status: trade.status,
        raw_r: trade.raw_r, priceDigits: String(payload.symbol || "").includes("JPY") ? 3 : 5 });
    }
  }
  const indicator = payload.indicator;
  let visibleAnnotations = [];
  if (indicatorLayers.events && indicator) {
    const infoEvents = indicator.annotations.filter(e => !["sweep", "turtle", "exit"].includes(e.kind));
    const visibleInfo = new Set(indicatorLabelMode === "Minimal" ? [] : indicatorLabelMode === "Smart" ? infoEvents.slice(-5) : infoEvents);
    visibleAnnotations = indicator.annotations.filter(e => ["sweep", "turtle"].includes(e.kind) || visibleInfo.has(e));
    for (const event of indicator.annotations) {
      if (!visibleInfo.has(event)) continue;
      if (["sweep", "turtle"].includes(event.kind)) continue; // Triangles/diamonds are drawn in the pane.
      const time = barTime(event.epoch);
      if (time === null) continue;
      const bull = event.side > 0;
      markers.push({ time, position: bull ? "belowBar" : "aboveBar",
        color: event.kind === "cisd" ? "#65a9ff" : event.kind === "turtle" ? "#d152ff" : bull ? "#18c7b5" : "#b33772",
        shape: event.kind === "turtle" ? "square" : bull ? "arrowUp" : "arrowDown",
        text: ["sweep", "turtle"].includes(event.kind) ? "" : event.text });
    }
  }
  candleSeries.setMarkers(markers.sort((a, b) => a.time - b.time));
  const zoneNames = { 1: "FVG", 2: "IFVG", 3: "Order block", 4: "Breaker", 5: "Displacement" };
  const zones = indicatorLayers.zones ? (payload.context.d1_pois || []).slice(0, 8).map((zone) => ({
    ...zone, label: `D1 ${zoneNames[zone.type] || "POI"} ${zone.direction > 0 ? "BUY" : zone.direction < 0 ? "SELL" : ""}${zone.score !== undefined ? ` · score ${zone.score}` : ""}`,
  })) : [];
  const displayPlan = (p) => ({ ...p, start: Math.max(p.start, payload.first_epoch),
    priceDigits: String(payload.symbol || "").includes("JPY") ? 3 : 5 });
  indicatorAnnotations.setData({
    times: candles.map(c => c.time),
    areas: indicatorLayers.zones && indicator ? indicator.areas.filter(a => indicatorLayers.fallback || !a.fallback).slice(indicatorLabelMode === "Smart" ? -8 : 0) : [],
    historicalLevels: indicatorLayers.liquidity && indicator ? indicator.levels : [],
    annotations: visibleAnnotations,
    week: indicatorLayers.weekly && indicator ? indicator.week : null,
    weekTotal: indicator?.week_total_r, weekCount: indicator?.week_count,
    safeLevel: indicatorLayers.signals ? indicator?.safe_level : null,
    first: payload.first_epoch, last: payload.last_epoch,
    zoneStart: candles[Math.max(0, candles.length - Math.ceil(259200 / ({M15:900,H1:3600,H4:14400,D1:86400}[payload.timeframe] || 900)))].time,
    zones: indicatorLayers.zones && indicator ? indicator.zones : zones,
    plans: indicator ? [
      ...(indicatorLayers.positions ? indicator.previews.map(displayPlan) : []),
      ...(indicatorLayers.signals ? indicator.plans.slice(indicatorLabelMode === "Smart" ? -16 : 0).map(displayPlan) : []),
    ] : plans,
    structure: indicatorLayers.structure ? (payload.overlays.structure || []).filter(e =>
      !indicator || indicator.configuration.struct_mode === "BOS + CHoCH" ||
      (indicator.configuration.struct_mode === "CHoCH only" && e.label === "CHoCH")) : [],
    levels: indicatorLayers.liquidity && !indicator ? (payload.context.liquidity || []) : [],
    dashboard: !indicatorLayers.dashboard ? [] : indicator ? indicator.dashboard : [
      ["BUCKSHOTS 6.4", "SIMULATED"],
      ["Stage", payload.context.last_run?.final_stage || "No replay yet"],
      ["D1 bias", payload.context.d1_bias > 0 ? "LONG" : payload.context.d1_bias < 0 ? "SHORT" : "NEUTRAL"],
      ["Chart", `${payload.timeframe || ""} · ${payload.count || candles.length} bars`],
      ["Replay W / L / BE", payload.context.last_run ? `${payload.context.last_run.wins} / ${payload.context.last_run.losses} / ${payload.context.last_run.break_evens}` : "—"],
      ["Last candle UTC", new Date(payload.last_epoch * 1000).toISOString().slice(5, 16).replace("T", " ")],
    ],
  });
}

function renderChartMeta(payload) {
  const diagnosticPanel = $("indicatorDiagnostics");
  if (diagnosticPanel) {
    diagnosticPanel.hidden = !payload.indicator;
    $("indicatorDiagnosticRows").innerHTML = (payload.indicator?.dashboard_full || []).map(([key, value]) =>
      `<div><dt>${escapeHtml(key)}</dt><dd>${escapeHtml(value)}</dd></div>`).join("");
  }
  $("chartMeta").textContent = `${payload.timeframe} · ${payload.count} bars`;
  $("chartSubtitle").textContent = `${payload.pair} · ${fmtDate(payload.first, { short: true })} → ${fmtDate(payload.last, { short: true })}`;
  $("chartBias").textContent = payload.context.d1_bias > 0 ? "LONG" : payload.context.d1_bias < 0 ? "SHORT" : "NEUTRAL";
  $("chartBias").className = payload.context.d1_bias > 0 ? "positive" : payload.context.d1_bias < 0 ? "negative" : "";
  $("chartEquity").textContent = `${fmtR(payload.equity.sized_r)} · ${payload.equity.points.length} closed`;
  $("chartDrawdown").textContent = fmtR(payload.equity.max_drawdown, false);
  $("chartPois").textContent = String((payload.context.d1_pois || []).length);
  $("chartLegend").innerHTML = `<span class="legend-up">LONG / BUY ↑</span><span class="legend-down">SHORT / SELL ↓</span><span class="legend-ema">Blue box: entry → TP</span><span class="legend-down">Red box: entry → SL</span><span class="legend-ema">EMA 20 / 50</span><span class="legend-poi">D1 EMA 200 / POIs</span><span>BOS / CHoCH</span><span>PDH / PDL · PWH / PWL</span>`;
}

async function loadChart() {
  if (!state.symbol) return;
  const requestId = ++chartRequestId;
  const symbol = state.symbol, timeframe = state.chartTf;
  if (chartLoaded.symbol !== symbol || chartLoaded.tf !== timeframe) {
    $("chartMeta").textContent = `Loading ${pairLabel(symbol)}…`;
  }
  const payload = await api(
    `/api/chart?symbol=${encodeURIComponent(symbol)}&timeframe=${timeframe}&lookback=800`,
  );
  if (requestId !== chartRequestId || symbol !== state.symbol || timeframe !== state.chartTf) return;
  const candles = chartCandles(payload.candles);
  if (!candles.length) throw new Error("No candles available for this chart.");
  const changedView = chartLoaded.symbol !== payload.symbol || chartLoaded.tf !== payload.timeframe;
  // Each instrument needs its own price scale and timeline. Reusing the old
  // instance can leave, for example, EUR/USD candles outside a JPY price scale.
  if (changedView) resetChart();
  ensureChart();
  // Old trade markers can refer to a different pair/timeframe during a refresh.
  candleSeries.setMarkers([]);
  candleSeries.setData(candles);
  candleSeries.applyOptions({ priceFormat: { type: "price", precision: payload.symbol.includes("JPY") ? 3 : 5, minMove: payload.symbol.includes("JPY") ? 0.001 : 0.00001 } });
  renderOverlays(payload, candles);
  renderChartMeta(payload);
  if (changedView) chart.timeScale().setVisibleRange({
    from: candles[Math.max(0, candles.length - 160)].time,
    to: candles[candles.length - 1].time,
  });
  state.chart = payload;
  chartLoaded = { symbol: payload.symbol, tf: payload.timeframe, lastEpoch: payload.last_epoch };
}

function shiftChart(direction) {
  if (!chart || !state.chart) return;
  const step = CHART_STEP_SECONDS[state.chartTf] || 900;
  const range = chart.timeScale().getVisibleLogicalRange();
  if (!range) return;
  const width = range.to - range.from;
  const shift = direction * Math.round(width * 0.7);
  chart.timeScale().setVisibleLogicalRange({ from: range.from + shift, to: range.to + shift });
}

function savedSymbol() {
  try { return localStorage.getItem("buckshots.selectedSymbol"); }
  catch { return null; }
}

function rememberSymbol(symbol) {
  try { localStorage.setItem("buckshots.selectedSymbol", symbol); }
  catch { /* Selection still works when browser storage is unavailable. */ }
}

function populateSymbols(status) {
  const select = $("symbolSelect");
  const symbols = (status.symbols || []).map((item) => item.symbol);
  const current = state.symbol || savedSymbol() || select.value;
  select.innerHTML = "";

  if (!symbols.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "No data";
    select.append(option);
    state.symbol = null;
    return;
  }

  for (const symbol of symbols) {
    const option = document.createElement("option");
    option.value = symbol;
    option.textContent = pairLabel(symbol);
    select.append(option);
  }

  const available = symbols.includes(current) ? current : null;
  state.symbol = available || (symbols.includes(status.default_symbol) ? status.default_symbol : symbols[0]);
  select.value = state.symbol;
  rememberSymbol(state.symbol);
}

function selectedStatus() {
  if (!state.status || !state.symbol) return null;
  return (state.status.symbols || []).find((item) => item.symbol === state.symbol) || null;
}

function renderStatus() {
  const status = state.status;
  const data = selectedStatus();
  const lastRun = data && data.last_run ? data.last_run : null;

  $("lastRun").textContent = lastRun ? `Last run ${fmtRelative(lastRun.at)}` : "Not run yet";

  const bias = lastRun ? Number(lastRun.final_bias) : null;
  const biasNode = $("biasValue");
  if (!lastRun || bias === null || !Number.isFinite(bias)) {
    biasNode.textContent = "—";
    biasNode.className = "bias-value flat";
    $("biasNote").textContent = "Run a replay to load context";
  } else if (bias > 0) {
    biasNode.textContent = "LONG";
    biasNode.className = "bias-value long";
    $("biasNote").textContent = "Daily context favours longs";
  } else if (bias < 0) {
    biasNode.textContent = "SHORT";
    biasNode.className = "bias-value short";
    $("biasNote").textContent = "Daily context favours shorts";
  } else {
    biasNode.textContent = "NEUTRAL";
    biasNode.className = "bias-value flat";
    $("biasNote").textContent = "No daily directional bias";
  }

  $("stageValue").textContent = lastRun ? String(lastRun.final_stage || "—").replaceAll("_", " ") : "NOT RUN";
  $("stageNote").textContent = lastRun
    ? `${lastRun.trades || 0} trades · ${lastRun.wins || 0}W / ${lastRun.losses || 0}L`
    : "Closed candles only";

  const m15 = data && data.m15 ? data.m15 : null;
  const h1 = data && data.h1 ? data.h1 : null;
  const d1 = data && data.d1 ? data.d1 : null;
  const stale = data && data.m15_age_minutes !== null && data.m15_age_minutes > 45;

  $("dataGrid").innerHTML = [
    dataItem("M15", m15, stale),
    dataItem("H1", h1, false),
    dataItem("D1", d1, false, data ? data.d1_seed_count : 0),
  ].join("");

  if (!status || !status.symbols || !status.symbols.length) {
    $("engineNote").textContent = "No candles stored yet. Run the history fetcher, then replay.";
  } else if (!lastRun) {
    $("engineNote").textContent = "Candles are loaded. Signals are generated automatically after each sync.";
  } else {
    const seed = lastRun.d1_seed_bars ? ` · ${lastRun.d1_seed_bars} D1 seed` : "";
    $("engineNote").textContent =
      `${lastRun.m15_bars || 0} M15 · ${lastRun.h1_bars || 0} H1 · ${lastRun.d1_bars || 0} D1${seed}` +
      ` · ${lastRun.engine_version || "signals"}`;
  }
}

function dataItem(label, meta, stale, seedCount = 0) {
  if (!meta || !meta.count) {
    return `<div class="data-item"><span class="data-label">${label}</span><span class="data-count">no data</span><span class="data-time">—</span></div>`;
  }
  const seed = seedCount ? ` + ${seedCount} seed` : "";
  return `
    <div class="data-item${stale ? " is-stale" : ""}">
      <span class="data-label">${label}</span>
      <span class="data-count">${meta.count} bars${seed}</span>
      <span class="data-time">${fmtDate(meta.last, { short: true })}</span>
    </div>
  `;
}

function renderStats() {
  const stats = state.stats || {
    open: 0,
    closed: 0,
    wins: 0,
    losses: 0,
    win_rate: null,
    sized_r: 0,
  };
  const winRate = stats.win_rate === null || stats.win_rate === undefined ? "—" : `${stats.win_rate.toFixed(0)}%`;
  const netR = asNumber(stats.sized_r);
  const netClass = resultClass(netR);

  $("statsGrid").innerHTML = `
    <div class="stat"><span>Open</span><strong>${stats.open ?? 0}</strong></div>
    <div class="stat"><span>Closed</span><strong>${stats.closed ?? 0}</strong></div>
    <div class="stat"><span>Win rate</span><strong>${winRate}</strong></div>
    <div class="stat"><span>Sized R (before costs)</span><strong class="${netClass}">${fmtR(netR)}</strong></div>
  `;
}

function renderSignals() {
  const all = state.signals || [];
  const visible = state.filter === "ALL" ? all : all.filter((signal) => signal.status === state.filter);
  const stats = state.stats || { open: 0 };
  const pair = state.symbol ? pairLabel(state.symbol) : "pair";

  $("signalCount").textContent = String(visible.length);
  $("signalsSubtitle").textContent =
    `${all.length} stored signal${all.length === 1 ? "" : "s"} · ${stats.open || 0} open · ${pair}`;

  if (!visible.length) {
    $("signalsList").innerHTML = emptyState(all.length > 0);
    return;
  }

  $("signalsList").innerHTML = visible.map(signalRow).join("");
}

// Engine diagnostics panels

function updateEngineState() {
  // Directly fetch status from API so we don't depend on loadAll timing
  api("/api/status").then(status => {
    const lastRun = status.last_run || null;
    const signalsFrom = status.signals_from || null;
    const now = status.now ? new Date(status.now) : new Date();

    // Stage inference from recent signals
    const signals = state.signals || [];
    const recentSignals = signals.filter(s => new Date(s.opened_at || 0) > new Date(now.getTime() - 24 * 60 * 60 * 1000));
    const stage = inferStage(recentSignals);

    $("state-stage").textContent = `Stage: ${stage || "—"}`;
    $("state-bias").textContent = `Bias: ${status.default_symbol ? "—" : "—"}`;

    // Gates: check if London/NY sessions are active
    const nowHour = now.getHours();
    const isLondon = nowHour >= 7 && nowHour < 11;  // 07:00-11:00 London local
    const isNY = nowHour >= 8 && nowHour < 12;       // 08:00-12:00 NY local
    $("state-gates").textContent = `Gates: London ${isLondon ? "✅" : "❌"} NY ${isNY ? "✅" : "❌"}`;

    // Last run display
    if (lastRun) {
      $("last-run").textContent = `Last run: ${fmtDate(lastRun.at, { short: true })}`;
    } else {
      $("last-run").textContent = `Last run: never`;
    }
  }).catch(() => {
    $("state-stage").textContent = `Stage: —`;
    $("state-bias").textContent = `Bias: —`;
    $("state-gates").textContent = `Gates: London ❌ NY ❌`;
    $("last-run").textContent = `Last run: never`;
  });
}

function inferStage(signals) {
  if (!signals || signals.length === 0) return "—";
  // Simple heuristic: based on the most recent signal's characteristics
  const last = signals[signals.length - 1];
  if (!last) return "—";
  if (last.status === "TP") return "TP Take Profit";
  if (last.status === "SL") return "SL Stop Loss";
  if (last.status === "OPEN") return "IN_TRADE";
  return "—";
}

function inferBias(status) {
  // Use default_symbol from status to determine bias
  // Simple: if signals have more wins as BUY, bias is long, etc.
  // For now, show dash
  return "—";
}

function updatePipelineView() {
  const symbol = state.symbol || "—";
  $("pipeline-symbol").textContent = `Symbol: ${symbol}`;

  // Count candles for current symbol from status
  const status = state.status || {};
  const symbols = status.symbols || [];
  let candleCount = 0;
  if (symbols[symbol]) {
    candleCount = (symbols[symbol].m15 ? symbols[symbol].m15.count : 0) +
                  (symbols[symbol].h1 ? symbols[symbol].h1.count : 0) +
                  (symbols[symbol].d1 ? symbols[symbol].d1.count : 0);
  }
  $("pipeline-candles").textContent = `Candles: ${candleCount}`;

  // Stage progression: M15 → H1 → D1
  $("pipeline-stage").textContent = `Stage: M15 → H1 → D1`;

  // Signals in last 24h
  const twentyFourHoursAgo = Date.now() - 24 * 60 * 60 * 1000;
  const recentSignals = (state.signals || []).filter(s => new Date(s.opened_at || 0).getTime() > twentyFourHoursAgo);
  $("pipeline-signals").textContent = `Signals (24h): ${recentSignals.length}`;
}

function updateCandleQuality() {
  const symbol = state.symbol || "—";
  $("quality-symbol").textContent = `Symbol: ${symbol}`;

  // Use rejection data from meta if available
  const meta = state.meta || {};
  const rejections = meta.rejections || {};
  let totalRejections = 0;
  for (const key in rejections) {
    totalRejections += rejections[key];
  }
  $("quality-rejections").textContent = `Rejections (24h): ${totalRejections}`;

  // Approximate wick percentages from candle data via status
  // For now, use a simple estimate based on signal outcomes
  $("quality-top-wick").textContent = `Avg top wick: --%`;
  $("quality-bottom-wick").textContent = `Avg bottom wick: --%`;
  $("quality-rr").textContent = `Min RR: 2.0`;
}
  return [...document.querySelectorAll('#pairList input[type="checkbox"]:checked')]
    .map((input) => input.value);
}

function renderPairList() {
  const selected = new Set(selectedPairs());
  $("pairList").innerHTML = state.catalog.map((item) => {
    const last = item.last_run ? fmtRelative(item.last_run.at) : (item.last ? fmtRelative(item.last) : "not synced");
    const stateLabel = item.synced ? "Synced" : "Not synced";
    return `
      <label class="pair-item${item.synced ? " is-synced" : ""}">
        <input type="checkbox" value="${escapeHtml(item.symbol)}" ${selected.has(item.symbol) || item.synced ? "checked" : ""}>
        <span class="pair-item__name">${escapeHtml(item.pair)}</span>
        <span class="pair-item__state">${stateLabel}</span>
        <span class="pair-item__meta">${escapeHtml(item.bars)} bars · ${escapeHtml(last)}</span>
      </label>
    `;
  }).join("");
}

function renderSyncSummary(results, errors = []) {
  const lines = [];
  for (const item of results || []) {
    lines.push(`
      <div class="sync-line${item.status === "error" ? " is-error" : ""}">
        ${escapeHtml(item.pair)} · ${item.status === "ok" ? `${escapeHtml(item.fetched.M15 || 0)} M15 · ${escapeHtml(item.run ? item.run.signals : 0)} signals` : escapeHtml(item.error || "failed")}
      </div>
    `);
  }
  for (const item of errors || []) {
    lines.push(`<div class="sync-line is-error">${escapeHtml(pairLabel(item.symbol))} · ${escapeHtml(item.error)}</div>`);
  }
  $("syncSummary").innerHTML = lines.join("");
}

function emptyState(filtered = false) {
  return `
    <div class="empty-state">
      <div class="empty-icon" aria-hidden="true">◎</div>
      <div>
        <h3>${filtered ? "No signals match this filter" : "No signals yet"}</h3>
        <p>${filtered ? "Try the All filter to see every stored signal." : ""}</p>
      </div>
    </div>
  `;
}

function signalRow(signal) {
  const side = String(signal.side || "").toUpperCase();
  const sideClass = side === "BUY" ? "buy" : "sell";
  const arrow = side === "BUY" ? "↗" : "↘";
  const result = signal.sized_r ?? signal.raw_r;
  const rr = asNumber(signal.rr);
  const time = fmtDate(signal.opened_at, { short: true });

  return `
    <article class="signal-row ${sideClass}" data-id="${escapeHtml(signal.id)}" tabindex="0" role="button" aria-label="Open ${escapeHtml(side)} ${escapeHtml(signal.pair)} signal details">
      <div class="side-pill"><span class="side-arrow">${arrow}</span><span>${escapeHtml(side)}</span></div>
      <div class="signal-main">
        <div class="signal-head">
          <span class="pair-name">${escapeHtml(signal.pair || pairLabel(signal.symbol))}</span>
          <span class="chip">${escapeHtml(signal.setup || "SIGNAL")}</span>
          ${signal.grade ? `<span class="grade">${escapeHtml(signal.grade)}</span>` : ""}
          ${signal.counter_trend ? '<span class="chip chip-ct">CT</span>' : ""}
          <span class="signal-time">${escapeHtml(time)}</span>
        </div>
        <div class="price-grid">
          <div class="price-cell entry"><label>Entry</label><b>${fmtPrice(signal.entry)}</b></div>
          <div class="price-cell sl"><label>Stop</label><b>${fmtPrice(signal.sl)}</b></div>
          <div class="price-cell tp"><label>Target</label><b>${fmtPrice(signal.tp)}</b></div>
        </div>
      </div>
      <div class="signal-result">
        <span class="status ${statusClass(signal.status)}">${escapeHtml(statusLabel(signal.status))}</span>
        <strong class="result-r ${resultClass(result)}">${fmtR(result)}</strong>
        <span class="rr-label">RR ${rr === null ? "—" : rr.toFixed(2)}</span>
      </div>
    </article>
  `;
}

function openSignal(id) {
  const signal = state.signals.find((item) => item.id === id);
  if (!signal) return;

  const side = String(signal.side || "").toUpperCase();
  const sideClass = side === "BUY" ? "buy" : "sell";
  const result = signal.sized_r ?? signal.raw_r;
  const risk = signal.entry !== null && signal.sl !== null ? Math.abs(Number(signal.entry) - Number(signal.sl)) : null;
  const pipFactor = String(signal.pair || "").includes("JPY") ? 100 : 10000;
  const riskPips = risk ? risk * pipFactor : null;
  const rr = asNumber(signal.rr);
  const duration = signal.closed_at ? fmtDuration(signal.opened_at, signal.closed_at) : "Open";

  $("drawerBody").innerHTML = `
    <div class="detail-hero">
      <div>
        <span class="detail-side ${sideClass}">${side === "BUY" ? "↗" : "↘"} ${escapeHtml(side)}</span>
        <h2 class="detail-pair">${escapeHtml(signal.pair || pairLabel(signal.symbol))}</h2>
        <p class="detail-meta-line">${escapeHtml(signal.setup || "SIGNAL")}${signal.grade ? ` · Grade ${escapeHtml(signal.grade)}` : ""}${signal.counter_trend ? " · Counter-trend" : ""}</p>
      </div>
      <div class="detail-status">
        <span class="status ${statusClass(signal.status)}">${escapeHtml(statusLabel(signal.status))}</span>
      </div>
    </div>

    <div class="detail-price-list">
      <div class="detail-price-row entry"><span>Entry</span><b>${fmtPrice(signal.entry)}</b></div>
      <div class="detail-price-row sl"><span>Stop loss</span><b>${fmtPrice(signal.sl)}</b></div>
      <div class="detail-price-row tp"><span>Take profit</span><b>${fmtPrice(signal.tp)}</b></div>
      <div class="detail-price-row exit"><span>Exit</span><b>${signal.exit_price === null || signal.exit_price === undefined ? "Still open" : fmtPrice(signal.exit_price)}</b></div>
    </div>

    <div class="detail-grid">
      <div class="detail-cell"><span>Result</span><b class="${resultClass(result)}">${fmtR(result)}</b></div>
      <div class="detail-cell"><span>Risk / reward</span><b>${rr === null ? "—" : `1 : ${rr.toFixed(2)}`}</b></div>
      <div class="detail-cell"><span>Opened</span><b>${fmtDate(signal.opened_at)}</b></div>
      <div class="detail-cell"><span>Closed</span><b>${signal.closed_at ? fmtDate(signal.closed_at) : "Still open"}</b></div>
      <div class="detail-cell"><span>Duration</span><b>${duration}</b></div>
      <div class="detail-cell"><span>Risk</span><b>${fmtPips(riskPips)}</b></div>
      <div class="detail-cell"><span>Exit reason</span><b>${escapeHtml(signal.reason || "—")}</b></div>
      <div class="detail-cell"><span>Timeframe</span><b>${escapeHtml(signal.timeframe || "M15")} · UTC</b></div>
    </div>

    <p class="detail-note">Live signal generated from the latest closed Deriv candles. This service does not execute trades. Spread, commission and slippage are not included.</p>
  `;

  $("drawerBackdrop").hidden = false;
  $("drawer").hidden = false;
  document.body.classList.add("drawer-open");
  $("drawerClose").focus();
}

function closeDrawer() {
  $("drawer").hidden = true;
  $("drawerBackdrop").hidden = true;
  document.body.classList.remove("drawer-open");
}

async function loadAll({ initial = false, silent = false } = {}) {
  if (initial) showSkeletons();

  try {
    const status = await api("/api/status");
    const catalog = await api("/api/symbols");
    state.status = status;
    state.catalog = catalog.supported || [];
    populateSymbols(status);
    renderPairList();

    if (state.symbol) {
      try {
        await loadChart();
      } catch (error) {
        toast(error.message, true);
      }
    }

    if (!state.symbol) {
      state.signals = [];
      state.stats = status.stats || null;
      renderStatus();
      renderStats();
      renderSignals();
      return;
    }

    await loadSignals();
  } catch (error) {
    if (!silent) toast(error.message, true);
    throw error;
  }
}

async function loadSignals() {
  if (!state.symbol) {
    state.signals = [];
    renderStatus();
    renderStats();
    renderSignals();
    return;
  }
  const symbol = state.symbol;
  try {
    const data = await api(`/api/signals?symbol=${encodeURIComponent(symbol)}`);
    if (symbol !== state.symbol) return;
    state.signals = data.signals || [];
    state.stats = data.stats || null;
    renderStatus();
    renderStats();
    renderSignals();
  } catch (error) {
    toast(error.message, true);
  }
}

function openPairs() {
  $("pairBackdrop").hidden = false;
  $("pairDrawer").hidden = false;
  document.body.classList.add("drawer-open");
  $("pairsNav").classList.add("is-active");
  $("signalsNav").classList.remove("is-active");
}

function closePairs() {
  $("pairBackdrop").hidden = true;
  $("pairDrawer").hidden = true;
  document.body.classList.remove("drawer-open");
  $("pairsNav").classList.remove("is-active");
  $("signalsNav").classList.add("is-active");
}

function setSyncBusy(busy) {
  state.syncBusy = busy;
  const button = $("syncPairsBtn");
  button.classList.toggle("is-busy", busy);
  button.disabled = busy;
  button.querySelector(".btn-label").textContent = busy ? "Syncing…" : "Sync selected";
}

async function syncPairs() {
  if (state.syncBusy) return;
  const symbols = selectedPairs();
  if (!symbols.length) {
    toast("Select at least one pair to sync.", true);
    return;
  }
  setSyncBusy(true);
  try {
    const payload = await api("/api/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbols, seed_years: 12 }),
    });
    const ok = (payload.results || []).filter((item) => item.status === "ok").length;
    renderSyncSummary(payload.results || []);
    toast(`Synced ${ok} of ${symbols.length} pairs`);
    await loadAll({ silent: true });
  } catch (error) {
    toast(error.message, true);
  } finally {
    setSyncBusy(false);
  }
}

function bindEvents() {
  $("indicatorLabelMode").addEventListener("change", (event) => {
    indicatorLabelMode = event.target.value;
    if (state.chart) renderOverlays(state.chart, chartCandles(state.chart.candles));
  });
  $("indicatorControls").addEventListener("change", (event) => {
    const layer = event.target.dataset.layer;
    if (!(layer in indicatorLayers)) return;
    indicatorLayers[layer] = event.target.checked;
    if (state.chart) renderOverlays(state.chart, chartCandles(state.chart.candles));
  });
  $("pairsBtn").addEventListener("click", openPairs);
  $("pairsNav").addEventListener("click", openPairs);
  $("signalsNav").addEventListener("click", () => {
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  $("pairClose").addEventListener("click", closePairs);
  $("pairBackdrop").addEventListener("click", closePairs);
  $("syncPairsBtn").addEventListener("click", syncPairs);
  $("selectAllPairs").addEventListener("click", () => {
    document.querySelectorAll('#pairList input[type="checkbox"]').forEach((input) => { input.checked = true; });
  });
  $("clearPairs").addEventListener("click", () => {
    document.querySelectorAll('#pairList input[type="checkbox"]').forEach((input) => { input.checked = false; });
  });

  $("symbolSelect").addEventListener("change", (event) => {
    state.symbol = event.target.value;
    rememberSymbol(state.symbol);
    loadSignals();
    loadChart().catch((error) => toast(error.message, true));
  });

  $("filters").addEventListener("click", (event) => {
    const button = event.target.closest(".filter");
    if (!button) return;
    state.filter = button.dataset.filter || "ALL";
    for (const item of $("filters").querySelectorAll(".filter")) {
      const active = item === button;
      item.classList.toggle("is-active", active);
      item.setAttribute("aria-selected", active ? "true" : "false");
    }
    renderSignals();
  });

  $("chartTimeframe").addEventListener("click", (event) => {
    const button = event.target.closest(".filter");
    if (!button) return;
    state.chartTf = button.dataset.tf || "M15";
    for (const item of $("chartTimeframe").querySelectorAll(".filter")) {
      const active = item === button;
      item.classList.toggle("is-active", active);
      item.setAttribute("aria-selected", active ? "true" : "false");
    }
    loadChart().catch((error) => toast(error.message, true));
  });

  $("chartBack").addEventListener("click", () => shiftChart(-1));
  $("chartForward").addEventListener("click", () => shiftChart(1));
  $("chartLive").addEventListener("click", () => {
    state.chartOffset = 0;
    loadChart().catch((error) => toast(error.message, true));
  });

  $("signalsList").addEventListener("click", (event) => {
    const row = event.target.closest(".signal-row");
    if (row) openSignal(row.dataset.id);
  });

  $("signalsList").addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const row = event.target.closest(".signal-row");
    if (!row) return;
    event.preventDefault();
    openSignal(row.dataset.id);
  });

  $("drawerClose").addEventListener("click", closeDrawer);
  $("drawerBackdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeDrawer();
      closePairs();
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  bindEvents();
  loadAll({ initial: true }).catch(() => {});
  // Engine diagnostics panels auto-refresh
  window.setInterval(() => {
    if (!document.hidden && !state.busy) {
      updateEngineState();
      updatePipelineView();
      updateCandleQuality();
    }
  }, 30000);

  // Initial populate on load
  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    loadAll({ initial: true }).catch(() => {});
    // Small delay ensures loadAll has time to populate state before first update
    setTimeout(() => {
      updateEngineState();
      updatePipelineView();
      updateCandleQuality();
    }, 1000);
  });

  // Initial populate: wait longer for loadAll to populate state
  setTimeout(() => {
    updateEngineState();
    updatePipelineView();
    updateCandleQuality();
  }, 2000);

  window.addEventListener("resize", () => {
    if (chart) chart.applyOptions({ width: $("chart").clientWidth, height: $("chart").clientHeight });
  });
});
