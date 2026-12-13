"""Import Dukascopy-style M1 CSV data and aggregate to M15/H1/D1 for backtesting.

Reads CSV files like:
    20000530 172700;0.930200;0.930200;0.930200;0.930200;0

Aggregates M1 → M15 → H1 → D1 and stores into signals.db as frxEURUSD.
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from store import connect, upsert_candles, DB_PATH

CSV_DIR = Path("/home/jaksonjk/Desktop/forex ai/csv")
SYMBOL = "frxEURUSD"

SECONDS = {"M15": 900, "H1": 3600, "D1": 86400}


def parse_csv_timestamp(ts_str: str) -> int:
    """Parse 'YYYYMMDD HHMMSS' to UTC epoch seconds."""
    dt = datetime.strptime(ts_str.strip(), "%Y%m%d %H%M%S").replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def _valid_ohlc(op: float, hi: float, lo: float, cl: float) -> bool:
    """Check OHLC values are finite, positive, and internally consistent."""
    import math

    for v in (op, hi, lo, cl):
        if not math.isfinite(v) or v <= 0:
            return False
    return lo <= min(op, cl) <= max(op, cl) <= hi


def read_m1_csvs(csv_dir: Path) -> list[dict[str, Any]]:
    """Read all M1 CSV files and return sorted list of candle dicts."""
    candles: list[dict[str, Any]] = []
    files = sorted(csv_dir.glob("DAT_ASCII_EURUSD_M1_*.csv"))
    skipped = 0

    if not files:
        print(f"No CSV files found in {csv_dir}")
        return candles

    for file_path in files:
        print(f"Reading {file_path.name} ...", flush=True)
        with open(file_path, "r", encoding="utf-8") as f:
            reader = csv.reader(f, delimiter=";")
            for row in reader:
                if len(row) < 5:
                    continue
                try:
                    epoch = parse_csv_timestamp(row[0])
                    op = float(row[1])
                    hi = float(row[2])
                    lo = float(row[3])
                    cl = float(row[4])
                    if not _valid_ohlc(op, hi, lo, cl):
                        skipped += 1
                        continue
                    candles.append(
                        {
                            "epoch": epoch,
                            "open": op,
                            "high": hi,
                            "low": lo,
                            "close": cl,
                        }
                    )
                except (ValueError, IndexError):
                    skipped += 1
                    continue

    candles.sort(key=lambda c: c["epoch"])
    print(f"Loaded {len(candles)} M1 candles ({skipped} invalid rows skipped)", flush=True)
    if candles:
        print(f"Range: {candles[0]['epoch']} to {candles[-1]['epoch']}", flush=True)
    return candles


def aggregate_candles(candles: list[dict[str, Any]], seconds: int) -> list[dict[str, Any]]:
    """Aggregate M1 candles into larger timeframes. Only complete buckets are emitted."""
    if not candles:
        return []

    aggregated: list[dict[str, Any]] = []
    current_bucket: int | None = None
    current_group: list[dict[str, Any]] = []

    for candle in candles:
        epoch = candle["epoch"]
        bucket = (epoch // seconds) * seconds

        if current_bucket is None:
            current_bucket = bucket
            current_group = [candle]
        elif bucket == current_bucket:
            current_group.append(candle)
        else:
            # Emit previous complete bucket
            agg = _build_agg_candle(current_group, current_bucket, seconds)
            if agg is not None:
                aggregated.append(agg)
            current_bucket = bucket
            current_group = [candle]

    # Emit last bucket only if it's complete (last M1 candle closes exactly at bucket boundary)
    if current_group:
        last_epoch = current_group[-1]["epoch"]
        if (last_epoch + 60) == (current_bucket + seconds):
            agg = _build_agg_candle(current_group, current_bucket, seconds)
            if agg is not None:
                aggregated.append(agg)

    return aggregated


def _build_agg_candle(
    group: list[dict[str, Any]], bucket_epoch: int, seconds: int
) -> dict[str, Any] | None:
    """Build an aggregated candle from a group of M1 candles. Returns None if invalid."""
    op = group[0]["open"]
    hi = max(c["high"] for c in group)
    lo = min(c["low"] for c in group)
    cl = group[-1]["close"]
    if not _valid_ohlc(op, hi, lo, cl):
        return None
    return {
        "epoch": bucket_epoch,
        "open": op,
        "high": hi,
        "low": lo,
        "close": cl,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import M1 CSV data and aggregate to M15/H1/D1 for backtesting."
    )
    parser.add_argument("--csv-dir", default=str(CSV_DIR), help="Directory containing M1 CSV files")
    parser.add_argument("--symbol", default=SYMBOL, help="Symbol to store as")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite database path")
    args = parser.parse_args()

    csv_dir = Path(args.csv_dir)
    if not csv_dir.exists():
        print(f"CSV directory not found: {csv_dir}", file=sys.stderr)
        return 1

    # 1. Read all M1 data
    m1_candles = read_m1_csvs(csv_dir)
    if not m1_candles:
        print("No M1 candles found", file=sys.stderr)
        return 1

    # 2. Aggregate
    m15_candles = aggregate_candles(m1_candles, SECONDS["M15"])
    h1_candles = aggregate_candles(m1_candles, SECONDS["H1"])
    d1_candles = aggregate_candles(m1_candles, SECONDS["D1"])

    print(
        f"Aggregated: {len(m15_candles)} M15, {len(h1_candles)} H1, {len(d1_candles)} D1",
        flush=True,
    )

    # 3. Store in SQLite
    conn = connect(args.db)
    try:
        for tf, candles in [
            ("M15", m15_candles),
            ("H1", h1_candles),
            ("D1", d1_candles),
        ]:
            if candles:
                saved = upsert_candles(conn, args.symbol, tf, candles)
                print(f"{args.symbol} {tf}: {saved} candles saved", flush=True)

        conn.close()
        print("Done!", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"Error storing candles: {exc}", file=sys.stderr)
        try:
            conn.close()
        except Exception:
            pass
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
