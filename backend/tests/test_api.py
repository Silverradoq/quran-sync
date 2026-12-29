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

        # Test surah_hint parameter (Al-Fatihah Basmalah -> 1:1)
        hint_resp = client.post(
            "/api/match-text",
            json={"text": "بسم الله الرحمن الرحيم", "surah_hint": 1},
        )
        assert hint_resp.status_code == 200
        mh = hint_resp.json()
        assert mh["status"] == "matched"
        assert (mh["surah"], mh["ayah"]) == (1, 1)

        # Test locked_surah parameter prevents matching outside locked Surah
        locked_resp = client.post(
            "/api/match-text",
            json={
                "text": "تبارك الذي بيده الملك وهو على كل شيء قدير",
                "locked_surah": 18,
            },
        )
        assert locked_resp.status_code == 200
        ml = locked_resp.json()
        assert ml["surah"] != 67


def test_websocket_sync_protocol_and_silence_gating() -> None:
    with TestClient(app) as client:
        with client.websocket_connect("/ws/sync") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"

            ws.send_json({"type": "ping"})
            assert ws.receive_json() == {"type": "pong"}

            # Invalid JSON returns an error without dropping the socket
            ws.send_text("{not-valid-json")
            err = ws.receive_json()
            assert err["type"] == "error"
            assert "Invalid JSON" in err["message"]

            ws.send_json({"type": "config", "surah_hint": "Surah Al-Kahf - Mishary"})
            hint_ack = ws.receive_json()
            assert hint_ack["type"] == "hint_ack"
            assert hint_ack["surah_hint"] == 18

            # Invalid locked_surah returns an error frame without dropping the socket
            ws.send_json({"type": "config", "locked_surah": 999})
            lock_err = ws.receive_json()
            assert lock_err["type"] == "error"
            assert "Invalid locked_surah" in lock_err["message"]

            ws.send_json({"type": "config", "locked_surah": "abc"})
            lock_err_str = ws.receive_json()
            assert lock_err_str["type"] == "error"
            assert "Invalid locked_surah" in lock_err_str["message"]

            # Lock to Surah 18 via config message (connection remains healthy)
            ws.send_json({"type": "config", "locked_surah": 18})
            assert ws.receive_json() == {"type": "lock_ack", "locked_surah": 18}

            # Send 1 second of pure silence (16kHz Int16 zeros) -> must be gated without invoking Whisper
            silence_pcm = np.zeros(16000, dtype=np.int16).tobytes()
            ws.send_bytes(silence_pcm)
            status = ws.receive_json()
            assert status["type"] == "status"
            assert status["state"] == "silence"

            # Send short (< 0.4s) loud audio -> must also be gated as silence
            short_loud_pcm = (np.ones(3200, dtype=np.int16) * 16000).tobytes()
            ws.send_bytes(short_loud_pcm)
            short_status = ws.receive_json()
            assert short_status["type"] == "status"
            assert short_status["state"] == "silence"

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

            # While locked to 18, Surah 67 transcript must not switch away from 18
            ws.send_json(
                {
                    "type": "transcript",
                    "text": "تبارك الذي بيده الملك وهو على كل شيء قدير",
                }
            )
            sync_locked = ws.receive_json()
            assert sync_locked["type"] == "sync"
            assert sync_locked["surah"] == 18
            assert sync_locked["surah_changed"] is False

            # Unlock surah
            ws.send_json({"type": "config", "locked_surah": None})
            assert ws.receive_json() == {"type": "lock_ack", "locked_surah": None}

            # Invalid anchor returns an error without dropping the socket
            ws.send_json({"type": "anchor", "surah": 1, "ayah": 99})
            anchor_err = ws.receive_json()
            assert anchor_err["type"] == "error"
            assert "Invalid anchor" in anchor_err["message"]

            ws.send_json({"type": "anchor", "surah": "abc", "ayah": 1})
            anchor_err_str = ws.receive_json()
            assert anchor_err_str["type"] == "error"
            assert "Invalid anchor" in anchor_err_str["message"]

            # Valid anchor re-anchors matcher to 2:255 (Ayat al-Kursi)
            ws.send_json({"type": "anchor", "surah": 2, "ayah": 255})
            anchor_ack = ws.receive_json()
            assert anchor_ack["type"] == "anchor_ack"
            assert (anchor_ack["surah"], anchor_ack["ayah"]) == (2, 255)
            assert anchor_ack["verse_key"] == "2:255"

            ws.send_json({"type": "reset"})
            assert ws.receive_json() == {"type": "reset_ack"}
