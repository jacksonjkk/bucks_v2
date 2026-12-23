"""Live signal emitter for Buckshots SMC v6.4.

Polls Deriv for the latest closed M15/H1/D1 candles, stores them, replays the
signal engine, and prints only signals generated on the most recent closed bar.

Signals only: no alerts, no orders, no user delivery yet. Use this to verify
the engine emits live signals before adding Telegram, auth, or payments.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone

from deriv_client import DerivClient
from store import connect, upsert_candles, DB_PATH
from engine.candles import load_candles, load_d1_seeded
from engine.config import EngineConfig
from engine.shadow import ShadowEngine

# How many closed candles to pull from Deriv on each run.
COUNTS = {"M15": 1000, "H1": 500, "D1": 300}

# Deriv granularity in seconds (mirrors store.GRANULARITIES).
SECONDS = {"M15": 900, "H1": 3600, "D1": 86400}


def _align(candles: list[dict], seconds: int) -> list[dict]:
    """Keep only UTC-grid-aligned candles. Deriv returns irregular bars."""
    return [c for c in candles if int(c["epoch"]) % seconds == 0]


async def fetch_latest(symbol: str) -> dict[str, list[dict]]:
    """Fetch the most recent closed candles for M15, H1, and D1 from Deriv."""
    async with DerivClient() as client:
        data: dict[str, list[dict]] = {}
        for tf, count in COUNTS.items():
            seconds = SECONDS[tf]
            candles = await client.candles(symbol, tf, count, closed_only=True)
            aligned = _align(candles, seconds)
            excluded = len(candles) - len(aligned)
            data[tf] = aligned
            print(
                f"{symbol} {tf}: {len(aligned)} closed candles fetched "
                f"({excluded} irregular rows excluded)"
            )
        return data


def _format_event(e) -> str:
    ts = datetime.fromtimestamp(e.epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    if e.kind == "entry":
        return (
            f"{ts}  ENTRY  {e.direction:4}  {e.model or 'SIGNAL':8}  "
            f"@{e.entry:.5f}  SL {e.stop:.5f}  TP {e.target:.5f}  "
            f"{e.rr:.2f}R  {e.reason}"
        )
    if e.kind == "exit":
        px = f"{e.exit_price:.5f}" if e.exit_price is not None else "?     "
        return (
            f"{ts}  EXIT   {e.direction:4}  {e.model or 'SIGNAL':8}  "
            f"@{px:>8}  raw {e.raw_r:+.2f}R  sized {e.sized_r:+.2f}R  {e.reason}"
        )
    if e.kind == "setup":
        return (
            f"{ts}  SETUP  {e.direction:4}  {e.model:8}  "
            f"@{e.entry:.5f}  SL {e.stop:.5f}  TP {e.target:.5f}  "
            f"{e.rr:.2f}R  {e.reason}"
        )
    if e.kind == "cancel":
        return f"{ts}  CANCEL {e.direction:4}  {e.reason}"
    if e.kind == "invalid":
        return f"{ts}  INVALID {e.reason}"
    if e.kind == "touch":
        return f"{ts}  TOUCH  D1 POI touched  {e.reason}"
    if e.kind == "cisd":
        return f"{ts}  CISD   H1 confirmation  {e.reason}"
    if e.kind == "runaway":
        return f"{ts}  RUNAWAY {e.reason}"
    return f"{ts}  {e.kind.upper():6} {e.reason or ''}"


def emit_live_signals(symbol: str, db_path: str = str(DB_PATH)) -> None:
    """Fetch latest Deriv candles, run engine, print signals for latest bar only."""
    # 1. Fetch latest closed candles from Deriv.
    data = asyncio.run(fetch_latest(symbol))

    # 2. Store new candles in SQLite.
    conn = connect(db_path)
    try:
        for tf, candles in data.items():
            if candles:
                upsert_candles(conn, symbol, tf, candles)

        # 3. Load all stored candles for engine context.
        m15 = load_candles(conn, symbol, "M15")
        h1 = load_candles(conn, symbol, "H1")
        d1 = load_d1_seeded(conn, symbol)

        if not m15 or not h1 or not d1:
            print(f"{symbol}: insufficient stored data. Run fetch_history.py first.")
            return

        latest_epoch = m15[-1].epoch
        latest_bar = datetime.fromtimestamp(latest_epoch, tz=timezone.utc)

        print(f"\n=== Live Signal Check: {symbol} ===")
        print(f"Latest M15 bar: {latest_bar.isoformat()}")
        print(f"M15 bars: {len(m15)}, H1 bars: {len(h1)}, D1 bars: {len(d1)}")

        # 4. Run the signal engine (full replay for context).
        result = ShadowEngine(EngineConfig()).run(m15, d1, h1)

        # 5. Filter events to only the most recent closed M15 bar.
        latest_events = [e for e in result.events if e.epoch == latest_epoch]

        if not latest_events:
            print("No signals on the latest closed bar.")
        else:
            print("\nSignals on latest bar:")
            for e in latest_events:
                print("  " + _format_event(e))

        print(f"\nEngine stage: {result.final_stage} | trades: {result.trades} | "
              f"sized R: {result.total_sized_r:+.2f}")

    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Emit live signals for the latest closed M15 bar (signals only)."
    )
    parser.add_argument("--symbol", default="frxEURUSD", help="Deriv symbol")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite database path")
    args = parser.parse_args()

    try:
        emit_live_signals(args.symbol, args.db)
    except Exception as exc:  # noqa: BLE001 - CLI top-level catch
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
