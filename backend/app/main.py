"""FastAPI WebSocket server for real-time Quran recitation ASR & Ayah sync."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .asr import ASREngine, compute_rms, pcm16_bytes_to_float32
from .config import settings
from .corpus import QuranCorpus
from .matcher import SequentialAyahMatcher

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("quran_sync")


class AppState:
    corpus: QuranCorpus | None = None
    asr: ASREngine | None = None


state = AppState()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Loading verified Quran corpus from %s ...", settings.corpus_path)
    state.corpus = QuranCorpus.load(settings.corpus_path, auto_fetch=True)
    logger.info(
        "Corpus loaded: %d Surahs, %d Ayat",
        len(state.corpus.surahs),
        len(state.corpus.ordered_verses),
    )

    state.asr = ASREngine(settings)
    if not settings.asr_lazy_load:
        await asyncio.to_thread(state.asr.load)
    yield


app = FastAPI(
    title="Quran Sync Local ASR Backend",
    version="1.1.1",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class MatchTextRequest(BaseModel):
    text: str
    surah_hint: str | int | None = None
    locked_surah: int | None = None


@app.get("/health")
async def health() -> dict[str, Any]:
    corpus = state.corpus
    asr = state.asr
    return {
        "status": "ok",
        "surahs": len(corpus.surahs) if corpus else 0,
        "ayat": len(corpus.ordered_verses) if corpus else 0,
        "asr_engine": settings.asr_engine,
        "asr_model": settings.asr_model,
        "model_loaded": asr.is_loaded if asr else False,
    }


@app.post("/api/match-text")
async def match_text_endpoint(req: MatchTextRequest) -> dict[str, Any]:
    if state.corpus is None:
        return {"error": "Corpus not initialized"}
    matcher = SequentialAyahMatcher(state.corpus)
    if req.surah_hint is not None:
        matcher.set_surah_hint(req.surah_hint)
    if req.locked_surah is not None:
        matcher.set_locked_surah(req.locked_surah)
    return matcher.match(req.text).to_dict()


@app.websocket("/ws/sync")
async def ws_sync(websocket: WebSocket) -> None:
    await websocket.accept()
    if state.corpus is None or state.asr is None:
        await websocket.send_json({"type": "error", "message": "Backend not ready"})
        await websocket.close(code=1011)
        return

    matcher = SequentialAyahMatcher(state.corpus)
    send_lock = asyncio.Lock()
    audio_event = asyncio.Event()
    latest_audio: Any = None
    logger.info("WebSocket sync session connected")

    async def safe_send_json(data: dict[str, Any]) -> None:
        async with send_lock:
            await websocket.send_json(data)

    async def asr_worker() -> None:
        """Latest-frame-wins background worker: always transcribes the freshest
        audio chunk so WebSocket frames never pile up behind real time.
        """
        nonlocal latest_audio
        assert state.asr is not None
        while True:
            await audio_event.wait()
            audio_event.clear()
            audio_f32 = latest_audio
            latest_audio = None
            if audio_f32 is None:
                continue
            try:
                if not state.asr.is_loaded:
                    await safe_send_json({"type": "status", "state": "loading_model"})
                asr_res = await asyncio.to_thread(
                    state.asr.transcribe_float32, audio_f32
                )
                if asr_res.skipped_silence:
                    await safe_send_json(
                        {
                            "type": "status",
                            "state": "silence",
                            "rms": round(asr_res.rms, 4),
                        }
                    )
                else:
                    match_res = matcher.match(asr_res.text)
                    logger.info(
                        "[%.0fms] %s -> %s (conf=%.2f, %s) | %s",
                        asr_res.latency_ms,
                        match_res.status,
                        f"{match_res.surah}:{match_res.ayah}"
                        if match_res.surah and match_res.ayah
                        else "-",
                        match_res.confidence,
                        match_res.reason,
                        asr_res.text[:60],
                    )
                    await safe_send_json(
                        {
                            "type": "sync",
                            "latency_ms": round(asr_res.latency_ms, 1),
                            "rms": round(asr_res.rms, 4),
                            **match_res.to_dict(),
                        }
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Error processing audio chunk: %s", exc)
                try:
                    await safe_send_json(
                        {"type": "error", "message": f"ASR error: {exc}"}
                    )
                except Exception:
                    return

    worker_task = asyncio.create_task(asr_worker())

    await safe_send_json(
        {
            "type": "ready",
            "asr_engine": settings.asr_engine,
            "asr_model": settings.asr_model,
            "model_loaded": state.asr.is_loaded,
        }
    )

    try:
        while True:
            message = await websocket.receive()

            if message["type"] == "websocket.disconnect":
                break

            # Handle JSON control / metadata messages
            if "text" in message and message["text"] is not None:
                try:
                    payload = json.loads(message["text"])
                except json.JSONDecodeError:
                    await safe_send_json({"type": "error", "message": "Invalid JSON"})
                    continue

                msg_type = payload.get("type")

                if msg_type == "ping":
                    await safe_send_json({"type": "pong"})
                elif msg_type == "reset":
                    matcher.reset()
                    await safe_send_json({"type": "reset_ack"})
                elif msg_type == "anchor":
                    try:
                        surah_val = int(payload["surah"])
                        ayah_val = int(payload.get("ayah", 1))
                        res = matcher.anchor(surah_val, ayah_val)
                    except (KeyError, TypeError, ValueError) as exc:
                        await safe_send_json(
                            {
                                "type": "error",
                                "message": f"Invalid anchor: {exc}",
                            }
                        )
                        continue
                    await safe_send_json({"type": "anchor_ack", **res.to_dict()})
                elif msg_type == "config":
                    if "surah_hint" in payload:
                        resolved = matcher.set_surah_hint(payload["surah_hint"])
                        await safe_send_json(
                            {
                                "type": "hint_ack",
                                "surah_hint": resolved,
                                "raw_hint": payload["surah_hint"],
                            }
                        )
                    if "locked_surah" in payload:
                        locked = payload["locked_surah"]
                        try:
                            matcher.set_locked_surah(int(locked) if locked else None)
                        except (TypeError, ValueError) as exc:
                            await safe_send_json(
                                {
                                    "type": "error",
                                    "message": f"Invalid locked_surah: {exc}",
                                }
                            )
                            continue
                        await safe_send_json(
                            {"type": "lock_ack", "locked_surah": matcher.locked_surah}
                        )
                elif msg_type == "transcript":
                    # Direct text injection (useful for testing or external ASR)
                    text = str(payload.get("text", ""))
                    result = matcher.match(text)
                    await safe_send_json({"type": "sync", **result.to_dict()})
                continue

            # Handle raw 16 kHz mono Int16 PCM audio chunks
            if "bytes" in message and message["bytes"] is not None:
                pcm_bytes = message["bytes"]
                audio_f32 = pcm16_bytes_to_float32(pcm_bytes)
                rms = compute_rms(audio_f32)
                if (
                    audio_f32.size < int(settings.sample_rate * 0.4)
                    or rms < settings.min_rms_threshold
                ):
                    await safe_send_json(
                        {
                            "type": "status",
                            "state": "silence",
                            "rms": round(rms, 4),
                        }
                    )
                    continue

                # Overwrite any stale unprocessed chunk so worker always gets freshest audio
                latest_audio = audio_f32
                audio_event.set()

    except WebSocketDisconnect:
        logger.info("WebSocket sync session disconnected")
    finally:
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )
