"""Market-structure tracker (BOS / CHoCH), port of f_structUpdate."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Structure:
    sh: float | None = None
    sl: float | None = None
    sh_bar: int | None = None
    sl_bar: int | None = None
    sh_broken: bool = True
    sl_broken: bool = True
    trend: int = 0
    shifting: bool = False
    ext_lo: float | None = None
    ext_lo_bar: int | None = None
    ext_hi: float | None = None
    ext_hi_bar: int | None = None
    leg_lo: float | None = None
    leg_lo_bar: int | None = None
    leg_hi: float | None = None
    leg_hi_bar: int | None = None
    brk: float | None = None


def update(
    s: Structure,
    pv_high: float | None,
    pv_low: float | None,
    back: int,
    bar_index: int,
    high: float,
    low: float,
    close: float,
) -> int:
    """Update one confirmed bar and return 1/-1 BOS or 2/-2 CHoCH."""

    if s.ext_lo is None or low < s.ext_lo:
        s.ext_lo = low
        s.ext_lo_bar = bar_index
    if s.ext_hi is None or high > s.ext_hi:
        s.ext_hi = high
        s.ext_hi_bar = bar_index

    if pv_high is not None:
        s.sh = pv_high
        s.sh_bar = bar_index - back
        s.sh_broken = False
    if pv_low is not None:
        s.sl = pv_low
        s.sl_bar = bar_index - back
        s.sl_broken = False

    ev = 0
    if not s.sh_broken and s.sh is not None and close > s.sh:
        ev = 2 if s.trend == -1 else 1
        s.shifting = s.trend == -1
        s.brk = s.sh
        if ev == 2:
            s.leg_lo = s.ext_lo
            s.leg_lo_bar = s.ext_lo_bar
        s.trend = 1
        s.sh_broken = True
        s.ext_lo = low
        s.ext_lo_bar = bar_index
        s.ext_hi = high
        s.ext_hi_bar = bar_index

    if not s.sl_broken and s.sl is not None and close < s.sl:
        ev = -2 if s.trend == 1 else -1
        s.shifting = s.trend == 1
        s.brk = s.sl
        if ev == -2:
            s.leg_hi = s.ext_hi
            s.leg_hi_bar = s.ext_hi_bar
        s.trend = -1
        s.sl_broken = True
        s.ext_lo = low
        s.ext_lo_bar = bar_index
        s.ext_hi = high
        s.ext_hi_bar = bar_index

    return ev
