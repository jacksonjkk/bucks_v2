"""Seed older daily history before the Deriv public D1 window.

The public Deriv market-data WebSocket returns roughly one year of daily
candles. A 200-period daily EMA needs a much longer history to converge. This
script downloads older daily EUR/USD candles from Yahoo Finance and stores them
in the ``D1_SEED`` timeframe. ``engine.candles.load_d1_seeded`` then prepends
that seed to the real Deriv ``D1`` series.

The seed is only used to stabilise long lookbacks (EMA / ATR). Recent trading,
D1 POIs, liquidity and structure all come from Deriv bars, which always win on
overlapping timestamps.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from store import DB_PATH, connect, upsert_candles

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"


def fetch_yahoo_daily(symbol: str, start: int, end: int) -> list[dict[str, float | int]]:
    query = urllib.parse.urlencode(
        {
            "period1": int(start),
            "period2": int(end),
            "interval": "1d",
            "events": "history",
        }
    )
    url = f"{YAHOO_CHART}{urllib.parse.quote(symbol)}?{query}"
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)

    results = payload.get("chart", {}).get("result") or []
    if not results:
        return []
    result = results[0]
    timestamps = result.get("timestamp") or []
    quote = (result.get("indicators", {}).get("quote") or [{}])[0]

    candles: list[dict[str, float | int]] = []
    for i, epoch in enumerate(timestamps):
        open_ = _at(quote.get("open"), i)
        high = _at(quote.get("high"), i)
        low = _at(quote.get("low"), i)
        close = _at(quote.get("close"), i)
        if None in (open_, high, low, close):
            continue
        candles.append(
            {
                "epoch": int(epoch),
                "open": float(open_),
                "high": float(high),
                "low": float(low),
                "close": float(close),
            }
        )
    return candles


def _at(values: list[float | None] | None, index: int) -> float | None:
    if not values or index >= len(values):
        return None
    value = values[index]
    return None if value is None else float(value)


def first_d1_epoch(conn: sqlite3.Connection, symbol: str) -> int | None:
    row = conn.execute(
        "SELECT MIN(epoch) FROM candles WHERE symbol = ? AND timeframe = 'D1'",
        (symbol,),
    ).fetchone()
    return int(row[0]) if row and row[0] is not None else None


def seed_d1(
    conn: sqlite3.Connection,
    symbol: str,
    yahoo_symbol: str,
    years: int = 12,
) -> int:
    """Fetch older Yahoo daily bars and store them under ``D1_SEED``.

    Returns the number of seed candles saved. The primary Deriv D1 series always
    wins on overlapping timestamps, so operation is idempotent.
    """

    deriv_start = first_d1_epoch(conn, symbol)
    if deriv_start is None:
        deriv_start = int(datetime.now(tz=timezone.utc).timestamp())
    start = deriv_start - years * 365 * 86400
    first_day = datetime.fromtimestamp(deriv_start, tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    first_day_epoch = int(first_day.timestamp())
    candles = [
        c
        for c in fetch_yahoo_daily(yahoo_symbol, start, first_day_epoch)
        if c["epoch"] < first_day_epoch
    ]
    if not candles:
        return 0

    saved = upsert_candles(conn, symbol, "D1_SEED", candles)
    conn.execute(
        "DELETE FROM candles WHERE symbol = ? AND timeframe = 'D1_SEED' AND epoch >= ?",
        (symbol, first_day_epoch),
    )
    conn.commit()
    return saved


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--symbol", default="frxEURUSD")
    parser.add_argument("--yahoo-symbol", default="EURUSD=X")
    parser.add_argument("--years", type=int, default=12)
    args = parser.parse_args()

    conn = connect(args.db)
    saved = seed_d1(conn, args.symbol, args.yahoo_symbol, args.years)
    if not saved:
        print("No seed candles returned.")
        conn.close()
        return

    row = conn.execute(
        "SELECT MIN(epoch), MAX(epoch) FROM candles WHERE symbol = ? AND timeframe = 'D1_SEED'",
        (args.symbol,),
    ).fetchone()
    first = datetime.fromtimestamp(int(row[0]), tz=timezone.utc)
    last = datetime.fromtimestamp(int(row[1]), tz=timezone.utc)
    print(f"Saved {saved} D1_SEED candles: {first:%Y-%m-%d} -> {last:%Y-%m-%d}")
    conn.close()


if __name__ == "__main__":
    main()
