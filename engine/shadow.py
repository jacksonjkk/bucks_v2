"""Bar-by-bar shadow engine for Buckshots SMC v6.4.

This is the setup finder that sits in front of the exact entry/SL/TP builders in
``engine.execution``. It uses the previous closed D1 context and the last closed
H1 context, exactly like the Pine script's request.security(..., lookahead_on)
with [1] shifts.

The engine is intentionally side-effect free: it returns events and statistics.
No orders are placed and no alerts are sent.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .candles import Candle, closes, highs, lows, opens
from .config import EngineConfig
from .daily import DailyContext, run_daily
from .execution import build_choch_signal, build_main_signal, nearest_liquidity, protected_swing
from .h1 import H1Context, run_h1
from .indicators import atr, ema, highest, lowest, lowestbars, highestbars, pivot_high, pivot_low, shift, sma
from .models import LONG, SHORT, ChochSetup, ExecutionConfig, MainSetup, TradeSignal
from .poi import POI, detect_pois, update_pois
from .structure import Structure, update as update_structure
from .weekly import WeeklyLevels, build_weekly_levels, previous_week, week_start

WAIT_MODEL = "WAIT_MODEL"
NO_POI = "NO_POI"
WAIT_TOUCH = "WAIT_TOUCH"
RUNAWAY = "RUNAWAY"
WAIT_CISD = "WAIT_CISD"
WAIT_M15 = "WAIT_M15"
CHOCH = "CHOCH"
PENDING = "PENDING"
IN_TRADE = "IN_TRADE"
DONE = "DONE"
INVALID = "INVALID"

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class SignalEvent:
    kind: str  # setup | entry | exit | cancel | touch | cisd | runaway | invalid
    epoch: int
    stage: str
    side: int = 0
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    risk: float | None = None
    rr: float | None = None
    model: str = ""
    grade: str = ""
    counter_trend: bool = False
    reason: str = ""
    raw_r: float | None = None
    sized_r: float | None = None
    exit_price: float | None = None

    available_epoch: int | None = None

    @property
    def direction(self) -> str:
        return "BUY" if self.side == LONG else "SELL" if self.side == SHORT else "-"


@dataclass
class ShadowResult:
    events: list[SignalEvent]
    final_stage: str
    final_bias: int
    trades: int
    wins: int
    losses: int
    break_evens: int
    total_raw_r: float
    total_sized_r: float
    week_losses: int
    rejections: dict[str, int]
    stage_bars: dict[str, int]
    daily_contexts: int
    m15_bars: int


def _nz(value: float | None, fallback: float = 0.0) -> float:
    return fallback if value is None else float(value)


def _lq_weight(kind: int) -> int:
    if kind == 0:
        return 0
    return 3 if kind <= 3 else 2 if kind <= 5 else 1


def _lq_name(kind: int, direction: int) -> str:
    if kind == 1:
        return "PWL" if direction == 1 else "PWH"
    if kind == 2:
        return "PDL" if direction == 1 else "PDH"
    if kind == 3:
        return "EQL" if direction == 1 else "EQH"
    if kind == 4:
        return "ASIA LOW" if direction == 1 else "ASIA HIGH"
    if kind == 5:
        return "TURTLE SOUP"
    if kind == 6:
        return "SWING LOW" if direction == 1 else "SWING HIGH"
    return "-"


def _pierce(
    direction: int,
    levels: list[float | None],
    low: float,
    high: float,
    close: float,
) -> tuple[float | None, int, float | None, int]:
    clean_lvl: float | None = None
    clean_kind = 0
    pierced_lvl: float | None = None
    pierced_kind = 0
    for k, level in enumerate(levels):
        if level is None:
            continue
        pierced = low < level if direction == 1 else high > level
        if not pierced:
            continue
        reclaimed = close > level if direction == 1 else close < level
        if reclaimed:
            if clean_kind == 0:
                clean_lvl = level
                clean_kind = k + 1
        else:
            if pierced_kind == 0 or (
                level > pierced_lvl if direction == 1 and pierced_lvl is not None else level < pierced_lvl if pierced_lvl is not None else False
            ):
                pierced_lvl = level
                pierced_kind = k + 1
    return clean_lvl, clean_kind, pierced_lvl, pierced_kind


def _execution_config(cfg: EngineConfig) -> ExecutionConfig:
    return ExecutionConfig(
        entry_mode=cfg.entry_mode,
        stop_mode=cfg.stop_mode,
        buffer_atr=cfg.buffer_atr,
        sl_beyond_sweep=cfg.sl_beyond_sweep,
        min_stop_atr=cfg.min_stop_atr,
        max_stop_atr=cfg.max_stop_atr,
        min_rr=cfg.min_rr,
        fixed_target_r=cfg.fixed_target_r,
        max_rr=cfg.max_rr,
        b_rr_min=cfg.b_rr_min,
        min_grade_pts=cfg.min_grade_pts,
        grade_ap_min=cfg.grade_ap_min,
        grade_a_min=cfg.grade_a_min,
        risk_mult_ap=cfg.risk_mult_ap,
        risk_mult_a=cfg.risk_mult_a,
        risk_mult_b=cfg.risk_mult_b,
        ch_min_rr=cfg.ch_min_rr,
        ch_max_r=cfg.ch_max_r,
        ch_inst_r=cfg.ch_inst_r,
        ch_risk=cfg.ch_risk,
        ct_min_rr=cfg.ct_min_rr,
        ct_max_r=cfg.ct_max_r,
        ct_risk=cfg.ct_risk,
        ct_min_pts=cfg.ct_min_pts,
        ct_ema_cap=cfg.ct_ema_cap,
    )


class ShadowEngine:
    def __init__(self, cfg: EngineConfig | None = None, *, capture_visuals: bool = False) -> None:
        self.cfg = cfg or EngineConfig()
        self.ecfg = _execution_config(self.cfg)
        self.capture_visuals = capture_visuals

    # ------------------------------------------------------------------ time
    def _session_raw(self, epoch: int) -> bool:
        dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
        lh = dt.astimezone(LONDON).hour
        nh = dt.astimezone(NEW_YORK).hour
        ldn = self.cfg.use_london and self.cfg.ldn_start <= lh < self.cfg.ldn_end
        ny = self.cfg.use_new_york and self.cfg.ny_start <= nh < self.cfg.ny_end
        return bool(ldn or ny)

    def _session_ok(self) -> bool:
        return self.cfg.session_off or self._session_raw(self.epoch)

    def _search_ok(self) -> bool:
        return (not self.cfg.session_strict) or self._session_raw(self.epoch)

    def _session_name(self) -> str:
        dt = datetime.fromtimestamp(self.epoch, tz=timezone.utc)
        lh = dt.astimezone(LONDON).hour
        nh = dt.astimezone(NEW_YORK).hour
        ldn = self.cfg.use_london and self.cfg.ldn_start <= lh < self.cfg.ldn_end
        ny = self.cfg.use_new_york and self.cfg.ny_start <= nh < self.cfg.ny_end
        if ldn and ny:
            return "LDN/NY"
        if ldn:
            return "LONDON"
        if ny:
            return "NEW YORK"
        return "OFF"

    def _ema_live(self, direction: int) -> bool:
        if not self.cfg.live_ema_gate or self.d_ctx is None or self.d_ctx.ema is None:
            return True
        if self.s_ct and direction == self.s_dir:
            return True
        return self.close > self.d_ctx.ema if direction == 1 else self.close < self.d_ctx.ema

    def _lq_pts(self, direction: int) -> int:
        bar = self.lq_up_bar if direction == 1 else self.lq_dn_bar
        kind = self.lq_up_kind if direction == 1 else self.lq_dn_kind
        if bar is None:
            return 0
        if self.i - bar <= self.cfg.lq_age_b:
            return 2 if _lq_weight(kind) >= 3 else 1
        return 0

    def _lq_recent(self, direction: int, bars: int) -> bool:
        bar = self.lq_up_bar if direction == 1 else self.lq_dn_bar
        return bar is not None and self.i - bar <= bars

    # --------------------------------------------------------------- helpers
    def _daily_for(self, epoch: int) -> DailyContext | None:
        day = datetime.fromtimestamp(epoch, tz=timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        day_start = int(day.timestamp())
        idx = bisect.bisect_left(self.daily_epochs, day_start) - 1
        if idx < 0:
            return None
        return self.daily_ctxs[idx]

    def _h1_for(self, epoch: int) -> H1Context | None:
        idx = bisect.bisect_right(self.h1_close_epochs, epoch) - 1
        if idx < 0:
            return None
        return self.h1_ctxs[idx]

    def _emit(self, kind: str, **kwargs: object) -> None:
        if self.capture_visuals:
            self.visual_event_context[len(self.events)] = {
                "side": kwargs.get("side", self.s_dir), "run_open": self.run_open,
                "points": self.t_points, "risk_multiplier": self.t_risk_mult,
            }
        self.events.append(SignalEvent(kind=kind, epoch=self.epoch, available_epoch=self.epoch + self.cfg.tf_seconds, stage=self.stage, **kwargs))

    # ------------------------------------------------------------------- run
    def run(self, m15: list[Candle], d1: list[Candle], h1: list[Candle]) -> ShadowResult:
        self.cfg = self.cfg
        self.visual_bars = []
        self.visual_event_context = {}
        self.events: list[SignalEvent] = []
        self.daily_ctxs = run_daily(d1, self.cfg)
        self.daily_epochs = [c.epoch for c in self.daily_ctxs]
        self.h1_ctxs = run_h1(h1, self.cfg)
        self.h1_close_epochs = [c.close_epoch for c in self.h1_ctxs]
        self.weekly = build_weekly_levels(d1)

        # M15 indicator series.
        op, hi, lo, cl = opens(m15), highs(m15), lows(m15), closes(m15)
        body = [abs(cl[i] - op[i]) for i in range(len(m15))]
        self.m_body_avg = shift(sma(body, self.cfg.body_lb_m), 1)
        self.m_range_hi = highest(hi, self.cfg.momo_lb_b)
        self.m_range_lo = lowest(lo, self.cfg.momo_lb_b)
        self.c_atr = atr(hi, lo, cl, 14)
        self.pv_lo = pivot_low(lo, self.cfg.piv_len, self.cfg.piv_len)
        self.pv_hi = pivot_high(hi, self.cfg.piv_len, self.cfg.piv_len)
        self.sp_lo = pivot_low(lo, self.cfg.s_piv_len, self.cfg.s_piv_len)
        self.sp_hi = pivot_high(hi, self.cfg.s_piv_len, self.cfg.s_piv_len)
        ts_lo_v = shift(lowest(lo, self.cfg.ts_len), 1)
        ts_hi_v = shift(highest(hi, self.cfg.ts_len), 1)
        ts_lo_off = [0 if v is None else -v for v in shift(lowestbars(lo, self.cfg.ts_len), 1)]
        ts_hi_off = [0 if v is None else -v for v in shift(highestbars(hi, self.cfg.ts_len), 1)]
        self.ts_lo = [
            ts_lo_v[i] if self.cfg.use_ts and ts_lo_off[i] + 1 >= self.cfg.ts_min_age else None
            for i in range(len(m15))
        ]
        self.ts_hi = [
            ts_hi_v[i] if self.cfg.use_ts and ts_hi_off[i] + 1 >= self.cfg.ts_min_age else None
            for i in range(len(m15))
        ]

        # State.
        self.m_zones: list[POI] = []
        self.sw_lo: list[tuple[float, int]] = []
        self.sw_hi: list[tuple[float, int]] = []
        self.m15s = Structure()
        self.stage = WAIT_MODEL
        self.invalid_reason = ""
        self.reset_missed = False
        self.s_dir = 0
        self.s_mode = 0
        self.s_shift = 0
        self.s_trend_fb = 0
        self.s_ct = False
        self.t_ct = False
        self.ct_today = 0
        self.s_atr: float | None = None
        self.s_pdh: float | None = None
        self.s_pdl: float | None = None
        self.s_rng_hi: float | None = None
        self.s_rng_lo: float | None = None
        self.day_open: float | None = None
        self.day_start_bar = 0
        self.min_zone_bar = 0
        self.last_zone_idx: int | None = None
        self.setups_today = 0
        self.attempts_today = 0
        self.momo_setup = False
        self.cur_lo: float | None = None
        self.cur_hi: float | None = None
        self.cur_kind = 0
        self.cur_score = 0
        self.fb_ready = False
        self.fb_lo: float | None = None
        self.fb_hi: float | None = None
        self.fb_kind = 0
        self.fb_score = 0
        self.touch_bar: int | None = None
        self.touch_time: int | None = None
        self.touch_h1_open: int | None = None
        self.cur_h1_open: int | None = None
        self.leg_hi: float | None = None
        self.leg_lo: float | None = None
        self.in_run = False
        self.run_open: float | None = None
        self.run_start_t: int | None = None
        self.cisd_dev = False
        self.cisd_bar: int | None = None
        self.cisd_atr: float | None = None
        self.gate_paused = 0

        # Liquidity state.
        self.lq_up_bar: int | None = None
        self.lq_up_ext: float | None = None
        self.lq_up_lvl: float | None = None
        self.lq_up_kind = 0
        self.lq_dn_bar: int | None = None
        self.lq_dn_ext: float | None = None
        self.lq_dn_lvl: float | None = None
        self.lq_dn_kind = 0
        self.pn_lo_bar: int | None = None
        self.pn_lo_lvl: float | None = None
        self.pn_lo_ext: float | None = None
        self.pn_lo_kind = 0
        self.pn_hi_bar: int | None = None
        self.pn_hi_lvl: float | None = None
        self.pn_hi_ext: float | None = None
        self.pn_hi_kind = 0

        # CHoCH restore state.
        self.ch_prev_stage = WAIT_MODEL
        self.ch_prev_dir = 0
        self.ch_prev_mode = 0

        # Trade state.
        self.t_dir = 0
        self.t_mode = 0
        self.t_mode_idx = 0
        self.t_kind = 0
        self.t_points = None
        self.t_grade = ""
        self.t_risk_mult = 1.0
        self.t_session = ""
        self.t_conf = False
        self.t_instant = False
        self.entry: float | None = None
        self.sl: float | None = None
        self.cur_sl: float | None = None
        self.tp: float | None = None
        self.risk: float | None = None
        self.tp_rr: float | None = None
        self.safe_lvl: float | None = None
        self.safe_shown = False
        self.setup_bar: int | None = None
        self.fill_bar: int | None = None
        self.partial_done = False
        self.banked = 0.0
        self.z_touched = False
        self.brk_seen = False
        self.z_touch_bar: int | None = None
        self.sel_lo: float | None = None
        self.sel_hi: float | None = None

        # Counters.
        self.trades = 0
        self.wins = 0
        self.losses = 0
        self.bes = 0
        self.total_raw_r = 0.0
        self.total_sized_r = 0.0
        self.week_losses = 0
        self.rej: dict[str, int] = {}
        self.stage_bars: dict[str, int] = {}

        self.prev_epoch: int | None = None
        self.prev_utc_date = None
        self.prev_week_start: int | None = None
        self.prev_hour: int | None = None
        self.prev_h1_epoch: int | None = None
        self.prev_lon_date = None
        self.asia_hi: float | None = None
        self.asia_lo: float | None = None

        self.d_ctx: DailyContext | None = None
        self.h1: H1Context | None = None
        self.i = 0
        self.epoch = 0
        self.open = 0.0
        self.high = 0.0
        self.low = 0.0
        self.close = 0.0
        self.m15_ev = 0
        self.pwh: float | None = None
        self.pwl: float | None = None
        self.eq_hi_lvl: float | None = None
        self.eq_lo_lvl: float | None = None

        for i, candle in enumerate(m15):
            self.i = i
            self.epoch = candle.epoch
            self.open, self.high, self.low, self.close = candle.open, candle.high, candle.low, candle.close
            dt = candle.dt
            utc_date = dt.date()
            hour = dt.hour
            week = week_start(candle.epoch)
            new_day = self.prev_utc_date is None or utc_date != self.prev_utc_date
            new_week = self.prev_week_start is None or week != self.prev_week_start
            new_hour = self.prev_hour is None or hour != self.prev_hour
            self.d_ctx = self._daily_for(candle.epoch)
            self.h1 = self._h1_for(candle.epoch)
            new_h1_closed = self.h1 is not None and (self.prev_h1_epoch != self.h1.epoch)
            if new_hour:
                self.cur_h1_open = candle.epoch
            wl = previous_week(self.weekly, candle.epoch)
            self.pwh = wl.high if wl is not None else None
            self.pwl = wl.low if wl is not None else None

            lon = dt.astimezone(LONDON)
            new_lon_day = self.prev_lon_date is None or lon.date() != self.prev_lon_date
            if new_lon_day:
                self.asia_hi, self.asia_lo = candle.high, candle.low
            elif lon.hour < self.cfg.ldn_start:
                self.asia_hi = max(_nz(self.asia_hi, candle.high), candle.high)
                self.asia_lo = min(_nz(self.asia_lo, candle.low), candle.low)

            prev_high = hi[i - 1] if i >= 1 else None
            prev_low = lo[i - 1] if i >= 1 else None
            prev_open = op[i - 1] if i >= 1 else None
            prev_close = cl[i - 1] if i >= 1 else None
            prev2_high = hi[i - 2] if i >= 2 else None
            prev2_low = lo[i - 2] if i >= 2 else None

            # M15 POIs.
            update_pois(
                self.m_zones,
                candle.close,
                candle.high,
                candle.low,
                prev_high,
                prev_low,
                i,
                self.cfg.m_zone_age,
            )
            detect_pois(
                self.m_zones,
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
                self.m_body_avg[i],
                use_fvg=self.cfg.use_fvg_m,
                use_ob=self.cfg.use_ob_m,
                use_disp=self.cfg.use_disp_m,
                mult=self.cfg.disp_mult_m,
                strong=False,
                bar_index=i,
            )

            if self.pv_lo[i] is not None:
                if len(self.sw_lo) >= 40:
                    self.sw_lo.pop(0)
                self.sw_lo.append((float(self.pv_lo[i]), i - self.cfg.piv_len))
            if self.pv_hi[i] is not None:
                if len(self.sw_hi) >= 40:
                    self.sw_hi.pop(0)
                self.sw_hi.append((float(self.pv_hi[i]), i - self.cfg.piv_len))

            # Equal highs/lows and latest swing levels.
            eq_hi_lvl: float | None = None
            eq_lo_lvl: float | None = None
            last_sw_hi: float | None = None
            last_sw_lo: float | None = None
            eq_tol = self.cfg.eq_tol_h1 * _nz(self.h1.atr if self.h1 else None)
            if self.sw_hi and i - self.sw_hi[-1][1] <= self.cfg.bars_per_day:
                last_sw_hi = self.sw_hi[-1][0]
            if self.sw_lo and i - self.sw_lo[-1][1] <= self.cfg.bars_per_day:
                last_sw_lo = self.sw_lo[-1][0]
            if self.cfg.use_lq_eq and len(self.sw_hi) >= 2 and eq_tol > 0:
                h1v, h1idx = self.sw_hi[-1]
                h2v, h2idx = self.sw_hi[-2]
                if abs(h1v - h2v) <= eq_tol and i - h2idx <= self.cfg.bars_per_day:
                    eq_hi_lvl = max(h1v, h2v)
            if self.cfg.use_lq_eq and len(self.sw_lo) >= 2 and eq_tol > 0:
                l1v, l1idx = self.sw_lo[-1]
                l2v, l2idx = self.sw_lo[-2]
                if abs(l1v - l2v) <= eq_tol and i - l2idx <= self.cfg.bars_per_day:
                    eq_lo_lvl = min(l1v, l2v)
            self.eq_hi_lvl = eq_hi_lvl
            self.eq_lo_lvl = eq_lo_lvl

            # Liquidity engine.
            fire_b = False
            fire_b_lvl: float | None = None
            fire_b_ext: float | None = None
            fire_b_kind = 0
            fire_s = False
            fire_s_lvl: float | None = None
            fire_s_ext: float | None = None
            fire_s_kind = 0
            if self.cfg.use_lq:
                if self.pn_lo_bar is not None:
                    self.pn_lo_ext = min(_nz(self.pn_lo_ext, candle.low), candle.low)
                    if self.pn_lo_lvl is not None and candle.close > self.pn_lo_lvl:
                        fire_b = True
                        fire_b_lvl = self.pn_lo_lvl
                        fire_b_ext = self.pn_lo_ext
                        fire_b_kind = self.pn_lo_kind
                        self.pn_lo_bar = None
                    elif i - self.pn_lo_bar > self.cfg.reclaim_b:
                        self.pn_lo_bar = None
                if self.pn_hi_bar is not None:
                    self.pn_hi_ext = max(_nz(self.pn_hi_ext, candle.high), candle.high)
                    if self.pn_hi_lvl is not None and candle.close < self.pn_hi_lvl:
                        fire_s = True
                        fire_s_lvl = self.pn_hi_lvl
                        fire_s_ext = self.pn_hi_ext
                        fire_s_kind = self.pn_hi_kind
                        self.pn_hi_bar = None
                    elif i - self.pn_hi_bar > self.cfg.reclaim_b:
                        self.pn_hi_bar = None

                pwh_u = self.pwh if self.cfg.lq_use_pw else None
                pwl_u = self.pwl if self.cfg.lq_use_pw else None
                bcl, bck, bpl, bpk = _pierce(
                    1,
                    [pwl_u, self.d_ctx.prev_low if self.d_ctx else None, eq_lo_lvl, self.asia_lo, self.ts_lo[i], last_sw_lo],
                    candle.low,
                    candle.high,
                    candle.close,
                )
                scl, sck, spl, spk = _pierce(
                    -1,
                    [pwh_u, self.d_ctx.prev_high if self.d_ctx else None, eq_hi_lvl, self.asia_hi, self.ts_hi[i], last_sw_hi],
                    candle.low,
                    candle.high,
                    candle.close,
                )
                if bck > 0 and not fire_b:
                    fire_b = True
                    fire_b_lvl, fire_b_ext, fire_b_kind = bcl, candle.low, bck
                elif bpk > 0 and self.pn_lo_bar is None and not fire_b:
                    self.pn_lo_bar, self.pn_lo_lvl, self.pn_lo_ext, self.pn_lo_kind = i, bpl, candle.low, bpk
                if sck > 0 and not fire_s:
                    fire_s = True
                    fire_s_lvl, fire_s_ext, fire_s_kind = scl, candle.high, sck
                elif spk > 0 and self.pn_hi_bar is None and not fire_s:
                    self.pn_hi_bar, self.pn_hi_lvl, self.pn_hi_ext, self.pn_hi_kind = i, spl, candle.high, spk

                if fire_b and fire_b_ext is not None:
                    dup_b = self.lq_up_bar is not None and i - self.lq_up_bar <= 4
                    self.lq_up_ext = min(_nz(self.lq_up_ext, fire_b_ext), fire_b_ext) if dup_b else fire_b_ext
                    if not dup_b:
                        self.lq_up_kind = fire_b_kind
                        self.lq_up_lvl = fire_b_lvl
                    self.lq_up_bar = i
                if fire_s and fire_s_ext is not None:
                    dup_s = self.lq_dn_bar is not None and i - self.lq_dn_bar <= 4
                    self.lq_dn_ext = max(_nz(self.lq_dn_ext, fire_s_ext), fire_s_ext) if dup_s else fire_s_ext
                    if not dup_s:
                        self.lq_dn_kind = fire_s_kind
                        self.lq_dn_lvl = fire_s_lvl
                    self.lq_dn_bar = i

            # M15 structure / CHoCH.
            self.m15_ev = update_structure(
                self.m15s,
                self.sp_hi[i],
                self.sp_lo[i],
                self.cfg.s_piv_len,
                i,
                candle.high,
                candle.low,
                candle.close,
            )

            if new_week:
                self.week_losses = 0

            # Daily reset.
            do_reset = (new_day or self.reset_missed) and self.stage != IN_TRADE
            if new_day and not do_reset:
                self.reset_missed = True
            if do_reset:
                self._daily_reset(new_day, candle)

            # POI failure -> fallback.
            if self.stage in (WAIT_TOUCH, WAIT_CISD, RUNAWAY) and self.cur_lo is not None and self.cur_hi is not None:
                inv_buf = self.cfg.inval_atr * _nz(self.s_atr)
                poi_broken = candle.close < self.cur_lo - inv_buf if self.s_dir == 1 else candle.close > self.cur_hi + inv_buf
                if poi_broken:
                    if self.fb_ready:
                        self.cur_lo, self.cur_hi = self.fb_lo, self.fb_hi
                        self.cur_kind, self.cur_score = self.fb_kind, self.fb_score
                        self.fb_ready = False
                        self.stage = WAIT_TOUCH
                        self.touch_bar = self.touch_time = self.touch_h1_open = None
                        self.in_run = False
                        self.run_open = None
                        self.cisd_dev = False
                    else:
                        self.stage = INVALID
                        self.invalid_reason = "NO VALID D1 POI"
                        self._emit("invalid", reason=self.invalid_reason)

            # Runaway / momentum.
            if self.stage == WAIT_TOUCH and self.cfg.use_momo and not self.s_ct and self.cur_lo is not None and self.cur_hi is not None and self.day_open is not None:
                moved = candle.close - self.day_open if self.s_dir == 1 else self.day_open - candle.close
                far = (
                    candle.close > self.cur_hi + self.cfg.run_away_atr * _nz(self.s_atr)
                    if self.s_dir == 1
                    else candle.close < self.cur_lo - self.cfg.run_away_atr * _nz(self.s_atr)
                )
                if moved >= self.cfg.run_move_atr * _nz(self.s_atr) and far:
                    self.stage = RUNAWAY
                    self._emit("runaway", reason="RUNAWAY")

            # D1 POI touch.
            if self.stage in (WAIT_TOUCH, RUNAWAY) and self.cur_lo is not None and self.cur_hi is not None:
                tol = self.cfg.touch_tol_atr * _nz(self.s_atr)
                if candle.high >= self.cur_lo - tol and candle.low <= self.cur_hi + tol:
                    self.stage = WAIT_CISD
                    self.touch_bar = i
                    self.touch_time = candle.epoch
                    self.touch_h1_open = self.cur_h1_open
                    self.min_zone_bar = i
                    self.leg_hi, self.leg_lo = candle.high, candle.low
                    self.in_run = False
                    self.run_open = None
                    self._emit("touch", reason="D1 POI TOUCHED")

            # H1 CISD confirmation.
            if self.stage == WAIT_CISD:
                self.leg_hi = max(_nz(self.leg_hi, candle.high), candle.high)
                self.leg_lo = min(_nz(self.leg_lo, candle.low), candle.low)
                if self.touch_time is not None and (candle.epoch - self.touch_time) / 3600.0 > self.cfg.h1_lookback:
                    self.stage = INVALID
                    self.invalid_reason = "H1 CONFIRM TIMEOUT"
                    self.rej["H1 TIMEOUT"] = self.rej.get("H1 TIMEOUT", 0) + 1
                    self._emit("invalid", reason=self.invalid_reason)
                elif new_h1_closed and self.h1 is not None and self.touch_h1_open is not None and self.h1.epoch >= self.touch_h1_open:
                    against = self.h1.close < self.h1.open if self.s_dir == 1 else self.h1.close > self.h1.open
                    cisd_hit = False
                    if against:
                        if not self.in_run:
                            self.in_run = True
                            self.run_open = self.h1.open
                            self.run_start_t = self.h1.epoch
                    elif self.in_run:
                        c_body = abs(self.h1.close - self.h1.open)
                        c_range = self.h1.high - self.h1.low
                        body_ok = c_body >= self.cfg.cisd_body_atr * _nz(self.h1.atr)
                        close_ok = c_range > 0 and (
                            (self.h1.close - self.h1.low) / c_range >= self.cfg.cisd_close_str
                            if self.s_dir == 1
                            else (self.h1.high - self.h1.close) / c_range >= self.cfg.cisd_close_str
                        )
                        broke_run = self.run_open is not None and (
                            self.h1.close > self.run_open if self.s_dir == 1 else self.h1.close < self.run_open
                        )
                        directional = self.h1.close > self.h1.open if self.s_dir == 1 else self.h1.close < self.h1.open
                        if directional and self.h1.atr is not None and body_ok and close_ok and broke_run:
                            cisd_hit = True
                    mss_hit = self.cfg.use_h1_mss and self.h1.ev * self.s_dir > 0
                    if cisd_hit or mss_hit:
                        self.stage = WAIT_M15
                        self.cisd_dev = True
                        self.cisd_bar = i
                        self.cisd_atr = self.h1.atr
                        self.in_run = False
                        self.gate_paused = 0
                        self._emit("cisd", reason="H1 CISD" if cisd_hit else "H1 MSS")

            # M15 CHoCH model.
            self._choch_model()

            # Main M15 POI chain.
            self._main_chain()

            # Pending entry.
            self._pending()

            # Trade management.
            self._manage_trade()

            if self.capture_visuals:
                self.visual_bars.append({
                    "epoch": candle.epoch, "open": candle.open, "high": candle.high,
                    "low": candle.low, "close": candle.close,
                    "side": self.s_dir, "mode": self.s_mode, "counter_trend": self.s_ct,
                    "trade_side": self.t_dir,
                    "trade_mode": self.t_mode_idx,
                    "points": self.t_points, "risk_multiplier": self.t_risk_mult,
                    "trend_fallback": self.s_trend_fb,
                    "zone": (self.cur_lo, self.cur_hi, self.cur_kind, self.cur_score),
                    "fallback": (self.fb_lo, self.fb_hi, self.fb_kind) if self.fb_ready else None,
                    "selected_m15": (self.sel_lo, self.sel_hi, self.t_kind) if self.stage in (PENDING, IN_TRADE) else None,
                    "stage": self.stage, "note": self.invalid_reason,
                    "levels": [self.d_ctx.prev_high if self.d_ctx else None,
                               self.d_ctx.prev_low if self.d_ctx else None,
                               self.pwh, self.pwl, self.asia_hi, self.asia_lo],
                    "sweep_bull": fire_b, "sweep_bear": fire_s,
                    "bull_kind": fire_b_kind, "bear_kind": fire_s_kind,
                    "bull_level": fire_b_lvl, "bear_level": fire_s_lvl,
                    "m15_event": self.m15_ev,
                    "m15_trend": self.m15s.trend, "m15_shifting": self.m15s.shifting,
                    "h1_event": self.h1.ev if new_h1_closed and self.h1 else 0,
                    "h1_trend": self.h1.trend if self.h1 else 0,
                    "h1_shifting": self.h1.shifting if self.h1 else False,
                    "d1_trend": self.d_ctx.struct_trend if self.d_ctx else 0,
                    "d1_shift": self.d_ctx.shift_dir if self.d_ctx else 0,
                    "run_open": self.run_open,
                    "preview_atr": self.h1.atr if self.h1 and self.h1.atr is not None else self.c_atr[i],
                    "leg_low": self.m15s.leg_lo, "leg_high": self.m15s.leg_hi,
                    "current_sl": self.cur_sl, "safe_level": self.safe_lvl,
                    "partial_done": self.partial_done,
                    "safe_shown": self.safe_shown,
                    "quality": self._choch_quality(1 if self.m15_ev > 0 else -1) if abs(self.m15_ev) == 2 else 0,
                    "daily_close": self.d_ctx.close if self.d_ctx else None,
                    "daily_ema": self.d_ctx.ema if self.d_ctx else None,
                    "setups": self.setups_today, "attempts": self.attempts_today,
                    "session": self._session_name(), "week_losses": self.week_losses,
                    "session_ok": self._session_ok(),
                })

            self.stage_bars[self.stage] = self.stage_bars.get(self.stage, 0) + 1

            self.prev_epoch = candle.epoch
            self.prev_utc_date = utc_date
            self.prev_week_start = week
            self.prev_hour = hour
            self.prev_h1_epoch = self.h1.epoch if self.h1 else None
            self.prev_lon_date = lon.date()

        return ShadowResult(
            events=self.events,
            final_stage=self.stage,
            final_bias=self.s_dir,
            trades=self.trades,
            wins=self.wins,
            losses=self.losses,
            break_evens=self.bes,
            total_raw_r=self.total_raw_r,
            total_sized_r=self.total_sized_r,
            week_losses=self.week_losses,
            rejections=self.rej,
            stage_bars=self.stage_bars,
            daily_contexts=len(self.daily_ctxs),
            m15_bars=len(m15),
        )

    # ------------------------------------------------------------ daily reset
    def _daily_reset(self, new_day: bool, candle: Candle) -> None:
        self.reset_missed = False
        if self.stage == PENDING:
            self._clear_pending()
        self.invalid_reason = ""
        self.touch_bar = self.touch_time = self.touch_h1_open = None
        self.in_run = False
        self.run_open = None
        self.cisd_dev = False
        self.gate_paused = 0
        self.z_touched = False
        self.brk_seen = False

        d = self.d_ctx
        self.s_dir = d.dir if d else 0
        self.s_mode = d.mode if d else 0
        self.s_shift = d.shift_dir if d else 0
        self.s_trend_fb = (d.trend_fb if d and d.dir != 0 else 0)
        self.s_ct = bool(d and d.dir != 0 and d.ct == 1)
        self.ct_today = 0
        self.s_atr = d.atr if d else None
        self.s_pdh = d.prev_high if d else None
        self.s_pdl = d.prev_low if d else None
        self.s_rng_hi = d.range_hi if d else None
        self.s_rng_lo = d.range_lo if d else None
        self.day_open = candle.open if new_day else candle.close
        self.day_start_bar = self.i
        self.min_zone_bar = self.i
        self.last_zone_idx = None
        self.setups_today = 0
        self.attempts_today = 0
        self.momo_setup = False
        self.cur_lo = d.p1_lo if d else None
        self.cur_hi = d.p1_hi if d else None
        self.cur_kind = d.p1_kind if d else 0
        self.cur_score = d.p1_score if d else 0
        self.fb_lo = d.p2_lo if d else None
        self.fb_hi = d.p2_hi if d else None
        self.fb_kind = d.p2_kind if d else 0
        self.fb_score = d.p2_score if d else 0
        self.fb_ready = self.fb_lo is not None

        if self.s_dir == 0:
            self.stage = CHOCH if self.cfg.use_choch else WAIT_MODEL
        elif self.cur_lo is None:
            self.stage = NO_POI
        elif self.week_losses >= self.cfg.week_loss_lim:
            self.stage = INVALID
            self.invalid_reason = "WEEKLY LOSS LIMIT"
        else:
            self.stage = WAIT_TOUCH

    def _clear_pending(self) -> None:
        self.z_touched = False
        self.brk_seen = False
        self.z_touch_bar = None

    # ---------------------------------------------------------------- CHoCH
    def _choch_model(self) -> None:
        cfg = self.cfg
        ch_dir = 1 if self.m15_ev == 2 else -1 if self.m15_ev == -2 else 0
        ch_idle = self.stage in (
            WAIT_MODEL,
            NO_POI,
            WAIT_TOUCH,
            RUNAWAY,
            INVALID,
            CHOCH,
        ) or (self.stage in (WAIT_CISD, WAIT_M15) and ch_dir == self.s_dir)
        if cfg.use_choch and ch_dir != 0:
            q_pass = self._choch_quality(ch_dir)
        else:
            q_pass = 0

        d = self.d_ctx
        d_ema = d.ema if d else None
        d_close = d.close if d else None
        d_atr = d.atr if d else None
        h1_trend = self.h1.trend if self.h1 else 0
        ch_trend_ok = (
            ch_dir != 0
            and d_ema is not None
            and d_close is not None
            and (d_close > d_ema if ch_dir == 1 else d_close < d_ema)
            and (not cfg.ch_need_h1 or h1_trend == ch_dir)
            and self._ema_live(ch_dir)
            and q_pass >= cfg.q_min_pass
        )
        ch_ct_dir = (
            ch_dir != 0
            and d_ema is not None
            and d_close is not None
            and (d_close < d_ema if ch_dir == 1 else d_close > d_ema)
        )
        ct_stretch = (
            (d_ema - self.close) / d_atr
            if ch_dir == 1 and d_ema is not None and d_atr
            else (self.close - d_ema) / d_atr
            if ch_dir == -1 and d_ema is not None and d_atr
            else 0.0
        )
        ct_sw_kind = self.lq_up_kind if ch_dir == 1 else self.lq_dn_kind if ch_dir == -1 else 0
        ch_ct_ok = (
            cfg.ct_on
            and cfg.ct_choch
            and ch_ct_dir
            and q_pass == 3
            and h1_trend == ch_dir
            and ct_stretch >= cfg.ct_stretch_atr
            and _lq_weight(ct_sw_kind) >= 3
            and self.ct_today < cfg.ct_max_per_day
        )
        if not (
            cfg.use_choch
            and (ch_trend_ok or ch_ct_ok)
            and ch_idle
            and self.setups_today < cfg.max_setups
            and self.attempts_today < cfg.max_attempts
            and self.week_losses < cfg.week_loss_lim
            and self._search_ok()
        ):
            return

        ch_inst = cfg.ch_instant and not ch_ct_ok
        ch_retest = cfg.ch_entry == "Retest of CHoCH zone" and not ch_inst
        ch_sw_recent = self._lq_recent(ch_dir, cfg.ch_sweep_b)
        ch_swept = ch_inst or (not cfg.ch_sweep_req) or ch_sw_recent
        if not ch_swept:
            self.rej["CHOCH NO SWEEP"] = self.rej.get("CHOCH NO SWEEP", 0) + 1
            return

        ch_a = _nz(d_atr)
        ch_h = _nz(self.h1.atr if self.h1 else None, ch_a * 0.2)
        ch_leg = self.m15s.leg_lo if ch_dir == 1 else self.m15s.leg_hi
        ch_brk = self.m15s.brk

        ch_z_lo: float | None = None
        ch_z_hi: float | None = None
        ch_z_kind = 0
        ch_z_idx = self.i
        if ch_retest and self.m_zones:
            best: float | None = None
            for cz in reversed(self.m_zones):
                if cz.dir != ch_dir or self.i - cz.idx > 4 or cz.kind not in (1, 3):
                    continue
                czm = (cz.lo + cz.hi) / 2.0
                cz_side = czm <= self.close if ch_dir == 1 else czm >= self.close
                if not cz_side:
                    continue
                czd = abs(self.close - czm)
                if best is None or czd < best:
                    best = czd
                    ch_z_lo, ch_z_hi = cz.lo, cz.hi
                    ch_z_kind, ch_z_idx = cz.kind, cz.idx
        if ch_retest and ch_z_lo is None and cfg.ch_lvl_fallback and ch_brk is not None:
            ch_z_lo, ch_z_hi = ch_brk - 0.2 * ch_h, ch_brk + 0.2 * ch_h
            ch_z_kind, ch_z_idx = 6, self.i - 1
        ch_no_zone = ch_retest and ch_z_lo is None

        ch_e = self.close
        if ch_retest and not ch_no_zone and ch_z_lo is not None and ch_z_hi is not None:
            ch_e = (ch_z_lo + ch_z_hi) / 2.0

        d_rng_hi = d.range_hi if d else None
        d_rng_lo = d.range_lo if d else None
        ch_eq = (_nz(d_rng_hi) + _nz(d_rng_lo)) / 2.0
        ch_pd_ok = (
            ch_inst
            or not cfg.ch_strict_pd
            or d_rng_hi is None
            or d_rng_lo is None
            or (ch_e <= ch_eq if ch_dir == 1 else ch_e >= ch_eq)
        )

        if ch_no_zone:
            self.rej["CHOCH NO ZONE"] = self.rej.get("CHOCH NO ZONE", 0) + 1
            return
        if not ch_pd_ok:
            self.rej["CHOCH WRONG SIDE"] = self.rej.get("CHOCH WRONG SIDE", 0) + 1
            return
        if not ch_retest and not self._session_ok():
            self.rej["CHOCH OUT OF SESSION"] = self.rej.get("CHOCH OUT OF SESSION", 0) + 1
            return

        ch_sw_e = self.lq_up_ext if ch_dir == 1 else self.lq_dn_ext
        ch_liq: float | None
        if ch_dir == 1:
            ch_liq = nearest_liquidity(
                LONG,
                ch_e,
                [
                    d.prev_high if d else None,
                    self.pwh if cfg.lq_use_pw else None,
                    self.asia_hi,
                    d_rng_hi,
                    self.m_range_hi[self.i],
                    self.eq_hi_lvl,
                ],
            )
        else:
            ch_liq = nearest_liquidity(
                SHORT,
                ch_e,
                [
                    d.prev_low if d else None,
                    self.pwl if cfg.lq_use_pw else None,
                    self.asia_lo,
                    d_rng_lo,
                    self.m_range_lo[self.i],
                    self.eq_lo_lvl,
                ],
            )
        if ch_ct_ok and cfg.ct_ema_cap and d_ema is not None:
            ema_ahead = d_ema > ch_e if ch_dir == 1 else d_ema < ch_e
            if ema_ahead and (ch_liq is None or (d_ema < ch_liq if ch_dir == 1 else d_ema > ch_liq)):
                ch_liq = d_ema - ch_dir * 0.1 * ch_a

        result = build_choch_signal(
            ChochSetup(
                side=LONG if ch_dir == 1 else SHORT,
                entry=ch_e,
                daily_atr=ch_a,
                leg_extreme=ch_leg,
                stop_atr=ch_h,
                sweep_extreme=ch_sw_e,
                sweep_recent=ch_sw_recent,
                liquidity_levels=[ch_liq],
                d1_ema=d_ema,
                instant=ch_inst,
                counter_trend=ch_ct_ok,
            ),
            self.ecfg,
        )
        if not result.ok or result.signal is None:
            reason = result.reject_reason or "CHOCH REJECTED"
            self.rej[reason] = self.rej.get(reason, 0) + 1
            return

        sig = result.signal
        self.ch_prev_stage = self.stage
        self.ch_prev_dir = self.s_dir
        self.ch_prev_mode = self.s_mode
        self.s_dir = ch_dir
        self.s_mode = 4
        self.momo_setup = False
        self.t_dir = ch_dir
        self.t_mode = 4
        self.t_mode_idx = 5 if ch_ct_ok else 4
        self.t_kind = ch_z_kind
        self.t_points = (self._lq_pts(ch_dir)
                         + int(self.h1 is not None and self.h1.ema is not None and (self.h1.close-self.h1.ema)*ch_dir > 0)
                         + int(d is not None and d.struct_trend == ch_dir)
                         + int(self._session_name() != "OFF")
                         + int((cfg.cot_bias == "Bullish" and ch_dir == 1) or (cfg.cot_bias == "Bearish" and ch_dir == -1))
                         + int(self.m_body_avg[self.i] is not None and abs(self.close-self.open) > cfg.disp_mult_m*self.m_body_avg[self.i]))
        self.t_grade = sig.grade
        self.t_risk_mult = sig.risk_multiplier
        self.t_ct = ch_ct_ok
        self.t_session = self._session_name()
        self.t_conf = False
        self.t_instant = not ch_retest
        self.entry = sig.entry
        self.sl = sig.stop
        self.cur_sl = sig.stop
        self.tp = sig.target
        self.risk = sig.risk
        self.tp_rr = sig.rr
        self.safe_lvl = ch_e + ch_dir * cfg.safe_exit_r * sig.risk
        self.safe_shown = False
        self.setup_bar = self.i
        self.fill_bar = None
        self.partial_done = False
        self.banked = 0.0
        self.z_touched = False
        self.brk_seen = False
        self.z_touch_bar = None
        self.sel_lo = ch_z_lo
        self.sel_hi = ch_z_hi
        if ch_retest:
            self.stage = PENDING
            self._emit(
                "setup",
                side=ch_dir,
                entry=sig.entry,
                stop=sig.stop,
                target=sig.target,
                risk=sig.risk,
                rr=sig.rr,
                model="CHoCH",
                grade=sig.grade,
                counter_trend=ch_ct_ok,
                reason="CHoCH RETEST",
            )
        else:
            self.stage = IN_TRADE
            self.fill_bar = self.i
            self._emit(
                "entry",
                side=ch_dir,
                entry=sig.entry,
                stop=sig.stop,
                target=sig.target,
                risk=sig.risk,
                rr=sig.rr,
                model="CHoCH",
                grade=sig.grade,
                counter_trend=ch_ct_ok,
                reason="CHoCH INSTANT",
            )

    def _choch_quality(self, ch_dir: int) -> int:
        cfg = self.cfg
        q_s = self._lq_recent(ch_dir, cfg.ch_sweep_b)
        q_rng = self.high - self.low
        q_body = abs(self.close - self.open)
        q_d = (
            self.m_body_avg[self.i] is not None
            and self.m_body_avg[self.i] > 0
            and q_rng > 0
            and q_body >= cfg.q_disp_mult * float(self.m_body_avg[self.i])
            and (
                self.close > self.open and (self.close - self.low) / q_rng >= 0.6
                if ch_dir == 1
                else self.close < self.open and (self.high - self.close) / q_rng >= 0.6
            )
        )
        m_hi = self.m_range_hi[self.i]
        m_lo = self.m_range_lo[self.i]
        q_l = False
        if m_hi is not None and m_lo is not None and m_hi > m_lo:
            q_l = (
                (self.close - m_lo) / (m_hi - m_lo) <= cfg.q_loc_max
                if ch_dir == 1
                else (m_hi - self.close) / (m_hi - m_lo) <= cfg.q_loc_max
            )
        return int(q_s) + int(q_d) + int(q_l)

    # ------------------------------------------------------------- main chain
    def _main_chain(self) -> None:
        cfg = self.cfg
        is_momo = self.stage == RUNAWAY
        if self.stage != WAIT_M15 and not (is_momo and cfg.use_momo):
            return

        timed_out = self.stage == WAIT_M15 and self.cisd_bar is not None and self.i - self.cisd_bar > cfg.search_exp_b
        against_struct = (self.m15s.trend != self.s_dir) if is_momo else (self.m15s.trend == -self.s_dir)
        ct_no_shift = self.s_ct and cfg.ct_need_shift and ((self.h1.trend if self.h1 else 0) != self.s_dir or self.m15s.trend != self.s_dir)
        gate_block = (cfg.gate_mode == "Block" and against_struct) or ct_no_shift
        cap_ok = (
            self.setups_today < cfg.max_setups
            and self.attempts_today < cfg.max_attempts
            and self.week_losses < cfg.week_loss_lim
            and (not self.s_ct or self.ct_today < cfg.ct_max_per_day)
        )
        if timed_out:
            self.stage = INVALID
            self.invalid_reason = "NO M15 POI"
            self.rej["NO M15 POI"] = self.rej.get("NO M15 POI", 0) + 1
            self._emit("invalid", reason=self.invalid_reason)
            return
        if not cap_ok:
            self.stage = DONE
            return
        if gate_block:
            self.gate_paused += 1
            return
        if not (self._search_ok() and self._ema_live(self.s_dir)):
            return
        self.gate_paused = 0

        m_hi = self.m_range_hi[self.i]
        m_lo = self.m_range_lo[self.i]
        r_hi = m_hi if is_momo else (self.leg_hi if self.leg_hi is not None else m_hi)
        r_lo = m_lo if is_momo else (self.leg_lo if self.leg_lo is not None else m_lo)
        if r_hi is None or r_lo is None:
            return
        r_eq = (r_hi + r_lo) / 2.0
        from_idx = max(self.day_start_bar, self.i - cfg.momo_lb_b) if is_momo else self.min_zone_bar
        need_sc = cfg.min_score_momo if is_momo else cfg.min_m_score

        b_lo = b_hi = None
        b_kind = b_sc = 0
        b_idx = 0
        for zp in reversed(self.m_zones):
            if zp.dir != self.s_dir or zp.idx < from_idx or (self.last_zone_idx is not None and zp.idx <= self.last_zone_idx):
                continue
            if (zp.kind == 2 and not cfg.use_ifvg_m) or (zp.kind == 4 and not cfg.use_breaker_m):
                continue
            zm = (zp.lo + zp.hi) / 2.0
            z_en = zm if cfg.entry_mode == "Zone 50%" else (zp.hi if self.s_dir == 1 else zp.lo)
            side_ok = z_en <= self.close if self.s_dir == 1 else z_en >= self.close
            pd_ok = zm <= r_eq if self.s_dir == 1 else zm >= r_eq
            if not side_ok or (cfg.strict_pdm and not pd_ok):
                continue
            sc = 0
            sc += 2 if zp.kind == 1 else 3 if zp.kind == 2 else 2 if zp.kind == 3 else 3 if zp.kind == 4 else 1
            sc += 1 if zp.strong else 0
            sc += 2 if pd_ok and not cfg.strict_pdm else 0
            sc += 1 if (
                self.cur_lo is not None
                and self.cur_hi is not None
                and zm >= self.cur_lo - 0.5 * _nz(self.s_atr)
                and zm <= self.cur_hi + 0.5 * _nz(self.s_atr)
            ) else 0
            sc += 1 if self.i - zp.idx <= 8 else 0
            sc += 1 if zp.tch == 0 else 0
            if sc >= need_sc and sc > b_sc:
                b_lo, b_hi, b_kind, b_sc, b_idx = zp.lo, zp.hi, zp.kind, sc, zp.idx

        if b_sc <= 0 or b_lo is None or b_hi is None:
            return

        z_far = b_lo if self.s_dir == 1 else b_hi
        leg_ext = (m_lo if self.s_dir == 1 else m_hi) if is_momo else (self.leg_lo if self.s_dir == 1 else self.leg_hi)
        if cfg.stop_mode == "H1 leg extreme" and leg_ext is not None:
            protected_level = leg_ext
        elif cfg.stop_mode == "Protected swing":
            protected_level = (
                protected_swing(self.sw_lo, LONG, z_far, b_idx, self.day_start_bar, z_far)
                if self.s_dir == 1
                else protected_swing(self.sw_hi, SHORT, z_far, b_idx, self.day_start_bar, z_far)
            )
        else:
            protected_level = z_far

        sw_e = self.lq_up_ext if self.s_dir == 1 else self.lq_dn_ext
        sw_recent = self._lq_recent(self.s_dir, cfg.lq_age_b)
        stop_atr = (
            (self.h1.atr if self.h1 is not None else None)
            if is_momo
            else self.cisd_atr
        )
        if stop_atr is None or stop_atr <= 0:
            stop_atr = _nz(self.s_atr) * 0.2

        if self.s_dir == 1:
            liq_levels = [
                self.s_pdh,
                self.pwh if cfg.lq_use_pw else None,
                self.asia_hi,
                self.s_rng_hi,
                m_hi,
                self.eq_hi_lvl,
            ]
        else:
            liq_levels = [
                self.s_pdl,
                self.pwl if cfg.lq_use_pw else None,
                self.asia_lo,
                self.s_rng_lo,
                m_lo,
                self.eq_lo_lvl,
            ]

        cot_ok = (cfg.cot_bias == "Bullish" and self.s_dir == 1) or (cfg.cot_bias == "Bearish" and self.s_dir == -1)
        d1_pd = (
            self.cur_lo is not None
            and self.cur_hi is not None
            and self.s_rng_hi is not None
            and self.s_rng_lo is not None
            and (
                (self.cur_lo + self.cur_hi) / 2.0 <= (self.s_rng_hi + self.s_rng_lo) / 2.0
                if self.s_dir == 1
                else (self.cur_lo + self.cur_hi) / 2.0 >= (self.s_rng_hi + self.s_rng_lo) / 2.0
            )
        )
        lq_p = self._lq_pts(self.s_dir)
        lq_bar = self.lq_up_bar if self.s_dir == 1 else self.lq_dn_bar
        lq_at_poi = self.touch_bar is not None and lq_bar is not None and lq_bar >= self.touch_bar
        pts = 0
        pts += lq_p
        pts += 1 if lq_p > 0 and lq_at_poi else 0
        pts += 1 if self.h1 is not None and self.h1.ema is not None and (self.h1.close > self.h1.ema if self.s_dir == 1 else self.h1.close < self.h1.ema) else 0
        pts += 1 if (self.h1.trend if self.h1 else 0) == self.s_dir else 0
        pts += 1 if self.cur_score >= 6 else 0
        pts += 1 if b_sc >= 6 else 0
        pts += 1 if self._session_name() != "OFF" else 0
        pts += 1 if self.s_mode == 1 else 0
        pts += 1 if cot_ok else 0
        pts += 1 if d1_pd else 0
        if cfg.gate_mode == "Penalty (-1 grade pt)" and against_struct:
            pts -= 1
        pts = max(pts, 0)

        model = (
            "MOMENTUM"
            if is_momo
            else "CRT"
            if self.s_mode == 1
            else "CONTINUATION"
            if self.s_mode == 2
            else "PULLBACK"
        )
        result = build_main_signal(
            MainSetup(
                side=LONG if self.s_dir == 1 else SHORT,
                zone_lo=b_lo,
                zone_hi=b_hi,
                daily_atr=_nz(self.s_atr),
                stop_atr=stop_atr,
                protected_level=protected_level,
                leg_extreme=leg_ext,
                sweep_extreme=sw_e,
                sweep_recent=sw_recent,
                liquidity_levels=liq_levels,
                d1_ema=self.d_ctx.ema if self.d_ctx else None,
                counter_trend=self.s_ct,
                points=pts,
                model=model,
            ),
            self.ecfg,
        )
        if not result.ok or result.signal is None:
            self.last_zone_idx = b_idx
            reason = result.reject_reason or "REJECTED"
            self.rej[reason] = self.rej.get(reason, 0) + 1
            return
        if (cfg.need_sweep_main or self.s_ct) and lq_p == 0:
            self.last_zone_idx = b_idx
            self.rej["NO RECENT LIQUIDITY SWEEP"] = self.rej.get("NO RECENT LIQUIDITY SWEEP", 0) + 1
            return

        sig: TradeSignal = result.signal
        self.t_dir = self.s_dir
        self.t_mode = self.s_mode
        self.t_mode_idx = 5 if self.s_ct else 3 if is_momo else 0 if self.s_mode == 1 else 1 if self.s_mode == 2 else 2
        self.t_kind = b_kind
        self.t_points = pts
        self.t_grade = sig.grade
        self.t_risk_mult = sig.risk_multiplier
        self.t_session = self._session_name()
        self.t_conf = cfg.confirm_entry
        self.t_instant = False
        self.t_ct = self.s_ct
        self.entry = sig.entry
        self.sl = sig.stop
        self.cur_sl = sig.stop
        self.tp = sig.target
        self.risk = sig.risk
        self.tp_rr = sig.rr
        self.safe_lvl = (
            sig.entry + cfg.safe_exit_r * sig.risk
            if self.s_dir == 1
            else sig.entry - cfg.safe_exit_r * sig.risk
        )
        self.safe_shown = False
        self.setup_bar = self.i
        self.fill_bar = None
        self.partial_done = False
        self.banked = 0.0
        self.z_touched = False
        self.brk_seen = False
        self.z_touch_bar = None
        self.sel_lo = b_lo
        self.sel_hi = b_hi
        self.last_zone_idx = b_idx
        self.momo_setup = is_momo
        self.stage = PENDING
        self._emit(
            "setup",
            side=self.s_dir,
            entry=sig.entry,
            stop=sig.stop,
            target=sig.target,
            risk=sig.risk,
            rr=sig.rr,
            model=model,
            grade=sig.grade,
            counter_trend=self.s_ct,
            reason="MAIN CHAIN",
        )

    # ---------------------------------------------------------------- pending
    def _pending(self) -> None:
        cfg = self.cfg
        if self.stage != PENDING or self.setup_bar is None or self.i <= self.setup_bar:
            return
        filled = False
        conf_fail = False
        rk_now: float | None = None
        rw_now: float | None = None
        if self.t_conf:
            if not self.z_touched and self.sel_lo is not None and self.sel_hi is not None and self.high >= self.sel_lo and self.low <= self.sel_hi:
                self.z_touched = True
                self.z_touch_bar = self.i
            brk = self.m15_ev > 0 if self.t_dir == 1 else self.m15_ev < 0
            if self.z_touched and brk:
                self.brk_seen = True
            if self.z_touched and self.brk_seen and self._session_ok():
                if self.t_dir == 1 and self.entry is not None and self.sl is not None and self.tp is not None:
                    rk_now = self.close - self.sl
                    rw_now = self.tp - self.close
                elif self.t_dir == -1 and self.entry is not None and self.sl is not None and self.tp is not None:
                    rk_now = self.sl - self.close
                    rw_now = self.close - self.tp
                if rk_now is not None and rw_now is not None and rk_now > 0 and rw_now / rk_now >= cfg.conf_min_rr and rk_now <= cfg.max_stop_atr * _nz(self.s_atr):
                    filled = True
                else:
                    conf_fail = True
        else:
            if self.t_dir == 1 and self.entry is not None:
                filled = self.low <= self.entry and self._session_ok()
            elif self.t_dir == -1 and self.entry is not None:
                filled = self.high >= self.entry and self._session_ok()

        p_failed = False
        if not filled and self.sl is not None:
            p_failed = self.close < self.sl if self.t_dir == 1 else self.close > self.sl
        p_expired = self.i - self.setup_bar > cfg.expiry_b
        p_missed = False
        if not filled and not self.t_conf and self.entry is not None and self.risk is not None:
            p_missed = (
                self.high >= self.entry + cfg.miss_r * self.risk
                if self.t_dir == 1
                else self.low <= self.entry - cfg.miss_r * self.risk
            )

        if p_failed or p_expired or p_missed or conf_fail:
            self.attempts_today += 1
            if cfg.count_cancels:
                self.setups_today += 1
            self.invalid_reason = (
                "ZONE FAILED" if p_failed else "ENTRY EXPIRED" if p_expired else "CONFIRMATION RR TOO LOW" if conf_fail else "MISSED - RAN AWAY"
            )
            self.rej[self.invalid_reason] = self.rej.get(self.invalid_reason, 0) + 1
            self._clear_pending()
            self._emit("cancel", reason=self.invalid_reason)
            if self.setups_today >= cfg.max_setups or self.attempts_today >= cfg.max_attempts:
                self.stage = DONE
            elif self.s_mode == 4:
                self.stage = self.ch_prev_stage
                self.s_dir = self.ch_prev_dir
                self.s_mode = self.ch_prev_mode
            elif self.momo_setup:
                self.stage = RUNAWAY
            else:
                self.stage = WAIT_TOUCH
                self.touch_bar = self.touch_time = self.touch_h1_open = None
                self.in_run = False
                self.run_open = None
                self.cisd_dev = False
            return

        if not filled:
            return

        self.stage = IN_TRADE
        self.fill_bar = self.i
        self.cur_sl = self.sl
        self.partial_done = False
        self.banked = 0.0
        self.safe_shown = False
        if self.t_conf:
            if rk_now is None or rw_now is None:
                return
            self.entry = self.close
            self.risk = rk_now
            self.tp_rr = rw_now / rk_now
            self.safe_lvl = (
                self.entry + cfg.safe_exit_r * self.risk
                if self.t_dir == 1
                else self.entry - cfg.safe_exit_r * self.risk
            )
        self._clear_pending()
        self._emit(
            "entry",
            side=self.t_dir,
            entry=self.entry,
            stop=self.sl,
            target=self.tp,
            risk=self.risk,
            rr=self.tp_rr,
            model="CHoCH" if self.s_mode == 4 else "CHAIN",
            grade=self.t_grade,
            counter_trend=self.t_ct,
            reason="CONFIRMATION FILL" if self.t_conf else "LIMIT FILL",
        )

    # ----------------------------------------------------------- trade manager
    def _manage_trade(self) -> None:
        cfg = self.cfg
        if self.stage != IN_TRADE or self.fill_bar is None:
            return
        if not (self.i > self.fill_bar or not (self.t_conf or self.t_instant)):
            return
        on_fill_bar = self.i == self.fill_bar
        stop_hit = False
        if self.cur_sl is not None:
            stop_hit = self.low <= self.cur_sl if self.t_dir == 1 else self.high >= self.cur_sl
        exit_px: float | None = None
        exit_why = ""
        if stop_hit:
            exit_px = self.cur_sl
            exit_why = "SL (after partial)" if self.partial_done else "SL"
        elif not on_fill_bar:
            if (
                not self.partial_done
                and cfg.partial_pct > 0
                and self.entry is not None
                and self.risk is not None
                and (
                    self.high >= self.entry + cfg.partial_r * self.risk
                    if self.t_dir == 1
                    else self.low <= self.entry - cfg.partial_r * self.risk
                )
            ):
                self.partial_done = True
                self.banked = (cfg.partial_pct / 100.0) * cfg.partial_r
                stop_keep = 0.0 if cfg.sl_after_partial == "Breakeven" else 1.0 if cfg.sl_after_partial == "Original stop" else 0.5
                self.cur_sl = (
                    self.entry - stop_keep * self.risk
                    if self.t_dir == 1
                    else self.entry + stop_keep * self.risk
                )

            # Trailing stop: lock in profit as price moves in our favor.
            if cfg.trail_atr > 0 and self.cur_sl is not None and self.s_atr is not None:
                trail_dist = cfg.trail_atr * _nz(self.s_atr)
                if self.t_dir == 1:
                    new_sl = self.high - trail_dist
                    if new_sl > self.cur_sl:
                        self.cur_sl = new_sl
                elif self.t_dir == -1:
                    new_sl = self.low + trail_dist
                    if new_sl < self.cur_sl:
                        self.cur_sl = new_sl
            if (
                not self.safe_shown
                and self.safe_lvl is not None
                and (self.high >= self.safe_lvl if self.t_dir == 1 else self.low <= self.safe_lvl)
            ):
                self.safe_shown = True
                if cfg.exit_at_safe:
                    exit_px = self.safe_lvl
                    exit_why = "SAFE"
            if exit_px is None and self.tp is not None and (self.high >= self.tp if self.t_dir == 1 else self.low <= self.tp):
                exit_px = self.tp
                exit_why = "TP"
            if exit_px is None and self.i - self.fill_bar >= cfg.max_hold_b:
                exit_px = self.close
                exit_why = "TIME"

        if exit_px is None or self.entry is None or self.risk is None or self.risk <= 0:
            return

        rem_frac = 1.0 - cfg.partial_pct / 100.0 if self.partial_done else 1.0
        ex_r = (exit_px - self.entry) / self.risk if self.t_dir == 1 else (self.entry - exit_px) / self.risk
        raw_r = self.banked + rem_frac * ex_r - cfg.cost_price / self.risk
        sized_r = raw_r * self.t_risk_mult
        is_win = raw_r > 0.05
        is_loss = raw_r < -0.05
        self.trades += 1
        self.total_raw_r += raw_r
        self.total_sized_r += sized_r
        if is_win:
            self.wins += 1
        elif is_loss:
            self.losses += 1
            self.week_losses += 1
        else:
            self.bes += 1
        self.setups_today += 1
        if self.t_ct:
            self.ct_today += 1
        self.attempts_today += 1
        self.gate_paused = 0
        self._emit(
            "exit",
            side=self.t_dir,
            entry=self.entry,
            stop=self.cur_sl,
            target=self.tp,
            risk=self.risk,
            rr=self.tp_rr,
            model="CHoCH" if self.s_mode == 4 else "CHAIN",
            grade=self.t_grade,
            counter_trend=self.t_ct,
            reason=exit_why,
            raw_r=raw_r,
            sized_r=sized_r,
            exit_price=exit_px,
        )

        can_re = (
            self.setups_today < cfg.max_setups
            and self.attempts_today < cfg.max_attempts
            and self.week_losses < cfg.week_loss_lim
            and (cfg.rearm_after_win if (is_win or not is_loss) else cfg.rearm_after_loss)
        )
        setups_left = (
            self.setups_today < cfg.max_setups
            and self.attempts_today < cfg.max_attempts
            and self.week_losses < cfg.week_loss_lim
        )
        if self.s_mode == 4:
            if setups_left:
                self.stage = self.ch_prev_stage
                self.s_dir = self.ch_prev_dir
                self.s_mode = self.ch_prev_mode
            else:
                self.stage = DONE
        elif can_re:
            self.last_zone_idx = self.i
            self.min_zone_bar = self.i
            if self.momo_setup:
                self.stage = RUNAWAY
            else:
                self.stage = WAIT_M15
                self.cisd_bar = self.i
                self.leg_hi = self.m_range_hi[self.i]
                self.leg_lo = self.m_range_lo[self.i]
        elif setups_left and cfg.use_choch:
            self.stage = CHOCH
        else:
            self.stage = DONE
        if self.week_losses >= cfg.week_loss_lim:
            self.invalid_reason = "WEEKLY LOSS LIMIT"
