const perf = { data: null, query: "", includeUnsynced: false, sort: "raw_r", direction: -1,
  start: "", end: "", selected: null, offset: 0, pageSize: 50, detailTotal: 0, request: 0, detailRequest: 0 };
const el = id => document.getElementById(id);
let summaryAbort = null, detailsAbort = null;

function html(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
function numeric(value) { return value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value)); }
function rText(value) { return numeric(value) ? `${Number(value) > 0 ? "+" : ""}${Number(value).toFixed(2)}R` : "—"; }
function percent(value) { return numeric(value) ? `${Number(value).toFixed(1)}%` : "—"; }
function tone(value) { return !numeric(value) || Number(value) === 0 ? "neutral" : Number(value) > 0 ? "positive" : "negative"; }
function dateText(epoch) {
  if (!numeric(epoch)) return "—";
  const date = new Date(Number(epoch)*1000);
  return Number.isNaN(date.getTime()) ? "—" : date.toISOString().slice(0,16).replace("T"," ");
}
function price(value, symbol) { return numeric(value) ? Number(value).toFixed(symbol.includes("JPY") ? 3 : 5) : "—"; }
function rangeText(data) {
  if (!data.start && !data.end) return "All stored history · entry dates in UTC";
  return `${data.start || "Beginning of history"} → ${data.end || "Latest stored entry"} · entry dates in UTC`;
}
function shownPairs(rows, query, includeUnsynced, sort, direction) {
  const q = String(query).toUpperCase().replace(/[^A-Z0-9]/g, "");
  return rows.filter(row => (includeUnsynced || row.tracked) &&
    `${row.symbol} ${row.pair}`.toUpperCase().replace(/[^A-Z0-9]/g, "").includes(q)).sort((a,b) => {
      const av = a[sort], bv = b[sort];
      if (av === null || av === undefined) return bv === null || bv === undefined ? a.pair.localeCompare(b.pair) : 1;
      if (bv === null || bv === undefined) return -1;
      const result = typeof av === "number" ? av-bv : String(av).localeCompare(String(bv));
      return result*direction || a.pair.localeCompare(b.pair);
    });
}
function csvCell(value) {
  if (value === null || value === undefined) return "";
  let text = String(value);
  if (typeof value === "string" && /^[=+\-@\t\r]/.test(text)) text = "'"+text;
  return `"${text.replace(/"/g,'""')}"`;
}
function csvContent(rows) {
  const fields = ["pair","total","open","pending","cancelled","expired","tp","sl","other_closed","wins","losses","break_evens","unpriced_closed","win_rate","raw_r","average_r","max_drawdown_r"];
  return [fields.join(","), ...rows.map(row => fields.map(key => csvCell(row[key])).join(","))].join("\r\n");
}
async function getJson(path, signal) {
  const response = await fetch(path, {headers:{Accept:"application/json"}, cache:"no-store", signal});
  let data;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) throw new Error(response.status === 401 ? "Admin login required. Reload this page and sign in." : data?.detail || `Request failed (${response.status})`);
  if (!data) throw new Error("The server returned an invalid response.");
  return data;
}
function parameters(start, end) {
  const params = new URLSearchParams();
  if (start) params.set("start", start);
  if (end) params.set("end", end);
  return params;
}
function renderSummary() {
  const d = perf.data, s = d.summary;
  el("performanceRange").textContent = rangeText(d);
  const cards = [
    ["TP HITS",s.tp,"positive",`${s.closed} completed trades`],
    ["SL HITS",s.sl,"negative",`${s.other_closed} other closed outcomes`],
    ["WIN RATE",percent(s.win_rate),"",`${s.wins} wins / ${s.losses} losses · ${s.break_evens} break-even`],
    ["RAW RETURN",rText(s.raw_r),tone(s.raw_r),`${s.open} active · ${s.pending} pending`],
  ];
  el("performanceSummary").innerHTML = cards.map(([label,value,cls,note]) =>
    `<article class="card"><span class="eyebrow">${label}</span><strong class="${cls}">${html(value)}</strong><small>${html(note)}</small></article>`).join("");
  el("performanceMissing").hidden = !s.unpriced_closed;
  el("performanceMissing").textContent = `${s.unpriced_closed} closed trade(s) have no recorded R result; they count as outcomes but are excluded from return and win-rate calculations.`;
  el("performanceUpdated").textContent = `Updated ${dateText(new Date(d.generated_at).getTime()/1000)} UTC`;
}
function renderPairs() {
  if (!perf.data) return;
  const rows = shownPairs(perf.data.pairs, perf.query, perf.includeUnsynced, perf.sort, perf.direction);
  el("performanceCount").textContent = `${rows.length} pairs shown · ${perf.data.tracked_pairs} tracked / ${perf.data.supported_pairs} supported`;
  el("performanceRows").innerHTML = rows.length ? rows.map(row => {
    const feed = !row.tracked ? "Not synced" : !row.candle_count ? "No candle data" : row.fresh ? "Feed current" : "Data delayed";
    const outcomes = row.closed ? `<div class="performance-outcomes" role="img" aria-label="${row.tp} TP, ${row.sl} SL, ${row.other_closed} other closed"><span style="width:${row.tp/row.closed*100}%;background:var(--green)"></span><span style="width:${row.sl/row.closed*100}%;background:var(--red)"></span><span style="width:${row.other_closed/row.closed*100}%;background:var(--muted)"></span></div>` : "—";
    return `<tr class="${perf.selected===row.symbol ? "is-selected" : ""}">
      <td><button class="performance-pair" data-symbol="${html(row.symbol)}" aria-controls="performanceDetails" aria-expanded="${perf.selected===row.symbol}">${html(row.pair)}</button><small>${row.total} signals · ${row.closed} closed</small><small class="${row.tracked && !row.fresh ? "performance-feed-late" : ""}" title="Last M15 candle: ${html(dateText(row.last_candle_epoch))} UTC">${feed}</small></td>
      <td class="positive">${row.tp}</td><td class="negative">${row.sl}</td><td>${row.other_closed}</td><td>${row.open}</td>
      <td title="${row.wins} positive-R wins; ${row.losses} negative-R losses; ${row.break_evens} break-even">${percent(row.win_rate)}</td>
      <td class="${tone(row.raw_r)}">${rText(row.raw_r)}</td><td>${numeric(row.max_drawdown_r) ? Number(row.max_drawdown_r).toFixed(2)+"R" : "—"}</td><td>${outcomes}</td></tr>`;
  }).join("") : '<tr><td colspan="9" class="performance-empty">No matching pairs. Clear your search or include unsynced pairs.</td></tr>';
  document.querySelectorAll("th[data-sort]").forEach(th => {
    if (th.dataset.sort === perf.sort) th.setAttribute("aria-sort", perf.direction===1 ? "ascending" : "descending");
    else th.removeAttribute("aria-sort");
  });
  el("performanceExport").disabled = !rows.length;
}
async function loadPerformance() {
  const request = ++perf.request;
  summaryAbort?.abort(); summaryAbort = new AbortController();
  el("performanceRefresh").disabled = true;
  el("performanceRefresh").textContent = "Updating…";
  try {
    const data = await getJson(`/api/performance?${parameters(perf.start,perf.end)}`, summaryAbort.signal);
    if (request !== perf.request) return;
    perf.data = data; el("performanceError").hidden = true;
    renderSummary(); renderPairs();
    if (perf.selected) await loadDetails();
  } catch (error) {
    if (request !== perf.request || error.name === "AbortError") return;
    el("performanceError").textContent = error.message + (perf.data ? " Showing the previous successful results." : "");
    el("performanceError").hidden = false;
    if (!perf.data) el("performanceRows").innerHTML = '<tr><td colspan="9" class="performance-empty">Results unavailable. Try Refresh.</td></tr>';
  } finally {
    if (request === perf.request) { el("performanceRefresh").disabled = false; el("performanceRefresh").textContent = "↻ Refresh"; }
  }
}
async function loadDetails() {
  if (!perf.selected || !perf.data) return;
  const request = ++perf.detailRequest, symbol = perf.selected;
  detailsAbort?.abort(); detailsAbort = new AbortController();
  const pair = perf.data.pairs.find(p => p.symbol === symbol);
  el("performanceDetailTitle").textContent = `${pair?.pair || symbol} · Trade outcomes`;
  el("performanceDetailMeta").textContent = rangeText(perf.data);
  el("performanceDetails").hidden = false;
  el("performanceDetailMetrics").innerHTML = pair ? `<span>Average R: <b>${rText(pair.average_r)}</b></span><span>Profit factor: <b>${pair.profit_factor ?? "—"}</b></span><span>TP / SL hit rate: <b>${percent(pair.tp_rate)}</b></span><span>Pending: <b>${pair.pending}</b></span><span>Unpriced closes: <b>${pair.unpriced_closed}</b></span>${pair.cancelled ? `<span>Cancelled: <b>${pair.cancelled}</b></span>` : ""}${pair.expired ? `<span>Expired: <b>${pair.expired}</b></span>` : ""}` : "";
  el("performanceTradeRows").innerHTML = '<tr><td colspan="8" class="performance-empty">Loading trades…</td></tr>';
  el("performancePrevious").disabled = true; el("performanceNext").disabled = true;
  try {
    const params = parameters(perf.data.start,perf.data.end);
    params.set("symbol",symbol); params.set("limit",perf.pageSize); params.set("offset",perf.offset);
    const data = await getJson(`/api/performance/trades?${params}`, detailsAbort.signal);
    if (request !== perf.detailRequest || symbol !== perf.selected) return;
    // A replay can replace rows between refreshes; recover if a page disappears.
    if (!data.trades.length && data.total && perf.offset) { perf.offset=0; return loadDetails(); }
    perf.detailTotal = data.total;
    el("performanceDetailError").hidden = true;
    el("performanceTradeRows").innerHTML = data.trades.length ? data.trades.map(t => `<tr>
      <td>${html(dateText(t.opened_epoch))}</td><td class="${t.side==="BUY" ? "positive" : "negative"}">${html(t.side)}<small>${html(t.setup || "—")} ${html(t.grade || "")}</small></td>
      <td>${price(t.entry,symbol)}</td><td class="positive">${price(t.tp,symbol)}</td><td class="negative">${price(t.sl,symbol)}</td>
      <td>${html(t.status)}<small>${html(t.reason || "")}</small></td><td>${html(dateText(t.closed_epoch))}</td><td class="${tone(t.raw_r)}">${rText(t.raw_r)}</td></tr>`).join("")
      : '<tr><td colspan="8" class="performance-empty">No signals opened in the selected date range.</td></tr>';
    el("performanceTradeCount").textContent = data.total ? `${data.offset+1}–${data.offset+data.trades.length} of ${data.total} signals` : "0 signals";
    el("performancePrevious").disabled = perf.offset===0;
    el("performanceNext").disabled = perf.offset+data.limit>=data.total;
  } catch (error) {
    if (request !== perf.detailRequest || error.name === "AbortError") return;
    el("performanceDetailError").textContent = error.message; el("performanceDetailError").hidden = false;
    el("performanceTradeRows").innerHTML = '<tr><td colspan="8" class="performance-empty">Trade details unavailable.</td></tr>';
  }
}
function datePreset(name, now=new Date()) {
  const today = new Date(Date.UTC(now.getUTCFullYear(),now.getUTCMonth(),now.getUTCDate()));
  const day = n => new Date(today.getTime()-n*86400000).toISOString().slice(0,10);
  if (name==="today") return [day(0),day(0)];
  if (name==="yesterday") return [day(1),day(1)];
  if (name==="week") return [day(6),day(0)];
  if (name==="month") return [day(29),day(0)];
  return ["",""];
}
function applyDates() {
  const start = el("performanceStart").value, end = el("performanceEnd").value;
  if (start && end && start>end) {
    el("performanceError").textContent = "The start date must not follow the end date."; el("performanceError").hidden=false; return;
  }
  perf.start=start; perf.end=end; perf.offset=0;
  const params = parameters(start,end);
  history.replaceState(null,"", `/performance${params.size ? "?"+params : ""}`);
  loadPerformance();
}
document.addEventListener("DOMContentLoaded", () => {
  const initial = new URLSearchParams(window.location.search);
  perf.start = initial.get("start") || ""; perf.end = initial.get("end") || "";
  el("performanceStart").value=perf.start; el("performanceEnd").value=perf.end;
  if (perf.start || perf.end) el("performancePeriod").value="custom";
  el("performanceFilters").addEventListener("submit", event => {event.preventDefault(); applyDates();});
  el("performancePeriod").addEventListener("change", event => {
    if (event.target.value==="custom") return;
    const [start,end]=datePreset(event.target.value);
    el("performanceStart").value=start; el("performanceEnd").value=end; applyDates();
  });
  ["performanceStart","performanceEnd"].forEach(id => el(id).addEventListener("input",()=>{el("performancePeriod").value="custom";}));
  el("performanceSearch").addEventListener("input",event=>{perf.query=event.target.value;renderPairs();});
  el("performanceUnsynced").addEventListener("change",event=>{perf.includeUnsynced=event.target.checked;renderPairs();});
  el("performanceRefresh").addEventListener("click",()=>loadPerformance());
  document.querySelectorAll("th[data-sort] button").forEach(button=>button.addEventListener("click",()=>{
    const key=button.parentElement.dataset.sort;
    perf.direction=perf.sort===key ? -perf.direction : key==="pair" ? 1 : -1; perf.sort=key; renderPairs();
  }));
  el("performanceRows").addEventListener("click",event=>{
    const button=event.target.closest("button[data-symbol]"); if(!button)return;
    perf.selected=button.dataset.symbol; perf.offset=0; renderPairs(); loadDetails();
    el("performanceDetails").hidden=false; el("performanceDetailTitle").focus();
  });
  el("performanceDetailClose").addEventListener("click",()=>{
    perf.detailRequest++; detailsAbort?.abort(); const symbol=perf.selected; perf.selected=null; el("performanceDetails").hidden=true; renderPairs();
    [...el("performanceRows").querySelectorAll("button[data-symbol]")].find(b=>b.dataset.symbol===symbol)?.focus();
  });
  el("performancePrevious").addEventListener("click",()=>{perf.offset=Math.max(0,perf.offset-perf.pageSize);loadDetails();});
  el("performanceNext").addEventListener("click",()=>{perf.offset+=perf.pageSize;loadDetails();});
  el("performanceExport").addEventListener("click",()=>{
    if(!perf.data)return;
    const rows=shownPairs(perf.data.pairs,perf.query,perf.includeUnsynced,perf.sort,perf.direction);
    const url=URL.createObjectURL(new Blob(["\uFEFF"+csvContent(rows)],{type:"text/csv;charset=utf-8"}));
    const link=document.createElement("a");link.href=url;link.download=`pair-performance-${perf.data.start || "all"}-${perf.data.end || "latest"}.csv`;
    document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  loadPerformance();
  window.setInterval(()=>{
    if(document.hidden)return;
    const preset=el("performancePeriod").value;
    if(!["all","custom"].includes(preset)) {
      const [start,end]=datePreset(preset);
      if(start!==perf.start || end!==perf.end) {
        el("performanceStart").value=start; el("performanceEnd").value=end; applyDates(); return;
      }
    }
    loadPerformance();
  },60000);
});
