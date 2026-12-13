"""Unit tests for the daily bias engine."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.candles import Candle, closes  # noqa: E402
from engine.config import EngineConfig  # noqa: E402
from engine.daily import run_daily  # noqa: E402
from engine.indicators import ema  # noqa: E402

START = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())


def _rising_daily(count: int = 260) -> list[Candle]:
    candles: list[Candle] = []
    price = 1.0
    for i in range(count):
        open_ = price
        close = open_ + 0.001
        candles.append(
            Candle(
                epoch=START + i * 86400,
                open=open_,
                high=close + 0.002,
                low=open_ - 0.002,
                close=close,
            )
        )
        price = close
    return candles


class DailyBiasTests(unittest.TestCase):
    def test_empty_input(self) -> None:
        self.assertEqual(run_daily([], EngineConfig()), [])

    def test_context_carries_ema_and_ranges(self) -> None:
        candles = _rising_daily()
        config = EngineConfig(need_poi_interact=False, use_cont=False, low_vol_min=0.0, ct_on=False)
        contexts = run_daily(candles, config)
        self.assertEqual(len(contexts), len(candles) - config.atr_len + 1)
        expected_ema = ema(closes(candles), config.ema_len)
        self.assertAlmostEqual(contexts[-1].ema, expected_ema[-1])
        self.assertEqual(contexts[-1].prev_high, candles[-1].high)
        self.assertEqual(contexts[-1].prev_low, candles[-1].low)
        self.assertAlmostEqual(contexts[-1].range_hi, max(c.high for c in candles[-config.range_lb :]))

    def test_bullish_crt_sets_long_bias(self) -> None:
        candles = _rising_daily()
        previous = candles[-2]
        # Sweep the previous low and close back above it.
        candles[-1] = Candle(
            epoch=candles[-1].epoch,
            open=previous.close,
            high=previous.low + 0.005,
            low=previous.low - 0.003,
            close=previous.low + 0.004,
        )
        config = EngineConfig(
            need_poi_interact=False,
            use_cont=False,
            trend_fallback=False,
            low_vol_min=0.0,
            ct_on=False,
        )
        context = run_daily(candles, config)[-1]
        self.assertEqual(context.dir, 1)
        self.assertEqual(context.mode, 1)

    def test_low_volatility_zeroes_direction_but_keeps_mode(self) -> None:
        candles = _rising_daily()
        previous = candles[-2]
        candles[-1] = Candle(
            epoch=candles[-1].epoch,
            open=previous.close,
            high=previous.low + 0.005,
            low=previous.low - 0.003,
            close=previous.low + 0.004,
        )
        config = EngineConfig(
            need_poi_interact=False,
            use_cont=False,
            trend_fallback=False,
            low_vol_min=10.0,
            ct_on=False,
        )
        context = run_daily(candles, config)[-1]
        self.assertEqual(context.mode, 1)
        self.assertEqual(context.dir, 0)


if __name__ == "__main__":
    unittest.main()
