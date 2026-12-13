"""Unit tests for the BOS / CHoCH structure tracker."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.structure import Structure, update  # noqa: E402


class StructureTests(unittest.TestCase):
    def test_bos_up_then_choch_down_then_choch_up(self) -> None:
        s = Structure()

        # Register a swing high, then break it: BOS up from an unknown trend.
        self.assertEqual(update(s, 1.0, None, 3, 0, 1.01, 0.99, 0.995), 0)
        self.assertEqual(update(s, None, None, 3, 1, 1.02, 0.99, 1.01), 1)
        self.assertEqual(s.trend, 1)
        self.assertTrue(s.sh_broken)

        # Register a swing low above the close, then break it: CHoCH down.
        self.assertEqual(update(s, None, 1.0, 3, 2, 1.008, 1.001, 1.004), 0)
        self.assertFalse(s.sl_broken)
        self.assertEqual(update(s, None, None, 3, 3, 1.006, 0.995, 0.999), -2)
        self.assertEqual(s.trend, -1)
        self.assertEqual(s.leg_hi, 1.02)
        self.assertEqual(s.leg_hi_bar, 1)

        # Register a new swing high, then break it: CHoCH up.
        self.assertEqual(update(s, 1.01, None, 3, 4, 1.007, 0.997, 1.005), 0)
        self.assertEqual(update(s, None, None, 3, 5, 1.015, 0.998, 1.012), 2)
        self.assertEqual(s.trend, 1)
        self.assertIsNotNone(s.leg_lo)

    def test_bos_down_does_not_set_choch_flag(self) -> None:
        s = Structure(trend=-1, sl=1.0, sl_broken=False)
        event = update(s, None, None, 3, 5, 0.99, 0.97, 0.98)
        self.assertEqual(event, -1)
        self.assertFalse(s.shifting)

    def test_pointer_high_and_low_can_register_on_the_same_bar(self) -> None:
        s = Structure()
        self.assertEqual(update(s, 1.02, 0.98, 3, 10, 1.01, 0.99, 1.0), 0)
        self.assertEqual((s.sh, s.sl, s.sh_bar, s.sl_bar), (1.02, 0.98, 7, 7))


if __name__ == "__main__":
    unittest.main()
