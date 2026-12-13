"""Read-only per-pair outcomes over all stored signals, without list limits."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
import math
import re

from symbols import PAIRS, pair_name

NON_CLOSED = {'OPEN', 'PENDING', 'CANCELLED', 'EXPIRED'}


def date_window(start=None, end=None):
    try:
        if any(value and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) for value in (start, end)):
            raise ValueError()
        a = date.fromisoformat(start) if start else None
        b = date.fromisoformat(end) if end else None
        if a and b and a > b:
            raise ValueError()
        lower = int(datetime.combine(a, time.min, timezone.utc).timestamp()) if a else None
        upper = int(datetime.combine(b+timedelta(days=1), time.min, timezone.utc).timestamp()) if b else None
        return lower, upper
    except (ValueError, OverflowError):
        raise ValueError('Use valid YYYY-MM-DD dates; the start date must not follow the end date.') from None


def _where(start, end, symbol=None):
    lower, upper = date_window(start, end)
    clauses, values = [], []
    opened = "COALESCE(opened_epoch, CAST(strftime('%s', opened_at) AS INTEGER))"
    if lower is not None:
        clauses.append(opened+' >= ?'); values.append(lower)
    if upper is not None:
        clauses.append(opened+' < ?'); values.append(upper)
    if symbol is not None:
        clauses.append('symbol = ?'); values.append(symbol)
    return (' WHERE '+' AND '.join(clauses) if clauses else ''), values


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def summarize(rows):
    counts = dict(total=len(rows), open=0, pending=0, cancelled=0, expired=0,
                  closed=0, tp=0, sl=0, other_closed=0, wins=0, losses=0,
                  break_evens=0, unpriced_closed=0)
    closed = []
    for row in rows:
        status = row['status']
        if status in NON_CLOSED:
            counts[{'OPEN':'open', 'PENDING':'pending', 'CANCELLED':'cancelled', 'EXPIRED':'expired'}[status]] += 1
            continue
        counts['closed'] += 1
        counts['tp' if status == 'TP' else 'sl' if status == 'SL' else 'other_closed'] += 1
        value = _number(row['raw_r'])
        if value is None:
            counts['unpriced_closed'] += 1
        else:
            counts['wins' if value > .05 else 'losses' if value < -.05 else 'break_evens'] += 1
            closed.append((row, value))
    # Closed-trade equity follows exit order, even when entry order differs.
    closed.sort(key=lambda item: (item[0]['closed_epoch'] or item[0]['opened_epoch'] or 0, item[0]['id']))
    equity = peak = drawdown = positive = negative = 0.0
    for _, value in closed:
        equity += value; peak = max(peak, equity); drawdown = max(drawdown, peak-equity)
        positive += max(0, value); negative += max(0, -value)
    decisive = counts['wins']+counts['losses']
    hit_count = counts['tp']+counts['sl']
    return {**counts,
            'win_rate': round(100*counts['wins']/decisive, 1) if decisive else None,
            'tp_rate': round(100*counts['tp']/hit_count, 1) if hit_count else None,
            'raw_r': round(equity, 2) if closed else None,
            'average_r': round(equity/len(closed), 2) if closed else None,
            'profit_factor': round(positive/negative, 2) if negative else None,
            'max_drawdown_r': round(drawdown, 2) if closed else None}


def performance_payload(conn, start=None, end=None):
    where, params = _where(start, end)
    records = [dict(r) for r in conn.execute('SELECT * FROM signals'+where, params)]
    grouped = defaultdict(list)
    for row in records:
        grouped[row['symbol']].append(row)
    candles = {row['symbol']:dict(row) for row in conn.execute(
        "SELECT symbol,COUNT(*) AS count,MIN(epoch) AS first_epoch,MAX(epoch) AS last_epoch FROM candles WHERE timeframe='M15' GROUP BY symbol")}
    # Keep pairs with no signals in the selected window visible, too.
    stored = {r[0] for r in conn.execute('SELECT DISTINCT symbol FROM signals')}
    symbols = sorted(set(PAIRS) | stored | set(candles))
    now = datetime.now(timezone.utc)
    pairs = []
    for symbol in symbols:
        data = candles.get(symbol)
        latest = data['last_epoch'] if data else None
        row = {'symbol':symbol, 'pair':pair_name(symbol), **summarize(grouped[symbol]),
               'tracked':bool(data or symbol in stored), 'candle_count':data['count'] if data else 0,
               'first_candle_epoch':data['first_epoch'] if data else None, 'last_candle_epoch':latest,
               'fresh': latest is not None and -60 <= now.timestamp()-latest <= 35*60}
        pairs.append(row)
    return {'generated_at':now.isoformat(), 'start':start, 'end':end,
            'date_basis':'entry_utc', 'scope':'stored_strategy_signals',
            'summary':summarize(records), 'tracked_pairs':sum(p['tracked'] for p in pairs),
            'supported_pairs':len(PAIRS), 'pairs':pairs}


def performance_trades(conn, symbol, start=None, end=None, limit=50, offset=0):
    where, params = _where(start, end, symbol)
    total = conn.execute('SELECT COUNT(*) FROM signals'+where, params).fetchone()[0]
    rows = conn.execute('SELECT * FROM signals'+where+' ORDER BY opened_epoch DESC,id DESC LIMIT ? OFFSET ?', [*params,limit,offset]).fetchall()
    fields = ('id','symbol','side','setup','grade','entry','sl','tp','status','reason',
              'opened_epoch','opened_at','closed_epoch','closed_at','raw_r','sized_r')
    return {'symbol':symbol, 'pair':pair_name(symbol), 'total':total, 'limit':limit,
            'offset':offset, 'trades':[{key:row[key] for key in fields} for row in rows]}
