"""Unit and synthetic integration tests for the shadow state machine."""

from __future__ import annotations

import random
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.candles import Candle  # noqa: E402
from engine.config import EngineConfig  # noqa: E402
from engine.models import LONG, SHORT  # noqa: E402
from engine.shadow import (  # noqa: E402
    IN_TRADE,
    PENDING,
    WAIT_TOUCH,
    ShadowEngine,
    _pierce,
)


def _no_session() -> EngineConfig:
    return EngineConfig(sess_mode="Off (trade anytime)")


def _pending_engine(direction: int = LONG) -> ShadowEngine:
    engine = ShadowEngine(_no_session())
    engine.events = []
    engine.stage = PENDING
    engine.setup_bar = 0
    engine.i = 1
    engine.epoch = 1_800_000_000
    engine.t_conf = False
    engine.t_instant = False
    engine.t_dir = direction
    engine.entry = 1.0 if direction == LONG else 1.1
    engine.sl = 0.99 if direction == LONG else 1.11
    engine.tp = 1.03 if direction == LONG else 1.07
    engine.risk = 0.01
    engine.tp_rr = 3.0
    engine.s_atr = 0.011
    engine.s_mode = 1
    engine.momo_setup = False
    engine.attempts_today = 0
    engine.setups_today = 0
    engine.rej = {}
    engine.t_grade = "A"
    engine.t_ct = False
    engine.z_touched = False
    engine.brk_seen = False
    engine.z_touch_bar = None
    engine.sel_lo = None
    engine.sel_hi = None
    return engine


def _manage_engine(direction: int = LONG) -> ShadowEngine:
    engine = _pending_engine(direction)
    # These tests exercise the partial-profit path (banked 0.5R at +1R,
    # then remaining 50% toward the 3R TP = 2.0R total). Pin the config
    # the tests were written against instead of relying on defaults.
    engine.cfg = EngineConfig(
        sess_mode="Off (trade anytime)",
        partial_pct=50.0,
        partial_r=1.0,
    )
    engine.stage = IN_TRADE
    engine.fill_bar = 0
    engine.t_instant = False
    engine.cur_sl = engine.sl
    engine.partial_done = False
    engine.safe_shown = True
    engine.safe_lvl = engine.entry + 0.02 if direction == LONG else engine.entry - 0.02
    engine.banked = 0.0
    engine.trades = 0
    engine.wins = 0
    engine.losses = 0
    engine.bes = 0
    engine.total_raw_r = 0.0
    engine.total_sized_r = 0.0
    engine.week_losses = 0
    engine.ct_today = 0
    engine.gate_paused = 0
    engine.t_risk_mult = 1.0
    return engine


class PiercingTests(unittest.TestCase):
    def test_long_side_clean_and_pierced_levels(self) -> None:
        clean, clean_kind, pierced, pierced_kind = _pierce(1, [1.0, 1.05, None], 0.98, 1.02, 1.01)
        self.assertEqual((clean, clean_kind), (1.0, 1))
        self.assertEqual((pierced, pierced_kind), (1.05, 2))

    def test_short_side_clean_and_pierced_levels(self) -> None:
        clean, clean_kind, pierced, pierced_kind = _pierce(-1, [1.05, 1.0], 0.99, 1.07, 1.02)
        self.assertEqual((clean, clean_kind), (1.05, 1))
        self.assertEqual((pierced, pierced_kind), (1.0, 2))

    def test_clean_level_is_first_in_input_order(self) -> None:
        clean, clean_kind, _, _ = _pierce(1, [1.05, 1.0], 1.0, 1.07, 1.06)
        self.assertEqual((clean, clean_kind), (1.05, 1))


class DailyAlignmentTests(unittest.TestCase):
    def test_previous_daily_context_is_used(self) -> None:
        engine = ShadowEngine()
        day0 = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
        day1 = day0 + 86400
        day2 = day0 + 2 * 86400
        engine.daily_epochs = [day0, day1, day2]
        engine.daily_ctxs = ["d0", "d1", "d2"]  # type: ignore[assignment]
        self.assertEqual(engine._daily_for(day1 + 3600), "d0")
        self.assertEqual(engine._daily_for(day2), "d1")
        self.assertEqual(engine._daily_for(day2 + 86399), "d1")

    def test_no_previous_daily_context(self) -> None:
        engine = ShadowEngine()
        day0 = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
        engine.daily_epochs = [day0]
        engine.daily_ctxs = ["d0"]  # type: ignore[assignment]
        self.assertIsNone(engine._daily_for(day0 + 3600))


class PendingTests(unittest.TestCase):
    def test_no_fill_on_setup_bar(self) -> None:
        engine = _pending_engine()
        engine.i = engine.setup_bar
        engine.high = 1.01
        engine.low = 0.995
        engine.close = 1.005
        engine._pending()
        self.assertEqual(engine.stage, PENDING)
        self.assertEqual(engine.events, [])

    def test_limit_fill_on_later_bar(self) -> None:
        engine = _pending_engine()
        engine.high = 1.02
        engine.low = 0.995
        engine.close = 1.01
        engine._pending()
        self.assertEqual(engine.stage, IN_TRADE)
        self.assertEqual(engine.events[0].kind, "entry")
        self.assertEqual(engine.events[0].entry, 1.0)
        self.assertEqual(engine.events[0].reason, "LIMIT FILL")

    def test_missed_entry_is_cancelled(self) -> None:
        engine = _pending_engine()
        engine.high = 1.02
        engine.low = 1.015
        engine.close = 1.019
        engine._pending()
        self.assertEqual(engine.stage, WAIT_TOUCH)
        self.assertEqual(engine.events[0].kind, "cancel")
        self.assertIn("MISSED", engine.events[0].reason)

    def test_confirmation_fill_uses_close_and_new_risk(self) -> None:
        engine = _pending_engine()
        engine.t_conf = True
        engine.z_touched = False
        engine.brk_seen = False
        engine.sel_lo = 0.995
        engine.sel_hi = 1.005
        engine.m15_ev = 1
        engine.high = 1.006
        engine.low = 0.994
        engine.close = 1.0
        engine._pending()
        self.assertEqual(engine.stage, IN_TRADE)
        self.assertEqual(engine.events[0].kind, "entry")
        self.assertEqual(engine.events[0].entry, 1.0)
        self.assertAlmostEqual(engine.risk, 0.01)
        self.assertEqual(engine.events[0].reason, "CONFIRMATION FILL")


class TradeManagementTests(unittest.TestCase):
    def test_stop_loss_exit(self) -> None:
        engine = _manage_engine()
        engine.high = 1.005
        engine.low = 0.98
        engine.close = 0.985
        engine._manage_trade()
        self.assertEqual(engine.losses, 1)
        self.assertAlmostEqual(engine.events[0].raw_r, -1.0)
        self.assertEqual(engine.events[0].reason, "SL")

    def test_take_profit_exit(self) -> None:
        engine = _manage_engine()
        engine.high = 1.04
        engine.low = 1.0
        engine.close = 1.03
        engine._manage_trade()
        self.assertEqual(engine.wins, 1)
        # 50% partial at +1R (banked 0.5R) + remaining 50% at +3R TP = 2.0R total
        self.assertAlmostEqual(engine.events[0].raw_r, 2.0)
        self.assertEqual(engine.events[0].reason, "TP")

    def test_stop_wins_when_stop_and_target_are_both_touched(self) -> None:
        engine = _manage_engine()
        engine.high = 1.04
        engine.low = 0.98
        engine.close = 1.0
        engine._manage_trade()
        self.assertEqual(engine.events[0].reason, "SL")
        self.assertAlmostEqual(engine.events[0].raw_r, -1.0)

    def test_short_take_profit(self) -> None:
        engine = _manage_engine(SHORT)
        engine.high = 1.1
        engine.low = 1.06
        engine.close = 1.07
        engine._manage_trade()
        self.assertEqual(engine.wins, 1)
        # 50% partial at +1R (banked 0.5R) + remaining 50% at +3R TP = 2.0R total
        self.assertAlmostEqual(engine.events[0].raw_r, 2.0)
        self.assertEqual(engine.events[0].reason, "TP")


def _synthetic_series(seed: int = 0) -> tuple[list[Candle], list[Candle]]:
    rng = random.Random(seed)
    start = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())

    daily: list[Candle] = []
    price = 1.10
    for i in range(500):
        open_ = price
        close = open_ + 0.00008 + rng.uniform(-0.0015, 0.0015)
        high = max(open_, close) + rng.uniform(0.0002, 0.0015)
        low = min(open_, close) - rng.uniform(0.0002, 0.0015)
        daily.append(Candle(start + i * 86400, open_, high, low, close))
        price = close

    m15_start = int(datetime(2026, 1, 2, tzinfo=timezone.utc).timestamp())
    m15: list[Candle] = []
    price = daily[-1].close
    for i in range(400):
        open_ = price
        close = open_ + rng.uniform(-0.0008, 0.0008)
        high = max(open_, close) + rng.uniform(0.0001, 0.0004)
        low = min(open_, close) - rng.uniform(0.0001, 0.0004)
        m15.append(Candle(m15_start + i * 900, open_, high, low, close))
        price = close

    return m15, daily


class SyntheticEndToEndTests(unittest.TestCase):
    def test_choch_instant_entries_and_exits(self) -> None:
        config = EngineConfig(
            sess_mode="Off (trade anytime)",
            use_lq=False,
            q_min_pass=0,
            ch_sweep_req=False,
            ch_need_h1=False,
            live_ema_gate=False,
            ch_strict_pd=False,
            ch_entry="Break close",
            ch_instant=True,
            use_choch=True,
            use_momo=False,
            ct_on=False,
            need_poi_interact=False,
            use_cont=False,
            trend_fallback=False,
            low_vol_min=0.0,
            max_setups=100,
            max_attempts=100,
        )
        m15, daily = _synthetic_series(seed=0)
        result = ShadowEngine(config).run(m15, daily, [])

        entries = [event for event in result.events if event.kind == "entry"]
        exits = [event for event in result.events if event.kind == "exit"]
        self.assertGreaterEqual(len(entries), 1)
        self.assertEqual(len(entries), len(exits))
        self.assertGreaterEqual(result.trades, 1)
        for entry in entries:
            self.assertEqual(entry.model, "CHoCH")
            self.assertEqual(entry.reason, "CHoCH INSTANT")
            self.assertAlmostEqual(entry.rr, 2.0)
            self.assertIsNotNone(entry.entry)
            self.assertIsNotNone(entry.stop)
            self.assertIsNotNone(entry.target)
        self.assertGreater(sum(result.stage_bars.values()), 0)


if __name__ == "__main__":
    unittest.main()
