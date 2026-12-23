"""Live signal application for Buckshots SMC v6.4.

Polls Deriv for closed candles, runs the signal engine, and delivers NEW
pending-order signals BEFORE price reaches the entry level.

Signal types emitted:
  - BUY STOP   (entry above current price, for breakout/CHoCH long)
  - SELL STOP  (entry below current price, for breakout/CHoCH short)
  - BUY LIMIT  (entry below current price, for pullback/zone long)
  - SELL LIMIT (entry above current price, for pullback/zone short)

Signals only: no orders are placed. Add TELEGRAM_BOT_TOKEN and
TELEGRAM_CHAT_ID to your environment/.env to get Telegram alerts.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from deriv_client import DerivClient
from store import connect, upsert_candles, DB_PATH
from symbols import pair_name
from engine.candles import load_candles, load_d1_seeded
from engine.config import EngineConfig
from engine.shadow import ShadowEngine, PENDING, IN_TRADE
from alerts import deliver, send_telegram

COUNTS = {"M15": 1000, "H1": 500, "D1": 300}
SECONDS = {"M15": 900, "H1": 3600, "D1": 86400}
STATE_FILE = Path(__file__).with_name("signal_state.json")
POLL_INTERVAL = 60  # seconds between Deriv polls
PENDING_EXPIRY_BARS = 32  # cancel a pending signal if not filled within this many bars


def _align(candles: list[dict], seconds: int) -> list[dict]:
    return [c for c in candles if int(c["epoch"]) % seconds == 0]


def load_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2))


def _order_type(side: int, entry: float, close: float) -> str:
    """Determine pending order type from side and entry vs current close."""
    if side == 1:  # LONG
        return "BUY STOP" if entry > close else "BUY LIMIT"
    else:  # SHORT
        return "SELL STOP" if entry < close else "SELL LIMIT"


async def fetch_latest(symbol: str) -> dict[str, list[dict]]:
    async with DerivClient() as client:
        data: dict[str, list[dict]] = {}
        for tf, count in COUNTS.items():
            seconds = SECONDS[tf]
            candles = await client.candles(symbol, tf, count, closed_only=True)
            aligned = _align(candles, seconds)
            data[tf] = aligned
        return data


def process_symbol(
    conn: Any,
    symbol: str,
    state: dict[str, Any],
) -> list[dict[str, Any]]:
    """Fetch, store, run engine, and return NEW pending-order signals.

    Returns a list of alert dicts with keys: kind, side, entry, sl, tp, rr,
    model, grade, reason, epoch, order_type, expired (bool).
    """
    data = asyncio.run(fetch_latest(symbol))

    for tf, candles in data.items():
        if candles:
            upsert_candles(conn, symbol, tf, candles)

    m15 = load_candles(conn, symbol, "M15")
    h1 = load_candles(conn, symbol, "H1")
    d1 = load_d1_seeded(conn, symbol)

    if not m15 or not h1 or not d1:
        print(f"{symbol}: insufficient data, skipping", flush=True)
        return []

    latest_epoch = m15[-1].epoch
    latest_close = m15[-1].close
    latest_bar = datetime.fromtimestamp(latest_epoch, tz=timezone.utc)

    result = ShadowEngine(EngineConfig()).run(m15, d1, h1)

    alerts: list[dict[str, Any]] = []

    # Track pending signals per symbol in state.
    pending_key = f"{symbol}:pending"
    pending_signals: dict[str, Any] = state.get(pending_key, {})

    # 1. Check existing pending signals for expiry or fill.
    to_remove: list[str] = []
    for sig_id, sig in pending_signals.items():
        sig_epoch = int(sig["epoch"])
        bars_elapsed = (latest_epoch - sig_epoch) // 900

        # Check if price hit the entry (filled) on the latest bar.
        filled = False
        if sig["side"] == 1:  # LONG - buy stop/limit filled if low <= entry
            filled = m15[-1].low <= sig["entry"]
        else:  # SHORT - sell stop/limit filled if high >= entry
            filled = m15[-1].high >= sig["entry"]

        if filled:
            alerts.append({
                "kind": "FILLED",
                "symbol": symbol,
                "side": sig["side"],
                "entry": sig["entry"],
                "sl": sig["sl"],
                "tp": sig["tp"],
                "rr": sig["rr"],
                "model": sig["model"],
                "grade": sig["grade"],
                "reason": "PENDING ORDER FILLED",
                "epoch": latest_epoch,
                "order_type": sig["order_type"],
            })
            to_remove.append(sig_id)
        elif bars_elapsed >= PENDING_EXPIRY_BARS:
            alerts.append({
                "kind": "CANCEL",
                "symbol": symbol,
                "side": sig["side"],
                "entry": sig["entry"],
                "reason": "PENDING ORDER EXPIRED",
                "epoch": latest_epoch,
                "order_type": sig["order_type"],
            })
            to_remove.append(sig_id)

    for sig_id in to_remove:
        del pending_signals[sig_id]

    # 2. Emit NEW setup events as pending-order signals (only on latest bar).
    latest_events = [e for e in result.events if e.epoch == latest_epoch]

    for event in latest_events:
        if event.kind != "setup":
            continue

        # Skip if we already alerted on this exact setup.
        setup_key = f"{symbol}:{event.epoch}:{event.side}:{event.entry}"
        if setup_key in state.get("alerted", {}):
            continue

        order_type = _order_type(event.side, event.entry, latest_close)

        alerts.append({
            "kind": "SIGNAL",
            "symbol": symbol,
            "side": event.side,
            "entry": event.entry,
            "sl": event.stop,
            "tp": event.target,
            "rr": event.rr,
            "model": event.model,
            "grade": event.grade,
            "reason": event.reason,
            "epoch": event.epoch,
            "order_type": order_type,
            "setup_key": setup_key,
        })

        # Mark as alerted and add to pending tracking.
        alerted = state.setdefault("alerted", {})
        alerted[setup_key] = {
            "symbol": symbol,
            "epoch": event.epoch,
            "side": event.side,
            "entry": event.entry,
            "alerted_at": datetime.now(tz=timezone.utc).isoformat(),
        }

        pending_signals[setup_key] = {
            "symbol": symbol,
            "epoch": event.epoch,
            "side": event.side,
            "entry": event.entry,
            "sl": event.stop,
            "tp": event.target,
            "rr": event.rr,
            "model": event.model,
            "grade": event.grade,
            "order_type": order_type,
        }

    state[pending_key] = pending_signals
    save_state(state)

    if alerts:
        print(
            f"\n=== {symbol} | {latest_bar.isoformat()} ==="
            f"\nEngine stage: {result.final_stage}",
            flush=True,
        )
    return alerts


def run_loop(symbols: list[str], db_path: str = str(DB_PATH), once: bool = False) -> None:
    state = load_state()
    conn = connect(db_path)

    stop = False

    def handle_stop(signum, frame):
        nonlocal stop
        stop = True
        print("\nStopping... finishing current pass.", flush=True)

    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)

    try:
        while not stop:
            for symbol in symbols:
                if stop:
                    break
                try:
                    alerts = process_symbol(conn, symbol, state)
                    for alert in alerts:
                        asyncio.run(_deliver_alert(alert, symbol))
                except Exception as exc:  # noqa: BLE001 - keep loop alive
                    print(f"{symbol}: error {exc}", flush=True)

            if once:
                break

            time.sleep(POLL_INTERVAL)
    finally:
        conn.close()
        print("Signal app stopped.", flush=True)


async def _deliver_alert(alert: dict[str, Any], symbol: str) -> None:
    """Format and deliver a pending-order alert."""
    side_str = "BUY" if alert["side"] == 1 else "SELL"
    ts = datetime.fromtimestamp(alert["epoch"], tz=timezone.utc).strftime("%H:%M UTC")
    pair = pair_name(symbol)

    if alert["kind"] == "SIGNAL":
        text = (
            f"🟡 <b>PENDING SIGNAL</b> {pair}\n"
            f"<b>{alert['order_type']}</b> {side_str}\n"
            f"Entry: {alert['entry']:.5f}\n"
            f"SL: {alert['sl']:.5f}\n"
            f"TP: {alert['tp']:.5f}\n"
            f"RR: {alert['rr']:.2f} | Grade: {alert['grade']}\n"
            f"Model: {alert['model']}\n"
            f"Time: {ts} UTC | {alert['reason']}\n"
            f"⚠️ Place this order now. Expires if not filled within {PENDING_EXPIRY_BARS} bars."
        )
    elif alert["kind"] == "FILLED":
        text = (
            f"✅ <b>ORDER FILLED</b> {pair}\n"
            f"{side_str} at {alert['entry']:.5f}\n"
            f"SL: {alert['sl']:.5f} | TP: {alert['tp']:.5f}\n"
            f"RR: {alert['rr']:.2f} | {alert['model']}\n"
            f"Time: {ts} UTC"
        )
    elif alert["kind"] == "CANCEL":
        text = (
            f"❌ <b>ORDER CANCELLED</b> {pair}\n"
            f"{side_str} was {alert['entry']:.5f}\n"
            f"Not filled within {PENDING_EXPIRY_BARS} bars.\n"
            f"Time: {ts} UTC | {alert['reason']}"
        )
    else:
        text = f"ℹ️ {pair}: {alert.get('reason', '')}"

    print(text, flush=True)
    await deliver(alert, symbol, pair_name(symbol))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the Buckshots SMC live pending-order signal application."
    )
    parser.add_argument(
        "--symbols",
        nargs="+",
        default=["frxEURUSD"],
        help="Deriv symbols to watch",
    )
    parser.add_argument(
        "--db",
        default=str(DB_PATH),
        help="SQLite database path",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one pass and exit (useful for testing/cron)",
    )
    parser.add_argument(
        "--clear-state",
        action="store_true",
        help="Clear saved signal state and start fresh",
    )
    parser.add_argument(
        "--test-telegram",
        action="store_true",
        help="Send a test Telegram message and exit",
    )
    args = parser.parse_args()

    if args.test_telegram:
        asyncio.run(_test_telegram())
        return

    if args.clear_state and STATE_FILE.exists():
        STATE_FILE.unlink()
        print("Cleared signal state.", flush=True)

    invalid = [s for s in args.symbols if not s.startswith("frx")]
    if invalid:
        print(f"Warning: symbols should be Deriv forex format (e.g. frxEURUSD): {invalid}")

    print(
        f"Signal app starting. Watching: {', '.join(args.symbols)} "
        f"(poll every {POLL_INTERVAL}s)",
        flush=True,
    )
    print("Signal-only mode. No orders placed.", flush=True)
    print("Emits pending orders (Buy Stop / Sell Limit) before price reaches entry.", flush=True)

    run_loop(args.symbols, args.db, once=args.once)


async def _test_telegram() -> None:
    """Send a test Telegram message and report result."""
    message = (
        "🔔 <b>Buckshots SMC v6.4 — Telegram Test</b>\n"
        "If you can read this, your Telegram alerts are working!\n"
        "Live pending-order signals will be delivered here automatically."
    )
    print("Sending test message to Telegram...")
    success = await send_telegram(message)
    if success:
        print("✅ Telegram test message sent successfully!")
    else:
        print("❌ Failed to send Telegram message.")
        print("   Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables.")
        print("   Get them from @BotFather and @userinfobot on Telegram.")


if __name__ == "__main__":
    main()
