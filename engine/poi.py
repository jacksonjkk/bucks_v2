"""Point-of-interest (POI) zones from Buckshots SMC v6.4.

Kinds:
  1 FVG, 2 IFVG, 3 OB, 4 Breaker, 5 Displacement, 6 Level.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


@dataclass
class POI:
    lo: float
    hi: float
    dir: int
    kind: int
    idx: int
    strong: bool
    tch: int = 0

    @property
    def mid(self) -> float:
        return (self.lo + self.hi) / 2.0


def add_poi(
    arr: list[POI],
    lo: float,
    hi: float,
    direction: int,
    kind: int,
    idx: int,
    strong: bool,
) -> None:
    if len(arr) >= 60:
        arr.pop(0)
    arr.append(POI(float(lo), float(hi), int(direction), int(kind), int(idx), bool(strong)))


def update_pois(
    arr: list[POI],
    close: float,
    high: float,
    low: float,
    prev_high: float | None,
    prev_low: float | None,
    bar_index: int,
    max_age: int,
) -> None:
    """Port of f_update: lifecycle, flips and touch counting."""

    for j in range(len(arr) - 1, -1, -1):
        p = arr[j]
        broken_bull = p.dir == 1 and close < p.lo
        broken_bear = p.dir == -1 and close > p.hi
        old = bar_index - p.idx > max_age
        broken = broken_bull or broken_bear
        flip_it = (not old) and broken and p.kind in (1, 3)
        kill_it = old or (broken and not flip_it)

        if flip_it:
            p.dir = -p.dir
            p.kind = 2 if p.kind == 1 else 4
            p.idx = bar_index
            p.tch = 0
        elif not kill_it and bar_index - p.idx >= 2 and prev_high is not None and prev_low is not None:
            ov_now = high >= p.lo and low <= p.hi
            ov_prev = prev_high >= p.lo and prev_low <= p.hi
            if ov_now and not ov_prev:
                p.tch += 1

        if kill_it:
            arr.pop(j)


def detect_pois(
    arr: list[POI],
    open_: float,
    high: float,
    low: float,
    close: float,
    prev_open: float | None,
    prev_high: float | None,
    prev_low: float | None,
    prev_close: float | None,
    prev2_high: float | None,
    prev2_low: float | None,
    avg_body: float | None,
    *,
    use_fvg: bool,
    use_ob: bool,
    use_disp: bool,
    mult: float,
    strong: bool,
    bar_index: int,
) -> None:
    """Port of f_detect. Requires at least two previous candles."""

    if avg_body is None or avg_body <= 0 or bar_index < 2:
        return
    if None in (prev_open, prev_high, prev_low, prev_close, prev2_high, prev2_low):
        return

    body = abs(close - open_)
    mid_body = abs(float(prev_close) - float(prev_open))
    mid_strong = mid_body > mult * avg_body
    min_gap = 0.1 * avg_body

    if use_fvg and low - float(prev2_high) > min_gap and float(prev_close) > float(prev_open):
        add_poi(arr, float(prev2_high), low, 1, 1, bar_index, mid_strong or strong)
    if use_fvg and float(prev2_low) - high > min_gap and float(prev_close) < float(prev_open):
        add_poi(arr, high, float(prev2_low), -1, 1, bar_index, mid_strong or strong)

    bull_disp = close > open_ and body > mult * avg_body and close > float(prev_high)
    bear_disp = close < open_ and body > mult * avg_body and close < float(prev_low)

    if bull_disp and use_ob and float(prev_close) < float(prev_open):
        add_poi(arr, float(prev_low), float(prev_high), 1, 3, bar_index, strong)
    if bear_disp and use_ob and float(prev_close) > float(prev_open):
        add_poi(arr, float(prev_low), float(prev_high), -1, 3, bar_index, strong)

    if bull_disp and use_disp:
        add_poi(arr, open_, (open_ + close) / 2.0, 1, 5, bar_index, strong)
    if bear_disp and use_disp:
        add_poi(arr, (open_ + close) / 2.0, open_, -1, 5, bar_index, strong)


def interact(
    arr: Sequence[POI],
    direction: int,
    close: float,
    high: float,
    low: float,
    prev_high: float | None,
    prev_low: float | None,
    bar_index: int,
    tol: float,
) -> bool:
    """Port of f_interact: current or previous candle reached a zone."""

    if prev_high is None or prev_low is None:
        return False
    for p in arr:
        if p.dir != direction or p.idx >= bar_index - 1:
            continue
        side_ok = p.lo <= close if direction == 1 else p.hi >= close
        hit = (
            min(low, prev_low) <= p.hi + tol
            if direction == 1
            else max(high, prev_high) >= p.lo - tol
        )
        if side_ok and hit:
            return True
    return False


def kind_name(kind: int) -> str:
    return {
        1: "FVG",
        2: "IFVG",
        3: "OB",
        4: "BREAKER",
        5: "DISP",
        6: "LEVEL",
    }.get(kind, "POI")
