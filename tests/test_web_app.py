"""API smoke tests for the web UI."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import app as web_app  # noqa: E402
from store import connect, replace_symbol_signals, upsert_candles  # noqa: E402

SYMBOL = "frxEURUSD"
SIGNAL_ID = "frxEURUSD:-1:1000"


def _candles(start: int, step: int, count: int) -> list[dict[str, float | int]]:
    return [
        {
            "epoch": start + i * step,
            "open": 1.1,
            "high": 1.101,
            "low": 1.099,
            "close": 1.1005,
        }
        for i in range(count)
    ]


def _signal() -> dict[str, object]:
    return {
        "id": SIGNAL_ID,
        "symbol": SYMBOL,
        "side": "SELL",
        "setup": "CHoCH",
        "model": "CHoCH",
        "grade": "CH",
        "entry": 1.12571,
        "sl": 1.12702,
        "tp": 1.12309,
        "rr": 2.0,
        "risk": 0.00131,
        "status": "TP",
        "reason": "TP",
        "opened_epoch": 1000,
        "opened_at": "2026-11-05T07:00:00+00:00",
        "closed_epoch": 2000,
        "closed_at": "2026-11-05T09:45:00+00:00",
        "exit_price": 1.12309,
        "raw_r": 2.0,
        "sized_r": 1.5,
        "counter_trend": 0,
        "timeframe": "M15",
        "created_at": "2026-11-05T10:00:00+00:00",
        "updated_at": "2026-11-05T09:45:00+00:00",
        "engine_version": "test",
    }


class WebAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = os.environ.get("SIGNALS_DB")
        os.environ["SIGNALS_DB"] = str(Path(self.tmp.name) / "test.db")

        conn = connect(os.environ["SIGNALS_DB"])
        upsert_candles(conn, SYMBOL, "M15", _candles(0, 900, 96))
        upsert_candles(conn, SYMBOL, "H1", _candles(0, 3600, 24))
        upsert_candles(conn, SYMBOL, "D1", _candles(0, 86400, 5))
        replace_symbol_signals(conn, SYMBOL, [_signal()])
        conn.close()

        self.client = TestClient(web_app.app)

    def tearDown(self) -> None:
        self.client.close()
        self.tmp.cleanup()
        if self.old_db is None:
            os.environ.pop("SIGNALS_DB", None)
        else:
            os.environ["SIGNALS_DB"] = self.old_db

    def test_health(self) -> None:
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "signals")

    def test_index_and_static_assets(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Buckshots SMC", response.text)
        self.assertEqual(self.client.get("/static/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)

    def test_status_lists_symbol_and_stats(self) -> None:
        response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["mode"], "signals")
        self.assertEqual(payload["symbols"][0]["symbol"], SYMBOL)
        self.assertEqual(payload["stats"]["total"], 1)

    def test_status_reports_current_diagnostic_inputs(self) -> None:
        last_closed = int(time.time() // 900) * 900 - 900
        conn = connect(os.environ["SIGNALS_DB"])
        try:
            upsert_candles(conn, SYMBOL, "M15", _candles(last_closed - 95 * 900, 900, 96))
        finally:
            conn.close()

        payload = self.client.get("/api/status").json()
        pair = payload["symbols"][0]
        self.assertEqual(pair["quality"]["avg_top_wick_pct"], 25.0)
        self.assertEqual(pair["quality"]["avg_bottom_wick_pct"], 50.0)
        self.assertEqual(pair["quality"]["min_rr"], 2.0)
        self.assertEqual(set(payload["session_gates"]), {"london", "new_york"})

    def test_signals_and_detail(self) -> None:
        response = self.client.get("/api/signals", params={"symbol": SYMBOL})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["signals"]), 1)
        self.assertEqual(payload["signals"][0]["pair"], "EUR/USD")
        self.assertEqual(payload["stats"]["sized_r"], 1.5)

        detail = self.client.get(f"/api/signals/{SIGNAL_ID}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["status"], "TP")
        self.assertFalse(detail.json()["counter_trend"])

    def test_missing_signal_is_404(self) -> None:
        self.assertEqual(self.client.get("/api/signals/nope").status_code, 404)

    def test_basic_auth_disabled_without_password(self) -> None:
        os.environ.pop("DASHBOARD_PASSWORD", None)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_basic_auth_required_when_password_set(self) -> None:
        os.environ["DASHBOARD_PASSWORD"] = "test-secret"
        self.addCleanup(os.environ.pop, "DASHBOARD_PASSWORD", None)
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 401)
        self.assertEqual(self.client.get("/", auth=("admin", "wrong")).status_code, 401)
        self.assertEqual(self.client.get("/", auth=("admin", "test-secret")).status_code, 200)
        # Read-only feed used by the Android app (no credentials) stays public,
        # mirroring the EC2 Caddy "@mobile" policy; mutating routes stay closed.
        self.assertEqual(self.client.get("/api/status").status_code, 200)
        self.assertEqual(self.client.get("/api/signals", params={"symbol": SYMBOL}).status_code, 200)
        self.assertEqual(self.client.get(f"/api/signals/{SIGNAL_ID}").status_code, 200)
        self.assertEqual(self.client.post("/api/sync", json={}).status_code, 401)

    def test_replay_reports_per_pair_errors(self) -> None:
        response = self.client.post("/api/replay", json={"symbol": "frxGBPUSD"})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["runs"], [])
        self.assertEqual(payload["errors"][0]["symbol"], "frxGBPUSD")
        self.assertIn("/api/sync", payload["errors"][0]["error"])

    def test_symbol_catalog(self) -> None:
        response = self.client.get("/api/symbols")
        self.assertEqual(response.status_code, 200)
        catalog = response.json()["supported"]
        self.assertEqual(len(catalog), 25)
        self.assertTrue(any(item["symbol"] == SYMBOL and item["synced"] for item in catalog))


class AutoRefreshSettingsTests(unittest.TestCase):
    def test_interval_parsing(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(web_app._auto_refresh_seconds(), 0)
        with patch.dict(os.environ, {"AUTO_REFRESH_SECONDS": "300"}):
            self.assertEqual(web_app._auto_refresh_seconds(), 300)
        with patch.dict(os.environ, {"AUTO_REFRESH_SECONDS": "bogus"}):
            self.assertEqual(web_app._auto_refresh_seconds(), 0)
        with patch.dict(os.environ, {"AUTO_REFRESH_SECONDS": "-5"}):
            self.assertEqual(web_app._auto_refresh_seconds(), 0)


if __name__ == "__main__":
    unittest.main()
