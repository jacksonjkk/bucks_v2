"""Signal alert delivery.

Console output is always active. Telegram is optional: set
TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in your environment/.env.
"""

from __future__ import annotations

import os
import asyncio
from datetime import datetime, timezone
from typing import Any


def _env(key: str) -> str | None:
    return os.getenv(key)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Get a value from either a dict or an object."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


async def send_telegram(message: str) -> bool:
    """Send a message via Telegram Bot API. Returns False if misconfigured."""
    token = _env("TELEGRAM_BOT_TOKEN")
    chat_id = _env("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False

    try:
        import aiohttp

        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        async with aiohttp.ClientSession(timeout=asyncio.timeout(10)) as session:
            async with session.post(url, json=payload) as resp:
                return resp.status == 200
    except Exception:  # noqa: BLE001 - alert failures must not kill the app
        return False


def format_signal_alert(event: Any, symbol: str, pair_name: str | None = None) -> str:
    pair = pair_name or symbol.replace("frx", "")
    kind = _get(event, "kind", "")
    epoch = _get(event, "epoch", 0)
    ts = datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%H:%M UTC") if epoch else ""

    side = _get(event, "side", 0)
    side_str = "BUY" if side == 1 else "SELL" if side == -1 else "-"
    entry = _get(event, "entry", None)
    sl = _get(event, "sl", None)
    tp = _get(event, "tp", None)
    rr = _get(event, "rr", None)
    model = _get(event, "model", "")
    grade = _get(event, "grade", "")
    reason = _get(event, "reason", "")
    order_type = _get(event, "order_type", "")
    exit_price = _get(event, "exit_price", None)
    raw_r = _get(event, "raw_r", None)
    sized_r = _get(event, "sized_r", None)

    if kind == "SIGNAL":
        entry_str = f"{entry:.5f}" if entry is not None else "?"
        sl_str = f"{sl:.5f}" if sl is not None else "?"
        tp_str = f"{tp:.5f}" if tp is not None else "?"
        return (
            f"🟡 <b>PENDING SIGNAL</b> {pair}\n"
            f"<b>{order_type}</b> {side_str}\n"
            f"Entry: {entry_str}\n"
            f"SL: {sl_str}\n"
            f"TP: {tp_str}\n"
            f"RR: {rr:.2f} | Grade: {grade}\n"
            f"Model: {model}\n"
            f"Time: {ts} UTC | {reason}"
        )
    if kind == "FILLED":
        entry_str = f"{entry:.5f}" if entry is not None else "?"
        sl_str = f"{sl:.5f}" if sl is not None else "?"
        tp_str = f"{tp:.5f}" if tp is not None else "?"
        return (
            f"✅ <b>ORDER FILLED</b> {pair}\n"
            f"{side_str} at {entry_str}\n"
            f"SL: {sl_str} | TP: {tp_str}\n"
            f"RR: {rr:.2f} | {model}\n"
            f"Time: {ts} UTC"
        )
    if kind == "CANCEL":
        entry_str = f"{entry:.5f}" if entry is not None else "?"
        return (
            f"❌ <b>ORDER CANCELLED</b> {pair}\n"
            f"{side_str} was {entry_str}\n"
            f"Not filled within the expiry window.\n"
            f"Time: {ts} UTC | {reason}"
        )
    if kind == "entry":
        entry_str = f"{entry:.5f}" if entry is not None else "?"
        sl_str = f"{sl:.5f}" if sl is not None else "?"
        tp_str = f"{tp:.5f}" if tp is not None else "?"
        return (
            f"🟢 <b>SIGNAL</b> {pair}\n"
            f"{side_str} | {model}\n"
            f"Entry: {entry_str}\n"
            f"SL: {sl_str}\n"
            f"TP: {tp_str}\n"
            f"RR: {rr:.2f} | Grade: {grade}\n"
            f"Time: {ts} UTC | {reason}"
        )
    if kind == "exit":
        px = f"{exit_price:.5f}" if exit_price is not None else "?"
        return (
            f"🔴 <b>EXIT</b> {pair}\n"
            f"{side_str} | {model}\n"
            f"Exit: {px}\n"
            f"Result: {raw_r:+.2f}R ({sized_r:+.2f}R sized)\n"
            f"Reason: {reason}\n"
            f"Time: {ts} UTC"
        )
    return f"ℹ️ {pair}: {kind} — {reason or ''}"


async def deliver(event: Any, symbol: str, pair_name: str | None = None) -> None:
    """Print to console and send Telegram if configured. Accepts dict or object."""
    text = format_signal_alert(event, symbol, pair_name)
    print(text, flush=True)
    await send_telegram(text)
