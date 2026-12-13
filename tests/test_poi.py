"""Unit tests for POI detection, lifecycle and interaction."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.poi import POI, add_poi, detect_pois, interact, update_pois  # noqa: E402


def _detect(arr: list[POI], **overrides: object) -> None:
    values: dict[str, object] = {
        "open_": 1.03,
        "high": 1.05,
        "low": 1.02,
        "close": 1.04,
        "prev_open": 1.0,
        "prev_high": 1.02,
        "prev_low": 0.99,
        "prev_close": 1.01,
        "prev2_high": 1.0,
        "prev2_low": 0.98,
        "avg_body": 0.1,
        "use_fvg": True,
        "use_ob": False,
        "use_disp": False,
        "mult": 1.5,
        "strong": False,
        "bar_index": 2,
    }
    values.update(overrides)
    detect_pois(arr, **values)  # type: ignore[arg-type]


class DetectionTests(unittest.TestCase):
    def test_bullish_fvg(self) -> None:
        arr: list[POI] = []
        _detect(arr)
        self.assertEqual(len(arr), 1)
        self.assertEqual((arr[0].lo, arr[0].hi, arr[0].dir, arr[0].kind), (1.0, 1.02, 1, 1))

    def test_bearish_fvg(self) -> None:
        arr: list[POI] = []
        _detect(
            arr,
            open_=0.99,
            high=1.0,
            low=0.97,
            close=0.98,
            prev_open=1.04,
            prev_high=1.05,
            prev_low=1.01,
            prev_close=1.02,
            prev2_high=1.06,
            prev2_low=1.04,
            use_ob=False,
        )
        self.assertEqual(len(arr), 1)
        self.assertEqual((arr[0].lo, arr[0].hi, arr[0].dir, arr[0].kind), (1.0, 1.04, -1, 1))

    def test_bullish_order_block_and_displacement(self) -> None:
        arr: list[POI] = []
        _detect(
            arr,
            open_=1.0,
            high=1.11,
            low=0.99,
            close=1.1,
            prev_open=1.05,
            prev_high=1.06,
            prev_low=0.98,
            prev_close=1.0,
            avg_body=0.05,
            use_fvg=False,
            use_ob=True,
            use_disp=True,
        )
        kinds = {(p.kind, p.lo, p.hi, p.dir) for p in arr}
        self.assertIn((3, 0.98, 1.06, 1), kinds)
        self.assertIn((5, 1.0, 1.05, 1), kinds)

    def test_requires_enough_history(self) -> None:
        arr: list[POI] = []
        _detect(arr, bar_index=1)
        self.assertEqual(arr, [])

    def test_no_zone_without_gap_or_displacement(self) -> None:
        arr: list[POI] = []
        _detect(arr, prev2_high=1.025)
        self.assertEqual(arr, [])


class LifecycleTests(unittest.TestCase):
    def test_touch_is_counted_once_per_entry(self) -> None:
        arr = [POI(0.9, 1.0, 1, 1, 0, False)]
        update_pois(
            arr,
            close=0.98,
            high=0.99,
            low=0.95,
            prev_high=1.1,
            prev_low=1.05,
            bar_index=2,
            max_age=60,
        )
        self.assertEqual(arr[0].tch, 1)
        # Still overlapping on the next bar: no second touch.
        update_pois(
            arr,
            close=0.98,
            high=0.99,
            low=0.95,
            prev_high=0.99,
            prev_low=0.95,
            bar_index=3,
            max_age=60,
        )
        self.assertEqual(arr[0].tch, 1)

    def test_broken_fvg_flips_to_ifvg(self) -> None:
        arr = [POI(0.9, 1.0, 1, 1, 0, False)]
        update_pois(
            arr,
            close=0.8,
            high=0.85,
            low=0.75,
            prev_high=0.9,
            prev_low=0.85,
            bar_index=3,
            max_age=60,
        )
        self.assertEqual(len(arr), 1)
        self.assertEqual((arr[0].dir, arr[0].kind, arr[0].idx), (-1, 2, 3))

    def test_broken_displacement_is_removed(self) -> None:
        arr = [
            POI(0.9, 1.0, 1, 5, 0, False),
            POI(0.9, 1.0, -1, 1, 0, False),
        ]
        update_pois(
            arr,
            close=0.8,
            high=0.85,
            low=0.75,
            prev_high=0.9,
            prev_low=0.85,
            bar_index=3,
            max_age=60,
        )
        self.assertEqual([p.kind for p in arr], [1])

    def test_old_zone_is_removed(self) -> None:
        arr = [POI(0.9, 1.0, 1, 1, 0, False)]
        update_pois(
            arr,
            close=0.95,
            high=0.96,
            low=0.94,
            prev_high=0.96,
            prev_low=0.94,
            bar_index=61,
            max_age=60,
        )
        self.assertEqual(arr, [])

    def test_add_poi_keeps_latest_sixty(self) -> None:
        arr: list[POI] = []
        for i in range(65):
            add_poi(arr, float(i), float(i) + 0.1, 1, 1, i, False)
        self.assertEqual(len(arr), 60)
        self.assertEqual(arr[0].idx, 5)
        self.assertEqual(arr[-1].idx, 64)


class InteractionTests(unittest.TestCase):
    def test_long_zone_hit(self) -> None:
        arr = [POI(0.9, 1.0, 1, 1, 0, False)]
        self.assertTrue(
            interact(arr, 1, close=1.05, high=1.06, low=0.95, prev_high=1.1, prev_low=1.01, bar_index=3, tol=0.01)
        )

    def test_wrong_side_is_ignored(self) -> None:
        arr = [POI(0.9, 1.0, 1, 1, 0, False)]
        self.assertFalse(
            interact(arr, 1, close=0.85, high=0.95, low=0.8, prev_high=1.1, prev_low=1.01, bar_index=3, tol=0.01)
        )

    def test_zone_created_on_previous_bar_is_ignored(self) -> None:
        arr = [POI(0.9, 1.0, 1, 1, 2, False)]
        self.assertFalse(
            interact(arr, 1, close=1.05, high=1.06, low=0.95, prev_high=1.1, prev_low=1.01, bar_index=3, tol=0.01)
        )


if __name__ == "__main__":
    unittest.main()
