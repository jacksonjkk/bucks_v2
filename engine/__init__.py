"""Signal engine: exact port of the Buckshots SMC execution rules."""

from .execution import (
    ExecutionResult,
    build_choch_signal,
    build_main_signal,
    format_signal,
    nearest_liquidity,
    protected_swing,
)
from .models import (
    LONG,
    SHORT,
    ChochSetup,
    ExecutionConfig,
    MainSetup,
    TradeSignal,
)

__all__ = [
    "LONG",
    "SHORT",
    "ExecutionConfig",
    "MainSetup",
    "ChochSetup",
    "TradeSignal",
    "ExecutionResult",
    "build_main_signal",
    "build_choch_signal",
    "nearest_liquidity",
    "protected_swing",
    "format_signal",
]
