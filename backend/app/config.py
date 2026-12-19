"""Application configuration for the Quran Sync backend."""

from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORPUS_PATH = BACKEND_ROOT / "data" / "quran_corpus.json"


class Settings(BaseSettings):
    """Runtime settings configurable via environment variables or .env."""

    model_config = SettingsConfigDict(
        env_prefix="QURAN_SYNC_",
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 8765

    # ASR backend: "transformers" (default for tarteel-ai/whisper-base-ar-quran),
    # "faster-whisper" (for CTranslate2 models), or "mock" (for testing).
    asr_engine: str = "transformers"
    asr_model: str = "tarteel-ai/whisper-base-ar-quran"
    asr_device: str = "auto"  # "auto", "cpu", "cuda"
    asr_compute_type: str = "int8"  # used by faster-whisper
    asr_language: str = "ar"
    asr_lazy_load: bool = True

    # Audio & VAD settings
    sample_rate: int = 16000
    min_rms_threshold: float = 0.008  # Skip silence chunks below this RMS

    # Corpus path
    corpus_path: Path = DEFAULT_CORPUS_PATH

    # Matcher thresholds
    min_match_confidence: float = 0.52
    cross_surah_min_confidence: float = 0.74
    cross_surah_confirm_chunks: int = 2
    cross_surah_instant_confidence: float = 0.90
    cross_surah_instant_min_words: int = 6


settings = Settings()
