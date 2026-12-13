"""Live shadow worker.

This process polls Deriv for the latest closed candles, stores them in SQLite,
and replays the engine. It is still shadow-only: it does not send alerts or
place orders.

One refresh:

    python live_worker.py --once --symbols frxEURUSD

Continuous live mode:

    python live_worker.py --interval 60
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from typing import Any

from app_service import list_symbols, run_shadow_for_symbol
from backfill_d1_seed import seed_d1
from deriv_client import DerivClient
from store import DB_PATH, connect, get_meta, set_meta, upsert_candles
from symbols import PAIRS, pair_name

COUNTS = {"M15": 5000, "H1": 2000, "D1": 300}


def watched_symbols(conn, explicit: list[str] | None = None) -> list[str]:  # noqa: ANN001 - CLI helper
    if explicit:
        return [symbol for symbol in explicit if symbol in PAIRS]

    stored = list_symbols(conn)
    watchlist = get_meta(conn, "watchlist")
    if isinstance(watchlist, list):
        symbols = [symbol for symbol in watchlist if symbol in stored]
        if symbols:
            return symbols
    return stored or ["frxEURUSD"]


async def _fetch_all(symbols: list[str]) -> dict[str, dict[str, Any]]:
    async with DerivClient() as client:
        output: dict[str, dict[str, Any]] = {}
        for symbol in symbols:
            output[symbol] = {}
            for timeframe, count in COUNTS.items():
                output[symbol][timeframe] = await client.candles(symbol, timeframe, count)
        return output


def _seed_count(conn, symbol: str) -> int:  # noqa: ANN001 - CLI helper
    row = conn.execute(
        "SELECT COUNT(*) FROM candles WHERE symbol = ? AND timeframe = 'D1_SEED'",
        (symbol,),
    ).fetchone()
    return int(row[0]) if row else 0


def refresh_pairs(conn, symbols: list[str]) -> list[dict[str, Any]]:  # noqa: ANN001 - CLI helper
    fetched = asyncio.run(_fetch_all(symbols))
    results: list[dict[str, Any]] = []

    for symbol in symbols:
        item: dict[str, Any] = {"symbol": symbol, "pair": pair_name(symbol)}
        try:
            for timeframe, candles in fetched.get(symbol, {}).items():
                if candles:
                    item[f"fetched_{timeframe}"] = upsert_candles(conn, symbol, timeframe, candles)
            item["seed_bars"] = 0  # strict mode uses primary broker D1 only
            item["run"] = run_shadow_for_symbol(conn, symbol)
        except Exception as exc:  # noqa: BLE001 - keep the live loop running
            item["error"] = str(exc)
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 - rollback is best effort
                pass
        results.append(item)

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh Deriv candles and replay the shadow engine.")
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--symbols", nargs="*", default=None, help="Deriv symbols. Omit to use stored/watchlisted pairs.")
    parser.add_argument("--interval", type=int, default=60, help="Polling interval in seconds.")
    parser.add_argument("--once", action="store_true", help="Run one refresh and exit.")
    args = parser.parse_args()

    conn = connect(args.db)
    symbols = watched_symbols(conn, args.symbols)
    if not symbols:
        print("No pairs to refresh. Sync at least one pair first.")
        return

    print(f"Live shadow worker watching: {', '.join(pair_name(s) for s in symbols)}")
    try:
        while True:
            try:
                results = refresh_pairs(conn, symbols)
            except Exception as exc:  # A dropped socket must not terminate polling.
                results = [{"pair": pair_name(symbol), "error": str(exc)} for symbol in symbols]
            summary = []
            for item in results:
                if "error" in item:
                    summary.append(f"{item['pair']}: error {item['error']}")
                else:
                    run = item.get("run", {})
                    summary.append(
                        f"{item['pair']}: M15 {item.get('fetched_M15', 0)} bars, "
                        f"{run.get('signals', 0)} signals, stage {run.get('final_stage', '?')}"
                    )
            print(" | ".join(summary), flush=True)
            try:
                set_meta(
                    conn,
                    "live_status",
                    {
                        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "symbols": symbols,
                        "results": summary,
                    },
                )
            except Exception:  # noqa: BLE001 - status metadata must not stop live mode
                pass
            if args.once:
                break
            time.sleep(max(10, args.interval))
    except KeyboardInterrupt:
        print("\nStopped live worker.")
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
