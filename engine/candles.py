"""Candle loading and small candle helpers."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from store import validate_candle


@dataclass(frozen=True)
class Candle:
    epoch: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def dt(self) -> datetime:
        return datetime.fromtimestamp(self.epoch, tz=timezone.utc)


def load_candles(
    conn: sqlite3.Connection,
    symbol: str,
    timeframe: str,
    limit: int | None = None,
) -> list[Candle]:
    sql = (
        "SELECT epoch, open, high, low, close FROM candles "
        "WHERE symbol = ? AND timeframe = ? ORDER BY epoch"
    )
    params: list[object] = [symbol, timeframe]
    if limit is not None:
        sql = (
            "SELECT epoch, open, high, low, close FROM ("
            "  SELECT epoch, open, high, low, close FROM candles "
            "  WHERE symbol = ? AND timeframe = ? ORDER BY epoch DESC LIMIT ?"
            ") ORDER BY epoch"
        )
        params.append(int(limit))
    rows = conn.execute(sql, params).fetchall()
    result = []
    for row in rows:
        record = dict(zip(("epoch", "open", "high", "low", "close"), row))
        try:
            validate_candle(timeframe, record)
        except ValueError:
            continue  # Legacy pollution is never passed into the engine.
        result.append(Candle(int(row[0]), *(float(v) for v in row[1:])))
    return result


def merge_candles(*series: list[Candle]) -> list[Candle]:
    """Merge candle series by epoch.

    Later series win on duplicate timestamps. This lets a newer/primary feed
    override an older seed series without creating duplicate bars.
    """

    merged: dict[int, Candle] = {}
    for candles in series:
        for candle in candles:
            merged[candle.epoch] = candle
    return [merged[epoch] for epoch in sorted(merged)]


def load_d1_seeded(conn: sqlite3.Connection, symbol: str) -> list[Candle]:
    """Load D1 candles, prepending the optional ``D1_SEED`` history.

    The public Deriv endpoint only exposes about one year of daily bars. That is
    not enough to stabilise a 200-period daily EMA. A seed series (stored under
    the same symbol and timeframe ``D1_SEED``) can supply older bars. The
    primary ``D1`` series always wins on overlapping timestamps.
    """

    # Mixed-provider seed bars are excluded from the strict strategy.
    seed: list[Candle] = []
    primary = load_candles(conn, symbol, "D1")
    if primary:
        first_day = datetime.fromtimestamp(primary[0].epoch, tz=timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        first_day_epoch = int(first_day.timestamp())
        # Drop seed bars that share the first Deriv calendar day. The Deriv bar
        # is authoritative and the seed bar would otherwise create a duplicate
        # daily candle.
        seed = [candle for candle in seed if candle.epoch < first_day_epoch]
    return merge_candles(seed, primary)


def opens(candles: list[Candle]) -> list[float]:
    return [c.open for c in candles]


def highs(candles: list[Candle]) -> list[float]:
    return [c.high for c in candles]


def lows(candles: list[Candle]) -> list[float]:
    return [c.low for c in candles]


def closes(candles: list[Candle]) -> list[float]:
    return [c.close for c in candles]


def volumes(candles: list[Candle]) -> list[float]:
    return [c.volume for c in candles]
