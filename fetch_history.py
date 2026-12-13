"""Fetch M15, H1 and D1 history for one symbol and store it locally."""

from __future__ import annotations

import argparse
import asyncio
import os

from config import load_env
from deriv_client import DerivClient
from store import connect, upsert_candles

load_env()

DEFAULT_COUNTS = {"M15": 1000, "H1": 500, "D1": 300}
SECONDS = {"M15": 900, "H1": 3600, "D1": 86400}


def _align(candles: list[dict], seconds: int) -> list[dict]:
    """Keep only UTC-grid-aligned candles. Deriv returns irregular bars."""
    return [c for c in candles if int(c["epoch"]) % seconds == 0]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default=os.getenv("DERIV_SYMBOL", "frxEURUSD"))
    args = parser.parse_args()

    conn = connect()
    async with DerivClient() as client:
        for timeframe, count in DEFAULT_COUNTS.items():
            seconds = SECONDS[timeframe]
            candles = await client.candles(args.symbol, timeframe, count)
            aligned = _align(candles, seconds)
            excluded = len(candles) - len(aligned)
            saved = upsert_candles(conn, args.symbol, timeframe, aligned)
            print(
                f"{args.symbol} {timeframe}: {saved} closed candles saved "
                f"({excluded} irregular rows excluded)"
            )

    conn.close()


if __name__ == "__main__":
    asyncio.run(main())
