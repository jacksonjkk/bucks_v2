"""Tests for candle loading and the seeded daily series."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.candles import Candle, load_candles, load_d1_seeded, merge_candles  # noqa: E402
from store import connect, upsert_candles  # noqa: E402


def _candle(epoch: int, price: float) -> dict[str, float | int]:
    return {
        "epoch": epoch,
        "open": price,
        "high": price + 0.01,
        "low": price - 0.01,
        "close": price + 0.005,
    }


class MergeTests(unittest.TestCase):
    def test_later_series_wins_on_duplicate_epoch(self) -> None:
        seed = [Candle(1, 1, 2, 0.5, 1.5), Candle(2, 1.5, 2, 1, 1.8)]
        primary = [Candle(2, 1.6, 2.1, 1.1, 1.9), Candle(3, 1.9, 2.2, 1.8, 2.0)]
        merged = merge_candles(seed, primary)
        self.assertEqual([c.epoch for c in merged], [1, 2, 3])
        self.assertEqual(merged[1].close, 1.9)


class SeededDailyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = connect(":memory:")
        self.symbol = "TEST"

    def tearDown(self) -> None:
        self.conn.close()

    def test_seed_is_prepended_but_not_duplicated_on_first_primary_day(self) -> None:
        day0 = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
        day1 = day0 + 86400
        day2 = day0 + 2 * 86400
        # Primary starts irregularly at 13:56 on day1, as the real Deriv D1 feed did.
        primary_first = day1 + 13 * 3600 + 56 * 60
        upsert_candles(
            self.conn,
            self.symbol,
            "D1_SEED",
            [_candle(day0, 1.0), _candle(day1, 1.1)],
        )
        with self.assertRaises(ValueError):
            upsert_candles(self.conn, self.symbol, "D1", [_candle(primary_first, 1.2)])
        upsert_candles(self.conn, self.symbol, "D1", [_candle(day2, 1.3)])
        candles = load_d1_seeded(self.conn, self.symbol)
        self.assertEqual([c.epoch for c in candles], [day2])

    def test_without_primary_returns_seed(self) -> None:
        day0 = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
        upsert_candles(self.conn, self.symbol, "D1_SEED", [_candle(day0, 1.0)])
        candles = load_d1_seeded(self.conn, self.symbol)
        self.assertEqual(candles, [])


class LegacyPollutionTests(unittest.TestCase):
    """Pre-validation databases may hold unaligned rows; never feed them to the engine."""

    def setUp(self) -> None:
        self.conn = connect(":memory:")
        self.base = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())

    def tearDown(self) -> None:
        self.conn.close()

    def _insert_raw(self, epoch: int) -> None:
        c = _candle(epoch, 1.1)
        self.conn.execute(
            "INSERT INTO candles (symbol, timeframe, epoch, open, high, low, close) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("TEST", "M15", epoch, c["open"], c["high"], c["low"], c["close"]),
        )
        self.conn.commit()

    def test_load_candles_skips_unaligned_legacy_rows(self) -> None:
        self._insert_raw(self.base + 791)  # irregular partial bar from an old fetch
        self._insert_raw(self.base)
        self._insert_raw(self.base + 900)
        epochs = [c.epoch for c in load_candles(self.conn, "TEST", "M15")]
        self.assertEqual(epochs, [self.base, self.base + 900])

    def test_repair_quarantines_unaligned_rows(self) -> None:
        import tempfile

        from repair_data import repair

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "polluted.db"
            conn = connect(path)
            c = _candle(self.base, 1.1)
            for epoch in (self.base, self.base + 791):
                conn.execute(
                    "INSERT INTO candles (symbol, timeframe, epoch, open, high, low, close) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("TEST", "M15", epoch, c["open"], c["high"], c["low"], c["close"]),
                )
            conn.commit()
            conn.close()

            result = repair(path)

            self.assertEqual(result["total"], 1)
            self.assertEqual(result["quarantined"], {"TEST:M15": 1})
            backups = list(Path(tmp).glob("polluted.db.backup-*"))
            self.assertEqual(len(backups), 1)
            conn = connect(path)
            try:
                epochs = [c.epoch for c in load_candles(conn, "TEST", "M15")]
            finally:
                conn.close()
            self.assertEqual(epochs, [self.base])


if __name__ == "__main__":
    unittest.main()
