"""Application services shared by the CLI and the web UI.

The service is a signal provider only: it replays closed candles, maps entry
and exit events into signal rows, and stores the result. It never sends alerts
or executes trades.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from engine.candles import load_candles, load_d1_seeded
from engine.config import EngineConfig
from engine.shadow import ShadowEngine, SignalEvent
from store import (
    DB_PATH,
    connect,
    get_meta,
    replace_symbol_signals,
    set_meta,
    signal_stats,
)
from symbols import pair_name

ENGINE_VERSION = "buckshots-strict-v1"
DEFAULT_SYMBOL = "frxEURUSD"
DEFAULT_TIMEFRAME = "M15"


def utc_iso(epoch: int | float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()


def now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _candle_quality(conn: sqlite3.Connection, symbol: str) -> dict[str, Any]:
    cutoff = int(datetime.now(tz=timezone.utc).timestamp()) - 24 * 60 * 60
    rows = conn.execute(
        """
        SELECT open, high, low, close
        FROM candles
        WHERE symbol = ? AND timeframe = 'M15' AND epoch >= ?
        ORDER BY epoch DESC
        LIMIT 96
        """,
        (symbol, cutoff),
    ).fetchall()
    upper_wicks = []
    lower_wicks = []
    for row in rows:
        candle_range = float(row["high"]) - float(row["low"])
        if candle_range <= 0:
            continue
        upper_wicks.append((float(row["high"]) - max(float(row["open"]), float(row["close"]))) / candle_range * 100)
        lower_wicks.append((min(float(row["open"]), float(row["close"])) - float(row["low"])) / candle_range * 100)

    quarantine_exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'quarantined_candles'"
    ).fetchone()
    rejected = None
    if quarantine_exists:
        rejected = conn.execute(
            """
            SELECT COUNT(*) FROM quarantined_candles
            WHERE symbol = ? AND quarantined_at >= datetime('now', '-1 day')
            """,
            (symbol,),
        ).fetchone()[0]

    return {
        "rejections_24h": int(rejected) if rejected is not None else None,
        "wick_bars_24h": len(upper_wicks),
        "avg_top_wick_pct": round(sum(upper_wicks) / len(upper_wicks), 1) if upper_wicks else None,
        "avg_bottom_wick_pct": round(sum(lower_wicks) / len(lower_wicks), 1) if lower_wicks else None,
        "min_rr": EngineConfig().min_rr,
    }


def _session_gates(now: datetime | None = None) -> dict[str, bool]:
    now = now or datetime.now(tz=timezone.utc)
    config = EngineConfig()
    london_hour = now.astimezone(ZoneInfo("Europe/London")).hour
    new_york_hour = now.astimezone(ZoneInfo("America/New_York")).hour
    return {
        "london": config.use_london and config.ldn_start <= london_hour < config.ldn_end,
        "new_york": config.use_new_york and config.ny_start <= new_york_hour < config.ny_end,
    }


FORWARD_ONLY_META_KEY = "forward_only_started_at_epoch"


def _forward_only_enabled() -> bool:
    return os.environ.get("FORWARD_ONLY_SIGNALS", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def _stored_forward_only_cutoff(conn: sqlite3.Connection) -> int | None:
    """Read the persisted forward-only start epoch without initializing it."""

    if not _forward_only_enabled():
        return None
    value = get_meta(conn, FORWARD_ONLY_META_KEY)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _forward_only_cutoff(conn: sqlite3.Connection) -> int | None:
    """Return the signal cutoff, initializing (and purging history) once.

    The first signal run on a database stamps the current time: signals
    opened before that moment are deleted, and every later replay only
    stores signals opened at or after it. Candles are still stored and
    replayed in full, so the engine state is warmed up; only the stored
    signal rows are forward-only. Set FORWARD_ONLY_SIGNALS=0 to disable.
    """

    if not _forward_only_enabled():
        return None
    cutoff = _stored_forward_only_cutoff(conn)
    if cutoff is not None:
        return cutoff
    cutoff = int(datetime.now(tz=timezone.utc).timestamp())
    set_meta(conn, FORWARD_ONLY_META_KEY, cutoff)
    with conn:
        conn.execute(
            "DELETE FROM signals WHERE opened_epoch IS NULL OR opened_epoch < ?",
            (cutoff,),
        )
    return cutoff


def _status_for_exit(reason: str, raw_r: float | None) -> str:
    label = reason.upper()
    if label.startswith("TP"):
        return "TP"
    if label.startswith("SL"):
        return "SL"
    if label.startswith("SAFE") or label.startswith("TIME"):
        return "CLOSED"
    if raw_r is not None and abs(raw_r) <= 0.05:
        return "BE"
    return "CLOSED"


def signals_from_events(symbol: str, events: Iterable[SignalEvent]) -> list[dict[str, Any]]:
    """Pair entry and exit events into one row per completed or open trade."""

    records: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    inserted_at = now_iso()

    for event in events:
        if event.kind == "entry":
            if current is not None:
                records.append(current)
            current = {
                "id": f"{ENGINE_VERSION}:{symbol}:{event.side}:{event.epoch}",
                "symbol": symbol,
                "side": event.direction,
                "setup": event.model or "SIGNAL",
                "model": event.model,
                "grade": event.grade,
                "entry": event.entry,
                "sl": event.stop,
                "tp": event.target,
                "rr": event.rr,
                "risk": event.risk,
                "status": "OPEN",
                "reason": event.reason,
                "opened_epoch": event.epoch,
                "opened_at": utc_iso(event.epoch),
                "closed_epoch": None,
                "closed_at": None,
                "exit_price": None,
                "raw_r": None,
                "sized_r": None,
                "counter_trend": 1 if event.counter_trend else 0,
                "timeframe": DEFAULT_TIMEFRAME,
                "created_at": inserted_at,
                "updated_at": inserted_at,
                "engine_version": ENGINE_VERSION,
            }
            continue

        if event.kind != "exit" or current is None:
            continue

        status = _status_for_exit(event.reason, event.raw_r)
        exit_price = event.exit_price
        if exit_price is None:
            if status == "TP":
                exit_price = event.target
            elif status == "SL":
                exit_price = event.stop
            elif status == "BE":
                exit_price = event.entry
        current.update(
            {
                "status": status,
                "reason": event.reason or status,
                "closed_epoch": event.epoch,
                "closed_at": utc_iso(event.epoch),
                "exit_price": exit_price,
                "raw_r": event.raw_r,
                "sized_r": event.sized_r,
                "updated_at": utc_iso(event.epoch),
            }
        )
        records.append(current)
        current = None

    if current is not None:
        records.append(current)
    return records


def _forward_only_records(
    records: Iterable[dict[str, Any]], cutoff: int | None
) -> list[dict[str, Any]]:
    if cutoff is None:
        return list(records)
    return [
        record
        for record in records
        if int(record.get("opened_epoch") or 0) >= cutoff
    ]


def _forward_trade_metrics(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    closed = [
        record
        for record in records
        if record.get("closed_epoch") is not None and record.get("raw_r") is not None
    ]
    raw_results = [float(record["raw_r"]) for record in closed]
    sized_results = [float(record.get("sized_r") or 0) for record in closed]
    return {
        "trades": len(closed),
        "wins": sum(value > 0.05 for value in raw_results),
        "losses": sum(value < -0.05 for value in raw_results),
        "break_evens": sum(abs(value) <= 0.05 for value in raw_results),
        "total_raw_r": sum(raw_results),
        "total_sized_r": sum(sized_results),
    }


def _series_meta(conn: sqlite3.Connection, symbol: str, timeframe: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT COUNT(*) AS count, MIN(epoch) AS first_epoch, MAX(epoch) AS last_epoch
        FROM candles WHERE symbol = ? AND timeframe = ?
        """,
        (symbol, timeframe),
    ).fetchone()
    return {
        "count": int(row["count"]),
        "first": utc_iso(row["first_epoch"]),
        "last": utc_iso(row["last_epoch"]),
        "last_epoch": int(row["last_epoch"]) if row["last_epoch"] is not None else None,
    }


def data_status(conn: sqlite3.Connection, symbol: str) -> dict[str, Any]:
    m15 = _series_meta(conn, symbol, "M15")
    h1 = _series_meta(conn, symbol, "H1")
    d1 = _series_meta(conn, symbol, "D1")
    seed = _series_meta(conn, symbol, "D1_SEED")
    last_m15 = m15["last_epoch"]
    age_minutes = (
        round(max(0.0, (datetime.now(tz=timezone.utc).timestamp() - last_m15) / 60.0), 1)
        if last_m15 is not None
        else None
    )
    last_run = get_meta(conn, f"last_run:{symbol}")
    return {
        "symbol": symbol,
        "pair": pair_name(symbol),
        "m15": m15,
        "h1": h1,
        "d1": d1,
        "d1_seed_count": seed["count"],
        "m15_age_minutes": age_minutes,
        "last_run": last_run,
        "quality": _candle_quality(conn, symbol),
    }


def list_symbols(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT symbol, MAX(epoch) AS last_epoch
        FROM candles
        WHERE timeframe = 'M15'
        GROUP BY symbol
        ORDER BY symbol
        """
    ).fetchall()
    return [str(row["symbol"]) for row in rows]


def app_status(conn: sqlite3.Connection) -> dict[str, Any]:
    symbols = list_symbols(conn)
    now = datetime.now(tz=timezone.utc)
    return {
        "mode": "signals",
        "engine_version": ENGINE_VERSION,
        "now": now.isoformat(),
        "session_gates": _session_gates(now),
        "default_symbol": DEFAULT_SYMBOL if DEFAULT_SYMBOL in symbols else (symbols[0] if symbols else None),
        "symbols": [data_status(conn, symbol) for symbol in symbols],
        "last_run": get_meta(conn, "last_run"),
        "signals_from": utc_iso(_stored_forward_only_cutoff(conn)),
        "stats": signal_stats(conn),
    }


def run_shadow_for_symbol(
    conn: sqlite3.Connection,
    symbol: str,
    config: EngineConfig | None = None,
) -> dict[str, Any]:
    m15 = load_candles(conn, symbol, "M15")
    h1 = load_candles(conn, symbol, "H1")
    d1 = load_d1_seeded(conn, symbol)
    if not m15 or not h1 or not d1:
        raise ValueError(
            f"No complete candle set for {symbol}. Use `/api/sync` to fetch pair data first."
        )

    result = ShadowEngine(config or EngineConfig()).run(m15, d1, h1)
    records = signals_from_events(symbol, result.events)
    cutoff = _forward_only_cutoff(conn)
    records = _forward_only_records(records, cutoff)
    forward_metrics = _forward_trade_metrics(records)
    replace_symbol_signals(conn, symbol, records)
    from dataclasses import asdict
    import json
    import hashlib
    with conn:
        conn.executemany(
            "INSERT OR IGNORE INTO strategy_events (engine_version, symbol, event_key, payload) VALUES (?, ?, ?, ?)",
            [(ENGINE_VERSION, symbol, hashlib.sha256(json.dumps(asdict(event), sort_keys=True).encode()).hexdigest(), json.dumps(asdict(event)))
             for index, event in enumerate(result.events)],
        )

    primary_d1 = load_candles(conn, symbol, "D1")
    summary = {
        "at": now_iso(),
        "symbol": symbol,
        "pair": pair_name(symbol),
        "engine_version": ENGINE_VERSION,
        "strategy_profile": "strict-main-chain",
        "parity_verified": False,
        "costs_included": False,
        "data_stale": datetime.now(timezone.utc).timestamp() - (m15[-1].epoch + 900) > 1800,
        "execution_permitted": False,
        "final_stage": result.final_stage,
        "final_bias": result.final_bias,
        "trades": forward_metrics["trades"],
        "wins": forward_metrics["wins"],
        "losses": forward_metrics["losses"],
        "break_evens": forward_metrics["break_evens"],
        "total_raw_r": round(forward_metrics["total_raw_r"], 2),
        "total_sized_r": round(forward_metrics["total_sized_r"], 2),
        "m15_bars": len(m15),
        "h1_bars": len(h1),
        "d1_bars": len(d1),
        "d1_primary_bars": len(primary_d1),
        "d1_seed_bars": max(0, len(d1) - len(primary_d1)),
        "m15_first": utc_iso(m15[0].epoch),
        "m15_last": utc_iso(m15[-1].epoch),
        "signals": len(records),
        "signals_from": utc_iso(cutoff),
        "rejections": result.rejections,
        "stage_bars": result.stage_bars,
    }
    set_meta(conn, "last_run", summary)
    set_meta(conn, f"last_run:{symbol}", summary)
    return summary


def signal_payload(
    conn: sqlite3.Connection,
    symbol: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    from store import list_signals

    rows = [enrich_signal(row) for row in list_signals(conn, symbol=symbol, status=status, limit=limit)]
    return {"signals": rows, "stats": signal_stats(conn, symbol)}


def enrich_signal(row: dict[str, Any]) -> dict[str, Any]:
    row["counter_trend"] = bool(row["counter_trend"])
    row["pair"] = pair_name(str(row["symbol"]))
    return row


def seed_demo_if_empty(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """Convenience for a fresh local UI: replay the default symbol once."""

    if get_meta(conn, "last_run") is not None:
        return None
    symbols = list_symbols(conn)
    if not symbols:
        return None
    symbol = DEFAULT_SYMBOL if DEFAULT_SYMBOL in symbols else symbols[0]
    return run_shadow_for_symbol(conn, symbol)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Replay stored candles and refresh the signal mirror."
    )
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--symbol", default=None, help="Deriv symbol. Omit to replay all stored symbols.")
    args = parser.parse_args()

    conn = connect(args.db)
    symbols = [args.symbol] if args.symbol else list_symbols(conn)
    if not symbols:
        raise SystemExit("No candles stored. Run fetch_history.py first.")

    for symbol in symbols:
        try:
            summary = run_shadow_for_symbol(conn, symbol)
        except ValueError as exc:
            print(f"{symbol}: {exc}")
            continue
        print(
            f"{summary['pair']}: {summary['signals']} signals, "
            f"{summary['trades']} trades, final stage {summary['final_stage']}, "
            f"bias {summary['final_bias']:+d}, sized {summary['total_sized_r']:+.2f}R"
        )
    conn.close()


if __name__ == "__main__":
    main()
