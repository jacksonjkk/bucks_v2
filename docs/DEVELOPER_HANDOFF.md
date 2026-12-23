# Buckshots SMC — Developer Handoff

_Last updated: 2026-12-23 (working copy snapshot — see "Code state" below)._

## 1. What this system is

A **signal provider service** for a forex SMC (Smart Money Concepts) strategy.

- It ports the TradingView Pine indicator `Buckshots_SMC_v6.4` to Python.
- It fetches live forex candles from Deriv's public API, runs the strategy engine
  over them, and publishes signals (entry / stop-loss / take-profit, grade, risk)
  through a web dashboard, a REST API, and an Android app.
- It is **signal-only by design**: it never executes trades, never talks to a
  broker account, and (in the main web/worker path) sends no alerts. Consumers
  of the signals decide themselves what to do with them.

It is **not**: an auto-trader, a broker terminal, or a TradingView webhook
receiver. There is no order placement code in the deployed service.

### Code state (important)

- GitHub: `jacksonjkk/bucks_v2`, branch `main` at `ff0e850`
  ("Align engine defaults to Pine script defaults…").
- The working copy this document was written from has **additional uncommitted
  changes** on top of `ff0e850`: forward-only signal cutoff, in-app
  auto-refresh, sync error-handling fixes, and the "shadow" → "signals"
  rebrand. Everything below describes the **working copy**. Commit and push
  before sharing the repo if you want the recipient to have this exact code.

## 2. Architecture at a glance

```
                        ┌── live_worker.py (compose `worker`, every 60s)
                        │     fetch → store → replay engine
Deriv public WS ────────┤
(no key/token needed)   ├── POST /api/sync (dashboard Pairs drawer)
                        │     fetch → store → replay engine
                        └── in-app auto-refresh (optional, AUTO_REFRESH_SECONDS)
                              fetch → store → replay engine
                                               │
                                               ▼
                                   ShadowEngine (engine/shadow.py)
                                   replays ALL stored candles each run
                                               │ events (setup/entry/exit)
                                               ▼
                                   app_service.signals_from_events()
                                   filters by forward-only cutoff
                                               │ upsert
                                               ▼
                                        SQLite (signals.db)
                                   candles │ signals │ meta │ strategy_events
                                               │
                        ┌──────────────────────┼──────────────────────┐
                        ▼                      ▼                      ▼
                  FastAPI web app        Web dashboard        REST API consumers
                  (app.py, uvicorn)      (web/, polling 60s)  (Android app, scripts)
```

Key insight: there is no incremental/streaming analysis. Every analysis run
(fetch cycle, sync, worker tick, manual replay) **replays the engine over the
full stored candle history** for the symbol and upserts the resulting signal
rows. This is deliberate — it keeps engine state deterministic and lets a
restart/resync self-heal. For ~1,400 M15 bars × 25 pairs a full cycle is on
the order of a minute.

## 3. The strategy engine (`engine/`)

A bar-by-bar Python port of the Pine indicator. Timeframe roles:

- **D1** — bias: 200-EMA side/slope, CRT vs continuation bias, daily POIs
  (FVG, IFVG, order blocks, breakers, displacement), premium/discount,
  previous-day/week liquidity, Asia range.
- **H1** — confirmation: CISD, EMA, structure context.
- **M15** — execution: zone search, CHoCH model (instant + retest entries),
  momentum/runaway model, counter-trend CHoCH model, session limits
  (London 07:00–11:00 and New York 08:00–12:00 **local** time in current
  defaults — DST-aware via `ZoneInfo("Europe/London")` /
  `ZoneInfo("America/New_York")` at `engine/shadow.py:42-43,184-189`, not UTC), daily setup limit
  (2), weekly loss limit (2).

State machine stages (`engine/shadow.py`): `WAIT_MODEL → WAIT_TOUCH →
WAIT_CISD → WAIT_M15 → CHOCH → PENDING → IN_TRADE`, plus a momentum path
through `RUNAWAY`. Trade management is simulated bar-by-bar with
stop-first resolution when both SL and TP are touched in one bar.

Current defaults follow the Pine script's inputs (`engine/config.py`),
notably: `min_rr=2.0`, fixed target `3.0R`, `partial_pct=0.0` (no partials),
`exit_at_safe=False`, `trail_atr=0.0`, `max_hold_bars=192`, momentum/CHoCH/
counter-trend models enabled, `struct_mode="CHoCH only"`, gate mode `Block`.
Only **closed** candles are used (the forming candle is dropped), and
irregular Deriv bars whose epoch is not on the timeframe boundary are
discarded at ingestion (`deriv_client.py`).

Outcomes are *simulated fills* from candle prices. Costs (spread, commission,
slippage) are **not** modelled (`costs_included: False`,
`parity_verified: False` in every run summary — TradingView parity is
explicitly unverified).

Internal naming note: the engine class/file are still called `ShadowEngine`
/ `engine/shadow.py` / `run_shadow_for_symbol` / `shadow_run.py`. This is
legacy internal naming only; all API/UI output says "signals"
(`mode: "signals"`, engine versions `buckshots-smc-v6.4` /
`buckshots-strict-v1`). Renaming the internal files was judged churn/risk
with no user benefit — do it only as a deliberate refactor with import/test
updates.

## 4. Data layer

**Source:** Deriv public WebSocket,
`wss://api.derivws.com/trading/v1/options/ws/public` (`deriv_client.py`),
via `ticks_history` candle requests. **No API key, app_id, or token is
required or used** — public market data is anonymous. `DERIV_TOKEN` /
`DERIV_APP_ID` exist only as empty placeholders in `.env.example` for a
possible future execution feature. A token would only be needed for
account/trading endpoints (balance, orders), which this service does not call.

**Symbols:** 25 Deriv forex pairs (`symbols.py` `PAIRS`), e.g. `frxEURUSD`,
`frxGBPJPY`, `frxUSDPLN`. The dashboard pair dropdown lists only pairs that
have candles stored in the DB; the Pairs drawer lists all 25 with sync state.

**Fetch sizes:** the code requests M15×5000 / H1×2000 / D1×300 per pair, but
Deriv's public endpoint currently returns roughly 1,387 M15 bars (it caps
history). D1 seed rows (`D1_SEED`, via `backfill_d1_seed.py` from Yahoo) are a
legacy warm-up aid — current sync/worker paths set `seed_bars=0` (strict
mode), though the loader can still merge existing seed rows.

**Storage:** single SQLite file (WAL mode, `store.py`), path from
`SIGNALS_DB` env or `./signals.db`. Tables:

| Table | Contents |
|---|---|
| `candles` | OHLC per symbol/timeframe/epoch (M15, H1, D1, D1_SEED) |
| `signals` | One row per signal: id, side, setup/model, grade, entry/SL/TP, RR, risk, status (`OPEN`/`TP`/`SL`/`BE`/`CLOSED`…), opened/closed epochs, exit price, `raw_r`, `sized_r`, timeframe, engine version |
| `strategy_events` | Append-only audit of every engine event (JSON payload) |
| `meta` | Key/value: watchlist, `last_run[:symbol]`, `live_status`, forward-only cutoff |

Signal IDs are deterministic: `{engine_version}:{symbol}:{side}:{entry_epoch}`.
`replace_symbol_signals()` **upserts and preserves** rows — absence from a
replay window does *not* delete prior signals. Consequence: after a strategy
config change, replaying updates overlapping signals but does not retract
signals the old config produced that the new one wouldn't. Treat replay as
merge, not as a clean rebuild (except forward-only initialisation, below).

## 5. Automation: how signals get produced

Three entry points, all ending in the same "fetch (optional) → store →
replay engine → upsert signals" pipeline (`pair_sync.sync_pairs()`,
`live_worker.refresh_pairs()`, both calling
`app_service.run_shadow_for_symbol()`):

1. **Live worker** (`live_worker.py`, compose `worker` service): polls Deriv
   every `--interval` seconds (60 in compose) for the watched symbols
   (explicit `--symbols`, else watchlist ∩ stored, else stored, else just
   `frxEURUSD`), storing candles and replaying each. This is the production
   automation path alongside the web app.
2. **In-app auto-refresh** (`AUTO_REFRESH_SECONDS`, default `0` = off): a
   background task inside the FastAPI lifespan that does the same sync+replay
   cycle. Intended for web-only deployments (Render blueprint sets `300`).
   Mutually exclusive with the worker — enabling both double-fetches and
   contends on SQLite.
3. **Manual API/UI**: `POST /api/sync` (Pairs drawer "Sync selected") and
   `POST /api/replay` (kept for API/ops; the dashboard button was removed).
   Replay alone never fetches — it only re-analyzes stored candles.

### Forward-only signals (clean-start semantics)

`FORWARD_ONLY_SIGNALS=1` (default, set in compose) makes stored signals
forward-only:

- The first engine run on a database stamps `forward_only_started_at_epoch`
  = now in `meta`, deletes any signals opened before it, and from then on
  every replay only stores signals with `opened_epoch >= cutoff`.
- Candles are still stored and fully replayed, so indicator/structure state
  is properly warmed up; only the *signal rows* are forward-only.
- Result: a fresh DB shows **zero signals** until the strategy finds a new
  entry after startup. (`/api/status` exposes `signals_from`.)
- Set `FORWARD_ONLY_SIGNALS=0` to restore full-history replay behaviour.

### Display refresh

The web dashboard polls `/api/status`+`/api/signals` every 60 s while the tab
is visible (`web/app.js`); the Android app polls every 15 s while open. Display
freshness therefore depends on the worker/auto-refresh writing to the DB.

## 6. HTTP API (`app.py`)

Base: FastAPI/uvicorn, port from `$PORT` (Render) or `8001` (local/Docker).

| Route | Purpose |
|---|---|
| `GET /health` | `{"ok":true,"mode":"signals","engine_version":"buckshots-smc-v6.4"}` |
| `GET /` | Dashboard (`web/index.html`) |
| `GET /performance` | Admin pair-performance page |
| `GET /api/status` | Mode, engine version, per-symbol candle ranges/freshness, last run, `signals_from`, global stats |
| `GET /api/symbols` | All 25 supported pairs + sync state, stored symbols |
| `PUT /api/symbols` | Save watchlist |
| `POST /api/sync` | Fetch + store + replay given pairs (body: `{"symbols":[...], "seed_years":12}`); per-pair errors returned in `results`, HTTP 200 |
| `POST /api/repair` | Re-run sync for all pairs |
| `POST /api/replay` | Replay stored candles (one symbol, or all stored); no fetching |
| `GET /api/signals?symbol=&status=&limit=` | Signal list + stats |
| `GET /api/signals/{id}` | Single signal detail |
| `GET /api/chart?symbol=&timeframe=&lookback=` | Candles + engine overlay data (POIs, structure, liquidity, EMA, trade markers) |
| `GET /api/performance?start=&end=` | Per-pair TP/SL/open counts, win rate, raw R, drawdown |
| `GET /api/performance/trades?symbol=` | Paginated trade drill-down (dates = entry date, UTC) |
| `GET /api/live` | Last worker status + watchlist |
| `GET /docs` | FastAPI Swagger docs |

**Auth:** optional HTTP Basic auth middleware, enabled only when
`DASHBOARD_PASSWORD` is set (`DASHBOARD_USER` optional, default `admin`).
When enabled, everything except `/health` and the read-only mobile feed
(`GET /api/status`, `GET /api/signals*`) requires credentials — the Android
app reads the feed unauthenticated, so anyone with the URL can read signals.
The EC2 deployment terminates auth in Caddy instead (see
`docs/AWS_DEPLOYMENT_GUIDE.md`); Render uses the built-in Basic auth.

Failure behaviour worth knowing: a failed Deriv connection during sync is
recorded per-pair (`status:"error"` with the reason, HTTP 200) rather than
aborting the request; the dashboard toasts "Synced X of Y pairs" plus
per-pair error lines.

## 7. Clients

**Web dashboard** (`web/`): single-page admin UI — pair selector (stored
pairs only), engine context (D1 bias, state-machine stage, data freshness),
stats (open/closed/win-rate/net-R), signal list + detail drawer (price plan
and timeline), Pairs drawer (tick + sync), Lightweight-Charts chart with
toggleable engine overlays (D1 POI bands, BOS/CHoCH, liquidity, EMA200,
entry/SL/TP segments — see `CHART_PARITY.md`), and a `/performance` admin
page (sortable per-pair table, date presets, CSV export, trade drill-down).
PWA manifest included.

**Android app** (`android-user-app/`, native Java, API 26+): read-only signal
consumer. Polls `/api/status` + `/api/signals` every 15 s, streams live ticks
directly from Deriv's public WS (same endpoint as the backend; quotes older
than 30 s are not labelled live), search/filter, share/copy levels, saved
server URL/filter. Backend outcomes are authoritative — phone quotes never
close trades locally. No charts, sync, or admin functions. Debug-signed APK:
`android-user-app/app/build/outputs/apk/debug/buckshots-signals-debug.apk`.
The Docker image excludes this folder.

## 8. Configuration

| Env var | Default | Purpose |
|---|---|---|
| `SIGNALS_DB` | `./signals.db` | SQLite path |
| `FORWARD_ONLY_SIGNALS` | `1` | Forward-only signal cutoff on/off |
| `AUTO_REFRESH_SECONDS` | `0` | In-app sync+replay interval; `0`=off. Don't combine with `live_worker` |
| `PORT` | `8001` | HTTP port (injected by Render) |
| `DASHBOARD_PASSWORD` / `DASHBOARD_USER` | unset / `admin` | Optional Basic auth |
| `DERIV_SYMBOL`, `DERIV_TIMEFRAME` | `frxEURUSD`, `M15` | Defaults for CLI tools only |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | unset | Only used by standalone `signal_app.py`/`alerts.py` (not wired into web/worker) |
| `DERIV_TOKEN`, `DERIV_APP_ID` | unset | **Unused placeholders** — reserved for a possible future execution feature |

Copy `.env.example` → `.env` locally (loader in `config.py`; absent file is
fine). Never commit `.env`, `*.db`, or key files — all are gitignored and
dockerignored. Note: a token starting `pat_` was shared in chat in the
project's early days and is treated as compromised (`README.md` "Security"
section) — rotate/revoke if you ever find it anywhere; the service itself
never needed it.

## 9. Repository map

| Path | Purpose |
|---|---|
| `app.py` | FastAPI app: routes, auth middleware, auto-refresh lifespan, static hosting |
| `app_service.py` | Replay orchestration, signal mapping, status/stats, forward-only cutoff |
| `pair_sync.py` | Multi-pair fetch→store→replay used by `/api/sync` |
| `live_worker.py` | Continuous polling worker (fetch + replay loop) |
| `deriv_client.py` | Deriv public WebSocket client (candles, active symbols) |
| `store.py` | SQLite schema, candle/signal/meta persistence, validation |
| `symbols.py` | The 25 supported Deriv pairs |
| `engine/` | Strategy port: `config.py` (Pine defaults), `indicators.py`, `poi.py`, `structure.py`, `daily.py`, `h1.py`, `weekly.py`, `candles.py`, `models.py`, `execution.py` (entry/SL/TP formulas), `shadow.py` (state machine), `chart_visuals.py` |
| `web/` | Dashboard + performance page (HTML/CSS/JS, PWA manifest) |
| `android-user-app/` | Native Android signal-consumer app |
| `fetch_history.py`, `backfill_d1_seed.py` | CLI candle download / D1 warm-up seeding |
| `shadow_run.py` | CLI: replay stored candles, print events (filename kept for compatibility) |
| `live_signal.py` | CLI: poll Deriv once, print signals from the latest closed bar |
| `signal_app.py`, `alerts.py`, `test_telegram.py` | Standalone Telegram-alert variant (not in the deployed path) |
| `demo_execution.py` | Prints example entry/SL/TP calculations (no broker calls) |
| `backtest_report.py`, `backtest_ten_pairs.py` | Offline backtests using `ShadowEngine` directly (unaffected by forward-only/API filters) |
| `repair_data.py`, `csv_importer.py` | DB candle quarantine/repair; Dukascopy M1 CSV import for backtests |
| `probe.py` | Deriv connectivity/symbol/candle probe |
| `chart_service.py`, `performance.py` | `/api/chart` payloads; `/api/performance` computations |
| `Dockerfile`, `docker-compose.yml` | `python:3.12-slim`, uvicorn on `$PORT`; compose = `app` + `worker` sharing the `signals_data` volume |
| `render.yaml` | Render blueprint (single web service, auto-refresh 300 s, prompted dashboard password) |
| `docs/AWS_DEPLOYMENT_GUIDE.md` (+PDF) | Full EC2/Docker/DuckDNS/HTTPS/Android walkthrough |
| `tests/` | `unittest` suites (`python -m unittest discover -s tests`) + node chart tests (`node tests/test_chart_render.js`, `test_chart_switch.js`) |

## 10. Running it

**Host (dev):**
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional; values mostly unnecessary
python fetch_history.py --symbol frxEURUSD   # or use dashboard Sync
python -m uvicorn app:app --port 8000         # dashboard at :8000
python live_worker.py --interval 60           # optional: continuous automation
```

**Docker (this copy):**
```bash
docker build -t buckshots-smc:bucks-v2 .     # clean build (needs registry access)
docker compose up -d --build                 # app (:8001) + worker, DB in `signals_data` volume
```
Caveats: `docker-compose.yml` pins `image: buckshots-smc:latest` for both
services — building in this copy must not clobber an existing `:latest` you
care about (use a distinct tag, e.g. `buckshots-smc:bucks-v2` via
`docker run -p 8003:8001`). Images are **not** stored in git; every deploy
host must rebuild after pulling code changes. The SQLite DB lives in the
compose volume (or `SIGNALS_DB` path) and survives rebuilds — signals/candles
are data, not code.

**Render:** deploy the blueprint (`render.yaml`); single Docker web service,
`AUTO_REFRESH_SECONDS=300`, dashboard password prompted. No persistent disk
by default — attach one and set `SIGNALS_DB` for longevity.

**EC2:** follow `docs/AWS_DEPLOYMENT_GUIDE.md` (Caddy terminates TLS/auth,
public mobile matcher for Android feed).

## 11. Known limitations & gotchas

- **Parity unverified.** The port aims to match the Pine indicator on the
  Deriv TradingView feed, but exact inputs/chart symbol are unconfirmed and
  `PARITY.md`/`CHART_PARITY.md` validation is incomplete. Don't trust signal
  equivalence with TradingView yet.
- **Two failing tests** (pre-existing, from the Pine-defaults change):
  `tests/test_shadow.py` TP tests expect the old 50%-partial outcome
  (2.0R) but defaults now have `partial_pct=0` (3.0R). Fix by updating the
  tests to pin config explicitly. Everything else passes.
- **Deriv history caps**: requests for 5,000 M15 bars return ~1,387
  (roughly two to three trading weeks); D1 history is ~1 year via the public
  endpoint. The earliest M15 days have little warm-up (e.g. the D1 200-EMA
  barely reaches length), so for parity comparisons use the most recent
  week. Long-horizon backtests need `csv_importer.py`/seed data. For such
  historical comparisons in a *test* copy, set `FORWARD_ONLY_SIGNALS=0` and
  replay/sync — production clean DBs should keep it at `1`.
- **Replay is a merge, not a rebuild** (see §4): changing strategy config
  and replaying won't remove signals the old config created. For a true
  rebuild, use a fresh DB (forward-only init purges pre-cutoff rows once).
- **SQLite file copies**: when copying a DB between host and container,
  checkpoint/remove `-wal`/`-shm` first — copying the main file next to a
  stale WAL silently reverts to the WAL's state. Prefer
  `PRAGMA wal_checkpoint(TRUNCATE)` + single-file (DELETE journal) copies.
- **One automation path only**: worker *or* `AUTO_REFRESH_SECONDS`, not both.
- **Fresh DB defaults to EUR/USD**: with no stored symbols/watchlist, the
  worker and auto-refresh watch only `frxEURUSD` until a sync sets the
  watchlist (`pair_sync` stores it in `meta`).
- **No alert delivery in the deployed path**: `alerts.py`/`signal_app.py`
  (Telegram) are standalone experiments. The dashboard/Android are pull-based.
- `README.md` predates some of the above (auth, auto-refresh, worker
  deployment) — trust this document and the code over it where they differ.

## 12. Suggested next steps for a new developer

1. `git pull` (working-copy changes first — see "Code state"), run the test
   suite, and fix the two known `test_shadow.py` failures.
2. Run host-mode: fetch EUR/USD history, start uvicorn + worker, watch the
   dashboard populate; then try `POST /api/sync` for a second pair.
3. Read in order: `engine/config.py` → `engine/shadow.py` →
   `app_service.py` → `pair_sync.py`/`live_worker.py` → `app.py`.
4. Work through `PARITY.md` against the TradingView Deriv chart before
   trusting live signals beyond paper evaluation.
