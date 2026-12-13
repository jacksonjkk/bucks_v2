"""H1 context: ATR, EMA, structure and CHoCH/BOS events."""

from __future__ import annotations

from dataclasses import dataclass

from .candles import Candle, closes, highs, lows, opens
from .config import EngineConfig
from .indicators import atr, ema, pivot_high, pivot_low
from .structure import Structure, update as update_structure


@dataclass(frozen=True)
class H1Context:
    epoch: int
    open: float
    high: float
    low: float
    close: float
    atr: float | None
    ema: float | None
    trend: int
    ev: int
    shifting: bool

    @property
    def close_epoch(self) -> int:
        return self.epoch + 3600


def run_h1(candles: list[Candle], cfg: EngineConfig | None = None) -> list[H1Context]:
    cfg = cfg or EngineConfig()
    if not candles:
        return []

    op, hi, lo, cl = opens(candles), highs(candles), lows(candles), closes(candles)
    atr_v = atr(hi, lo, cl, 14)
    ema_v = ema(cl, cfg.h1_ema_len)
    pv_h = pivot_high(hi, cfg.s_piv_len, cfg.s_piv_len)
    pv_l = pivot_low(lo, cfg.s_piv_len, cfg.s_piv_len)
    struct = Structure()
    out: list[H1Context] = []

    for i, candle in enumerate(candles):
        ev = update_structure(
            struct,
            pv_h[i],
            pv_l[i],
            cfg.s_piv_len,
            i,
            candle.high,
            candle.low,
            candle.close,
        )
        out.append(
            H1Context(
                epoch=candle.epoch,
                open=candle.open,
                high=candle.high,
                low=candle.low,
                close=candle.close,
                atr=atr_v[i],
                ema=ema_v[i],
                trend=struct.trend,
                ev=ev,
                shifting=struct.shifting,
            )
        )
    return out
