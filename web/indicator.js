/* Price/time anchored annotations rendered inside Lightweight Charts' pane. */
class SMCAnnotations {
  constructor() {
    this.data = { zones: [], structure: [], levels: [], plans: [] };
    this.view = { zOrder: () => "normal", renderer: () => ({ draw: (target) => this.draw(target) }) };
  }
  attached({ chart, series, requestUpdate }) {
    this.chart = chart;
    this.series = series;
    this.requestUpdate = requestUpdate;
  }
  detached() { this.requestUpdate = null; }
  updateAllViews() {}
  paneViews() { return [this.view]; }
  setData(data) { this.data = data; this.requestUpdate?.(); }
  draw(target) {
    if (!this.chart || !this.series || !Number.isFinite(this.data.last)) return;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize: size }) => {
      const x = (time) => {
        const times = this.data.times;
        if (times?.length) {
          let lo = 0, hi = times.length;
          while (lo < hi) { const mid = (lo+hi) >>> 1; if (times[mid] <= time) lo = mid+1; else hi = mid; }
          time = times[Math.max(0, lo-1)];
        }
        return this.chart.timeScale().timeToCoordinate(Number(time));
      };
      const y = (price) => this.series.priceToCoordinate(Number(price));
      const label = (text, px, py, color) => {
        if (py < 10 || py > size.height - 5) return;
        ctx.font = "10px monospace";
        const w = ctx.measureText(text).width + 8;
        px = Math.max(0, Math.min(px, size.width - w));
        ctx.fillStyle = "rgba(11,17,25,0.9)";
        ctx.fillRect(px, py - 11, w, 14);
        ctx.fillStyle = color;
        ctx.fillText(text, px + 4, py);
      };
      const line = (a, b, price, color, text, dashed = true) => {
        const py = y(price);
        if (a === null || b === null || py === null || !Number.isFinite(py)) return;
        ctx.strokeStyle = color;
        ctx.setLineDash(dashed ? [4, 4] : []);
        ctx.beginPath(); ctx.moveTo(a, py); ctx.lineTo(b, py); ctx.stroke();
        if (text) label(text, Math.max(a, b) - ctx.measureText(text).width - 10, py - 3, color);
      };
      ctx.save();
      ctx.beginPath(); ctx.rect(0, 0, size.width, size.height); ctx.clip();
      ctx.font = "10px monospace";
      const end = x(this.data.last);
      const zoneStart = x(this.data.zoneStart);
      for (const zone of [...(this.data.areas || []), ...this.data.zones]) {
        const top = y(zone.top), bottom = y(zone.bottom);
        if ([top, bottom, end, zoneStart].some((v) => v === null)) continue;
        const left = Math.max(0, zone.start ? x(Math.max(zone.start, this.data.first)) : zoneStart);
        const right = Math.min(size.width, zone.end ? Math.max(left+3, x(zone.end)) : end + 24);
        const bull = zone.direction > 0;
        ctx.fillStyle = bull ? "rgba(46,204,143,0.10)" : "rgba(241,93,116,0.10)";
        ctx.fillRect(left, Math.min(top, bottom), Math.max(0, right - left), Math.abs(bottom - top));
        const color = bull ? "rgba(46,204,143,0.7)" : "rgba(241,93,116,0.7)";
        line(left, right, zone.top, color, zone.label, !zone.end || zone.fallback);
        line(left, right, zone.bottom, color, "", !zone.end || zone.fallback);
      }
      for (const event of this.data.structure) {
        line(x(Math.max(event.start_epoch, this.data.first)), x(event.epoch), event.price,
          event.side === "BUY" ? "#2ecc8f" : "#f15d74", event.label);
      }
      for (const level of this.data.levels) {
        if (level.price !== null) line(zoneStart, end, level.price, "#b09bdb", level.label);
      }
      for (const [index, level] of (this.data.historicalLevels || []).entries()) {
        const points = level.points;
        const color = index < 4 ? (index % 2 ? "rgba(241,93,116,0.65)" : "rgba(46,204,143,0.65)") : "rgba(167,184,203,0.45)";
        for (let i = 0; i < points.length-1; i++) {
          if (points[i].price === null) continue;
          line(x(points[i].epoch), x(points[i+1].epoch), points[i].price, color, "", false);
        }
        const latest = points[points.length-1];
        if (latest && latest.price !== null && end !== null) line(Math.max(0, end-30), end, latest.price, color, level.label);
      }
      for (const event of this.data.annotations || []) {
        if (event.price === null || !["cisd", "sweep", "turtle"].includes(event.kind)) continue;
        const px = x(event.epoch);
        if (px === null) continue;
        if (event.kind !== "cisd") {
          const py = y(event.anchor);
          if (py !== null && Number.isFinite(py)) {
            const cy = py + (event.side > 0 ? 10 : -10);
            ctx.fillStyle = event.kind === "turtle" ? (event.side > 0 ? "#00d9e8" : "#df47ff") : (event.side > 0 ? "#18b6a1" : "#a1326c");
            ctx.beginPath();
            if (event.kind === "turtle") {
              ctx.moveTo(px, cy-4); ctx.lineTo(px+4, cy); ctx.lineTo(px, cy+4); ctx.lineTo(px-4, cy);
            } else {
              ctx.moveTo(px, cy+(event.side > 0 ? -4 : 4));
              ctx.lineTo(px+4, cy+(event.side > 0 ? 3 : -3));
              ctx.lineTo(px-4, cy+(event.side > 0 ? 3 : -3));
            }
            ctx.closePath(); ctx.fill();
          }
          const latest = (this.data.annotations || []).findLast(a => ["sweep", "turtle"].includes(a.kind) && a.side === event.side);
          if (event !== latest) continue;
        }
        line(px-35, px+35, event.price, event.kind === "cisd" ? "#65a9ff" : "#18c7b5", event.text);
      }
      if (this.data.safeLevel !== null && this.data.safeLevel !== undefined) {
        line(zoneStart, end, this.data.safeLevel, "#f3c65a", "SAFE");
      }
      for (const plan of this.data.plans) {
        const start = x(plan.start), finish = x(plan.end);
        const entryY = y(plan.entry);
        if (start === null || finish === null || entryY === null) continue;
        const boxRight = Math.max(start + 6, finish);
        for (const [price, color] of [[plan.tp, "rgba(62,105,231,0.25)"], [plan.sl, "rgba(225,62,89,0.25)"]]) {
          if (price === null || price === undefined) continue;
          const py = y(price);
          if (py === null) continue;
          ctx.fillStyle = color;
          ctx.fillRect(start, Math.min(entryY, py), boxRight-start, Math.abs(py-entryY));
        }
        line(start, finish, plan.entry, "#65a9ff", "ENTRY", false);
        if (plan.sl !== null) line(start, finish, plan.sl, "#f15d74", "SL");
        if (plan.tp !== null) line(start, finish, plan.tp, "#2ecc8f", "TP");
        const tagStart = plan.fill_epoch ? x(plan.fill_epoch) : start;
        if (tagStart === null || tagStart < 0 || tagStart > size.width || entryY < 0 || entryY > size.height) continue;
        const buy = plan.side === "BUY";
        const details = [
          `${buy ? "BUY" : "SELL"} ${plan.preview ? "1:2" : "HERE"} ${Number(plan.entry).toFixed(plan.priceDigits || 5)}`,
          `${plan.preview ? `CHoCH position${plan.counter_trend ? " (CT)" : ""}` : `${plan.counter_trend ? "CT " : ""}${plan.setup || ""} ${plan.grade || ""}`} | ${Number(plan.rr || 0).toFixed(1)}R${plan.points !== null && plan.points !== undefined ? ` | pts ${plan.points}` : ""}`.trim(),
          ["OPEN", "PENDING", "FILLED", "CANCELLED"].includes(plan.status) ? plan.status : `${plan.status || "CLOSED"} · ${Number(plan.raw_r || 0).toFixed(2)}R`,
        ];
        ctx.font = "bold 10px monospace";
        const w = Math.max(...details.map(t => ctx.measureText(t).width)) + 14;
        const px = Math.max(0, Math.min(tagStart, size.width-w));
        const py = Math.max(2, Math.min(entryY + (buy ? 14 : -60), size.height-54));
        ctx.fillStyle = plan.preview && plan.status === "SL" ? "rgba(109,116,128,0.94)"
          : plan.preview && plan.status === "TP" ? "rgba(0,147,136,0.94)"
          : plan.counter_trend ? "rgba(178,108,27,0.94)"
          : buy ? "rgba(32,136,79,0.94)" : "rgba(166,49,73,0.94)";
        ctx.fillRect(px, py, w, 50);
        ctx.fillStyle = "#fff";
        details.forEach((t, i) => ctx.fillText(t, px+7, py+13+i*14));
      }
      const rows = this.data.dashboard || [];
      if (rows.length && size.width >= 380) {
        const width = Math.min(370, size.width-20), height = rows.length*18+12;
        const left = size.width-width-10;
        ctx.fillStyle = "rgba(23,29,42,0.94)";
        ctx.fillRect(left, 10, width, height);
        ctx.strokeStyle = "rgba(167,184,203,0.5)";
        ctx.setLineDash([]);
        ctx.strokeRect(left, 10, width, height);
        ctx.font = "10px monospace";
        rows.forEach(([key, value], i) => {
          ctx.fillStyle = "#b7c4d5";
          ctx.fillText(key, left+8, 26+i*18);
          ctx.fillStyle = i === 1 ? "#f3c65a" : "#e5edf7";
          ctx.fillText(String(value), left+110, 26+i*18, width-118);
        });
      }
      if (this.data.week && size.width >= 380) {
        const rows = this.data.week;
        const left = size.width-350, top = Math.max(12, size.height-(rows.length+2)*17-12);
        ctx.fillStyle = "rgba(23,29,42,0.94)";
        ctx.fillRect(left, top, 340, (rows.length+2)*17+4);
        ctx.font = "10px monospace";
        ctx.fillStyle = "#b7c4d5";
        ctx.fillText("Day (London)    Mode     Dir  Grade   R", left+7, top+13);
        const date = new Intl.DateTimeFormat("en-GB", {timeZone: "Europe/London", weekday: "short", hour: "2-digit", minute: "2-digit"});
        rows.forEach((r,i) => {
          ctx.fillStyle = r.raw_r > .05 ? "#2ecc8f" : r.raw_r < -.05 ? "#f15d74" : "#b7c4d5";
          const text = `${date.format(new Date(r.epoch*1000))}  ${r.model}  ${r.side > 0 ? "BUY" : "SELL"}  ${r.grade}  ${Number(r.raw_r).toFixed(2)}`;
          ctx.fillText(text, left+7, top+30+i*17, 326);
        });
        ctx.fillStyle = "#e5edf7";
        ctx.fillText(`WEEK ${this.data.weekCount || 0}T    ${Number(this.data.weekTotal || 0).toFixed(2)}R`, left+7, top+30+rows.length*17);
      }
      ctx.restore();
    });
  }
}
