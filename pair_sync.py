"""Fetch and replay more than one Deriv forex pair.

This module is used by the web app's ``POST /api/sync`` endpoint. It fetches
the M15, H1 and D1 series for each requested pair, downloads older Yahoo daily
bars to warm up the 200-period D1 EMA, and then runs the signal engine.
"""

from __future__ import annotations

import asyncio
import sqlite3
from typing import Any

from app_service import run_shadow_for_symbol
from backfill_d1_seed import seed_d1
from deriv_client import DerivClient
from store import set_meta, upsert_candles
from symbols import PAIRS, pair_name

COUNTS = {"M15": 5000, "H1": 2000, "D1": 300}


def sync_pairs(
    conn: sqlite3.Connection,
    symbols: list[str],
    seed_years: int = 12,
) -> list[dict[str, Any]]:
    """Fetch, seed and replay every requested pair.

    Failures are recorded per pair and do not stop the remaining pairs.
    """

    symbols = [symbol for symbol in symbols if symbol in PAIRS]
    if not symbols:
        return []

    # Fetch with one persistent public WebSocket connection.
    async def _fetch_all() -> dict[str, dict[str, Any]]:
        try:
            async with DerivClient() as client:
                output: dict[str, dict[str, Any]] = {}
                for symbol in symbols:
                    output[symbol] = {}
                    for timeframe, count in COUNTS.items():
                        try:
                            output[symbol][timeframe] = await client.candles(symbol, timeframe, count)
                        except Exception as exc:  # noqa: BLE001 - record and continue
                            output[symbol][timeframe] = {"_error": str(exc)}
                return output
        except Exception as exc:  # noqa: BLE001 - connect failed: record per pair, do not abort
            return {
                symbol: {timeframe: {"_error": str(exc)} for timeframe in COUNTS}
                for symbol in symbols
            }

    fetched = asyncio.run(_fetch_all())
    results: list[dict[str, Any]] = []

    for symbol in symbols:
        item: dict[str, Any] = {
            "symbol": symbol,
            "pair": pair_name(symbol),
            "status": "ok",
            "fetched": {},
        }
        series = fetched.get(symbol, {})
        for timeframe in COUNTS:
            candles = series.get(timeframe)
            if isinstance(candles, dict) and "_error" in candles:
                item["status"] = "error"
                item["error"] = f"{timeframe}: {candles['_error']}"
                continue
            if not candles:
                item["status"] = "error"
                item["error"] = f"No {timeframe} candles returned"
                continue
            try:
                saved = upsert_candles(conn, symbol, timeframe, candles)
            except Exception as exc:  # noqa: BLE001 - record and continue
                item["status"] = "error"
                item["error"] = f"{timeframe}: {exc}"
                continue
            item["fetched"][timeframe] = saved

        if item["status"] == "error":
            results.append(item)
            continue

        item["seed_bars"] = 0  # strict mode excludes mixed-provider seeds

        try:
            item["run"] = run_shadow_for_symbol(conn, symbol)
        except Exception as exc:  # noqa: BLE001 - record and continue
            item["status"] = "error"
            item["error"] = str(exc)

        results.append(item)

    set_meta(conn, "watchlist", symbols)
    return results


def sync_all_pairs(conn: sqlite3.Connection, seed_years: int = 12) -> list[dict[str, Any]]:
    return sync_pairs(conn, list(PAIRS), seed_years=seed_years)
