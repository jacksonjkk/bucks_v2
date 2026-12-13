"""Outcome counts, returns, date cohorts and pagination must agree."""
import unittest
from datetime import datetime, timezone

from performance import date_window, performance_payload, performance_trades, summarize
from store import connect, replace_symbol_signals, upsert_candles


def epoch(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp())


def signal(identity, status, value, hour=9, closed_hour=None, symbol='frxEURUSD'):
    opened = epoch(f'2026-11-10T{hour:02d}:00:00')
    closed = epoch(f'2026-11-10T{closed_hour:02d}:00:00') if closed_hour is not None else None
    return dict(id=identity, symbol=symbol, side='BUY', status=status, raw_r=value, sized_r=value,
                opened_epoch=opened, opened_at=datetime.fromtimestamp(opened,timezone.utc).isoformat(),
                closed_epoch=closed, closed_at=datetime.fromtimestamp(closed,timezone.utc).isoformat() if closed else None,
                entry=1.1, tp=1.12, sl=1.09, created_at='2026-11-10T00:00:00Z', counter_trend=0, timeframe='M15')


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(':memory:')
        rows = [signal('tp','TP',2,9,10), signal('sl','SL',-1,10,11),
                signal('time','CLOSED',.2,11,12), signal('be','BE',0,12,13),
                signal('partial','SL',.25,13,14), signal('open','OPEN',99,14)]
        replace_symbol_signals(self.conn,'frxEURUSD',rows)
        replace_symbol_signals(self.conn,'frxGBPUSD',[
            signal('unpriced','TP',None,9,10,symbol='frxGBPUSD'),
            signal('pending','PENDING',None,symbol='frxGBPUSD'),
            signal('cancel','CANCELLED',None,symbol='frxGBPUSD'),
            signal('expired','EXPIRED',None,symbol='frxGBPUSD'),
        ])
        upsert_candles(self.conn,'frxEURUSD','M15',[dict(epoch=epoch('2026-11-10T14:00:00'),open=1,high=2,low=.5,close=1)])

    def tearDown(self):
        self.conn.close()

    def test_hits_are_distinct_from_r_wins_and_non_trade_states(self):
        payload = performance_payload(self.conn)
        row = next(p for p in payload['pairs'] if p['symbol']=='frxEURUSD')
        self.assertEqual((row['tp'],row['sl'],row['other_closed'],row['closed'],row['open']), (1,2,2,5,1))
        self.assertEqual((row['wins'],row['losses'],row['break_evens']), (3,1,1))
        self.assertEqual(row['win_rate'],75)
        self.assertEqual(row['raw_r'],1.45)
        summary = payload['summary']
        self.assertEqual((summary['closed'],summary['pending'],summary['cancelled'],summary['expired']), (6,1,1,1))
        self.assertEqual(summary['unpriced_closed'],1)
        self.assertEqual(summary['raw_r'],1.45)

    def test_unsynced_and_zero_signal_pairs_are_preserved(self):
        payload = performance_payload(self.conn,'2026-11-11','2026-11-11')
        self.assertEqual(len(payload['pairs']),25)
        eur = next(p for p in payload['pairs'] if p['symbol']=='frxEURUSD')
        self.assertTrue(eur['tracked'])
        self.assertEqual(eur['total'],0)
        self.assertIsNone(eur['win_rate'])
        self.assertIsNone(eur['raw_r'])
        aud = next(p for p in payload['pairs'] if p['symbol']=='frxAUDUSD')
        self.assertFalse(aud['tracked'])

    def test_entry_dates_are_inclusive_utc_and_exits_can_be_later(self):
        # replace_symbol_signals is append-only (preserves journal history);
        # clear the symbol first so this scenario starts from an empty cohort.
        self.conn.execute("DELETE FROM signals WHERE symbol='frxEURUSD'"); self.conn.commit()
        late = signal('late','TP',2)
        late['opened_epoch'] = epoch('2026-11-10T23:59:59')
        late['closed_epoch'] = epoch('2026-11-12T12:00:00')
        next_day = signal('next','SL',-1)
        next_day['opened_epoch'] = epoch('2026-11-11T00:00:00')
        replace_symbol_signals(self.conn,'frxEURUSD',[late,next_day])
        row = performance_payload(self.conn,'2026-11-10','2026-11-10')['summary']
        self.assertEqual((row['tp'],row['sl'],row['raw_r']), (2,0,2))  # Includes the separate unpriced GBP TP.

    def test_drawdown_follows_exit_order(self):
        rows = [signal('a','TP',4,9,12),signal('b','SL',-2,10,11),signal('c','SL',-3,11,13)]
        self.assertEqual(summarize(rows)['max_drawdown_r'],3)

    def test_counts_are_not_capped_at_signal_list_limit(self):
        self.conn.execute("DELETE FROM signals WHERE symbol='frxEURUSD'"); self.conn.commit()
        replace_symbol_signals(self.conn,'frxEURUSD',[signal(str(i),'TP',2,9,10) for i in range(1201)])
        row = next(p for p in performance_payload(self.conn)['pairs'] if p['symbol']=='frxEURUSD')
        self.assertEqual(row['tp'],1201)
        self.assertEqual(row['raw_r'],2402)

    def test_details_paginate_the_same_filtered_cohort(self):
        details = performance_trades(self.conn,'frxEURUSD','2026-11-10','2026-11-10',2,2)
        self.assertEqual(details['total'],6)
        self.assertEqual(len(details['trades']),2)
        self.assertEqual([t['id'] for t in details['trades']], ['be','time'])
        self.assertEqual(performance_trades(self.conn,"' OR 1=1 --")['total'],0)

    def test_legacy_opened_at_is_used_for_date_filter(self):
        self.conn.execute("DELETE FROM signals WHERE symbol='frxEURUSD'"); self.conn.commit()
        row = signal('legacy','TP',2,9,10)
        row['opened_epoch'] = None
        replace_symbol_signals(self.conn,'frxEURUSD',[row])
        details = performance_trades(self.conn,'frxEURUSD','2026-11-10','2026-11-10')
        self.assertEqual(details['total'],1)

    def test_invalid_dates_are_rejected(self):
        for start,end in [('2026-11-12','2026-11-10'),('2026-02-30',None),('20261110',None),(None,'9999-12-31')]:
            with self.assertRaises(ValueError): date_window(start,end)

    def test_admin_routes_exist_and_validate_bad_dates(self):
        import app
        from fastapi import HTTPException
        paths = {r.path for r in app.app.routes}
        self.assertTrue({'/performance','/api/performance','/api/performance/trades'} <= paths)
        self.assertEqual(app.performance(conn=self.conn)['summary']['tp'],2)
        with self.assertRaises(HTTPException) as caught:
            app.performance('bad-date',None,self.conn)
        self.assertEqual(caught.exception.status_code,400)


if __name__ == '__main__':
    unittest.main()
