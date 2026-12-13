"""Drawing capture must leave strategy results unchanged."""

import math
import unittest
from dataclasses import asdict
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from chart_service import chart_payload
from engine.candles import Candle
from engine.chart_visuals import build_visuals
from engine.config import EngineConfig
from engine.shadow import ShadowEngine
from store import connect, upsert_candles


class VisualTraceTests(unittest.TestCase):
    def setUp(self):
        self.start = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
        def series(start, step, count, swing):
            out = []
            for i in range(count):
                close = 1.1 + math.sin(i*.22)*swing + math.sin(i*.041)*swing*.6
                out.append(Candle(start+i*step, close-.0001, close+.0004, close-.0004, close))
            return out
        self.d1 = series(self.start-400*86400, 86400, 410, .01)
        self.h1 = series(self.start-20*86400, 3600, 20*24+250, .003)
        self.m15 = series(self.start, 900, 600, .005)

    def test_capture_does_not_change_trades_or_counters(self):
        normal = ShadowEngine().run(self.m15, self.d1, self.h1)
        traced = ShadowEngine(capture_visuals=True)
        result = traced.run(self.m15, self.d1, self.h1)
        self.assertEqual(asdict(normal), asdict(result))
        self.assertEqual(len(traced.visual_bars), len(self.m15))
        self.assertTrue(any(abs(b['m15_event']) == 2 for b in traced.visual_bars))

    def test_preview_positions_are_independent_and_stop_first(self):
        cfg = EngineConfig(sess_mode='Off (trade anytime)', ct_need_shift=False)
        v = build_visuals(self.m15, self.d1, self.h1, 'frxEURUSD', self.start, self.m15[-1].epoch, cfg)
        self.assertTrue(v['previews'])
        self.assertTrue(all(p['preview'] for p in v['previews']))
        traced = ShadowEngine(cfg, capture_visuals=True)
        traced.run(self.m15, self.d1, self.h1)
        states = {b['epoch']: b for b in traced.visual_bars}
        for p in v['previews']:
            state = states[p['start']]
            self.assertTrue(state['session_ok'])
            if p['counter_trend'] and cfg.ct_need_shift:
                self.assertEqual(state['h1_trend'], 1 if p['side'] == 'BUY' else -1)
            side = 1 if p['side'] == 'BUY' else -1
            self.assertAlmostEqual(side*(p['tp']-p['entry']) / abs(p['entry']-p['sl']), 2)
            subsequent = [c for c in self.m15 if p['start'] < c.epoch <= p['end']]
            for c in subsequent:
                stop = c.low <= p['sl'] if side > 0 else c.high >= p['sl']
                target = c.high >= p['tp'] if side > 0 else c.low <= p['tp']
                if stop or target:
                    self.assertEqual(p['end'], c.epoch)
                    self.assertEqual(p['status'], 'SL' if stop else 'TP')
                    break

    def test_preview_session_gate_does_not_hide_structure_diagnostics(self):
        cfg = EngineConfig(use_london=False, use_new_york=False)
        v = build_visuals(self.m15, self.d1, self.h1, 'frxEURUSD', self.start, self.m15[-1].epoch, cfg)
        self.assertEqual(v['previews'], [])
        self.assertGreater(v['diagnostics']['with'][0]+v['diagnostics']['against'][0], 0)

    def test_past_visuals_do_not_change_when_future_bars_are_added(self):
        end = self.m15[349].epoch
        cfg = EngineConfig()
        full = build_visuals(self.m15, self.d1, self.h1, 'frxEURUSD', self.start, self.m15[-1].epoch, cfg)
        prefix = build_visuals(self.m15[:350], [c for c in self.d1 if c.epoch <= end],
                               [c for c in self.h1 if c.epoch+3600 <= end], 'frxEURUSD', self.start, end, cfg)
        self.assertEqual([e for e in full['annotations'] if e['epoch'] <= end], prefix['annotations'])
        for p in prefix['previews']:
            other = next(r for r in full['previews'] if r['start'] == p['start'])
            for field in ('entry', 'sl', 'tp', 'side'):
                self.assertEqual(p[field], other[field])

    def test_daily_zone_tuple_preserves_direction_kind_and_touches(self):
        conn = connect(':memory:')
        try:
            upsert_candles(conn, 'TEST', 'M15', [dict(epoch=self.start, open=1,high=2,low=.5,close=1)])
            upsert_candles(conn, 'TEST', 'D1', [dict(epoch=self.start-86400, open=1,high=2,low=.5,close=1)])
            daily = SimpleNamespace(epoch=self.start-86400, ema=1, dir=-1, prev_high=2, prev_low=.5,
                                    zones=((1, 1.2, -1, 4, 2),))
            with patch('chart_service.run_daily', return_value=[daily]):
                p = chart_payload(conn, 'TEST')
            zone = p['context']['d1_pois'][0]
            self.assertEqual((zone['direction'], zone['type'], zone['touches']), (-1, 4, 2))
            self.assertNotIn('score', zone)
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()
