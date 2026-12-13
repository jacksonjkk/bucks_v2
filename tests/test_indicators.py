"""Unit tests for the Pine-compatible indicator primitives."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.indicators import (  # noqa: E402
    atr,
    diff,
    ema,
    highest,
    highestbars,
    lowest,
    lowestbars,
    pivot_high,
    pivot_low,
    rma,
    shift,
    sma,
)


class MovingAverageTests(unittest.TestCase):
    def test_sma_waits_for_full_window(self) -> None:
        self.assertEqual(sma([1, 2, 3, 4, 5], 3), [None, None, 2.0, 3.0, 4.0])

    def test_sma_resets_after_none(self) -> None:
        self.assertEqual(
            sma([1, 2, None, 3, 4, 5], 2),
            [None, 1.5, None, None, 3.5, 4.5],
        )

    def test_ema_seeded_with_first_value(self) -> None:
        # alpha = 2 / (3 + 1) = 0.5
        self.assertEqual(ema([1, 2, 3], 3), [1.0, 1.5, 2.25])

    def test_rma_seeded_with_sma(self) -> None:
        # alpha = 1 / 2 = 0.5
        self.assertEqual(rma([2, 4, 6], 2), [None, 3.0, 4.5])

    def test_atr_first_bar_is_high_minus_low(self) -> None:
        values = atr([2, 3, 4], [0, 1, 2], [1, 2, 3], 2)
        self.assertEqual(values, [None, 2.0, 2.0])


class PivotTests(unittest.TestCase):
    def test_pivot_high_appears_on_confirmation_bar(self) -> None:
        highs = [1, 2, 3, 2, 1, 2, 3, 2]
        self.assertEqual(
            pivot_high(highs, 1, 1),
            [None, None, None, 3.0, None, None, None, 3.0],
        )

    def test_pivot_low_appears_on_confirmation_bar(self) -> None:
        lows = [3, 2, 1, 2, 3, 2, 1, 2]
        self.assertEqual(
            pivot_low(lows, 1, 1),
            [None, None, None, 1.0, None, None, None, 1.0],
        )

    def test_equal_pivots_are_not_pivots(self) -> None:
        self.assertEqual(pivot_high([1, 2, 2, 2, 1], 1, 1)[2], None)


class WindowTests(unittest.TestCase):
    def test_highest_and_lowest_include_current_bar(self) -> None:
        self.assertEqual(highest([1, 3, 2], 2), [None, 3.0, 3.0])
        self.assertEqual(lowest([3, 1, 2], 2), [None, 1.0, 1.0])

    def test_highestbars_tie_picks_most_recent(self) -> None:
        self.assertEqual(highestbars([1, 2, 2], 3), [None, None, 0])
        self.assertEqual(highestbars([2, 2, 1], 3), [None, None, -1])

    def test_lowestbars_tie_picks_most_recent(self) -> None:
        self.assertEqual(lowestbars([3, 1, 1], 3), [None, None, 0])
        self.assertEqual(lowestbars([1, 1, 3], 3), [None, None, -1])

    def test_shift_and_diff(self) -> None:
        self.assertEqual(shift([1, 2, 3], 1), [None, 1, 2])
        self.assertEqual(shift([1, 2, 3], 2), [None, None, 1])
        self.assertEqual(diff([1, 3, 6], 1), [None, 2.0, 3.0])


if __name__ == "__main__":
    unittest.main()
