"""Default inputs for the ported Buckshots SMC v6.4 engine.

Defaults implement the supplied strict D1 → H1 → M15 requirements.
Optional models require explicit opt-in; TradingView parity remains unverified.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EngineConfig:
    # D1 bias
    ema_len: int = 200
    atr_len: int = 14
    ema_slope_lb: int = 10
    use_slope: bool = False
    range_lb: int = 20
    macro_lb: int = 40
    persist_days: int = 3
    use_cont: bool = True
    use_pullback: bool = False
    trend_fallback: bool = False
    require_counter: bool = True
    need_poi_interact: bool = True
    inter_tol_atr: float = 0.25
    live_ema_gate: bool = True
    low_vol_min: float = 0.7
    cot_bias: str = "Disabled"

    # D1 POIs
    use_fvg_d: bool = True
    use_ifvg_d: bool = True
    use_ob_d: bool = True
    use_breaker_d: bool = True
    use_disp_d: bool = True
    disp_mult_d: float = 1.5
    body_lb_d: int = 10
    max_poi_age_d: int = 60
    max_touch_d: int = 3
    strict_pd: bool = True
    refine_zones: bool = True
    max_zone_atr: float = 0.5
    min_score_crt: int = 3
    min_score_cont: int = 3
    min_score_pb: int = 5
    dist_crt: float = 4.0
    dist_cont: float = 3.0
    dist_pb: float = 2.5

    # D1 touch / H1 confirmation
    touch_tol_atr: float = 0.1
    inval_atr: float = 0.25
    h1_lookback: int = 18
    use_h1_mss: bool = False
    cisd_body_atr: float = 0.4
    cisd_close_str: float = 0.5
    h1_ema_len: int = 21

    # M15 POIs
    use_fvg_m: bool = True
    use_ifvg_m: bool = True
    use_ob_m: bool = True
    use_breaker_m: bool = True
    use_disp_m: bool = True
    disp_mult_m: float = 1.5
    body_lb_m: int = 10
    use_volume: bool = True
    vol_mult: float = 1.3
    strict_pdm: bool = True
    min_m_score: int = 2
    entry_mode: str = "Zone 50%"
    search_expiry: int = 48
    expiry_bars: int = 32

    # Sessions
    use_london: bool = True
    ldn_start: int = 7
    ldn_end: int = 11
    use_new_york: bool = True
    ny_start: int = 8
    ny_end: int = 12
    sess_mode: str = "Strict (search in session only)"

    # Stops / targets
    stop_mode: str = "Protected swing"
    piv_len: int = 3
    buffer_atr: float = 0.15
    sl_beyond_sweep: bool = True
    min_stop_atr: float = 0.5
    max_stop_atr: float = 1.0
    safe_exit_r: float = 1.5
    exit_at_safe: bool = True
    min_rr: float = 2.0
    fixed_target_r: float = 3.0
    max_rr: float = 6.0
    partial_r: float = 1.0
    partial_pct: float = 50.0
    sl_after_partial: str = "Breakeven"
    max_hold_bars: int = 96
    miss_r: float = 1.0
    week_loss_lim: int = 2
    cost_price: float = 0.0
    trail_atr: float = 1.0

    # Momentum / daily limits
    use_momo: bool = False
    run_move_atr: float = 0.6
    run_away_atr: float = 0.4
    momo_lb: int = 48
    min_score_momo: int = 3
    max_setups: int = 2
    count_cancels: bool = False
    max_attempts: int = 6
    rearm_after_win: bool = False
    rearm_after_loss: bool = False

    # Grades
    min_grade_pts: int = 1
    grade_ap_min: int = 7
    grade_a_min: int = 4
    b_rr_min: float = 2.5
    risk_mult_ap: float = 1.0
    risk_mult_a: float = 0.75
    risk_mult_b: float = 0.5

    # Structure
    s_piv_len: int = 3
    d_piv_len: int = 3
    struct_mode: str = "CHoCH only"
    gate_mode: str = "Block"
    pause_shift: bool = False
    confirm_entry: bool = True
    conf_min_rr: float = 1.25

    # Liquidity
    use_lq: bool = True
    lq_use_pw: bool = True
    use_lq_eq: bool = True
    eq_tol_h1: float = 0.3
    use_ts: bool = True
    ts_len: int = 20
    ts_min_age: int = 4
    reclaim_bars: int = 8
    lq_age_hours: float = 24.0
    need_sweep_main: bool = False

    # CHoCH
    use_choch: bool = False
    ch_sweep_req: bool = True
    ch_sweep_bars: int = 24
    ch_entry: str = "Retest of CHoCH zone"
    ch_lvl_fallback: bool = True
    ch_strict_pd: bool = True
    ch_min_rr: float = 1.5
    ch_max_r: float = 3.0
    ch_risk: float = 0.75
    diag_bars: int = 48
    ch_instant: bool = True
    ch_inst_r: float = 2.0
    ch_need_h1: bool = True

    # CHoCH quality
    q_min_pass: int = 2
    q_disp_mult: float = 1.2
    q_loc_max: float = 0.6

    # Counter-trend
    ct_on: bool = False
    ct_d1: bool = False
    ct_choch: bool = False
    ct_stretch_atr: float = 1.0
    ct_close_str: float = 0.6
    ct_min_score_d: int = 4
    ct_min_pts: int = 5
    ct_min_rr: float = 2.5
    ct_max_r: float = 4.0
    ct_risk: float = 0.5
    ct_max_per_day: int = 1
    ct_ema_cap: bool = True
    ct_need_shift: bool = True

    # Derived for a 15-minute chart
    tf_seconds: int = 900

    @property
    def tf_k(self) -> float:
        return 900.0 / self.tf_seconds

    @property
    def bars_per_day(self) -> int:
        return round(86400.0 / self.tf_seconds)

    @property
    def expiry_b(self) -> int:
        return max(2, round(self.expiry_bars * self.tf_k))

    @property
    def search_exp_b(self) -> int:
        return max(2, round(self.search_expiry * self.tf_k))

    @property
    def max_hold_b(self) -> int:
        return max(2, round(self.max_hold_bars * self.tf_k))

    @property
    def ch_sweep_b(self) -> int:
        return max(1, round(self.ch_sweep_bars * self.tf_k))

    @property
    def diag_b(self) -> int:
        return max(2, round(self.diag_bars * self.tf_k))

    @property
    def reclaim_b(self) -> int:
        return max(1, round(self.reclaim_bars * self.tf_k))

    @property
    def lq_age_b(self) -> int:
        return max(2, round(self.lq_age_hours * 3600.0 / self.tf_seconds))

    @property
    def momo_lb_b(self) -> int:
        return max(6, round(self.momo_lb * self.tf_k))

    @property
    def m_zone_age(self) -> int:
        return self.bars_per_day * 3

    @property
    def session_strict(self) -> bool:
        return self.sess_mode == "Strict (search in session only)"

    @property
    def session_off(self) -> bool:
        return self.sess_mode == "Off (trade anytime)"
