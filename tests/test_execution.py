"""Unit tests for the execution rules ported from Buckshots SMC v6.4."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import (  # noqa: E402
    LONG,
    SHORT,
    ChochSetup,
    ExecutionConfig,
    MainSetup,
    build_choch_signal,
    build_main_signal,
    nearest_liquidity,
    protected_swing,
)


class MainChainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = ExecutionConfig()

    def test_long_entry_stop_target(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0780,
                liquidity_levels=(1.0890,),
                points=10,
            ),
            self.cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        sig = result.signal
        assert sig is not None
        self.assertAlmostEqual(sig.entry, 1.0810)
        self.assertAlmostEqual(sig.stop, 1.0777)
        self.assertAlmostEqual(sig.risk, 0.0033)
        self.assertAlmostEqual(sig.raw_rr, 0.0080 / 0.0033)
        self.assertAlmostEqual(sig.target, 1.0890)
        self.assertEqual(sig.direction, "BUY")

    def test_short_entry_stop_target(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=SHORT,
                zone_lo=1.0820,
                zone_hi=1.0840,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0860,
                liquidity_levels=(1.0750,),
                points=10,
            ),
            self.cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        sig = result.signal
        assert sig is not None
        self.assertAlmostEqual(sig.entry, 1.0830)
        self.assertAlmostEqual(sig.stop, 1.0863)
        self.assertAlmostEqual(sig.target, 1.0750)
        self.assertEqual(sig.direction, "SELL")

    def test_zone_edge_entry(self) -> None:
        cfg = ExecutionConfig(entry_mode="Zone edge")
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0780,
                liquidity_levels=(1.0910,),
                points=10,
            ),
            cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        assert result.signal is not None
        self.assertAlmostEqual(result.signal.entry, 1.0820)
        self.assertAlmostEqual(result.signal.target, 1.0910)

    def test_no_liquidity_uses_fixed_target(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0780,
                liquidity_levels=(),
                points=10,
            ),
            self.cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        assert result.signal is not None
        self.assertAlmostEqual(result.signal.rr, 3.0)
        self.assertAlmostEqual(result.signal.target, 1.0810 + 3.0 * 0.0033)

    def test_max_rr_cap(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0780,
                liquidity_levels=(1.2000,),
                points=10,
            ),
            self.cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        assert result.signal is not None
        self.assertAlmostEqual(result.signal.rr, 6.0)
        self.assertAlmostEqual(result.signal.target, 1.0810 + 6.0 * 0.0033)

    def test_min_stop_distance(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0809,
                liquidity_levels=(1.0850,),
                points=10,
            ),
            self.cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        assert result.signal is not None
        self.assertAlmostEqual(result.signal.risk, 0.0010)
        self.assertAlmostEqual(result.signal.stop, 1.0800)

    def test_stop_too_wide_is_rejected(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0010,
                protected_level=1.0780,
                liquidity_levels=(1.0890,),
                points=10,
            ),
            self.cfg,
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.reject_reason, "STOP TOO WIDE")

    def test_low_rr_is_rejected(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0780,
                liquidity_levels=(1.0820,),
                points=10,
            ),
            self.cfg,
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.reject_reason, "RR TOO LOW")

    def test_b_grade_requires_more_rr(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0780,
                liquidity_levels=(1.0876,),
                points=1,
            ),
            self.cfg,
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.reject_reason, "B-GRADE NEEDS 2.5R")

    def test_min_grade_points(self) -> None:
        result = build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0780,
                liquidity_levels=(1.0890,),
                points=0,
            ),
            self.cfg,
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.reject_reason, "GRADE TOO LOW")


class ChochTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = ExecutionConfig()

    def test_retest_long(self) -> None:
        result = build_choch_signal(
            ChochSetup(
                side=LONG,
                entry=1.0810,
                leg_extreme=1.0780,
                stop_atr=0.0020,
                daily_atr=0.0100,
                liquidity_levels=(1.0870,),
            ),
            self.cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        assert result.signal is not None
        self.assertAlmostEqual(result.signal.stop, 1.0777)
        self.assertAlmostEqual(result.signal.raw_rr, 0.0060 / 0.0033)
        self.assertAlmostEqual(result.signal.target, 1.0870)

    def test_instant_uses_fixed_rr(self) -> None:
        result = build_choch_signal(
            ChochSetup(
                side=LONG,
                entry=1.0810,
                leg_extreme=1.0780,
                stop_atr=0.0020,
                daily_atr=0.0100,
                liquidity_levels=(1.2000,),
                instant=True,
            ),
            self.cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        assert result.signal is not None
        self.assertAlmostEqual(result.signal.rr, 2.0)
        self.assertAlmostEqual(result.signal.target, 1.0810 + 2.0 * 0.0033)

    def test_counter_trend_ema_cap(self) -> None:
        cfg = ExecutionConfig(ct_max_r=10.0)
        result = build_choch_signal(
            ChochSetup(
                side=LONG,
                entry=1.0800,
                leg_extreme=1.0795,
                stop_atr=0.0010,
                daily_atr=0.0100,
                d1_ema=1.0840,
                liquidity_levels=(1.0900,),
                counter_trend=True,
            ),
            cfg,
        )
        self.assertTrue(result.ok, result.reject_reason)
        assert result.signal is not None
        self.assertAlmostEqual(result.signal.target, 1.0830)
        self.assertTrue(result.signal.counter_trend)
        self.assertEqual(result.signal.grade, "CT")


class HelperTests(unittest.TestCase):
    def test_nearest_liquidity_long(self) -> None:
        self.assertEqual(
            nearest_liquidity(LONG, 1.0810, (1.0790, 1.0850, 1.0900, None)),
            1.0850,
        )

    def test_nearest_liquidity_short(self) -> None:
        self.assertEqual(
            nearest_liquidity(SHORT, 1.0810, (1.0790, 1.0850, 1.0900, None)),
            1.0790,
        )

    def test_protected_swing_long(self) -> None:
        swings = [(1.0700, 1), (1.0750, 5), (1.0790, 10), (1.0785, 12)]
        self.assertEqual(
            protected_swing(swings, LONG, 1.0800, 11, 3, 1.0800),
            1.0790,
        )

    def test_protected_swing_short(self) -> None:
        swings = [(1.0900, 1), (1.0850, 5), (1.0820, 10)]
        self.assertEqual(
            protected_swing(swings, SHORT, 1.0800, 11, 3, 1.0800),
            1.0820,
        )

    def test_protected_swing_stops_at_from_bar(self) -> None:
        swings = [(1.0700, 1), (1.0850, 10)]
        self.assertEqual(
            protected_swing(swings, LONG, 1.0800, 11, 5, 1.0800),
            1.0800,
        )


if __name__ == "__main__":
    unittest.main()
