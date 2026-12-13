"""Replay stored, UTC-aligned candles and save an auditable preliminary report."""

import argparse
import csv
import json
import sqlite3
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from engine.candles import load_candles, merge_candles
from engine.config import EngineConfig
from engine.shadow import IN_TRADE, PENDING, ShadowEngine
from store import DB_PATH


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DB_PATH)
    parser.add_argument('--output', type=Path, default=Path('reports/historical_backtest'))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(f'{args.db.resolve().as_uri()}?mode=ro', uri=True)
    symbols = [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM candles WHERE timeframe='M15' ORDER BY symbol")]
    cfg = EngineConfig()
    report = {
        'created_at': datetime.now(timezone.utc).isoformat(),
        'configuration': asdict(cfg),
        'limitations': [
            'Preliminary Python-engine replay; not validated against TradingView.',
            'Spread, commission and slippage are excluded (cost_price=0).',
            'Only UTC-grid-aligned primary candles are retained; irregular bars are excluded, not repaired.',
            'Missing candles are not synthesized. Weekend and other gaps are listed together.',
            'Seeded run uses older Yahoo D1 history; unseeded run is a sensitivity check.',
            'No separate out-of-sample period; sample size may be very small.',
            'Drawdown uses closed-trade sized R, not intratrade or account-percentage drawdown.',
            'Engine classifies wins above +0.05R, losses below -0.05R, otherwise break-even.',
        ],
        'runs': [],
    }
    for symbol in symbols:
        series, quality = {}, {}
        for tf, seconds in [('M15', 900), ('H1', 3600), ('D1', 86400)]:
            original = load_candles(conn, symbol, tf)
            bars = [c for c in original if c.epoch % seconds == 0]
            series[tf] = bars
            quality[tf] = {
                'stored': len(original), 'retained': len(bars),
                'excluded_irregular': len(original) - len(bars),
                'start': iso(bars[0].epoch) if bars else None,
                'end': iso(bars[-1].epoch) if bars else None,
                'gaps': [{'after': iso(a.epoch), 'before': iso(b.epoch), 'missing_intervals': (b.epoch-a.epoch)//seconds-1}
                         for a,b in zip(bars,bars[1:]) if b.epoch-a.epoch > seconds],
            }
        if not all(series.values()):
            report['runs'].append({'symbol': symbol, 'skipped': 'Missing aligned timeframe', 'data_quality': quality})
            continue
        seed = [c for c in load_candles(conn, symbol, 'D1_SEED') if c.epoch < series['D1'][0].epoch]
        for use_seed in (True, False):
            label = 'seeded' if use_seed else 'unseeded'
            d1 = merge_candles(seed, series['D1']) if use_seed else series['D1']
            result = ShadowEngine(cfg).run(series['M15'], d1, series['H1'])
            exits = [e for e in result.events if e.kind == 'exit']
            assert len(exits) == result.trades == result.wins + result.losses + result.break_evens
            equity = peak = drawdown = 0.0
            positive = negative = 0.0
            for event in exits:
                equity += event.sized_r
                peak = max(peak, equity)
                drawdown = max(drawdown, peak-equity)
                positive += max(0, event.raw_r)
                negative += max(0, -event.raw_r)
            assert abs(equity-result.total_sized_r) < 1e-8
            run = {
                'symbol': symbol, 'variant': label, 'data_quality': quality,
                'seed_bars': len(seed) if use_seed else 0,
                'completed_trades': result.trades, 'wins': result.wins,
                'losses': result.losses, 'break_evens': result.break_evens,
                'win_rate_pct': 100*result.wins/result.trades if result.trades else None,
                'raw_r': result.total_raw_r, 'sized_r': result.total_sized_r,
                'average_raw_r': result.total_raw_r/result.trades if result.trades else None,
                'profit_factor': positive/negative if negative else None,
                'max_closed_trade_drawdown_sized_r': drawdown,
                'open_trade_at_end': result.final_stage == IN_TRADE,
                'pending_setup_at_end': result.final_stage == PENDING,
                'event_counts': dict(Counter(e.kind for e in result.events)),
                'rejections': result.rejections,
            }
            report['runs'].append(run)
            rows = [asdict(e) for e in result.events]
            (args.output/f'{symbol}_{label}_events.json').write_text(json.dumps(rows, indent=2)+'\n')
            if rows:
                with (args.output/f'{symbol}_{label}_events.csv').open('w', newline='') as handle:
                    writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
            print(json.dumps({k:v for k,v in run.items() if k not in ('data_quality','rejections')}), flush=True)
    conn.close()
    (args.output/'summary.json').write_text(json.dumps(report, indent=2)+'\n')
    lines = ['# Preliminary historical backtest', '', *[f'- {s}' for s in report['limitations']], '',
             '| Pair | Variant | Closed | Wins | Losses | BE | Win rate | Raw R | Sized R | Max DD (sized R) |',
             '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in report['runs']:
        if 'skipped' in r:
            continue
        rate = f"{r['win_rate_pct']:.1f}%" if r['win_rate_pct'] is not None else 'N/A'
        lines.append(f"| {r['symbol']} | {r['variant']} | {r['completed_trades']} | {r['wins']} | {r['losses']} | {r['break_evens']} | {rate} | {r['raw_r']:.2f} | {r['sized_r']:.2f} | {r['max_closed_trade_drawdown_sized_r']:.2f} |")
    lines.extend(['', '## Combined counts (each variant counted separately)', ''])
    for variant in ('seeded', 'unseeded'):
        runs = [r for r in report['runs'] if r.get('variant') == variant]
        closed = sum(r['completed_trades'] for r in runs)
        wins = sum(r['wins'] for r in runs)
        losses = sum(r['losses'] for r in runs)
        be = sum(r['break_evens'] for r in runs)
        rate = f'{100*wins/closed:.1f}%' if closed else 'N/A'
        total = sum(r['raw_r'] for r in runs)
        lines.append(f'- {variant}: {closed} completed trades, {wins} wins, {losses} losses, {be} break-even; win rate {rate}; total raw R {total:+.2f}.')
    lines.extend(['', '## Data coverage', ''])
    for r in report['runs']:
        if r.get('variant') != 'seeded':
            continue
        lines.append(f"### {r['symbol']}")
        lines.append('')
        for tf,q in r['data_quality'].items():
            lines.append(f"- {tf}: {q['start']} to {q['end']}; {q['retained']} retained, {q['excluded_irregular']} irregular rows excluded, {len(q['gaps'])} gaps.")
        lines.append('')
    (args.output/'report.md').write_text('\n'.join(lines)+'\n')


if __name__ == '__main__':
    main()
