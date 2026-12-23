"""Small async client for Deriv's public market-data WebSocket.

Only public market data is used here, so no token is required yet.
Trading/account endpoints come later and will need the token.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import time
from typing import Any

import websockets

PUBLIC_WS = "wss://api.derivws.com/trading/v1/options/ws/public"

# Deriv granularity is in seconds.
TIMEFRAMES = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}


class DerivError(RuntimeError):
    pass


class DerivClient:
    def __init__(self, url: str = PUBLIC_WS, timeout: float = 20.0) -> None:
        self.url = url
        self.timeout = timeout
        self._ws: Any = None
        self._ids = itertools.count(1)

    async def __aenter__(self) -> "DerivClient":
        try:
            self._ws = await websockets.connect(self.url, open_timeout=self.timeout)
        except Exception as exc:  # DNS, TCP, TLS or handshake failures
            raise DerivError(f"Cannot connect to Deriv ({self.url}): {exc}") from exc
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._ws is not None:
            await self._ws.close()

    async def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        req_id = next(self._ids)
        await self._ws.send(json.dumps({**payload, "req_id": req_id}))

        while True:
            raw = await asyncio.wait_for(self._ws.recv(), timeout=self.timeout)
            msg = json.loads(raw)
            if msg.get("req_id") != req_id:
                continue
            if "error" in msg:
                err = msg["error"]
                raise DerivError(f'{err.get("code")}: {err.get("message")}')
            return msg

    async def active_symbols(self, market: str | None = "forex") -> list[dict[str, Any]]:
        msg = await self.request({"active_symbols": "brief"})
        symbols = msg.get("active_symbols", [])
        if market is None:
            return symbols
        return [s for s in symbols if s.get("market") == market]

    async def candles(
        self,
        symbol: str,
        timeframe: str = "M15",
        count: int = 500,
        closed_only: bool = True,
    ) -> list[dict[str, Any]]:
        if timeframe not in TIMEFRAMES:
            raise ValueError(f"Unknown timeframe {timeframe!r}; use one of {sorted(TIMEFRAMES)}")

        seconds = TIMEFRAMES[timeframe]
        msg = await self.request(
            {
                "ticks_history": symbol,
                "style": "candles",
                "granularity": seconds,
                "count": count,
                "end": "latest",
            }
        )
        candles = msg.get("candles", [])

        # `end: latest` includes the currently forming candle. The indicator
        # logic must only see closed bars, so drop it when requested.
        if closed_only and candles:
            now = int(time.time())
            if int(candles[-1]["epoch"]) + seconds > now:
                candles = candles[:-1]

        # Deriv returns one irregular (partial) bar at the start of the window
        # whose epoch is a tick time, not the bucket start. Keeping it inserts
        # a unique row on every poll (the epoch changes each fetch) and poisons
        # the stored series, so exclude irregular bars instead of repairing.
        candles = [c for c in candles if int(c["epoch"]) % seconds == 0]

        return candles
