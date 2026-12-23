# Buckshots SMC v6.4 - Deriv signal service

For the complete EC2, Docker, DuckDNS, HTTPS and Android connection walkthrough,
see [the AWS deployment guide](docs/AWS_DEPLOYMENT_GUIDE.md) or download
[the PDF version](docs/AWS_DEPLOYMENT_GUIDE.pdf).

This project ports the `Buckshots_SMC_v6.4` TradingView indicator to Python so it
can run as a hosted signal service on live Deriv forex candles.

The reference chart is now the **Deriv forex feed on TradingView**. Confirm the
exact TradingView symbol shown by your broker before comparing results. The
Python engine pulls the same provider's public candles through Deriv's WebSocket
API.

Current status: the full setup state machine runs as a **signal service**, and a
responsive web dashboard is available at the project root. It finds setups,
simulates entries/exits, and displays the signal history. It does **not** send
alerts or place orders yet.

## Security: rotate the old token

A token starting with `pat_` was shared in chat earlier. Treat it as
compromised:

1. Log in to Deriv.
2. Revoke that token.
3. Create a new one.
4. Put the new token in `.env` only - never in chat, source code, or git.

The current data and signal engine do **not** use a token. Public market data
works without authentication. A token is only needed later for account or
trading calls.

There was also a plaintext file `../deriv.txt` containing the old token. It has
been removed from this workspace. If you copied that token anywhere else,
delete it after revoking the token.

## Setup

```bash
cd signal_service
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## Fetch candles

```bash
python fetch_history.py --symbol frxEURUSD
```

This stores closed M15, H1 and D1 candles in `signals.db`.

The public Deriv endpoint limits history, especially daily candles. To stabilize
the 200-period daily EMA, add an older warm-up series:

```bash
python backfill_d1_seed.py --symbol frxEURUSD --years 12
```

`D1_SEED` is used only for long-lookback warm-up. Recent trading, daily POIs,
liquidity and structure always use the real Deriv `D1` bars, which override the
seed on overlapping timestamps.

## Run the signal engine

```bash
python shadow_run.py --symbol frxEURUSD
```

The command replays every closed M15 bar and prints:

- data ranges and bar counts,
- final stage, D1 bias and trade totals,
- bars spent in each state,
- rejection counts,
- every setup / entry / exit.

Example event output:

```
2026-11-05 07:00  ENTRY    SELL  CHoCH  CH  @ 1.12571  SL 1.12702  TP 1.12309  2.00R  CHoCH INSTANT
2026-11-05 09:45  EXIT     SELL  CHoCH  CH  @ 1.12571  SL 1.12702  TP 1.12309  2.00R  raw +2.00R  sized +1.50R  TP
```

Useful options:

```bash
python shadow_run.py --no-seed          # ignore D1_SEED
python shadow_run.py --m15-limit 500    # replay only the last 500 M15 bars
python shadow_run.py --json             # machine-readable output
```

## Open the web UI

The UI mirrors the latest replay into SQLite, so populate the signal table once:

```bash
python app_service.py --symbol frxEURUSD
```

Then start the app:

```bash
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>.

The dashboard shows:

- the current D1 bias and engine state,
- M15 / H1 / D1 data freshness,
- open, closed, win-rate and net-R statistics,
- every signal with entry, stop loss, take profit and result,
- a detail drawer with the full price plan and timeline,
- a **Run replay** button that reruns the selected pair and refreshes the list.

### Sync all forex pairs

The app supports the 25 live Deriv forex pairs. New pairs are not downloaded
until you choose them:

1. Tap **Pairs** (or the mobile **Pairs** tab).
2. Tick the pairs you want.
3. Tap **Sync selected**.

For each pair, the backend downloads M15 / H1 / D1 candles, adds older Yahoo
daily bars to warm up the D1 200 EMA, and runs the signal engine. Use
**All** to select every supported pair.

EUR/USD, GBP/USD and USD/JPY are already synced in `signals.db`. The remaining
22 pairs must be synced before they can appear in the dashboard pair selector.

The layout is mobile-first and includes a PWA manifest, so it can be added to a
phone home screen. It is not a native app yet.

**Do not expose the app publicly yet.** It has no login or access control. The
command above binds to localhost only. Use an SSH tunnel, Tailscale, or a private
reverse proxy until authentication and rate limits are added.

### API

| Route | Purpose |
|---|---|
| `GET /api/status` | Engine state, data ranges, last run, global stats |
| `GET /api/symbols` | All 25 supported forex pairs and their sync state |
| `PUT /api/symbols` | Save the selected pair watchlist |
| `POST /api/sync` | Fetch, seed and replay one or more pairs |
| `GET /api/signals?symbol=frxEURUSD` | Stored signals and per-pair stats |
| `GET /api/signals/{id}` | One signal |
| `POST /api/replay` | Replay one pair, or all stored pairs when `symbol` is omitted |
| `GET /health` | Health check |
| `GET /docs` | FastAPI generated API docs |

To point the app at another database:

```bash
SIGNALS_DB=/path/to/signals.db python -m uvicorn app:app --port 8000
```

## Run the tests

```bash
python -m unittest discover -s tests -v
```

The suite covers:

- Pine-compatible SMA / EMA / RMA / ATR / pivots / windows,
- POI detection, flips, touch counting and removal,
- BOS / CHoCH structure transitions,
- D1 bias and context alignment,
- exact entry / SL / TP builders,
- pending fills and cancellations,
- stop-first trade management,
- signal mapping and SQLite signal statistics,
- 25-pair symbol catalog and API smoke tests for the web UI,
- a deterministic synthetic CHoCH end-to-end replay.

## What the port covers

- D1 200 EMA side and D1 CRT / continuation bias,
- D1 POI lifecycle and selection,
- D1 structure and premium/discount checks,
- previous-day and previous-week liquidity,
- Asia range and turtle-soup levels,
- D1 POI touch, H1 CISD and M15 zone search,
- M15 CHoCH model, instant and retest entries,
- with-trend main chain and counter-trend CHoCH,
- session lock, daily setup limits and weekly loss limit,
- entry, stop loss, take profit, grade and risk multiplier,
- bar-by-bar trade simulation with stop-first handling.

## Known limitations

- Deriv candles have no volume. Volume-based confluences therefore stay off.
- The public Deriv endpoint exposes roughly one year of D1 history. The
  `D1_SEED` bridge is a warm-up aid, not a second trading feed.
- TradingView may aggregate or load history differently from the public API.
  This must be measured in the parity harness.
- Exact non-default TradingView inputs are still unconfirmed.
- The UI is a responsive web app, not a native iOS/Android build.
- The web app has no authentication yet. Keep it on localhost or a private
  network until login and access control are added.
- The service is not deployed publicly yet. `shadow_run.py` and the FastAPI app
  are the current local replay/validation entry points.

## Admin pair performance

Open **Pair performance** in the admin navigation, or visit `/performance`.
The page compares every tracked pair's TP hits, SL hits, other closed exits,
active trades, realized win rate, raw R and closed-trade drawdown. Click a pair
to inspect paginated trades with entry, TP, SL, outcome and timestamps.

Use UTC entry-date presets/custom dates, pair search, sortable columns and CSV
export. Counts use all stored signals, not the 200/1000-row signal-card limit.
No-signal pairs stay visible, while unsynced pairs can be included explicitly.
The page refreshes every minute while visible. Win rate uses positive/negative
R results; TP/SL hits remain distinct because a partial-profit stop exit can
still be profitable. Break-even and missing R results are excluded from the
win-rate denominator. This describes stored strategy replay results, not a
complete broker-account trade history.

`GET /api/performance` provides the summary and per-pair results;
`GET /api/performance/trades?symbol=frxEURUSD` provides the paginated drill-down.
Both accept optional `start=YYYY-MM-DD&end=YYYY-MM-DD` entry-date bounds. The
existing Caddy configuration keeps these routes behind the admin login; do not
add them to its public mobile matcher. Android endpoints are unchanged.

After pushing the source changes, update AWS with `git pull --ff-only`, then
`sudo docker compose up -d --build app`. No Caddy rule change is required.

## Chart indicator overlays

The chart displays the Python engine's Buckshots SMC calculations: D1 POI bands
(FVG, IFVG, order blocks, breakers and displacement), confirmed BOS/CHoCH breaks,
previous-day/week liquidity levels, D1 EMA 200, and simulated trade arrows with
entry/SL/TP segments. Layer checkboxes show or hide each group. The full valid-zone
collection represents the context at the last displayed candle; selected areas
and liquidity levels also have historical traces. This is a visualization of the Python port; Pine Script
does not execute in Lightweight Charts.

The chart now also replays selected D1/M15 area lifetimes, full live-zone
collections, liquidity sweeps, H1 confirmations and Asia levels. The separate
**CHoCH 1:2 positions** layer follows the Pine visual-position rules; those
positions are not added to the filtered strategy's results. Compact dashboard
and weekly tables use replay state, and full diagnostics expand below the chart.
See [the drawing audit](CHART_PARITY.md) for the source mapping and limits.

After changing chart code in a Docker installation, rebuild the web service:

```bash
docker compose up -d --build app
```

Then refresh the browser. The worker does not need rebuilding for chart-only
changes. Overlay checks can be run with:

```bash
python -m unittest discover -s tests -p test_chart_overlays.py -v
node tests/test_chart_render.js
```

## Files

| File | Purpose |
|---|---|
| `deriv_client.py` | Deriv public WebSocket client and candle fetcher |
| `probe.py` | Connectivity, symbol and candle test |
| `fetch_history.py` | Pull closed M15/H1/D1 history |
| `backfill_d1_seed.py` | Add older daily warm-up history |
| `symbols.py` | Supported Deriv forex pairs and Yahoo seed symbols |
| `pair_sync.py` | Multi-pair fetch, seed and replay service |
| `shadow_run.py` | Replay the engine and print signal events |
| `app_service.py` | Replay, signal mapping, status and stats services |
| `app.py` | FastAPI routes and static UI host |
| `web/` | Responsive dashboard, styles, JS, manifest and icon |
| `store.py` | SQLite schema, candles, signals and metadata |
| `engine/config.py` | Pine-default inputs and derived bar counts |
| `engine/models.py` | Execution config, setup inputs, trade signal |
| `engine/candles.py` | Candle loading, merging and seeded D1 |
| `engine/indicators.py` | Pine-compatible indicator primitives |
| `engine/poi.py` | POI detection and lifecycle |
| `engine/structure.py` | BOS / CHoCH tracker |
| `engine/daily.py` | D1 bias, POIs and context snapshots |
| `engine/h1.py` | H1 ATR, EMA and structure context |
| `engine/weekly.py` | Previous-week high/low |
| `engine/execution.py` | Exact entry / SL / TP formulas |
| `engine/shadow.py` | Full bar-by-bar state machine |
| `tests/` | Unit and synthetic end-to-end tests |
| `PARITY.md` | Validation plan before live signals |

## Next steps

1. Compare the current signals against the same dates on the Deriv TradingView
   chart.
2. Confirm every non-default indicator input and the exact chart symbol.
3. Add a bar-close scheduler so the engine runs once per closed M15 candle and
   appends new signals without a full manual replay.
4. Add authentication, duplicate-signal protection and alert delivery.
5. Add Telegram delivery in signal mode.
6. Decide whether the product should stay web-first or get a native mobile
   wrapper.
7. Deploy privately first, then run demo execution before any live size.

## Notes

- Deriv timestamps are UTC.
- The engine deliberately drops the currently forming candle.
- Do not commit `.env`, `signals.db`, or any token file.
