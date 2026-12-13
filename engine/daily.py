"""Daily bias, D1 POIs and D1 liquidity context.

This is a direct port of f_dailyEngine() from Buckshots SMC v6.4, without the
chart drawing. Each DailyContext stores the state produced on that D1 bar. The
M15 engine must use the *previous* DailyContext, because the Pine script returns
the daily values shifted by one closed day.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .candles import Candle, closes, highs, lows, opens
from .config import EngineConfig
from .indicators import atr, ema, highest, lowest, pivot_high, pivot_low, shift, sma
from .poi import POI, detect_pois, interact, update_pois
from .structure import Structure, update as update_structure


@dataclass(frozen=True)
class DailyContext:
    epoch: int
    dir: int
    mode: int
    p1_lo: float | None
    p1_hi: float | None
    p1_kind: int
    p1_score: int
    p2_lo: float | None
    p2_hi: float | None
    p2_kind: int
    p2_score: int
    atr: float | None
    prev_high: float | None
    prev_low: float | None
    range_hi: float | None
    range_lo: float | None
    ema: float | None
    close: float | None
    ema_slope: float | None
    shift_dir: int
    struct_trend: int
    trend_fb: int
    ct: int
    p_level: float | None
    zones: tuple[tuple[float, float, int, int, int], ...] = field(default_factory=tuple)


def _safe_div(a: float, b: float) -> float:
    return a / b if b else 0.0


def run_daily(candles: list[Candle], cfg: EngineConfig | None = None) -> list[DailyContext]:
    cfg = cfg or EngineConfig()
    if not candles:
        return []

    op = opens(candles)
    hi = highs(candles)
    lo = lows(candles)
    cl = closes(candles)
    body = [abs(cl[i] - op[i]) for i in range(len(candles))]

    ema_v = ema(cl, cfg.ema_len)
    atr_v = atr(hi, lo, cl, cfg.atr_len)
    atr_avg = sma(atr_v, 50)
    avg_body = shift(sma(body, cfg.body_lb_d), 1)

    slope: list[float] = []
    for i, value in enumerate(ema_v):
        if value is None:
            slope.append(0.0)
        else:
            base = ema_v[i - cfg.ema_slope_lb] if i >= cfg.ema_slope_lb else None
            slope.append(float(value) - float(base if base is not None else value))

    d_pv_h = pivot_high(hi, cfg.d_piv_len, cfg.d_piv_len)
    d_pv_l = pivot_low(lo, cfg.d_piv_len, cfg.d_piv_len)
    rng_hi = highest(hi, cfg.range_lb)
    rng_lo = lowest(lo, cfg.range_lb)
    mac_hi = highest(hi, cfg.macro_lb)
    mac_lo = lowest(lo, cfg.macro_lb)

    zones: list[POI] = []
    struct = Structure()

    p_dir = 0
    p_mode = 0
    p_level: float | None = None
    p_age = 0
    p_ct = False

    out: list[DailyContext] = []

    for i, candle in enumerate(candles):
        current_atr = atr_v[i]
        current_ema = ema_v[i]
        if current_atr is None or current_ema is None:
            continue

        prev_high = hi[i - 1] if i >= 1 else None
        prev_low = lo[i - 1] if i >= 1 else None
        prev_open = op[i - 1] if i >= 1 else None
        prev_close = cl[i - 1] if i >= 1 else None
        prev2_high = hi[i - 2] if i >= 2 else None
        prev2_low = lo[i - 2] if i >= 2 else None

        # D1 structure (confirmed bars only).
        update_structure(struct, d_pv_h[i], d_pv_l[i], cfg.d_piv_len, i, candle.high, candle.low, candle.close)
        ds_trend = struct.trend
        shift_dir = -1 if candle.close > current_ema and ds_trend == -1 else 1 if candle.close < current_ema and ds_trend == 1 else 0

        # D1 POIs.
        update_pois(zones, candle.close, candle.high, candle.low, prev_high, prev_low, i, cfg.max_poi_age_d)
        detect_pois(
            zones,
            candle.open,
            candle.high,
            candle.low,
            candle.close,
            prev_open,
            prev_high,
            prev_low,
            prev_close,
            prev2_high,
            prev2_low,
            avg_body[i],
            use_fvg=cfg.use_fvg_d,
            use_ob=cfg.use_ob_d,
            use_disp=cfg.use_disp_d,
            mult=cfg.disp_mult_d,
            strong=False,  # Deriv candles do not carry volume.
            bar_index=i,
        )

        r_hi = rng_hi[i]
        r_lo = rng_lo[i]
        m_hi = mac_hi[i]
        m_lo = mac_lo[i]
        eq = (r_hi + r_lo) / 2.0 if r_hi is not None and r_lo is not None else None
        mac_eq = (m_hi + m_lo) / 2.0 if m_hi is not None and m_lo is not None else None

        cur_slope = slope[i]
        warmed_up = i + 1 >= cfg.ema_len and atr_avg[i] is not None
        bull_trend = warmed_up and candle.close > current_ema and (not cfg.use_slope or cur_slope > 0)
        bear_trend = warmed_up and candle.close < current_ema and (not cfg.use_slope or cur_slope < 0)

        sweep_bull = i >= 1 and candle.low < lo[i - 1] and candle.close > lo[i - 1]
        sweep_bear = i >= 1 and candle.high > hi[i - 1] and candle.close < hi[i - 1]
        crt_bull = sweep_bull and not sweep_bear
        crt_bear = sweep_bear and not sweep_bull
        cont_bull = i >= 1 and candle.close > hi[i - 1]
        cont_bear = i >= 1 and candle.close < lo[i - 1]

        tol_i = cfg.inter_tol_atr * current_atr
        int_bull = (not cfg.need_poi_interact) or interact(
            zones, 1, candle.close, candle.high, candle.low, prev_high, prev_low, i, tol_i
        )
        int_bear = (not cfg.need_poi_interact) or interact(
            zones, -1, candle.close, candle.high, candle.low, prev_high, prev_low, i, tol_i
        )

        if p_dir != 0:
            p_age += 1
            lvl_broken = candle.close < p_level if p_dir == 1 and p_level is not None else candle.close > p_level if p_dir == -1 and p_level is not None else False
            trend_flip = (
                (candle.close >= current_ema if p_dir == 1 else candle.close <= current_ema)
                if p_ct
                else (candle.close < current_ema if p_dir == 1 else candle.close > current_ema)
            )
            if lvl_broken or trend_flip or p_age > cfg.persist_days:
                p_dir = 0
                p_mode = 0
                p_level = None
                p_ct = False

        ct_rng = candle.high - candle.low
        ct_bull_ok = (
            cfg.ct_on
            and cfg.ct_d1
            and candle.close < current_ema
            and crt_bull
            and int_bull
            and ct_rng > 0
            and (candle.close - candle.low) / ct_rng >= cfg.ct_close_str
            and (current_ema - candle.close) / current_atr >= cfg.ct_stretch_atr
        )
        ct_bear_ok = (
            cfg.ct_on
            and cfg.ct_d1
            and candle.close > current_ema
            and crt_bear
            and int_bear
            and ct_rng > 0
            and (candle.high - candle.close) / ct_rng >= cfg.ct_close_str
            and (candle.close - current_ema) / current_atr >= cfg.ct_stretch_atr
        )

        if bull_trend and crt_bull and int_bull:
            p_dir, p_mode, p_level, p_age, p_ct = 1, 1, candle.low, 0, False
        elif bear_trend and crt_bear and int_bear:
            p_dir, p_mode, p_level, p_age, p_ct = -1, 1, candle.high, 0, False
        elif cfg.use_cont and bull_trend and cont_bull and int_bull:
            p_dir, p_mode, p_level, p_age, p_ct = 1, 2, hi[i - 1], 0, False
        elif cfg.use_cont and bear_trend and cont_bear and int_bear:
            p_dir, p_mode, p_level, p_age, p_ct = -1, 2, lo[i - 1], 0, False
        elif ct_bull_ok:
            p_dir, p_mode, p_level, p_age, p_ct = 1, 1, candle.low, 0, True
        elif ct_bear_ok:
            p_dir, p_mode, p_level, p_age, p_ct = -1, 1, candle.high, 0, True

        direction = p_dir
        mode = p_mode
        ct_now = p_ct and p_dir != 0
        ct_i = 1 if ct_now else 0
        if direction == 0 and cfg.use_pullback:
            if bull_trend and (not cfg.require_counter or candle.close < candle.open):
                direction, mode = 1, 3
            elif bear_trend and (not cfg.require_counter or candle.close > candle.open):
                direction, mode = -1, 3

        trend_fb = 0
        if direction == 0 and cfg.trend_fallback:
            if candle.close > current_ema and ds_trend == 1:
                direction, mode, trend_fb = 1, 3, 1
            elif candle.close < current_ema and ds_trend == -1:
                direction, mode, trend_fb = -1, 3, 1

        min_score = cfg.ct_min_score_d if ct_now else cfg.min_score_crt if mode == 1 else cfg.min_score_cont if mode == 2 else cfg.min_score_pb
        max_dist = cfg.dist_crt if mode == 1 else cfg.dist_cont if mode == 2 else cfg.dist_pb

        b1_lo = b1_hi = None
        b1_kind = b1_score = 0
        b1_dist = 1.0e10
        b2_lo = b2_hi = None
        b2_kind = b2_score = 0
        b2_dist = 1.0e10

        if direction != 0 and zones and eq is not None and mac_eq is not None and current_atr > 0:
            for p in reversed(zones):
                if p.dir != direction:
                    continue
                if (p.kind == 2 and not cfg.use_ifvg_d) or (p.kind == 4 and not cfg.use_breaker_d):
                    continue
                if p.tch > cfg.max_touch_d:
                    continue
                mid = (p.lo + p.hi) / 2.0
                side_ok = p.lo <= candle.close if direction == 1 else p.hi >= candle.close
                dist_atr = (
                    max(0.0, candle.close - p.hi) if direction == 1 else max(0.0, p.lo - candle.close)
                ) / current_atr
                if not side_ok or dist_atr > max_dist:
                    continue

                cand_eq = (candle.high + candle.low) / 2.0
                in_candle = p.hi >= candle.low and p.lo <= candle.high
                eq_ok = (
                    mid <= cand_eq if direction == 1 else mid >= cand_eq
                ) if mode == 2 else (mid <= eq if direction == 1 else mid >= eq)
                if mode == 2 and not in_candle:
                    continue
                mac_ok = mid <= mac_eq if direction == 1 else mid >= mac_eq
                if cfg.strict_pd and not eq_ok:
                    continue

                score = 0
                score += 2 if (eq_ok and not cfg.strict_pd) else 0
                score += 2 if p.kind == 1 else 3 if p.kind == 2 else 2 if p.kind == 3 else 3 if p.kind == 4 else 1
                score += 1 if p.strong else 0
                score += 1 if i - p.idx <= 10 else 0
                score += 1 if dist_atr <= 1.0 else 0
                score += 1 if mac_ok else 0
                score += 1 if p.tch <= 1 else 0
                if mode != 3 and p_level is not None and abs(mid - p_level) <= current_atr:
                    score += 1
                if cfg.cot_bias == "Bullish":
                    score += 1 if direction == 1 else -1
                elif cfg.cot_bias == "Bearish":
                    score += 1 if direction == -1 else -1

                if score >= min_score:
                    z_lo, z_hi = p.lo, p.hi
                    if cfg.refine_zones and (p.hi - p.lo) > cfg.max_zone_atr * current_atr:
                        if direction == 1:
                            z_hi = mid
                        else:
                            z_lo = mid
                    if score > b1_score or (score == b1_score and dist_atr < b1_dist):
                        b2_lo, b2_hi, b2_kind, b2_score, b2_dist = b1_lo, b1_hi, b1_kind, b1_score, b1_dist
                        b1_lo, b1_hi, b1_kind, b1_score, b1_dist = z_lo, z_hi, p.kind, score, dist_atr
                    elif score > b2_score or (score == b2_score and dist_atr < b2_dist):
                        b2_lo, b2_hi, b2_kind, b2_score, b2_dist = z_lo, z_hi, p.kind, score, dist_atr

        low_vol = cfg.low_vol_min > 0 and atr_avg[i] is not None and current_atr < float(atr_avg[i]) * cfg.low_vol_min
        shift_pause = cfg.pause_shift and shift_dir != 0
        out_dir = 0 if low_vol or shift_pause else direction

        zone_snapshot = tuple(
            (p.lo, p.hi, p.dir, p.kind, p.tch)
            for p in reversed(zones)
            if p.tch <= cfg.max_touch_d
        )[:20]

        out.append(
            DailyContext(
                epoch=candle.epoch,
                dir=out_dir,
                mode=mode,
                p1_lo=b1_lo,
                p1_hi=b1_hi,
                p1_kind=b1_kind,
                p1_score=b1_score,
                p2_lo=b2_lo,
                p2_hi=b2_hi,
                p2_kind=b2_kind,
                p2_score=b2_score,
                atr=current_atr,
                prev_high=candle.high,
                prev_low=candle.low,
                range_hi=r_hi,
                range_lo=r_lo,
                ema=current_ema,
                close=candle.close,
                ema_slope=cur_slope,
                shift_dir=shift_dir,
                struct_trend=ds_trend,
                trend_fb=trend_fb,
                ct=ct_i,
                p_level=p_level,
                zones=zone_snapshot,
            )
        )

    return out
