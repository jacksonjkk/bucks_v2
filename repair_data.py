"""Back up SQLite, then quarantine invalid candles without rewriting timestamps."""
import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from store import DB_PATH, connect, validate_candle


def repair(path):
    path = Path(path)
    backup = path.with_name(path.name + '.backup-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    conn = connect(path)
    with sqlite3.connect(backup) as target:
        conn.backup(target)
    counts = {}
    with conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS quarantined_candles (
            symbol TEXT, timeframe TEXT, epoch INTEGER, open REAL, high REAL,
            low REAL, close REAL, reason TEXT, quarantined_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
        for row in conn.execute('SELECT * FROM candles').fetchall():
            try:
                validate_candle(row['timeframe'], dict(row))
            except (ValueError, TypeError, OverflowError) as exc:
                conn.execute('INSERT INTO quarantined_candles (symbol,timeframe,epoch,open,high,low,close,reason) VALUES (?,?,?,?,?,?,?,?)',
                             (*[row[k] for k in ('symbol','timeframe','epoch','open','high','low','close')], str(exc)))
                conn.execute('DELETE FROM candles WHERE symbol=? AND timeframe=? AND epoch=?',
                             (row['symbol'],row['timeframe'],row['epoch']))
                key = f"{row['symbol']}:{row['timeframe']}"
                counts[key] = counts.get(key,0)+1
    conn.close()
    return {'backup':str(backup), 'quarantined':counts, 'total':sum(counts.values())}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default=str(DB_PATH))
    print(json.dumps(repair(parser.parse_args().db), indent=2))
