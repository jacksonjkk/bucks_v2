"""Exact entry / stop-loss / take-profit calculations from Buckshots SMC v6.4.

These functions are deliberately pure: they take the values the indicator
already calculated (zone, swing, sweep, ATR, liquidity levels) and return the
same entry, SL and TP that the Pine script would use.

Main chain reference: Buckshots_SMC_v6.4.txt lines 1786-1885.
CHoCH reference:     Buckshots_SMC_v6.4.txt lines 1600-1683.
Liquidity helper:    Buckshots_SMC_v6.4.txt lines 441-449.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

from .models import (
    LONG,
    SHORT,
    ChochSetup,
    ExecutionConfig,
    ExecutionResult,
    MainSetup,
    TradeSignal,
)


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(float(value))


def nearest_liquidity(
    side: int,
    entry: float,
    levels: Sequence[float | None] | Iterable[float | None],
) -> float | None:
    """Nearest liquidity level beyond entry (above for longs, below for shorts).

    Mirrors Pine's f_nearest() from line 442.
    """

    candidates = [float(v) for v in levels if _finite(v)]
    if side == LONG:
        ahead = [v for v in candidates if v > entry]
        return min(ahead) if ahead else None
    if side == SHORT:
        ahead = [v for v in candidates if v < entry]
        return max(ahead) if ahead else None
    raise ValueError(f"side must be {LONG} or {SHORT}, got {side!r}")


def protected_swing(
    swings: Iterable[tuple[float, int]],
    side: int,
    zone_edge: float,
    zone_idx: int,
    from_bar: int,
    fallback: float,
) -> float:
    """Most recent swing beyond the zone, formed before the zone and after from_bar.

    Mirrors Pine's f_protected() from line 427. `swings` must be in
    chronological order as (price, bar_index) pairs.
    """

    result = fallback
    for price, idx in reversed(list(swings)):
        if idx < from_bar:
            break
        if idx <= zone_idx and (price < zone_edge if side == LONG else price > zone_edge):
            result = price
            break
    return result


def _choose_entry(
    side: int,
    zone_lo: float,
    zone_hi: float,
    entry_mode: str,
) -> float:
    """Entry at zone 50% or the near edge, matching line 1767 / 1788."""

    if entry_mode == "Zone 50%":
        return (zone_lo + zone_hi) / 2.0
    if entry_mode == "Zone edge":
        return zone_hi if side == LONG else zone_lo
    raise ValueError(
        f"entry_mode must be 'Zone 50%' or 'Zone edge', got {entry_mode!r}"
    )


def _grade_main(points: int, cfg: ExecutionConfig) -> str:
    if points >= cfg.grade_ap_min:
        return "A+"
    if points >= cfg.grade_a_min:
        return "A"
    return "B"


def _risk_multiplier(grade: str, counter_trend: bool, cfg: ExecutionConfig) -> float:
    if counter_trend:
        return cfg.ct_risk
    if grade == "A+":
        return cfg.risk_mult_ap
    if grade == "A":
        return cfg.risk_mult_a
    return cfg.risk_mult_b


def _apply_counter_trend_cap(
    side: int,
    entry: float,
    liquidity: float | None,
    d1_ema: float | None,
    daily_atr: float,
    cfg: ExecutionConfig,
) -> float | None:
    """CT target is capped just before the D1 EMA (lines 1813-1816 / 1621-1624)."""

    if not cfg.ct_ema_cap or not _finite(d1_ema) or daily_atr <= 0:
        return liquidity

    ema_ahead = d1_ema > entry if side == LONG else d1_ema < entry
    if not ema_ahead:
        return liquidity

    if liquidity is None or (d1_ema < liquidity if side == LONG else d1_ema > liquidity):
        return d1_ema - side * 0.1 * daily_atr
    return liquidity


def build_main_signal(
    setup: MainSetup,
    cfg: ExecutionConfig | None = None,
) -> ExecutionResult:
    """Entry / SL / TP for the CRT, continuation, pullback and momentum chain."""

    cfg = cfg or ExecutionConfig()
    side = setup.side
    if side not in (LONG, SHORT):
        raise ValueError(f"side must be {LONG} or {SHORT}, got {side!r}")
    if setup.daily_atr <= 0 or not math.isfinite(setup.daily_atr):
        return ExecutionResult(None, "INVALID D1 ATR")

    zone_lo, zone_hi = setup.zone_lo, setup.zone_hi
    if zone_hi < zone_lo:
        zone_lo, zone_hi = zone_hi, zone_lo

    stop_atr = setup.stop_atr if _finite(setup.stop_atr) and setup.stop_atr > 0 else setup.daily_atr * 0.2
    entry = _choose_entry(side, zone_lo, zone_hi, cfg.entry_mode)

    # Stop: protected swing / H1 leg extreme, extended beyond a recent sweep, + buffer.
    zone_far = zone_lo if side == LONG else zone_hi
    base = zone_far
    if cfg.stop_mode == "H1 leg extreme":
        if _finite(setup.leg_extreme):
            base = float(setup.leg_extreme)
    elif cfg.stop_mode == "Protected swing":
        if _finite(setup.protected_level):
            base = float(setup.protected_level)
    else:
        raise ValueError(
            "stop_mode must be 'Protected swing' or 'H1 leg extreme', "
            f"got {cfg.stop_mode!r}"
        )

    if cfg.sl_beyond_sweep and setup.sweep_recent and _finite(setup.sweep_extreme):
        sweep = float(setup.sweep_extreme)
        base = min(base, sweep) if side == LONG else max(base, sweep)

    raw_stop = base - cfg.buffer_atr * stop_atr if side == LONG else base + cfg.buffer_atr * stop_atr
    min_risk = cfg.min_stop_atr * stop_atr
    risk = max(entry - raw_stop if side == LONG else raw_stop - entry, min_risk)
    stop = entry - risk if side == LONG else entry + risk

    if risk <= 0 or risk > cfg.max_stop_atr * setup.daily_atr:
        return ExecutionResult(None, "STOP TOO WIDE")
    if setup.points < cfg.min_grade_pts:
        return ExecutionResult(None, "GRADE TOO LOW")

    liquidity = nearest_liquidity(side, entry, setup.liquidity_levels)
    if setup.counter_trend:
        liquidity = _apply_counter_trend_cap(
            side, entry, liquidity, setup.d1_ema, setup.daily_atr, cfg
        )

    raw_rr = (
        abs(liquidity - entry) / risk
        if _finite(liquidity)
        else cfg.fixed_target_r
    )
    min_rr = cfg.ct_min_rr if setup.counter_trend else cfg.min_rr
    if raw_rr < min_rr:
        return ExecutionResult(None, "RR TOO LOW")

    max_rr = cfg.ct_max_r if setup.counter_trend else cfg.max_rr
    rr = min(raw_rr, max_rr)
    grade = _grade_main(setup.points, cfg)

    if grade == "B" and rr < cfg.b_rr_min:
        return ExecutionResult(None, "B-GRADE NEEDS 2.5R")
    if setup.counter_trend and setup.points < cfg.ct_min_pts:
        return ExecutionResult(None, "CT GRADE LOW")

    target = entry + side * rr * risk
    return ExecutionResult(
        TradeSignal(
            side=side,
            entry=entry,
            stop=stop,
            target=target,
            risk=risk,
            rr=rr,
            raw_rr=raw_rr,
            model=setup.model,
            grade=grade,
            risk_multiplier=_risk_multiplier(grade, setup.counter_trend, cfg),
            counter_trend=setup.counter_trend,
        )
    )


def build_choch_signal(
    setup: ChochSetup,
    cfg: ExecutionConfig | None = None,
) -> ExecutionResult:
    """Entry / SL / TP for the M15 CHoCH retest or instant break-close model."""

    cfg = cfg or ExecutionConfig()
    side = setup.side
    if side not in (LONG, SHORT):
        raise ValueError(f"side must be {LONG} or {SHORT}, got {side!r}")
    if setup.daily_atr <= 0 or not math.isfinite(setup.daily_atr):
        return ExecutionResult(None, "INVALID D1 ATR")
    if not _finite(setup.entry):
        return ExecutionResult(None, "INVALID ENTRY")
    if not _finite(setup.leg_extreme):
        return ExecutionResult(None, "CHoCH: STOP TOO WIDE")

    stop_atr = setup.stop_atr if _finite(setup.stop_atr) and setup.stop_atr > 0 else setup.daily_atr * 0.2
    entry = float(setup.entry)
    base = float(setup.leg_extreme)

    if cfg.sl_beyond_sweep and setup.sweep_recent and _finite(setup.sweep_extreme):
        sweep = float(setup.sweep_extreme)
        base = min(base, sweep) if side == LONG else max(base, sweep)

    raw_stop = base - cfg.buffer_atr * stop_atr if side == LONG else base + cfg.buffer_atr * stop_atr
    raw_risk = entry - raw_stop if side == LONG else raw_stop - entry
    risk = max(raw_risk, cfg.min_stop_atr * stop_atr)
    stop = entry - risk if side == LONG else entry + risk

    if risk <= 0 or risk > cfg.max_stop_atr * setup.daily_atr:
        return ExecutionResult(None, "CHoCH: STOP TOO WIDE")

    if setup.instant:
        raw_rr = cfg.ch_inst_r
        rr = cfg.ch_inst_r
    else:
        liquidity = nearest_liquidity(side, entry, setup.liquidity_levels)
        if setup.counter_trend:
            liquidity = _apply_counter_trend_cap(
                side, entry, liquidity, setup.d1_ema, setup.daily_atr, cfg
            )

        raw_rr = (
            abs(liquidity - entry) / risk
            if _finite(liquidity)
            else cfg.fixed_target_r
        )
        min_rr = cfg.ct_min_rr if setup.counter_trend else cfg.ch_min_rr
        if raw_rr < min_rr:
            return ExecutionResult(None, "CHoCH: RR TOO LOW")
        max_rr = cfg.ct_max_r if setup.counter_trend else cfg.ch_max_r
        rr = min(raw_rr, max_rr)

    target = entry + side * rr * risk
    grade = "CT" if setup.counter_trend else "CH"
    return ExecutionResult(
        TradeSignal(
            side=side,
            entry=entry,
            stop=stop,
            target=target,
            risk=risk,
            rr=rr,
            raw_rr=raw_rr,
            model="CHoCH",
            grade=grade,
            risk_multiplier=cfg.ct_risk if setup.counter_trend else cfg.ch_risk,
            counter_trend=setup.counter_trend,
        )
    )


def format_signal(signal: TradeSignal, symbol: str = "EURUSD", digits: int = 5) -> str:
    """Human-readable line, close to the TradingView alert text."""

    return (
        f"{signal.direction} {symbol} @ {signal.entry:.{digits}f} | "
        f"SL {signal.stop:.{digits}f} | TP {signal.target:.{digits}f} | "
        f"{signal.rr:.1f}R | {signal.grade} {signal.model}"
        + (" COUNTER-TREND" if signal.counter_trend else "")
    )
