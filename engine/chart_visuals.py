"""Pine drawing adapter. CHoCH RR positions are illustrations, not strategy trades."""

from dataclasses import asdict

from .shadow import ShadowEngine, _lq_name
from .weekly import week_start

KINDS = {1: 'FVG', 2: 'IFVG', 3: 'OB', 4: 'BREAKER', 5: 'DISP', 6: 'CHoCH LEVEL'}
MODES = {0: 'NONE', 1: 'CRT', 2: 'CONTINUATION', 3: 'PULLBACK', 4: 'CHoCH', 5: 'MOMENTUM'}


def build_visuals(m15, d1, h1, symbol, first, last, cfg):
    engine = ShadowEngine(cfg, capture_visuals=True)
    result = engine.run(m15, d1, h1)
    bars = engine.visual_bars
    if not bars:
        return None
    marks, areas, previews, plans = [], [], [], []
    diagnostics, live_diagnostics = {'with': [0,0,0,0], 'against': [0,0,0,0], 'quality': [[0,0,0,0] for _ in range(4)]}, []
    mode_results = {m: {'count': 0, 'raw_r': 0} for m in ('CRT', 'CONT', 'PB', 'MOMO', 'CH', 'CT')}
    event_bars = {b['epoch']: b for b in bars}
    active = None
    setup = None
    def mark(epoch, side, text, kind='event', price=None):
        if first <= epoch <= last:
            b = event_bars[epoch]
            marks.append({'epoch': epoch, 'side': side, 'text': text, 'kind': kind, 'price': price,
                          'anchor': b['low'] if side > 0 else b['high']})

    # Preserve selected-area lifetimes rather than projecting today's zones backwards.
    for key, name in [('zone', 'D1'), ('fallback', 'FALLBACK'), ('selected_m15', 'M15 SELECTED')]:
        current = None
        for b in bars:
            value = b[key]
            side = b['trade_side'] if key == 'selected_m15' else b['side']
            identity = (tuple(value), side, b['mode'], b['counter_trend']) if side and value and value[0] is not None and value[1] is not None else None
            if current and identity == current['_key']:
                current['end'] = b['epoch']
            else:
                current = None
                if identity:
                    kind = KINDS.get(value[2], '') if len(value) > 2 else ''
                    current = {'_key': identity, 'start': b['epoch'], 'end': b['epoch'],
                               'bottom': value[0], 'top': value[1], 'direction': side,
                               'label': f"{name} {'BUY' if side == 1 else 'SELL' if side == -1 else ''} AREA | {kind} | {MODES.get(b['mode'], '')}" + (f' {value[3]}' if len(value) > 3 else ''),
                               'fallback': key == 'fallback'}
                    areas.append(current)
    areas = [{k:v for k,v in a.items() if k != '_key'} for a in areas if a['end'] >= first][-100:]

    # Separate 1:2 positions have Pine's session/CT-shift gates, but not the
    # strategy's other filters. Never include them in strategy win rate.
    tick = .001 if 'JPY' in symbol else .00001
    previous = None
    for bar_index, b in enumerate(bars):
        if previous and b['safe_shown'] and not previous['safe_shown']:
            mark(b['epoch'], b['trade_side'], f'SAFE EXIT 1:{cfg.safe_exit_r:g}', 'safe', b['safe_level'])
        if previous and b['partial_done'] and not previous['partial_done']:
            mark(b['epoch'], b['trade_side'], f'PARTIAL +{cfg.partial_r:g}R', 'partial', b['close'])
        previous = b
        for d in list(live_diagnostics):
            side = d['side']
            stop = b['low'] <= d['stop'] if side == 1 else b['high'] >= d['stop']
            hit = b['high'] >= d['entry'] + side*cfg.ch_inst_r*d['risk'] if side == 1 else b['low'] <= d['entry'] + side*cfg.ch_inst_r*d['risk']
            outcome = 2 if stop else 1 if hit else 3 if bar_index-d['index'] >= cfg.diag_b else 0
            if outcome:
                diagnostics['with' if d['with'] else 'against'][outcome] += 1
                if d['with']:
                    diagnostics['quality'][d['quality']][outcome] += 1
                live_diagnostics.remove(d)
        for p in previews:
            if p['status'] != 'OPEN':
                continue
            p['end'] = b['epoch']
            stop = b['low'] <= p['sl'] if p['side'] == 'BUY' else b['high'] >= p['sl']
            target = b['high'] >= p['tp'] if p['side'] == 'BUY' else b['low'] <= p['tp']
            if stop or target:
                p['status'] = 'SL' if stop else 'TP'
                p['raw_r'] = -1 if stop else 2
        ev = b['m15_event']
        if abs(ev) == 2:
            side = 1 if ev > 0 else -1
            atr = b['preview_atr'] or 0
            leg = b['leg_low'] if side == 1 else b['leg_high']
            risk = max(side * (b['close']-leg) + cfg.buffer_atr*atr if leg is not None else 0,
                       cfg.min_stop_atr*atr, tick*2)
            counter_trend = b['daily_ema'] is not None and b['daily_close'] is not None and side*(b['daily_close']-b['daily_ema']) < 0
            shift_ok = not (counter_trend and cfg.ct_need_shift) or b['h1_trend'] == side
            if b['session_ok'] and shift_ok:
                previews.append({'start': b['epoch'], 'end': b['epoch'], 'entry': b['close'],
                                 'sl': b['close']-side*risk, 'tp': b['close']+side*2*risk,
                                 'side': 'BUY' if side == 1 else 'SELL', 'rr': 2, 'status': 'OPEN',
                                 'raw_r': None, 'preview': True, 'counter_trend': counter_trend,
                                 'setup': 'CHoCH position', 'grade': ''})
            diag_risk = side*(b['close']-leg) if leg is not None else 0
            if diag_risk > 0:
                with_trend = b['daily_ema'] is not None and b['daily_close'] is not None and side*(b['daily_close']-b['daily_ema']) > 0 and b['h1_trend'] == side
                diagnostics['with' if with_trend else 'against'][0] += 1
                if with_trend:
                    diagnostics['quality'][b['quality']][0] += 1
                live_diagnostics.append({'side': side, 'entry': b['close'], 'stop': leg, 'risk': diag_risk,
                                         'with': with_trend, 'quality': b['quality'], 'index': bar_index})
        for side, flag, kind, level in [(1, b['sweep_bull'], b['bull_kind'], b['bull_level']),
                                        (-1, b['sweep_bear'], b['bear_kind'], b['bear_level'])]:
            if flag:
                mark(b['epoch'], side, _lq_name(kind, side)+' SWEPT', 'turtle' if kind == 5 else 'sweep', level)
        if b['h1_event'] and cfg.struct_mode != 'Off' and (abs(b['h1_event']) == 2 or cfg.struct_mode == 'BOS + CHoCH'):
            evh = b['h1_event']
            mark(b['epoch'], 1 if evh > 0 else -1, 'H1 '+('CHoCH' if abs(evh) == 2 else 'BOS'), 'structure')

    for event_index, event in enumerate(result.events):
        b = event_bars[event.epoch]
        event_context = engine.visual_event_context[event_index]
        side = event.side or event_context['side']
        if event.kind in ('setup', 'entry'):
            if event.kind == 'entry' and setup:
                setup.update(entry=event.entry, sl=event.stop, tp=event.target, rr=event.rr,
                             status='OPEN', fill_epoch=event.epoch)
                active = setup
                setup = None
                continue
            p = {'start': event.epoch, 'end': last, 'entry': event.entry, 'sl': event.stop,
                 'tp': event.target, 'side': event.direction, 'rr': event.rr, 'setup': event.model,
                 'grade': event.grade, 'status': 'PENDING' if event.kind == 'setup' else 'OPEN',
                 'points': event_context['points'], 'risk_multiplier': event_context['risk_multiplier'],
                 'raw_r': None, 'counter_trend': event.counter_trend}
            plans.append(p)
            if event.kind == 'setup':
                setup = p
            else:
                active = p
        elif event.kind == 'cancel' and setup:
            setup.update(end=event.epoch, status='CANCELLED')
            setup = None
        elif event.kind == 'exit' and active:
            active.update(end=event.epoch, status=event.reason, raw_r=event.raw_r)
            mark(event.epoch, side, f'{event.reason} {event.raw_r:+.2f}R', 'exit', event.exit_price)
            active = None
        elif event.kind in ('touch', 'cisd', 'runaway', 'invalid'):
            mark(event.epoch, side, event.reason, event.kind, event_context['run_open'] if event.kind == 'cisd' else None)

    latest = bars[-1]
    daily = engine.d_ctx
    live_zones = [{'top': p.hi, 'bottom': p.lo, 'direction': p.dir, 'type': p.kind,
                   'start': m15[max(0, p.idx-2)].epoch, 'label': f"M15 {KINDS[p.kind]} {'BUY' if p.dir == 1 else 'SELL'}"}
                  for p in reversed(engine.m_zones)][:8]
    d1_zones = [{'top': hi, 'bottom': lo, 'direction': side, 'type': kind,
                 'label': f"D1 {KINDS[kind]} {'BUY' if side == 1 else 'SELL'}", 'touches': touches}
                for lo,hi,side,kind,touches in daily.zones][:8] if daily else []
    sweep_candidates = [(bar, side, kind) for bar,side,kind in
                        [(engine.lq_up_bar, 1, engine.lq_up_kind), (engine.lq_dn_bar, -1, engine.lq_dn_kind)] if bar is not None]
    last_sweep = max(sweep_candidates, key=lambda s:s[0]) if sweep_candidates else None
    liquidity_text = f"{_lq_name(last_sweep[2], last_sweep[1])} swept ({'bull' if last_sweep[1] > 0 else 'bear'}) {engine.i-last_sweep[0]} bars ago" if last_sweep else 'none yet'
    win_r = sum(e.raw_r for e in result.events if e.kind == 'exit' and e.raw_r > .05)
    loss_r = sum(e.raw_r for e in result.events if e.kind == 'exit' and e.raw_r < -.05)
    profit_factor_text = f' | PF {win_r/-loss_r:.1f}' if loss_r < 0 else ''
    def trend(direction, shifting=False):
        return ('UP' if direction > 0 else 'DN' if direction < 0 else 'FLAT') + ('-CH' if shifting else '')
    dashboard = [
        ['BUCKSHOTS 6.4', symbol.removeprefix('frx')], ['Stage', engine.stage],
        ['Bias', ('LONG' if engine.s_dir == 1 else 'SHORT' if engine.s_dir == -1 else 'NONE')+' | '+('CT-' if engine.s_ct else '')+('TREND' if engine.s_mode == 3 and engine.s_trend_fb == 1 else MODES[engine.s_mode])],
        ['D1/H1/M15', ' / '.join([trend(latest['d1_trend'], latest['d1_shift'] != 0), trend(latest['h1_trend'], latest['h1_shifting']), trend(latest['m15_trend'], latest['m15_shifting'])])],
        ['Sess/setups', f"{latest['session']} | {engine.setups_today}/{cfg.max_setups} | wkL {engine.week_losses}/{cfg.week_loss_lim}"],
        ['Result', f'{result.trades}T {result.wins}/{result.losses}/{result.break_evens} | {result.total_raw_r:+.2f}R{profit_factor_text}'],
        ['Liquidity', liquidity_text],
        ['Attempts', f'{engine.attempts_today}/{cfg.max_attempts}'],
        ['Last note', engine.invalid_reason or '—'],
    ]
    if engine.stage in ('PENDING', 'IN_TRADE'):
        dashboard.extend([['Entry / SL', f'{engine.entry} / {engine.cur_sl}'], ['Target', str(engine.tp)]])
    week_exits = [asdict(e) for e in result.events if e.kind == 'exit' and week_start(e.epoch) == week_start(last)]
    for event in result.events:
        if event.kind == 'exit':
            mode = ('CRT', 'CONT', 'PB', 'MOMO', 'CH', 'CT')[event_bars[event.epoch]['trade_mode']]
            mode_results[mode]['count'] += 1
            mode_results[mode]['raw_r'] += event.raw_r or 0
    for row in week_exits:
        row['model'] = ('CRT', 'CONT', 'PB', 'MOMO', 'CH', 'CT')[event_bars[row['epoch']]['trade_mode']]
    dashboard_full = [
        ['D1 zone', f'{engine.cur_lo} – {engine.cur_hi}' if engine.cur_lo is not None else '—'],
        ['Win rate / avg R', f'{100*result.wins/result.trades:.1f}% / {result.total_raw_r/result.trades:.2f}R' if result.trades else '—'],
        ['Sized R', f'{result.total_sized_r:+.2f}R'],
    ]
    dashboard_full.extend([mode, f"{row['count']}T | {row['raw_r']:+.2f}R"] for mode,row in mode_results.items())
    for name, counts in [('CH with trend', diagnostics['with']), ('CH against', diagnostics['against']),
                          *[(f'WT quality {i}/3', q) for i,q in enumerate(diagnostics['quality'])]]:
        dashboard_full.append([name, f'{counts[0]}n TP {counts[1]} SL {counts[2]} TO {counts[3]}'])
    dashboard_full.extend([reason, str(count)] for reason,count in sorted(result.rejections.items()))
    level_names = ['PDH', 'PDL', 'PWH', 'PWL', 'Asia high', 'Asia low']
    levels = [{'label': label, 'points': [{'epoch': b['epoch'], 'price': b['levels'][i]} for b in bars if b['epoch'] >= first]}
              for i,label in enumerate(level_names)]
    return {'zones': d1_zones+live_zones, 'areas': areas, 'plans': [p for p in plans if p['end'] >= first],
            'previews': [p for p in previews if p['end'] >= first][-60:], 'annotations': marks,
            'levels': levels, 'dashboard': dashboard, 'week': week_exits[-5:],
            'dashboard_full': dashboard_full, 'diagnostics': diagnostics, 'mode_results': mode_results,
            'week_total_r': sum(e['raw_r'] or 0 for e in week_exits), 'week_count': len(week_exits),
            'rejections': result.rejections, 'configuration': asdict(cfg),
            'last': latest, 'safe_level': engine.safe_lvl if engine.stage in ('PENDING', 'IN_TRADE') else None}
