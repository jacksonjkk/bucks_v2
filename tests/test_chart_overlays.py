"""Chart context must respect closed daily bars and historical cutoffs."""

import unittest
from datetime import datetime, timezone

from chart_service import _structure_events, chart_payload
from engine.candles import Candle
from store import connect, replace_symbol_signals, upsert_candles


class ChartOverlayTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(':memory:')
        self.start = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
        # 300 pre-start D1 bars so ATR/EMA warm-ups are complete; prices are
        # keyed to the day offset from self.start (day 6 high == 1.106).
        upsert_candles(self.conn, 'TEST', 'D1', [
            {'epoch': self.start+i*86400, 'open': 1+i*.001, 'high': 1.1+i*.001,
             'low': .9+i*.001, 'close': 1.01+i*.001} for i in range(-300, 8)
        ])
        upsert_candles(self.conn, 'TEST', 'M15', [
            {'epoch': self.start+i*900, 'open': 1+i*.001, 'high': 1.1+i*.001,
             'low': .9+i*.001, 'close': 1.01+i*.001} for i in range(8*96)
        ])

    def tearDown(self):
        self.conn.close()

    def test_previous_closed_daily_context_and_stable_ema_warmup(self):
        payload = chart_payload(self.conn, 'TEST', lookback=20)
        self.assertEqual(payload['context']['poi_context_epoch'], self.start+6*86400)
        self.assertEqual(payload['context']['liquidity'][0]['price'], 1.106)
        full = chart_payload(self.conn, 'TEST', lookback=800)
        self.assertEqual(payload['overlays']['ema20'], full['overlays']['ema20'][-20:])
        self.assertEqual(payload['overlays']['d1_ema'], full['overlays']['d1_ema'][-20:])

    def test_future_exit_is_hidden_in_historical_view(self):
        opened, cutoff, closed = self.start+86400, self.start+2*86400, self.start+3*86400
        replace_symbol_signals(self.conn, 'TEST', [{
            'id': 'test', 'symbol': 'TEST', 'side': 'BUY', 'status': 'TP',
            'opened_epoch': opened, 'closed_epoch': closed, 'entry': 1, 'sl': .9, 'tp': 1.2,
            'raw_r': 2, 'sized_r': 1.5, 'created_at': '2026-01-05T00:00:00Z',
            'counter_trend': 0, 'timeframe': 'M15',
        }])
        payload = chart_payload(self.conn, 'TEST', end_iso=datetime.fromtimestamp(cutoff, timezone.utc).isoformat())
        self.assertEqual(payload['markers'][0]['status'], 'OPEN')
        self.assertIsNone(payload['markers'][0]['closed_epoch'])
        self.assertIsNone(payload['markers'][0]['raw_r'])
        self.assertEqual(payload['equity']['points'], [])

    def test_structure_breaks_mark_confirmation_bars(self):
        values = [1, 2, 3, 2, 1, 2, 4, 3, 2, 0]
        candles = [Candle(i*900, v, v+.1, v-.1, v) for i,v in enumerate(values)]
        events = _structure_events(candles, length=1)
        self.assertEqual([(e['epoch'], e['label'], e['side']) for e in events],
                         [(5400, 'BOS', 'BUY'), (8100, 'CHoCH', 'SELL')])
        self.assertEqual(events[0]['start_epoch'], 1800)

    def test_h1_chart_includes_m15_trade_inside_its_last_candle(self):
        upsert_candles(self.conn, 'TEST', 'H1', [dict(epoch=self.start, open=1, high=2, low=.5, close=1)])
        replace_symbol_signals(self.conn, 'TEST', [{
            'id': 'inside-hour', 'symbol': 'TEST', 'side': 'BUY', 'status': 'TP',
            'opened_epoch': self.start+1800, 'closed_epoch': self.start+2700,
            'entry': 1, 'sl': .9, 'tp': 1.2, 'raw_r': 2, 'sized_r': 1.5,
            'created_at': '2026-01-05T00:00:00Z', 'counter_trend': 0, 'timeframe': 'M15',
        }])
        payload = chart_payload(self.conn, 'TEST', timeframe='H1')
        self.assertEqual(len(payload['markers']), 1)
        self.assertEqual(payload['markers'][0]['status'], 'TP')
        self.assertEqual(payload['equity']['sized_r'], 1.5)


if __name__ == '__main__':
    unittest.main()
