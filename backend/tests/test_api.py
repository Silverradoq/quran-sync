"""Integration tests for FastAPI REST & WebSocket sync endpoints."""

from __future__ import annotations

import numpy as np
from fastapi.testclient import TestClient

from app.main import app


def test_health_and_match_text_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["surahs"] == 114
        assert body["ayat"] == 6236

        match_resp = client.post(
            "/api/match-text",
            json={"text": "الحمد لله الذي أنزل على عبده الكتاب ولم يجعل له عوجا"},
        )
        assert match_resp.status_code == 200
        m = match_resp.json()
        assert m["status"] == "matched"
        assert m["surah"] == 18
        assert m["ayah"] == 1


def test_websocket_sync_protocol_and_silence_gating() -> None:
    with TestClient(app) as client:
        with client.websocket_connect("/ws/sync") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"

            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}

            ws.send_json({"type": "config", "surah_hint": "Surah Al-Kahf - Mishary"})
            hint_ack = ws.receive_json()
            assert hint_ack["type"] == "hint_ack"
            assert hint_ack["surah_hint"] == 18

            # Send 1 second of pure silence (16kHz Int16 zeros) -> must be gated without invoking Whisper
            silence_pcm = np.zeros(16000, dtype=np.int16).tobytes()
            ws.send_bytes(silence_pcm)
            status = ws.receive_json()
            assert status["type"] == "status"
            assert status["state"] == "silence"

            # Send transcript chunks sequentially
            ws.send_json(
                {
                    "type": "transcript",
                    "text": "الحمد لله الذي أنزل على عبده الكتاب ولم يجعل له عوجا",
                }
            )
            sync1 = ws.receive_json()
            assert sync1["type"] == "sync"
            assert sync1["status"] == "matched"
            assert (sync1["surah"], sync1["ayah"]) == (18, 1)

            ws.send_json({"type": "reset"})
            assert ws.receive_json() == {"type": "reset_ack"}
