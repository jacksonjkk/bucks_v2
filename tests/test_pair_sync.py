"""A rejected candle batch for one pair must not abort the whole sync."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pair_sync  # noqa: E402
from store import connect  # noqa: E402

BASE = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
SECONDS = {"M15": 900, "H1": 3600, "D1": 86400}


def _series(timeframe: str, *, impossible: bool = False) -> list[dict[str, float]]:
    step = SECONDS[timeframe]
    rows = []
    for i in range(2):
        row = {"epoch": BASE + i * step, "open": 1.0, "high": 1.01, "low": 0.99, "close": 1.005}
        if impossible:
            row["low"] = 1.005  # low above open/close: validate_candle rejects the batch
        rows.append(row)
    return rows


class _FakeDerivClient:
    def __init__(self, data: dict[str, dict[str, list[dict[str, float]]]]) -> None:
        self.data = data

    async def __aenter__(self) -> "_FakeDerivClient":
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def candles(self, symbol: str, timeframe: str, count: int) -> list[dict[str, float]]:  # noqa: ARG002
        return [dict(row) for row in self.data[symbol][timeframe]]


class PairSyncIsolationTests(unittest.TestCase):
    def test_bad_pair_is_recorded_and_remaining_pairs_continue(self) -> None:
        conn = connect(":memory:")
        self.addCleanup(conn.close)
        data = {
            "frxEURUSD": {tf: _series(tf, impossible=(tf == "M15")) for tf in SECONDS},
            "frxGBPUSD": {tf: _series(tf) for tf in SECONDS},
        }
        original = pair_sync.DerivClient
        pair_sync.DerivClient = lambda *a, **k: _FakeDerivClient(data)  # noqa: SLF001
        try:
            results = pair_sync.sync_pairs(conn, ["frxEURUSD", "frxGBPUSD"])
        finally:
            pair_sync.DerivClient = original

        self.assertEqual([item["symbol"] for item in results], ["frxEURUSD", "frxGBPUSD"])
        self.assertEqual(results[0]["status"], "error")
        self.assertIn("M15", results[0]["error"])
        self.assertIn("M15", results[1]["fetched"])


if __name__ == "__main__":
    unittest.main()
