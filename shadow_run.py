"""Replay the ported engine over stored candles in shadow mode.

This never sends alerts or places orders. It prints the setup / entry / exit
events the engine would have produced, plus stage and rejection statistics.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import datetime, timezone

from engine.candles import load_candles, load_d1_seeded
from engine.shadow import ShadowEngine
from store import DB_PATH, connect


def _fmt_epoch(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def _fmt_price(value: float | None) -> str:
    return "-" if value is None else f"{value:.5f}"


def _fmt_r(value: float | None) -> str:
    return "-" if value is None else f"{value:+.2f}R"


def _event_line(event) -> str:  # noqa: ANN001 - simple display helper
    parts = [f"{_fmt_epoch(event.epoch)}  {event.kind.upper():8s} {event.direction:4s}"]
    if event.model:
        parts.append(event.model)
    if event.grade:
        parts.append(event.grade)
    if event.entry is not None:
        parts.append(
            f"@ {_fmt_price(event.entry)}  SL {_fmt_price(event.stop)}  "
            f"TP {_fmt_price(event.target)}  {event.rr:.2f}R"
        )
    if event.raw_r is not None:
        parts.append(f"raw {_fmt_r(event.raw_r)}  sized {_fmt_r(event.sized_r)}")
    if event.reason:
        parts.append(event.reason)
    return "  ".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Shadow-run the Buckshots SMC engine on stored candles.")
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--symbol", default="frxEURUSD")
    parser.add_argument("--m15-limit", type=int, default=None)
    parser.add_argument("--h1-limit", type=int, default=None)
    parser.add_argument("--d1-limit", type=int, default=None)
    parser.add_argument("--no-seed", action="store_true", help="Ignore the D1_SEED timeframe.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable output.")
    args = parser.parse_args()

    conn = connect(args.db)
    m15 = load_candles(conn, args.symbol, "M15", args.m15_limit)
    h1 = load_candles(conn, args.symbol, "H1", args.h1_limit)
    primary_d1 = load_candles(conn, args.symbol, "D1")
    d1 = primary_d1 if args.no_seed else load_d1_seeded(conn, args.symbol)
    seed_used = max(0, len(d1) - len(primary_d1))
    if args.d1_limit is not None:
        d1 = d1[-args.d1_limit :]
    conn.close()

    if not m15 or not h1 or not d1:
        raise SystemExit("Missing candles. Run fetch_history.py first.")

    result = ShadowEngine().run(m15, d1, h1)

    if args.json:
        print(
            json.dumps(
                {
                    "symbol": args.symbol,
                    "d1_seed_bars_used": seed_used,
                    "result": asdict(result),
                    "events": [asdict(event) for event in result.events],
                },
                indent=2,
            )
        )
        return

    print(f"Symbol: {args.symbol}")
    print(
        f"M15: {len(m15)} bars  {_fmt_epoch(m15[0].epoch)} -> {_fmt_epoch(m15[-1].epoch)}"
    )
    print(
        f"H1:  {len(h1)} bars  {_fmt_epoch(h1[0].epoch)} -> {_fmt_epoch(h1[-1].epoch)}"
    )
    print(
        f"D1:  {len(d1)} bars  {_fmt_epoch(d1[0].epoch)} -> {_fmt_epoch(d1[-1].epoch)}"
        f"  (seed warm-up bars: {seed_used})"
    )
    print(
        f"Result: final stage {result.final_stage}, bias {result.final_bias:+d}, "
        f"{result.trades} trades ({result.wins}W/{result.losses}L/{result.break_evens}BE)"
    )
    if result.trades:
        print(
            f"R: raw {result.total_raw_r:+.2f}, sized {result.total_sized_r:+.2f}"
        )
    print("\nStage bars:")
    for stage, bars in sorted(result.stage_bars.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {stage:12s} {bars:5d}")
    if result.rejections:
        print("\nRejections:")
        for reason, count in sorted(result.rejections.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"  {reason:32s} {count:4d}")
    print("\nEvents:")
    if not result.events:
        print("  (none)")
    for event in result.events:
        print("  " + _event_line(event))


if __name__ == "__main__":
    main()
