"""Test Telegram alert delivery.

Usage:
    export TELEGRAM_BOT_TOKEN="123456789:ABCdefGHIjklMNOpqrsTUVwxyz"
    export TELEGRAM_CHAT_ID="123456789"
    python3 test_telegram.py
"""

from __future__ import annotations

import asyncio
import os
import sys

from alerts import send_telegram


async def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        print("ERROR: Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables.")
        print()
        print("How to get them:")
        print("  1. Message @BotFather on Telegram to create a bot and get a token")
        print("  2. Message @userinfobot on Telegram to get your chat ID")
        print("  3. export TELEGRAM_BOT_TOKEN='your_token'")
        print("  4. export TELEGRAM_CHAT_ID='your_chat_id'")
        sys.exit(1)

    message = (
        "🔔 <b>Buckshots SMC v6.4 — Telegram Test</b>\n"
        "If you can read this, your Telegram alerts are working!\n"
        "Live signals will be delivered here automatically."
    )

    print("Sending test message to Telegram...")
    success = await send_telegram(message)

    if success:
        print("✅ Telegram test message sent successfully!")
    else:
        print("❌ Failed to send Telegram message. Check your token and chat ID.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
