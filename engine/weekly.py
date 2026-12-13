"""Previous-week high/low computed from daily candles.

TradingView uses request.security("W", [high[1], low[1]]) with lookahead_on, so
the value for a bar inside week W is the high/low of week W-1. We group the D1
candles by ISO week (UTC, Monday start) and return the previous completed week.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .candles import Candle, highs, lows


@dataclass(frozen=True)
class WeeklyLevels:
    epoch: int
    high: float
    low: float


def week_start(epoch: int) -> int:
    dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
    start = dt - timedelta(days=dt.weekday())
    start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(start.timestamp())


def build_weekly_levels(candles: list[Candle]) -> dict[int, WeeklyLevels]:
    grouped: dict[int, tuple[float, float]] = {}
    for c in candles:
        key = week_start(c.epoch)
        old = grouped.get(key)
        if old is None:
            grouped[key] = (c.high, c.low)
        else:
            grouped[key] = (max(old[0], c.high), min(old[1], c.low))
    return {
        key: WeeklyLevels(key, float(v[0]), float(v[1]))
        for key, v in grouped.items()
    }


def previous_week(levels: dict[int, WeeklyLevels], epoch: int) -> WeeklyLevels | None:
    start = week_start(epoch)
    return levels.get(start - 7 * 86400)
