"""Print example LONG / SHORT entry, stop and target calculations.

These are the exact formulas from the Pine indicator. They do not yet find the
setup; the engine will pass the real zone/swing/sweep values into these builders.
"""

from __future__ import annotations

from engine import (
    LONG,
    SHORT,
    ChochSetup,
    ExecutionConfig,
    MainSetup,
    build_choch_signal,
    build_main_signal,
    format_signal,
)

CFG = ExecutionConfig()


def show(label: str, result) -> None:
    if result.ok and result.signal is not None:
        print(f"{label:<22} {format_signal(result.signal)}")
    else:
        print(f"{label:<22} SKIPPED: {result.reject_reason}")


def main() -> None:
    show(
        "Main chain LONG",
        build_main_signal(
            MainSetup(
                side=LONG,
                zone_lo=1.0800,
                zone_hi=1.0820,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0780,
                liquidity_levels=(1.0890,),
                points=9,
                model="CRT",
            ),
            CFG,
        ),
    )
    show(
        "Main chain SHORT",
        build_main_signal(
            MainSetup(
                side=SHORT,
                zone_lo=1.0820,
                zone_hi=1.0840,
                stop_atr=0.0020,
                daily_atr=0.0100,
                protected_level=1.0860,
                liquidity_levels=(1.0750,),
                points=6,
                model="CONT",
            ),
            CFG,
        ),
    )
    show(
        "CHoCH retest LONG",
        build_choch_signal(
            ChochSetup(
                side=LONG,
                entry=1.0810,
                leg_extreme=1.0780,
                stop_atr=0.0020,
                daily_atr=0.0100,
                liquidity_levels=(1.0870,),
            ),
            CFG,
        ),
    )
    show(
        "CHoCH instant SHORT",
        build_choch_signal(
            ChochSetup(
                side=SHORT,
                entry=1.0830,
                leg_extreme=1.0860,
                stop_atr=0.0020,
                daily_atr=0.0100,
                instant=True,
            ),
            CFG,
        ),
    )


if __name__ == "__main__":
    main()
