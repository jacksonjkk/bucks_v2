"""Probe Deriv's public API.

Run:
    python probe.py
    python probe.py --symbol frxEURUSD --timeframe M15 --count 10

This does NOT need your token. It only uses public market data.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from datetime import datetime, timezone

from config import load_env
from deriv_client import DerivClient
from store import connect, upsert_candles

load_env()


def fmt_epoch(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default=os.getenv("DERIV_SYMBOL", "frxEURUSD"))
    parser.add_argument("--timeframe", default=os.getenv("DERIV_TIMEFRAME", "M15"))
    parser.add_argument("--count", type=int, default=500)
    args = parser.parse_args()

    async with DerivClient() as client:
        print("Connected to Deriv public market data.")

        forex = await client.active_symbols("forex")
        print(f"\nForex symbols available ({len(forex)}):")
        for s in forex:
            print(f'  {s.get("underlying_symbol", ""):14} {s.get("underlying_symbol_name", "")}')

        print(f"\nFetching {args.count} x {args.timeframe} candles for {args.symbol} ...")
        candles = await client.candles(args.symbol, args.timeframe, args.count)

        if not candles:
            print("No candles returned.")
            return

        print(f"Got {len(candles)} candles.")
        print(f"First: {fmt_epoch(candles[0]['epoch'])}  O={candles[0]['open']} H={candles[0]['high']} L={candles[0]['low']} C={candles[0]['close']}")
        print(f"Last:  {fmt_epoch(candles[-1]['epoch'])}  O={candles[-1]['open']} H={candles[-1]['high']} L={candles[-1]['low']} C={candles[-1]['close']}")

        conn = connect()
        saved = upsert_candles(conn, args.symbol, args.timeframe, candles)
        conn.close()
        print(f"Saved/updated {saved} rows in SQLite.")


if __name__ == "__main__":
    asyncio.run(main())
