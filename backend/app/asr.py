"""Speech-to-Text engine for Quran recitation (tarteel-ai/whisper-base-ar-quran & faster-whisper)."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from .config import Settings, settings

logger = logging.getLogger(__name__)
_WHISPER_TOKEN_RE = re.compile(r"<\|[^|]+\|>")


@dataclass(slots=True)
class ASRResult:
    text: str
    latency_ms: float
    rms: float
    skipped_silence: bool = False


def pcm16_bytes_to_float32(pcm_bytes: bytes) -> np.ndarray:
    """Convert raw 16-bit signed little-endian mono PCM bytes to float32 in [-1.0, 1.0]."""
    if not pcm_bytes:
        return np.zeros(0, dtype=np.float32)
    # Trim trailing odd byte if any
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable_len <= 0:
        return np.zeros(0, dtype=np.float32)
    samples = np.frombuffer(pcm_bytes[:usable_len], dtype=np.int16)
    return samples.astype(np.float32) / 32768.0


def compute_rms(audio: np.ndarray) -> float:
    """Compute Root Mean Square energy of a float32 audio array."""
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


class ASREngine:
    """Thread-safe wrapper supporting HuggingFace Transformers (default for
    tarteel-ai/whisper-base-ar-quran), faster-whisper (CTranslate2), and mock mode.
    """

    def __init__(self, cfg: Settings = settings) -> None:
        self.cfg = cfg
        self._lock = threading.Lock()
        self._loaded = False
        self._device = "cpu"
        self._processor: Any = None
        self._model: Any = None
        self._fw_model: Any = None

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def load(self) -> None:
        """Load the configured ASR model (idempotent, thread-safe)."""
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return

            engine = self.cfg.asr_engine.lower().strip()
            if engine == "mock":
                self._loaded = True
                logger.info("ASR engine initialized in mock mode")
                return

            if engine == "faster-whisper":
                self._load_faster_whisper()
            else:
                self._load_transformers()

            self._loaded = True

    def _load_transformers(self) -> None:
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor

        if self.cfg.asr_device == "auto":
            self._device = "cuda" if torch.cuda.is_available() else "cpu"
        else:
            self._device = self.cfg.asr_device

        logger.info(
            "Loading HuggingFace Whisper model '%s' on %s ...",
            self.cfg.asr_model,
            self._device,
        )
        t0 = time.perf_counter()
        self._processor = WhisperProcessor.from_pretrained(self.cfg.asr_model)
        self._model = WhisperForConditionalGeneration.from_pretrained(self.cfg.asr_model)
        if getattr(self._model, "generation_config", None) is not None:
            self._model.generation_config.max_length = None
        self._model.to(self._device)
        self._model.eval()
        logger.info(
            "Loaded '%s' in %.2fs", self.cfg.asr_model, time.perf_counter() - t0
        )

    def _load_faster_whisper(self) -> None:
        from faster_whisper import WhisperModel

        device = self.cfg.asr_device
        if device == "auto":
            try:
                import torch

                device = "cuda" if torch.cuda.is_available() else "cpu"
            except Exception:
                device = "cpu"
        self._device = device
        compute_type = "float16" if device == "cuda" else self.cfg.asr_compute_type

        logger.info(
            "Loading faster-whisper model '%s' on %s (%s) ...",
            self.cfg.asr_model,
            device,
            compute_type,
        )
        t0 = time.perf_counter()
        cpu_threads = min(8, os.cpu_count() or 4) if device == "cpu" else 0
        self._fw_model = WhisperModel(
            self.cfg.asr_model,
            device=device,
            compute_type=compute_type,
            cpu_threads=cpu_threads,
        )
        logger.info(
            "Loaded faster-whisper '%s' in %.2fs",
            self.cfg.asr_model,
            time.perf_counter() - t0,
        )

    def transcribe_pcm16(self, pcm_bytes: bytes) -> ASRResult:
        """Transcribe raw 16 kHz mono Int16 PCM bytes."""
        audio = pcm16_bytes_to_float32(pcm_bytes)
        return self.transcribe_float32(audio)

    def transcribe_float32(self, audio: np.ndarray) -> ASRResult:
        """Transcribe a 16 kHz mono float32 audio chunk with RMS silence gating."""
        t0 = time.perf_counter()
        rms = compute_rms(audio)

        # Skip silence or extremely short chunks (< 0.4s)
        if audio.size < int(self.cfg.sample_rate * 0.4) or rms < self.cfg.min_rms_threshold:
            return ASRResult(
                text="",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                rms=rms,
                skipped_silence=True,
            )

        if not self._loaded:
            self.load()

        engine = self.cfg.asr_engine.lower().strip()
        if engine == "mock":
            return ASRResult(
                text="",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                rms=rms,
                skipped_silence=False,
            )

        if engine == "faster-whisper":
            text = self._run_faster_whisper(audio)
        else:
            text = self._run_transformers(audio)

        latency_ms = (time.perf_counter() - t0) * 1000.0
        return ASRResult(
            text=text.strip(),
            latency_ms=latency_ms,
            rms=rms,
            skipped_silence=False,
        )

    def _run_transformers(self, audio: np.ndarray) -> str:
        import torch

        with self._lock:
            inputs = self._processor(
                audio,
                sampling_rate=self.cfg.sample_rate,
                return_tensors="pt",
            )
            input_features = inputs.input_features.to(self._device)
            with torch.no_grad():
                # tarteel-ai/whisper-base-ar-quran is fine-tuned directly for Arabic Quran;
                # greedy decoding (num_beams=1) keeps CPU inference well under 1s per 4s chunk.
                predicted_ids = self._model.generate(
                    input_features,
                    max_new_tokens=96,
                    num_beams=1,
                    do_sample=False,
                )
            decoded = self._processor.batch_decode(
                predicted_ids, skip_special_tokens=True
            )
            raw = decoded[0] if decoded else ""
            return _WHISPER_TOKEN_RE.sub("", raw).strip()

    def _run_faster_whisper(self, audio: np.ndarray) -> str:
        with self._lock:
            # Single-pass greedy decoding: temperature=0.0 disables faster-whisper's default
            # 6-step temperature fallback loop [0.0..1.0], which otherwise stalls 5-6s on
            # reverberant Haramain/mosque audio. without_timestamps=True skips timestamp tokens.
            segments, _ = self._fw_model.transcribe(
                audio,
                language=self.cfg.asr_language,
                beam_size=1,
                best_of=1,
                temperature=0.0,
                without_timestamps=True,
                vad_filter=False,
                condition_on_previous_text=False,
                compression_ratio_threshold=None,
                log_prob_threshold=None,
                no_speech_threshold=None,
            )
            raw = " ".join(seg.text.strip() for seg in segments if seg.text.strip())
            return _WHISPER_TOKEN_RE.sub("", raw).strip()
