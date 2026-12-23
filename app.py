"""FastAPI web app for the Buckshots SMC signal service.

Run locally:
    uvicorn app:app --reload --port 8000
"""

from __future__ import annotations

import asyncio
import base64
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterator

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app_service import (
    app_status,
    enrich_signal,
    list_symbols,
    run_shadow_for_symbol,
    signal_payload,
)
from store import connect, get_meta, get_signal, list_signals
from symbols import PAIRS, pair_name

WEB_DIR = Path(__file__).with_name("web")
ENGINE_VERSION = "buckshots-smc-v6.4"


def db_path() -> str | Path:
    return os.environ.get("SIGNALS_DB", str(Path(__file__).with_name("signals.db")))


def get_conn() -> Iterator[object]:
    conn = connect(db_path())
    try:
        yield conn
    finally:
        conn.close()


def _auto_refresh_seconds() -> int:
    try:
        return max(0, int(os.environ.get("AUTO_REFRESH_SECONDS", "0")))
    except ValueError:
        return 0


def _auto_sync_once() -> list[str]:
    """Fetch the latest Deriv candles for watched pairs and replay the engine."""

    from live_worker import watched_symbols
    from pair_sync import sync_pairs

    conn = connect(db_path())
    try:
        results = sync_pairs(conn, watched_symbols(conn))
        return [f"{item.get('pair')}: {item.get('status')}" for item in results]
    finally:
        conn.close()


async def _auto_refresh_loop(interval: int) -> None:
    while True:
        try:
            summary = await asyncio.to_thread(_auto_sync_once)
            print(f"Auto-refresh: {'; '.join(summary)}", flush=True)
        except Exception as exc:  # keep serving; the next cycle retries
            print(f"Auto-refresh failed: {exc}", flush=True)
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    interval = _auto_refresh_seconds()
    task = asyncio.create_task(_auto_refresh_loop(interval)) if interval else None
    if task is not None:
        print(f"Auto-refresh every {interval}s (Deriv sync + signal replay)", flush=True)
    try:
        yield
    finally:
        if task is not None:
            task.cancel()


app = FastAPI(
    lifespan=lifespan,
    title="Buckshots SMC Signals",
    description=(
        "Deriv forex live signals. Entry, stop-loss and take-profit are "
        "generated from the latest closed Deriv candles. Signals only: "
        "this service does not execute trades."
    ),
    version=ENGINE_VERSION,
)

if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.middleware("http")
async def _basic_auth(request, call_next):
    """Optional HTTP Basic auth, enabled only when DASHBOARD_PASSWORD is set.

    The EC2 deployment terminates auth in Caddy and leaves this unset. Public
    hosts without a reverse proxy (e.g. Render) should set DASHBOARD_PASSWORD
    (and optionally DASHBOARD_USER, default "admin") to protect the dashboard
    and the mutating endpoints (/api/sync, /api/repair, /api/replay).

    Public, mirroring the EC2 Caddy "@mobile" policy: /health (platform
    health checks) and the read-only feed GETs the Android app uses without
    credentials (/api/status, /api/signals, /api/signals/*). Anyone with the
    URL can still read the signal feed there, exactly as on EC2.
    """
    password = os.environ.get("DASHBOARD_PASSWORD", "")
    path = request.url.path
    mobile_public = request.method == "GET" and (
        path in ("/api/status", "/api/signals") or path.startswith("/api/signals/")
    )
    if not password or path == "/health" or mobile_public:
        return await call_next(request)
    expected_user = os.environ.get("DASHBOARD_USER", "admin")
    authorized = False
    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            decoded = base64.b64decode(header[6:], validate=True).decode()
            user, _, candidate = decoded.partition(":")
            authorized = secrets.compare_digest(user, expected_user) and secrets.compare_digest(
                candidate, password
            )
        except Exception:  # noqa: BLE001 - malformed credentials are simply unauthorized
            authorized = False
    if not authorized:
        return JSONResponse(
            {"detail": "Authentication required"},
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="restricted"'},
        )
    return await call_next(request)


class ReplayRequest(BaseModel):
    symbol: str | None = Field(
        default=None,
        description="Deriv symbol such as frxEURUSD. Omit to replay every stored symbol.",
    )


class SyncRequest(BaseModel):
    symbols: list[str] | None = Field(
        default=None,
        description="Deriv symbols to fetch. Omit to sync every supported forex pair.",
    )
    seed_years: int = Field(default=12, ge=1, le=20)


class CatalogRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list)


class ChartRequest(BaseModel):
    symbol: str | None = None
    timeframe: str = "M15"
    lookback: int = Field(default=800, ge=30, le=2500)
    end: str | None = None
    layers: list[str] | None = None
    mark_signals: bool = True


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    page = WEB_DIR / "index.html"
    if not page.exists():
        raise HTTPException(status_code=500, detail="web/index.html is missing")
    return FileResponse(page, headers={"Cache-Control": "no-store"})


@app.get("/api/status")
def status(conn=Depends(get_conn)) -> dict:
    return app_status(conn)


@app.get("/performance", include_in_schema=False)
def performance_page() -> FileResponse:
    return FileResponse(WEB_DIR / "performance.html", headers={"Cache-Control":"no-store"})


@app.get("/api/performance")
def performance(start: str | None = None, end: str | None = None, conn=Depends(get_conn)) -> dict:
    from performance import performance_payload
    try:
        return performance_payload(conn, start, end)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/performance/trades")
def performance_details(symbol: str, start: str | None = None, end: str | None = None,
                        limit: int = Query(default=50, ge=1, le=200),
                        offset: int = Query(default=0, ge=0), conn=Depends(get_conn)) -> dict:
    from performance import performance_trades
    try:
        return performance_trades(conn, symbol, start, end, limit, offset)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/symbols")
def symbols(conn=Depends(get_conn)) -> dict:
    statuses = {item["symbol"]: item for item in app_status(conn)["symbols"]}
    catalog = []
    for symbol, yahoo_symbol in PAIRS.items():
        item = statuses.get(symbol)
        catalog.append(
            {
                "symbol": symbol,
                "pair": pair_name(symbol),
                "yahoo_symbol": yahoo_symbol,
                "stored": bool(item),
                "synced": bool(item and item["m15"]["count"]),
                "bars": item["m15"]["count"] if item else 0,
                "last": item["m15"]["last"] if item else None,
                "last_run": item["last_run"] if item else None,
            }
        )
    return {"supported": catalog, "stored": list_symbols(conn)}


@app.put("/api/symbols")
def update_catalog(payload: CatalogRequest, conn=Depends(get_conn)) -> dict:
    unknown = [symbol for symbol in payload.symbols if symbol not in PAIRS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unsupported symbols: {', '.join(unknown)}")
    from store import set_meta

    set_meta(conn, "watchlist", payload.symbols)
    return {"watchlist": payload.symbols}


@app.post("/api/sync")
def sync_pairs(payload: SyncRequest, conn=Depends(get_conn)) -> dict:
    from pair_sync import sync_pairs as run_sync

    symbols = payload.symbols or list(PAIRS)
    unknown = [symbol for symbol in symbols if symbol not in PAIRS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unsupported symbols: {', '.join(unknown)}")
    try:
        results = run_sync(conn, symbols, seed_years=payload.seed_years)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"results": results, "status": app_status(conn)}


@app.get("/api/chart")
def chart(
    symbol: str = Query(default="frxEURUSD"),
    timeframe: str = Query(default="M15"),
    lookback: int = Query(default=800, ge=30, le=2500),
    end: str | None = Query(default=None),
    conn=Depends(get_conn),
) -> dict:
    from chart_service import chart_payload

    try:
        return chart_payload(
            conn,
            symbol=symbol,
            timeframe=timeframe,
            lookback=lookback,
            end_iso=end,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/signals")
def signals(
    symbol: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=1000),
    conn=Depends(get_conn),
) -> dict:
    return signal_payload(conn, symbol=symbol, status=status_filter, limit=limit)


@app.get("/api/signals/{signal_id}")
def signal_detail(signal_id: str, conn=Depends(get_conn)) -> dict:
    row = get_signal(conn, signal_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    return enrich_signal(row)


@app.post("/api/repair")
def repair_signals(conn=Depends(get_conn)) -> dict:
    from pair_sync import sync_all_pairs

    results = sync_all_pairs(conn, seed_years=12)
    return {"results": results, "status": app_status(conn)}


@app.post("/api/replay")
def replay(payload: ReplayRequest, conn=Depends(get_conn)) -> dict:
    symbols = [payload.symbol] if payload.symbol else list_symbols(conn)
    if not symbols:
        raise HTTPException(
            status_code=400,
            detail="No candles stored. Run `/api/sync` or fetch_history.py first.",
        )
    runs = []
    errors = []
    for symbol in symbols:
        if symbol not in PAIRS:
            errors.append({"symbol": symbol, "error": "Unsupported symbol"})
            continue
        try:
            runs.append(run_shadow_for_symbol(conn, symbol))
        except ValueError as exc:
            errors.append({"symbol": symbol, "error": str(exc)})
    primary = runs[0]["symbol"] if runs else payload.symbol
    return {
        "runs": runs,
        "errors": errors,
        "signals": signal_payload(conn, primary)["signals"] if primary else [],
        "status": app_status(conn),
    }


@app.get("/api/live")
def live_status(conn=Depends(get_conn)) -> dict:
    return {
        "live": get_meta(conn, "live_status"),
        "watchlist": get_meta(conn, "watchlist", []),
        "generated_at": app_status(conn)["now"],
    }


@app.get("/health")
def health() -> dict:
    return {"ok": True, "mode": "signals", "engine_version": ENGINE_VERSION}
