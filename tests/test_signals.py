"""Tests for signal mapping and persistence."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app_service import (  # noqa: E402
    _forward_only_cutoff,
    _forward_only_records,
    _forward_trade_metrics,
    pair_name,
    signals_from_events,
)
from engine.shadow import SignalEvent  # noqa: E402
from store import (  # noqa: E402
    connect,
    get_meta,
    list_signals,
    replace_symbol_signals,
    set_meta,
    signal_stats,
)


class PairNameTests(unittest.TestCase):
    def test_deriv_forex_symbol(self) -> None:
        self.assertEqual(pair_name("frxEURUSD"), "EUR/USD")
        self.assertEqual(pair_name("frxGBPJPY"), "GBP/JPY")

    def test_plain_symbol_is_not_mangled(self) -> None:
        self.assertEqual(pair_name("XAUUSD"), "XAU/USD")

    def test_all_supported_pairs_have_aliases(self) -> None:
        from symbols import PAIRS

        self.assertEqual(len(PAIRS), 25)
        for symbol, yahoo in PAIRS.items():
            self.assertTrue(symbol.startswith("frx"))
            self.assertTrue(yahoo.endswith("=X"))
            self.assertEqual(pair_name(symbol), symbol[3:].upper()[:3] + "/" + symbol[3:].upper()[3:])


class SignalMappingTests(unittest.TestCase):
    def test_entry_and_tp_exit_become_one_closed_signal(self) -> None:
        events = [
            SignalEvent(
                kind="entry",
                epoch=1_000,
                stage="IN_TRADE",
                side=-1,
                entry=1.1,
                stop=1.11,
                target=1.07,
                risk=0.01,
                rr=2.0,
                model="CHoCH",
                grade="CH",
                reason="CHoCH INSTANT",
            ),
            SignalEvent(
                kind="exit",
                epoch=2_000,
                stage="CHOCH",
                side=-1,
                entry=1.1,
                stop=1.11,
                target=1.07,
                risk=0.01,
                rr=2.0,
                model="CHoCH",
                grade="CH",
                reason="TP",
                raw_r=2.0,
                sized_r=1.5,
                exit_price=1.07,
            ),
        ]
        records = signals_from_events("frxEURUSD", events)
        self.assertEqual(len(records), 1)
        signal = records[0]
        self.assertEqual(signal["id"], "buckshots-strict-v1:frxEURUSD:-1:1000")
        self.assertEqual(signal["side"], "SELL")
        self.assertEqual(signal["status"], "TP")
        self.assertEqual(signal["opened_epoch"], 1_000)
        self.assertEqual(signal["closed_epoch"], 2_000)
        self.assertEqual(signal["exit_price"], 1.07)
        self.assertEqual(signal["raw_r"], 2.0)
        self.assertEqual(signal["sized_r"], 1.5)
        self.assertEqual(signal["reason"], "TP")

    def test_entry_without_exit_stays_open(self) -> None:
        events = [
            SignalEvent(
                kind="entry",
                epoch=1_000,
                stage="IN_TRADE",
                side=1,
                entry=1.1,
                stop=1.09,
                target=1.15,
                risk=0.02,
                rr=2.0,
                model="CHAIN",
                grade="A",
                reason="LIMIT FILL",
            )
        ]
        records = signals_from_events("frxEURUSD", events)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["status"], "OPEN")
        self.assertIsNone(records[0]["closed_at"])
        self.assertIsNone(records[0]["exit_price"])

    def test_safe_exit_is_closed(self) -> None:
        events = [
            SignalEvent(kind="entry", epoch=1_000, stage="IN_TRADE", side=-1, entry=1.1, stop=1.11, target=1.07, reason="LIMIT FILL"),
            SignalEvent(kind="exit", epoch=2_000, stage="CHOCH", side=-1, reason="SAFE", raw_r=1.0, sized_r=0.75, exit_price=1.09),
        ]
        records = signals_from_events("frxEURUSD", events)
        self.assertEqual(records[0]["status"], "CLOSED")
        self.assertEqual(records[0]["exit_price"], 1.09)


class SignalStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = connect(":memory:")

    def tearDown(self) -> None:
        self.conn.close()

    def _record(self, **overrides: object) -> dict[str, object]:
        record: dict[str, object] = {
            "id": "frxEURUSD:1:1000",
            "symbol": "frxEURUSD",
            "side": "BUY",
            "setup": "CHoCH",
            "model": "CHoCH",
            "grade": "A",
            "entry": 1.1,
            "sl": 1.09,
            "tp": 1.15,
            "rr": 2.0,
            "risk": 0.02,
            "status": "TP",
            "reason": "TP",
            "opened_epoch": 1000,
            "opened_at": "2026-01-01T00:00:00+00:00",
            "closed_epoch": 2000,
            "closed_at": "2026-01-01T00:16:40+00:00",
            "exit_price": 1.15,
            "raw_r": 2.5,
            "sized_r": 1.875,
            "counter_trend": 0,
            "timeframe": "M15",
            "created_at": "2026-01-01T00:17:00+00:00",
            "updated_at": "2026-01-01T00:16:40+00:00",
            "engine_version": "test",
        }
        record.update(overrides)
        return record

    def test_replace_list_and_stats(self) -> None:
        count = replace_symbol_signals(self.conn, "frxEURUSD", [self._record()])
        self.assertEqual(count, 1)
        rows = list_signals(self.conn, "frxEURUSD")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "TP")

        stats = signal_stats(self.conn, "frxEURUSD")
        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["wins"], 1)
        self.assertEqual(stats["win_rate"], 100.0)
        self.assertEqual(stats["sized_r"], 1.88)

    def test_replay_preserves_rows_outside_window(self) -> None:
        replace_symbol_signals(self.conn, "frxEURUSD", [self._record()])
        replace_symbol_signals(self.conn, "frxEURUSD", [self._record(id="new-id")])
        rows = list_signals(self.conn, "frxEURUSD")
        self.assertEqual({row["id"] for row in rows}, {"new-id", "frxEURUSD:1:1000"})

    def test_meta_round_trip(self) -> None:
        set_meta(self.conn, "last_run", {"symbol": "frxEURUSD", "trades": 3})
        self.assertEqual(get_meta(self.conn, "last_run")["trades"], 3)
        self.assertIsNone(get_meta(self.conn, "missing"))


class ForwardOnlyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = connect(":memory:")

    def tearDown(self) -> None:
        self.conn.close()

    def _record(self, record_id: str, opened_epoch: int) -> dict[str, object]:
        return {
            "id": record_id,
            "symbol": "frxEURUSD",
            "side": "BUY",
            "setup": "CHoCH",
            "model": "CHoCH",
            "grade": "A",
            "entry": 1.1,
            "sl": 1.09,
            "tp": 1.15,
            "rr": 2.0,
            "risk": 0.02,
            "status": "TP",
            "reason": "TP",
            "opened_epoch": opened_epoch,
            "opened_at": "2026-01-01T00:00:00+00:00",
            "closed_epoch": opened_epoch + 1000,
            "closed_at": "2026-01-01T00:16:40+00:00",
            "exit_price": 1.15,
            "raw_r": 2.5,
            "sized_r": 1.875,
            "counter_trend": 0,
            "timeframe": "M15",
            "created_at": "2026-01-01T00:17:00+00:00",
            "updated_at": "2026-01-01T00:16:40+00:00",
            "engine_version": "test",
        }

    def test_first_run_stamps_cutoff_and_purges_history(self) -> None:
        replace_symbol_signals(
            self.conn,
            "frxEURUSD",
            [self._record("past", 1000), self._record("future", 4102444800)],
        )
        cutoff = _forward_only_cutoff(self.conn)
        self.assertIsNotNone(cutoff)
        self.assertGreater(int(cutoff), 1_700_000_000)
        self.assertEqual(
            get_meta(self.conn, "forward_only_started_at_epoch"), cutoff
        )
        remaining = {row["id"] for row in list_signals(self.conn, "frxEURUSD")}
        self.assertEqual(remaining, {"future"})
        self.assertEqual(_forward_only_cutoff(self.conn), cutoff)

    def test_forward_metrics_exclude_historical_trades_but_keep_open_signals(self) -> None:
        historical_loss = self._record("historical", 1000)
        historical_loss.update(status="SL", raw_r=-1.0, sized_r=-0.75)
        forward_loss = self._record("forward-loss", 3000)
        forward_loss.update(status="SL", raw_r=-1.0, sized_r=-0.75)
        open_signal = self._record("forward-open", 4000)
        open_signal.update(status="OPEN", closed_epoch=None, raw_r=None, sized_r=None)

        records = _forward_only_records(
            [historical_loss, forward_loss, open_signal], cutoff=2000
        )
        metrics = _forward_trade_metrics(records)

        self.assertEqual([record["id"] for record in records], ["forward-loss", "forward-open"])
        self.assertEqual(metrics["trades"], 1)
        self.assertEqual(metrics["wins"], 0)
        self.assertEqual(metrics["losses"], 1)
        self.assertEqual(metrics["break_evens"], 0)
        self.assertEqual(metrics["total_raw_r"], -1.0)
        self.assertEqual(metrics["total_sized_r"], -0.75)

    def test_disabled_never_purges_or_stamps(self) -> None:
        replace_symbol_signals(self.conn, "frxEURUSD", [self._record("past", 1000)])
        with patch.dict(os.environ, {"FORWARD_ONLY_SIGNALS": "0"}):
            self.assertIsNone(_forward_only_cutoff(self.conn))
        self.assertEqual(len(list_signals(self.conn, "frxEURUSD")), 1)
        self.assertIsNone(get_meta(self.conn, "forward_only_started_at_epoch"))


if __name__ == "__main__":
    unittest.main()
