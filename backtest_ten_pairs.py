"""Download and backtest ten forex pairs in a separate report database."""

import asyncio
import json
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from backfill_d1_seed import seed_d1
from deriv_client import DerivClient
from store import DB_PATH, connect, upsert_candles
from symbols import PAIRS

SYMBOLS = (
    'frxEURUSD', 'frxGBPUSD', 'frxUSDJPY', 'frxGBPJPY', 'frxAUDUSD',
    'frxNZDUSD', 'frxUSDCAD', 'frxUSDCHF', 'frxEURJPY', 'frxEURGBP',
)
OUTPUT = Path(__file__).resolve().parent / 'reports' / 'ten_pair_backtest'


async def fetch(conn, manifest):
    async with DerivClient(timeout=15) as client:
        live = await client.active_symbols()
        available = {s['symbol'] for s in live}
        manifest['live_forex_count'] = len(available)
        for symbol in SYMBOLS:
            item = {'symbol': symbol, 'timeframes': {}}
            manifest['pairs'].append(item)
            if symbol not in available:
                item['error'] = 'Not returned by live forex catalog'
                continue
            for tf, count, seconds in [('M15', 5000, 900), ('H1', 2000, 3600), ('D1', 365, 86400)]:
                try:
                    candles = await client.candles(symbol, tf, count)
                    aligned = [c for c in candles if int(c['epoch']) % seconds == 0]
                    if not aligned:
                        raise ValueError('No UTC-aligned closed candles returned')
                    upsert_candles(conn, symbol, tf, aligned)
                    item['timeframes'][tf] = {'saved': len(aligned), 'excluded': len(candles)-len(aligned)}
                    print(f'{symbol} {tf}: {len(aligned)} candles saved', flush=True)
                except Exception as exc:
                    item['error'] = f'{tf}: {type(exc).__name__}: {exc}'
                    break


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    manifest = {'started_at': datetime.now(timezone.utc).isoformat(), 'requested_symbols': SYMBOLS, 'pairs': [], 'status': 'fetching'}
    db = OUTPUT / 'candles.db'
    conn = connect(db)
    try:
        socket.getaddrinfo('api.derivws.com', 443)
        asyncio.run(asyncio.wait_for(fetch(conn, manifest), timeout=300))
        ready = [p for p in manifest['pairs'] if not p.get('error') and len(p['timeframes']) == 3]
        if len(ready) != len(SYMBOLS):
            raise RuntimeError(f'Only {len(ready)} of {len(SYMBOLS)} pairs fetched; see per-pair errors')
        # Reuse older seed data where available, without changing the application database.
        source = sqlite3.connect(f'{DB_PATH.resolve().as_uri()}?mode=ro', uri=True) if DB_PATH.exists() else None
        try:
            for item in ready:
                symbol = item['symbol']
                rows = source.execute("SELECT epoch,open,high,low,close FROM candles WHERE symbol=? AND timeframe='D1_SEED'", (symbol,)).fetchall() if source else []
                if rows:
                    upsert_candles(conn, symbol, 'D1_SEED', [dict(zip(('epoch','open','high','low','close'), row)) for row in rows])
                    item['seed_bars'] = len(rows)
                else:
                    try:
                        item['seed_bars'] = seed_d1(conn, symbol, PAIRS[symbol])
                    except Exception as exc:
                        item['seed_error'] = f'{type(exc).__name__}: {exc}'
                if not item.get('seed_bars'):
                    raise RuntimeError(f'{symbol}: daily seed unavailable; seeded comparison would be misleading')
        finally:
            if source:
                source.close()
        subprocess.run([sys.executable, str(Path(__file__).with_name('backtest_report.py')), '--db', str(db), '--output', str(OUTPUT)], check=True)
        manifest['status'] = 'complete'
    except Exception as exc:
        manifest['status'] = 'incomplete'
        manifest['error'] = f'{type(exc).__name__}: {exc}'
        print(manifest['error'], file=sys.stderr)
    finally:
        conn.close()
        (OUTPUT/'fetch_status.json').write_text(json.dumps(manifest, indent=2)+'\n')
    return 0 if manifest['status'] == 'complete' else 1


if __name__ == '__main__':
    raise SystemExit(main())
