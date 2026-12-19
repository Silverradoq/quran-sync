"""Offline verification harness: tests tarteel-ai/whisper-base-ar-quran + SequentialAyahMatcher
against real Quran recitation audio sliced into 4-second sliding windows (2s stride).
"""

from __future__ import annotations

import argparse
import io
import sys
import tempfile
from pathlib import Path

import numpy as np
import requests
import soundfile as sf
from scipy.signal import resample_poly

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.asr import ASREngine
from app.config import settings
from app.corpus import QuranCorpus
from app.matcher import SequentialAyahMatcher

# Official public verse-by-verse recitation audio (Mishary Rashid Alafasy) from EveryAyah
SAMPLE_VERSES = [
    ("18:1", "https://everyayah.com/data/Alafasy_64kbps/018001.mp3"),
    ("18:2", "https://everyayah.com/data/Alafasy_64kbps/018002.mp3"),
    ("18:3", "https://everyayah.com/data/Alafasy_64kbps/018003.mp3"),
]


def load_audio_16k_mono(path: Path) -> np.ndarray:
    """Load WAV/FLAC/OGG/MP3 into 16 kHz mono float32 numpy array."""
    try:
        data, sr = sf.read(str(path), dtype="float32", always_2d=False)
    except Exception:
        # Fallback using PyAV (bundled with faster-whisper, no external ffmpeg required)
        import av

        frames = []
        with av.open(str(path)) as container:
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
            for frame in container.decode(audio=0):
                for resampled in resampler.resample(frame):
                    frames.append(resampled.to_ndarray()[0])
        return np.concatenate(frames).astype(np.float32) if frames else np.zeros(0, dtype=np.float32)

    if data.ndim > 1:
        data = np.mean(data, axis=1)
    if sr != 16000:
        from math import gcd

        g = gcd(16000, sr)
        data = resample_poly(data, 16000 // g, sr // g).astype(np.float32)
    return data.astype(np.float32)


def download_sample_recitation(tmp_dir: Path) -> np.ndarray:
    """Download 3 consecutive verses of Surah Al-Kahf (18:1-18:3) and concatenate them."""
    segments: list[np.ndarray] = []
    silence = np.zeros(int(16000 * 0.5), dtype=np.float32)
    for label, url in SAMPLE_VERSES:
        print(f"Downloading sample audio for {label}: {url}")
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        mp3_path = tmp_dir / f"{label.replace(':', '_')}.mp3"
        mp3_path.write_bytes(resp.content)
        audio = load_audio_16k_mono(mp3_path)
        segments.append(audio)
        segments.append(silence)
    return np.concatenate(segments)


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline ASR + Ayah Matcher test")
    parser.add_argument("--file", type=Path, default=None, help="Path to local audio file")
    parser.add_argument("--hint", type=str, default=None, help="Optional Surah hint")
    parser.add_argument("--window", type=float, default=4.0, help="Window size in seconds")
    parser.add_argument("--stride", type=float, default=2.0, help="Stride in seconds")
    args = parser.parse_args()

    corpus = QuranCorpus.load(settings.corpus_path, auto_fetch=True)
    matcher = SequentialAyahMatcher(corpus)
    if args.hint:
        resolved = matcher.set_surah_hint(args.hint)
        print(f"Surah hint '{args.hint}' -> {resolved}")

    asr = ASREngine(settings)
    asr.load()

    if args.file:
        audio = load_audio_16k_mono(args.file)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            audio = download_sample_recitation(Path(tmp))

    sr = 16000
    win_samples = int(args.window * sr)
    stride_samples = int(args.stride * sr)
    total_sec = len(audio) / sr
    print(f"\nStreaming {total_sec:.1f}s of audio ({args.window}s window, {args.stride}s stride)...\n")

    matched_keys: list[str] = []
    for offset in range(0, max(1, len(audio) - sr), stride_samples):
        chunk = audio[offset : offset + win_samples]
        t_start = offset / sr
        t_end = (offset + len(chunk)) / sr

        asr_res = asr.transcribe_float32(chunk)
        if asr_res.skipped_silence:
            print(f"[{t_start:5.1f}s - {t_end:5.1f}s] (silence rms={asr_res.rms:.4f})")
            continue

        m = matcher.match(asr_res.text)
        key = f"{m.surah}:{m.ayah}" if m.surah and m.ayah else "-"
        if m.status == "matched" and key not in matched_keys:
            matched_keys.append(key)
        print(
            f"[{t_start:5.1f}s - {t_end:5.1f}s] {m.status:18s} | "
            f"{key:7s} | conf={m.confidence:.2f} | {asr_res.latency_ms:5.0f}ms | {asr_res.text}"
        )

    print(f"\nDetected verse sequence: {matched_keys}")


if __name__ == "__main__":
    main()
