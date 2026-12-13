# Parity plan: Python engine vs Deriv TradingView chart

Goal: reproduce the signals from `Buckshots_SMC_v6.4.txt` on the same Deriv
forex feed the chart now uses, and prove it before any real alert is sent.

No implementation can guarantee zero losses. The purpose of this plan is to
remove *implementation* differences so the only remaining risk is market risk.

## Reference feed: Deriv

The reference chart is now the **Deriv forex feed on TradingView**. The earlier
ICE:EURUSD finding is obsolete.

- [x] Provider: Deriv
- [ ] Exact TradingView symbol shown by the chart (confirm, for example
      `DERIV:EURUSD`)
- [x] Primary candles: Deriv public WebSocket market data (`frxEURUSD`)
- [x] The Python engine uses closed candles only

Using the same provider removes the biggest source of divergence, but it does
not automatically prove bar-for-bar equality. TradingView and the public Deriv
endpoint can differ in:

- how much history they load,
- how older daily bars are aggregated,
- the exact first candle in the loaded history.

The parity harness below is how those differences are measured.

## 1. Lock the exact TradingView setup

Record these before trusting any comparison:

- [ ] Exact TradingView symbol and exchange
- [ ] Chart timeframe (15m recommended)
- [ ] Every non-default input value
- [ ] Which models are enabled: CRT, continuation, pullback, momentum,
      CHoCH, counter-trend, instant CHoCH
- [ ] Session settings and timezone
- [ ] Minimum grade, risk multipliers, max setups/day, max attempts
- [ ] Any manual overrides to D1/H1/M15 lengths

The current Python defaults are in `engine/config.py` and `engine/models.py`.
They mirror the Pine defaults until confirmed settings are supplied.

## 2. Match the data feed

- [x] Primary M15/H1/D1 bars come from Deriv.
- [x] The forming candle is dropped.
- [x] D1 timestamps are treated as UTC.
- [x] Previous closed D1 context is used for M15 bars, matching Pine's
      `request.security(..., lookahead_on)` plus `[1]`.
- [x] The last closed H1 context is used for M15 bars.
- [x] Previous-week high/low is built from daily candles.

### Known data limitation: D1 history

The public Deriv endpoint returns roughly **one year** of daily candles. A
200-period daily EMA needs a longer warm-up. To stabilize the EMA and ATR, the
project stores older daily bars under the separate timeframe `D1_SEED` and
prepends them:

```bash
python backfill_d1_seed.py --symbol frxEURUSD
```

Important:

- `D1_SEED` is only a warm-up series.
- Recent trading, D1 POIs, liquidity and structure use Deriv `D1` bars.
- Deriv `D1` always wins on overlapping timestamps.
- This seed source is not a Deriv feed. It must be documented on every live
  signal until a longer Deriv daily history is available.

## 3. Match time semantics

- [x] Use closed bars only.
- [ ] Confirm whether the TradingView Deriv D1 candle uses 00:00 UTC or another
      session boundary.
- [x] Use the last closed H1 only.
- [x] Session checks convert UTC to `Europe/London` and `America/New_York` with
      DST.
- [x] Use the bar's open time for session checks, matching Pine's `time`.
- [x] Daily reset and weekly loss limit use the UTC day boundary.

## 4. Match execution assumptions

The Pine script defaults to `costPrice = 0`, so its statistics exclude spread
and commission. The live service must model them.

- [ ] Apply spread + commission to entries and exits.
- [x] Assume SL first if SL and TP are both touched in one bar.
- [x] Do not fill a pending order on the bar that created the setup.
- [x] Do not use the forming candle.
- [x] Apply the same expiry, missed-entry and max-hold rules.
- [x] Apply partials only when enabled in the settings.

## 5. Current parity harness

```bash
cd signal_service

# Refresh real Deriv candles.
python fetch_history.py --symbol frxEURUSD

# Optional: stabilize the long D1 EMA with older daily warm-up data.
python backfill_d1_seed.py --symbol frxEURUSD

# Replay every closed M15 bar.
python shadow_run.py --symbol frxEURUSD

# Unit and synthetic end-to-end tests.
python -m unittest discover -s tests -v
```

`shadow_run.py` prints:

- data ranges and bar counts,
- final stage and D1 bias,
- trade count and raw/sized R,
- bars spent in each stage,
- rejection counts,
- every setup / entry / exit event.

It never sends alerts and never places orders.

### Stage A - Signal log

Run both systems over the same dates and record:

- signal time
- symbol
- direction
- setup type
- entry
- stop
- target
- R
- fill / TP / SL / expiry

### Stage B - Compare

Require **zero unexplained mismatches** across a meaningful sample:

- at least 50 signals, or
- 4-8 weeks of live bar-close signals.

Investigate every mismatch. Do not average them away.

### Stage C - Shadow mode

Deploy the engine and send signals **only to you**. Do not notify users yet.

### Stage D - Demo execution

Place trades on a demo account using the engine's signals. Compare fills and
slippage with the simulation.

### Stage E - Tiny live size

Only after A-D pass. Start with minimum size. Increase gradually.

## 6. Safety rules in the app

- [ ] Signal-only first; no auto-execution
- [ ] Manual confirmation for every trade
- [ ] Data-freshness check: no signal if the feed is stale
- [ ] Duplicate-signal guard
- [ ] Kill switch / pause button
- [ ] Full audit log of every signal and status change
- [ ] Show data source + candle timestamp on every alert
- [ ] Risk limits enforced independently of the strategy
- [ ] Paper-trade results compared with TradingView before charging anyone

## 7. Known differences to document

| Area | TradingView / Pine | Python engine |
|---|---|---|
| Feed | Deriv forex chart | Deriv public WebSocket |
| Older D1 warm-up | TradingView-loaded history | Yahoo `D1_SEED` bridge |
| D1 boundary | chart-dependent; validate | 00:00 UTC |
| Volume | TradingView may carry a volume series | Deriv candles carry no volume |
| Costs | `costPrice` default 0 | spread + commission + slippage |
| Fills | bar OHLC simulation | broker execution |
| Stats | indicator dashboard | app database |
| Latency | bar close | bar close + network |

## 8. Decision point

The native path is now the primary path because the chart was switched to the
Deriv feed. The remaining work is to prove parity against that chart.

If absolute fidelity matters more than independence, keep TradingView as the
signal engine and relay its alerts to the app as a fallback.

Either way: **no live user notifications until the parity gates are passed.**
