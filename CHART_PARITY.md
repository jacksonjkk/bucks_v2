# Buckshots v6.4 drawing audit

Reference: `../Buckshots_SMC_v6.4.txt`. This is a source-to-renderer audit,
not a claim of measured TradingView signal parity or pixel-identical rendering.

| Pine drawing | Source lines | App source / behavior |
|---|---|---|
| Previous closed D1 EMA 200 | 816–840 | `chart_service.py`: seeded daily EMA mapped to each chart candle using the previous closed daily context. |
| PDH/PDL, PWH/PWL, Asia high/low | 838–886 | Captured from `ShadowEngine` at every M15 bar; rendered as historical levels instead of extending today's prices backwards. |
| Selected D1 area and fallback | 1433–1469 | Replay state transitions produce dated directional areas. Fallback is hidden by default, matching Pine. |
| Selected M15 entry area | 1711, 1906 | Replay selected-zone lifetime, distinct from the full live-zone collection. |
| All valid D1/M15 zones | 2118–2153 | Latest closed replay snapshot; up to eight per timeframe; direction determines green/red borders and fill. |
| Sweep / Turtle Soup shapes | 2158–2161 | Replay liquidity fires, using triangles and diamonds. They are not trade-entry markers. Latest sweep levels are labelled. |
| Structure and H1 CISD/MSS | 1256–1265, 1539–1543 | Confirmed structure breaks respect structure mode. H1 confirmation comes from the actual replay events and run-open level. |
| CHoCH visual 1:2 positions | 1270–1311 | Separate visual simulation with session/CT-shift gates, protected-leg/ATR stop, 2R target, subsequent-bar management, stop-first resolution. These positions do not enter strategy stats. |
| Setup / entry / exit labels | 1714–1724, 1915, 2004, 2069 | Replay plans keep pending, cancelled, open and closed lifetimes. A filled setup becomes one trade drawing. Entry/exit arrows retain their trade timestamps. |
| Strategy blue target / red stop boxes | 1698, 1908, 2105–2110 | Boxes run from setup/entry until cancellation, exit, or replay end. Their target/stop levels come from the strategy. |
| Partial and safe notes | 2026–2037 | Captured state transitions produce notes. Their presence does not change execution. |
| Compact dashboard | 2185–2199 | Stage, bias/model, D1/H1/M15 structure, session/setup/week limits, results/PF, note, liquidity age, current entry/SL/target. |
| Full diagnostics | 2200–2214 | Expand “Full indicator diagnostics” below the chart for model N/R, rejection counts and CHoCH with/against-trend and quality buckets. Diagnostic hit tests use `ch_inst_r` and `diag_b`, independently of visual 1:2 positions. |
| Weekly results | 2222–2252 | Last five completed strategy trades in the current UTC week, London display times, model, direction, grade and raw R; totals include all trades that week. |
| Smart label/box retention | 127–133 | Minimal/Smart/Full control; Smart retains five informational labels, sixteen strategy plans and eight selected areas. All-zones and CHoCH positions have separate collections. |

## Corrected adapter bug

`DailyContext.zones` is `(low, high, direction, kind, touches)`. The previous
chart adapter incorrectly read it as `(low, high, kind, score, age)`. Zone type
and direction now use the actual tuple. Selected POI scores remain a separate
engine value; touch counts are not presented as scores.

## Validation and limits

- Regression tests compare strategy results with/without visual capture.
- Prefix replay tests check that future bars do not change earlier annotations
  or the initial prices of earlier visual positions.
- Visual-position tests check 2R geometry, session gating and stop-first exits.
- JavaScript checks cover timestamp alignment, independent position/trade
  switches, repeated refreshes and finite canvas coordinates, including a real
  stored-candle payload.
- Rendering uses Lightweight Charts and canvas rather than Pine drawing objects.
  Full diagnostics are expandable below the chart; compact tables are on-chart.
- Display colors/fonts/spacing are adapted to this app. Chart positions and
  TradingView's drawing-selection handles are not reproduced.
- Values use the Python port's defaults, Deriv candles and optional Yahoo daily
  seed. Non-default TradingView inputs still need matching. Closed-bar replay
  does not show tentative intrabar Pine drawings.
- Browser visual verification and a Docker rebuild cannot be performed from
  this environment; Docker socket access is denied. Native-browser equivalence
  and signal parity still require checking against the user's running chart.

## Apply to Docker

```bash
docker compose up -d --build app
```

The app image includes the replay engine, so the web rebuild includes the
drawing adapter. No signal-worker behavior changed. Refresh the browser after
the rebuild; indicator scripts have versioned URLs.
