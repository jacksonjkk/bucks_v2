"""Chart payloads for the web dashboard.

The chart is a local view of the same Deriv candles that feed the engine.
It intentionally does not use TradingView's proprietary widget here: the
indicator's POIs, bias and signal markers are derived from the Python port.

Payloads include:

- candles for the selected symbol/timeframe,
- D1 bias (200 EMA direction),
- D1 POIs that were active at the selected end candle,
- trend structure (BOS/CHoCH breaks computed from swings),
- stored signal markers (entry, stop, target, exit),
- drawdown and cumulative R for the selected range.
"""

from __future__ import annotations

from datetime import datetime, timezone
from bisect import bisect_left
from typing import Any

from engine.candles import closes, highs, load_candles, load_d1_seeded, lows, opens
from engine.daily import run_daily
from engine.indicators import ema, highest, lowest, pivot_high, pivot_low
from engine.config import EngineConfig
from engine.chart_visuals import build_visuals
from engine.structure import Structure, update as update_structure
from engine.weekly import build_weekly_levels, previous_week
from store import get_meta, list_signals
from symbols import pair_name

SUPPORTED_TIMEFRAMES = {"M15", "H1", "H4", "D1"}


def _structure_events(candles, length: int = 3):
    """Use the engine's confirmed structure breaks, never pivot-time guesses."""
    high, low = highs(candles), lows(candles)
    ph, pl = pivot_high(high, length, length), pivot_low(low, length, length)
    tracker = Structure()
    events = []
    for i, candle in enumerate(candles):
        event = update_structure(tracker, ph[i], pl[i], length, i, candle.high, candle.low, candle.close)
        if event:
            origin = tracker.sh_bar if event > 0 else tracker.sl_bar
            events.append({
                "epoch": candle.epoch, "start_epoch": candles[max(0, origin or 0)].epoch,
                "price": _round(tracker.brk), "side": "BUY" if event > 0 else "SELL",
                "label": "CHoCH" if abs(event) == 2 else "BOS",
            })
    return events


def _round(value: float | int | None, digits: int = 5) -> float | int | None:
    if value is None:
        return None
    return round(float(value), digits)


def _iso(epoch: int | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat()


def _parse_end(value: str | None) -> int | None:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())


def _slice_candles(candles, lookback: int, end_epoch: int | None):  # noqa: ANN001 - internal helper
    if end_epoch is None:
        return candles[-lookback:]
    available = [candle for candle in candles if candle.epoch <= end_epoch]
    return available[-lookback:]


def _breaks(highs_, lows_, left: int = 5, right: int = 3) -> tuple[list[float | None], list[float | None]]:
    """Compute swing highs/lows that form the chart structure lines."""

    swing_high = pivot_high(highs_, left, right)
    swing_low = pivot_low(lows_, left, right)

    # Keep only the last 40 actual swing points so the payload stays small.
    high_points = [(i, value) for i, value in enumerate(swing_high) if value is not None]
    low_points = [(i, value) for i, value in enumerate(swing_low) if value is not None]
    return swing_high, swing_low


def _swing_lines(swing: list[float | None], limit: int = 40) -> list[dict[str, Any]]:
    points = [(i, value) for i, value in enumerate(swing) if value is not None]
    points = points[-limit:]
    return [{"index": i, "price": _round(value)} for i, value in points]


def chart_payload(
    conn,
    symbol: str,
    timeframe: str = "M15",
    lookback: int = 800,
    end_iso: str | None = None,
) -> dict[str, Any]:  # noqa: ANN001 - FastAPI passes a sqlite connection
    if timeframe not in SUPPORTED_TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe {timeframe!r}. Use one of {sorted(SUPPORTED_TIMEFRAMES)}")

    history = load_candles(conn, symbol, timeframe)
    requested_end = _parse_end(end_iso)
    history = [c for c in history if requested_end is None or c.epoch <= requested_end]
    candles = _slice_candles(history, lookback, requested_end)
    if not candles:
        raise ValueError(f"No {timeframe} candles stored for {symbol}. Sync the pair first.")

    clock = closes(candles)
    high = highs(candles)
    low = lows(candles)
    open_ = opens(candles)
    epochs = [candle.epoch for candle in candles]

    ema20 = ema(closes(history), 20)[-len(candles):]
    ema50 = ema(closes(history), 50)[-len(candles):]
    ema200 = ema(closes(history), 200)[-len(candles):]

    swing_high, swing_low = _breaks(high, low)
    d1 = load_d1_seeded(conn, symbol)
    cfg = EngineConfig()
    daily = []
    if d1:
        daily = run_daily(d1, cfg)

    end_epoch = epochs[-1]
    # An H1/D1 chart candle contains multiple M15 events. Include those events
    # through its close, while an explicit historical cutoff remains exact.
    timeframe_seconds = {"M15": 900, "H1": 3600, "H4": 14400, "D1": 86400}[timeframe]
    snapshot_end = end_epoch + timeframe_seconds - 1 if requested_end is None else min(requested_end, end_epoch + timeframe_seconds - 1)
    d1_context = None
    d1_bias = 0
    daily_epochs = [context.epoch for context in daily]
    daily_ema = []
    for epoch in epochs:
        day_start = epoch - epoch % 86400
        idx = bisect_left(daily_epochs, day_start) - 1
        context = daily[idx] if idx >= 0 else None
        daily_ema.append(_round(context.ema) if context else None)
    idx = bisect_left(daily_epochs, end_epoch - end_epoch % 86400) - 1
    d1_context = daily[idx] if idx >= 0 else None
    if d1_context is not None:
        d1_bias = int(d1_context.dir)

    pois = []
    if d1_context is not None:
        for lo, hi, direction, kind, touches in d1_context.zones:
            pois.append(
                {
                    "type": kind,
                    "direction": direction,
                    "top": _round(max(lo, hi)),
                    "bottom": _round(min(lo, hi)),
                    "mid": _round((lo + hi) / 2.0),
                    "touches": touches,
                }
            )
    if not pois and d1_context is not None:
        if d1_context.p1_lo is not None and d1_context.p1_hi is not None:
            pois.append(
                {
                    "type": d1_context.p1_kind,
                    "top": _round(max(d1_context.p1_lo, d1_context.p1_hi)),
                    "bottom": _round(min(d1_context.p1_lo, d1_context.p1_hi)),
                    "mid": _round((d1_context.p1_lo + d1_context.p1_hi) / 2.0),
                    "score": d1_context.p1_score,
                    "age": None,
                }
            )
        if d1_context.p2_lo is not None and d1_context.p2_hi is not None:
            pois.append(
                {
                    "type": d1_context.p2_kind,
                    "top": _round(max(d1_context.p2_lo, d1_context.p2_hi)),
                    "bottom": _round(min(d1_context.p2_lo, d1_context.p2_hi)),
                    "mid": _round((d1_context.p2_lo + d1_context.p2_hi) / 2.0),
                    "score": d1_context.p2_score,
                    "age": None,
                }
            )
    signals = list_signals(conn, symbol=symbol, limit=500)
    max_drawdown = 0.0

    equity_points = []
    cumulative = 0.0
    peak = 0.0
    for signal in sorted(signals, key=lambda row: int(row["opened_epoch"])):
        if signal["status"] == "OPEN" or not signal["closed_epoch"] or int(signal["closed_epoch"]) > snapshot_end:
            continue
        size = signal.get("sized_r") if signal.get("sized_r") is not None else signal.get("raw_r") or 0.0
        cumulative += float(size)
        peak = max(peak, cumulative)
        drawdown = peak - cumulative
        max_drawdown = max(max_drawdown, drawdown)
        equity_points.append(
            {
                "epoch": int(signal["closed_epoch"]) if signal["closed_epoch"] else int(signal["opened_epoch"]),
                "time": signal.get("closed_at") or signal.get("opened_at"),
                "cumulative_r": _round(cumulative, 2),
                "drawdown": _round(drawdown, 2),
            }
        )

    first_epoch = epochs[0]
    last_epoch = epochs[-1]
    markers = []
    for signal in signals:
        opened = int(signal["opened_epoch"])
        if opened < first_epoch or opened > snapshot_end:
            continue
        closed_here = signal["closed_epoch"] is not None and int(signal["closed_epoch"]) <= snapshot_end
        markers.append(
            {
                "id": signal["id"],
                "epoch": opened,
                "time": signal.get("opened_at"),
                "symbol": signal["symbol"],
                "pair": pair_name(signal["symbol"]),
                "side": signal["side"],
                "setup": signal.get("setup"),
                "grade": signal.get("grade"),
                "entry": _round(signal.get("entry")),
                "sl": _round(signal.get("sl")),
                "tp": _round(signal.get("tp")),
                "rr": signal.get("rr"),
                "status": signal["status"] if closed_here else "OPEN",
                "exit_price": _round(signal.get("exit_price")) if closed_here else None,
                "closed_epoch": signal.get("closed_epoch") if closed_here else None,
                "closed_at": signal.get("closed_at") if closed_here else None,
                "sized_r": signal.get("sized_r") if closed_here else None,
                "raw_r": signal.get("raw_r") if closed_here else None,
            }
        )

    liquidity = []
    if d1_context:
        liquidity.extend([{"label": "PDH", "price": _round(d1_context.prev_high)},
                          {"label": "PDL", "price": _round(d1_context.prev_low)}])
    weekly = previous_week(build_weekly_levels(d1), last_epoch)
    if weekly:
        liquidity.extend([{"label": "PWH", "price": _round(weekly.high)},
                          {"label": "PWL", "price": _round(weekly.low)}])
    m15_history = [c for c in load_candles(conn, symbol, "M15") if c.epoch <= snapshot_end]
    h1_history = [c for c in load_candles(conn, symbol, "H1") if c.epoch + 3600 <= snapshot_end]
    indicator = build_visuals(m15_history, d1, h1_history, symbol, first_epoch, snapshot_end, cfg) if m15_history and d1 and h1_history else None
    body = {
        "indicator": indicator,
        "symbol": symbol,
        "pair": pair_name(symbol),
        "timeframe": timeframe,
        "count": len(candles),
        "first": _iso(first_epoch),
        "last": _iso(last_epoch),
        "first_epoch": first_epoch,
        "last_epoch": last_epoch,
        "candles": [
            {
                "epoch": epoch,
                "time": _iso(epoch),
                "open": _round(open_),
                "high": _round(high),
                "low": _round(low),
                "close": _round(close),
            }
            for epoch, open_, high, low, close in zip(epochs, open_, high, low, clock)
        ],
        "overlays": {
            "ema20": [_round(value) for value in ema20],
            "ema50": [_round(value) for value in ema50],
            "ema200": [_round(value) for value in ema200],
            "d1_ema": daily_ema,
            "structure": [e for e in _structure_events(history, cfg.s_piv_len) if e["epoch"] >= first_epoch][-80:],
            "swing_high": _swing_lines(swing_high),
            "swing_low": _swing_lines(swing_low),
        },
        "context": {
            "d1_bias": d1_bias,
            "d1_pois": pois,
            "liquidity": liquidity,
            "poi_context_epoch": d1_context.epoch if d1_context else None,
            "daily_count": len(daily),
            "last_run": get_meta(conn, f"last_run:{symbol}"),
        },
        "markers": sorted(markers, key=lambda item: item["epoch"]),
        "equity": {
            "points": equity_points,
            "max_drawdown": _round(max_drawdown, 2),
            "sized_r": _round(equity_points[-1]["cumulative_r"] if equity_points else 0.0, 2),
        },
    }
    return body
