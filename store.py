"""SQLite persistence for candles, signals and app metadata."""

from __future__ import annotations

import json
import math
import time
import sqlite3
from pathlib import Path
from typing import Any, Iterable

DB_PATH = Path(__file__).with_name("signals.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
    symbol       TEXT NOT NULL,
    timeframe    TEXT NOT NULL,
    epoch        INTEGER NOT NULL,
    open         REAL NOT NULL,
    high         REAL NOT NULL,
    low          REAL NOT NULL,
    close        REAL NOT NULL,
    PRIMARY KEY (symbol, timeframe, epoch)
);

CREATE TABLE IF NOT EXISTS signals (
    id             TEXT PRIMARY KEY,
    symbol         TEXT NOT NULL,
    side           TEXT NOT NULL,
    setup          TEXT,
    model          TEXT,
    grade          TEXT,
    entry          REAL,
    sl             REAL,
    tp             REAL,
    rr             REAL,
    risk           REAL,
    status         TEXT NOT NULL,
    reason         TEXT,
    opened_epoch   INTEGER,
    opened_at      TEXT,
    closed_epoch   INTEGER,
    closed_at      TEXT,
    exit_price     REAL,
    raw_r          REAL,
    sized_r          REAL,
    counter_trend  INTEGER NOT NULL DEFAULT 0,
    timeframe      TEXT NOT NULL DEFAULT 'M15',
    created_at     TEXT NOT NULL,
    updated_at     TEXT,
    engine_version TEXT
);

CREATE TABLE IF NOT EXISTS strategy_events (
    engine_version TEXT NOT NULL,
    symbol TEXT NOT NULL,
    event_key TEXT NOT NULL,
    payload TEXT NOT NULL,
    first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (engine_version, symbol, event_key)
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

INDEX_SCHEMA = """
CREATE INDEX IF NOT EXISTS idx_signals_symbol_opened
    ON signals (symbol, opened_epoch DESC);

CREATE INDEX IF NOT EXISTS idx_signals_status
    ON signals (status);
"""

# Columns added after the first version of the signals table. Existing local
# databases are upgraded in place so the UI can be deployed without a reset.
_SIGNAL_MIGRATIONS: dict[str, str] = {
    "model": "TEXT",
    "risk": "REAL",
    "reason": "TEXT",
    "opened_epoch": "INTEGER",
    "opened_at": "TEXT",
    "closed_epoch": "INTEGER",
    "closed_at": "TEXT",
    "exit_price": "REAL",
    "raw_r": "REAL",
    "sized_r": "REAL",
    "counter_trend": "INTEGER NOT NULL DEFAULT 0",
    "timeframe": "TEXT NOT NULL DEFAULT 'M15'",
}


def connect(path: str | Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate_signals(conn)
    conn.executescript(INDEX_SCHEMA)
    conn.commit()
    return conn


def _migrate_signals(conn: sqlite3.Connection) -> None:
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(signals)")}
    for name, ddl in _SIGNAL_MIGRATIONS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE signals ADD COLUMN {name} {ddl}")
    if "net_r" in existing and "sized_r" not in existing:
        conn.execute("UPDATE signals SET sized_r = net_r")


GRANULARITIES = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800,
                 "H1": 3600, "H4": 14400, "D1": 86400, "D1_SEED": 86400}


def validate_candle(timeframe: str, candle: dict[str, Any], now: float | None = None) -> None:
    seconds = GRANULARITIES.get(timeframe)
    if seconds is None:
        raise ValueError(f"Unknown timeframe: {timeframe}")
    epoch = float(candle["epoch"])
    if not math.isfinite(epoch) or epoch < 0 or epoch != int(epoch) or int(epoch) % seconds:
        raise ValueError(f"Unaligned {timeframe} candle epoch: {epoch}")
    if epoch + seconds > (time.time() if now is None else now):
        raise ValueError(f"Unfinished {timeframe} candle: {epoch}")
    op, hi, lo, cl = (float(candle[key]) for key in ("open", "high", "low", "close"))
    if not all(math.isfinite(v) and v > 0 for v in (op, hi, lo, cl)):
        raise ValueError("OHLC must be finite positive prices")
    if not lo <= min(op, cl) <= max(op, cl) <= hi:
        raise ValueError(f"Impossible OHLC at {epoch}")


def upsert_candles(
    conn: sqlite3.Connection,
    symbol: str,
    timeframe: str,
    candles: Iterable[dict[str, Any]],
) -> int:
    # Validate the complete batch before writing any row.
    rows = []
    for candle in candles:
        validate_candle(timeframe, candle)
        rows.append((symbol, timeframe, int(candle["epoch"]),
                     *(float(candle[key]) for key in ("open", "high", "low", "close"))))
    conn.executemany(
        """
        INSERT INTO candles (symbol, timeframe, epoch, open, high, low, close)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(symbol, timeframe, epoch) DO UPDATE SET
            open = excluded.open,
            high = excluded.high,
            low = excluded.low,
            close = excluded.close
        """,
        rows,
    )
    conn.commit()
    return len(rows)


SIGNAL_FIELDS = (
    "id",
    "symbol",
    "side",
    "setup",
    "model",
    "grade",
    "entry",
    "sl",
    "tp",
    "rr",
    "risk",
    "status",
    "reason",
    "opened_epoch",
    "opened_at",
    "closed_epoch",
    "closed_at",
    "exit_price",
    "raw_r",
    "sized_r",
    "counter_trend",
    "timeframe",
    "created_at",
    "updated_at",
    "engine_version",
)


def replace_symbol_signals(
    conn: sqlite3.Connection,
    symbol: str,
    signals: Iterable[dict[str, Any]],
) -> int:
    """Upsert replay observations, preserving history and first-seen timestamps.

    The legacy function name remains for callers. Absence from a replay window
    is not evidence that a prior signal should be deleted.
    """
    records = list(signals)
    if any(record.get("symbol") != symbol for record in records):
        raise ValueError("Signal symbol does not match replay symbol")
    updates = ", ".join(f"{field} = excluded.{field}" for field in SIGNAL_FIELDS
                        if field not in ("id", "created_at"))
    with conn:
        conn.executemany(
            f"INSERT INTO signals ({', '.join(SIGNAL_FIELDS)}) "
            f"VALUES ({', '.join('?' for _ in SIGNAL_FIELDS)}) "
            f"ON CONFLICT(id) DO UPDATE SET {updates}",
            [tuple(record.get(field) for field in SIGNAL_FIELDS) for record in records],
        )
    conn.commit()
    return len(records)


def list_signals(
    conn: sqlite3.Connection,
    symbol: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    if symbol:
        where.append("symbol = ?")
        params.append(symbol)
    if status:
        where.append("status = ?")
        params.append(status)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    params.append(max(1, min(int(limit), 1000)))
    rows = conn.execute(
        f"""
        SELECT * FROM signals
        {clause}
        ORDER BY COALESCE(opened_epoch, 0) DESC, created_at DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def get_signal(conn: sqlite3.Connection, signal_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM signals WHERE id = ?", (signal_id,)).fetchone()
    return dict(row) if row else None


def signal_stats(conn: sqlite3.Connection, symbol: str | None = None) -> dict[str, Any]:
    where = "WHERE symbol = ?" if symbol else ""
    params: tuple[Any, ...] = (symbol,) if symbol else ()
    row = conn.execute(
        f"""
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN status = 'OPEN' THEN 1 ELSE 0 END), 0) AS open,
            COALESCE(SUM(CASE WHEN status NOT IN ('OPEN','PENDING','CANCELLED','EXPIRED') AND raw_r > 0.05 THEN 1 ELSE 0 END), 0) AS wins,
            COALESCE(SUM(CASE WHEN status NOT IN ('OPEN','PENDING','CANCELLED','EXPIRED') AND raw_r < -0.05 THEN 1 ELSE 0 END), 0) AS losses,
            COALESCE(SUM(CASE WHEN status NOT IN ('OPEN','PENDING','CANCELLED','EXPIRED') AND ABS(raw_r) <= 0.05 THEN 1 ELSE 0 END), 0) AS break_evens,
            COALESCE(SUM(CASE WHEN status != 'OPEN' THEN COALESCE(sized_r, raw_r, 0) ELSE 0 END), 0) AS sized_r,
            COALESCE(SUM(CASE WHEN status != 'OPEN' THEN COALESCE(raw_r, 0) ELSE 0 END), 0) AS raw_r
        FROM signals
        {where}
        """,
        params,
    ).fetchone()
    wins = int(row["wins"])
    losses = int(row["losses"])
    closed = int(row["total"]) - int(row["open"])
    return {
        "total": int(row["total"]),
        "open": int(row["open"]),
        "closed": closed,
        "wins": wins,
        "losses": losses,
        "break_evens": int(row["break_evens"]),
        "win_rate": round((wins / (wins + losses)) * 100, 1) if wins + losses else None,
        "sized_r": round(float(row["sized_r"]), 2),
        "raw_r": round(float(row["raw_r"]), 2),
    }


def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    encoded = value if isinstance(value, str) else json.dumps(value)
    conn.execute(
        """
        INSERT INTO meta (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (key, encoded),
    )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    value = row["value"]
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value
