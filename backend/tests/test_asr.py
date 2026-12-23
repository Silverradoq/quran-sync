"""Unit tests for PCM conversion, RMS energy computation, and ASR silence gating."""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.asr import ASREngine, compute_rms, pcm16_bytes_to_float32
from app.config import Settings


class TestPCMAndRMSHelpers:
    def test_pcm16_empty_and_single_byte(self) -> None:
        empty = pcm16_bytes_to_float32(b"")
        assert empty.dtype == np.float32
        assert empty.size == 0

        single = pcm16_bytes_to_float32(b"\x7f")
        assert single.dtype == np.float32
        assert single.size == 0

    def test_pcm16_trims_trailing_odd_byte(self) -> None:
        raw = np.array([0, 16384, -16384], dtype=np.int16).tobytes() + b"\xff"
        samples = pcm16_bytes_to_float32(raw)
        assert samples.dtype == np.float32
        assert samples.size == 3
        assert samples[0] == pytest.approx(0.0)
        assert samples[1] == pytest.approx(0.5)
        assert samples[2] == pytest.approx(-0.5)

    def test_pcm16_full_scale_bounds(self) -> None:
        raw = np.array([-32768, 0, 32767], dtype=np.int16).tobytes()
        samples = pcm16_bytes_to_float32(raw)
        assert samples[0] == pytest.approx(-1.0)
        assert samples[1] == pytest.approx(0.0)
        assert samples[2] == pytest.approx(32767 / 32768.0, rel=1e-5)

    def test_compute_rms_edge_cases(self) -> None:
        assert compute_rms(np.zeros(0, dtype=np.float32)) == 0.0
        assert compute_rms(np.zeros(1600, dtype=np.float32)) == 0.0
        assert compute_rms(np.full(1600, 0.5, dtype=np.float32)) == pytest.approx(0.5)

        t = np.linspace(0.0, 2.0 * math.pi, 16000, endpoint=False, dtype=np.float32)
        sine = 0.4 * np.sin(t)
        assert compute_rms(sine) == pytest.approx(0.4 / math.sqrt(2.0), rel=1e-3)


class TestASREngineGatingAndMock:
    def test_gates_short_loud_and_silent_chunks_without_loading_model(self) -> None:
        cfg = Settings(asr_engine="mock", sample_rate=16000, min_rms_threshold=0.008)
        engine = ASREngine(cfg)
        assert engine.is_loaded is False

        # Loud but shorter than 0.4s (6400 samples) -> skipped
        short_loud = np.full(3200, 0.5, dtype=np.float32)
        res_short = engine.transcribe_float32(short_loud)
        assert res_short.skipped_silence is True
        assert res_short.text == ""
        assert engine.is_loaded is False

        # Long enough (1s) but below RMS threshold -> skipped
        quiet = np.full(16000, 0.001, dtype=np.float32)
        res_quiet = engine.transcribe_float32(quiet)
        assert res_quiet.skipped_silence is True
        assert engine.is_loaded is False

    def test_mock_engine_loads_and_processes_valid_pcm_chunk(self) -> None:
        cfg = Settings(asr_engine="mock", sample_rate=16000, min_rms_threshold=0.008)
        engine = ASREngine(cfg)

        pcm = np.full(16000, 8192, dtype=np.int16).tobytes()  # ~0.25 amplitude
        res = engine.transcribe_pcm16(pcm)
        assert res.skipped_silence is False
        assert res.rms == pytest.approx(0.25, rel=1e-3)
        assert engine.is_loaded is True
