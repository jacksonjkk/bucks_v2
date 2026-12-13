"""Deriv candle fetches must drop irregular (partial) bars.

Regression: the first bar of each Deriv window has a tick-time epoch.
Storing it inserted a unique unaligned row on every poll and poisoned
the hosted candle series.
"""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deriv_client import DerivClient  # noqa: E402


def _candle(epoch: int) -> dict[str, float]:
    return {"epoch": epoch, "open": 1.0, "high": 1.01, "low": 0.99, "close": 1.005}


class _FakeClient(DerivClient):
    def __init__(self, candles: list[dict[str, float]]) -> None:
        self._fake_candles = candles

    async def request(self, payload: dict) -> dict:  # noqa: ARG002
        return {"candles": self._fake_candles}


class DerivClientAlignmentTests(unittest.TestCase):
    def test_irregular_bars_are_excluded(self) -> None:
        base = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
        candles = [_candle(base + 791), _candle(base), _candle(base + 900), _candle(base + 1800)]
        result = asyncio.run(_FakeClient(candles).candles("frxEURUSD", "M15", 10))
        self.assertEqual([c["epoch"] for c in result], [base, base + 900, base + 1800])


if __name__ == "__main__":
    unittest.main()
