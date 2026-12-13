"""Data types for the execution engine.

The defaults mirror the Pine inputs in Buckshots_SMC_v6.4.txt. Keep them in
sync with the TradingView settings that produced the results you trust.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

LONG = 1
SHORT = -1


@dataclass(frozen=True)
class ExecutionConfig:
    # Section 4 / 6 of the Pine inputs
    entry_mode: str = "Zone 50%"
    stop_mode: str = "Protected swing"
    buffer_atr: float = 0.15
    sl_beyond_sweep: bool = True
    min_stop_atr: float = 0.5
    max_stop_atr: float = 1.0
    min_rr: float = 2.0
    fixed_target_r: float = 3.0
    max_rr: float = 6.0
    b_rr_min: float = 2.5

    # Section 8 / 11 / 12
    min_grade_pts: int = 1
    grade_ap_min: int = 7
    grade_a_min: int = 4
    risk_mult_ap: float = 1.0
    risk_mult_a: float = 0.75
    risk_mult_b: float = 0.5
    ch_min_rr: float = 1.5
    ch_max_r: float = 3.0
    ch_inst_r: float = 2.0
    ch_risk: float = 0.75

    # Section 15 (counter-trend)
    ct_min_rr: float = 2.5
    ct_max_r: float = 4.0
    ct_risk: float = 0.5
    ct_min_pts: int = 5
    ct_ema_cap: bool = True


@dataclass(frozen=True)
class TradeSignal:
    side: int
    entry: float
    stop: float
    target: float
    risk: float
    rr: float
    raw_rr: float
    model: str
    grade: str
    risk_multiplier: float
    counter_trend: bool = False

    @property
    def direction(self) -> str:
        return "BUY" if self.side == LONG else "SELL"


@dataclass(frozen=True)
class ExecutionResult:
    signal: TradeSignal | None
    reject_reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.signal is not None


@dataclass
class MainSetup:
    """Inputs for the main CRT / continuation / pullback / momentum chain."""

    side: int
    zone_lo: float
    zone_hi: float
    daily_atr: float
    stop_atr: float | None = None
    protected_level: float | None = None
    leg_extreme: float | None = None
    sweep_extreme: float | None = None
    sweep_recent: bool = False
    liquidity_levels: Sequence[float | None] = field(default_factory=tuple)
    d1_ema: float | None = None
    counter_trend: bool = False
    points: int = 0
    model: str = "CRT"


@dataclass
class ChochSetup:
    """Inputs for the M15 CHoCH model (retest or instant break close)."""

    side: int
    entry: float
    daily_atr: float
    leg_extreme: float | None
    stop_atr: float | None = None
    sweep_extreme: float | None = None
    sweep_recent: bool = False
    liquidity_levels: Sequence[float | None] = field(default_factory=tuple)
    d1_ema: float | None = None
    instant: bool = False
    counter_trend: bool = False
