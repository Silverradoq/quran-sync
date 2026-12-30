# Quran Sync — Live YouTube to Quran.com Desktop Sync

A desktop web solution consisting of a **Chrome / Microsoft Edge Manifest V3 Browser Extension** and a **local Python ASR & Ayah Matching backend** that listens to live Quran recitation playing in a YouTube tab (no microphone required, while keeping YouTube audible) and automatically navigates and smoothly scrolls an open `quran.com` tab to the exact Surah and Ayah in real time.

---

## Architecture

```
YouTube Tab (Audio + Title Hint)
   │
   ▼  chrome.tabCapture.getMediaStreamId() + MV3 Offscreen Document
AudioContext (passthrough to speakers + AudioWorklet 16 kHz mono PCM, 4s window / 1.5s stride + RMS VAD)
   │
   ▼  WebSocket ws://127.0.0.1:8765/ws/sync
Local Python FastAPI Backend
   ├── ASR Engine: tarteel-ai/whisper-base-ar-quran (HuggingFace Transformers or faster-whisper)
   ├── Arabic Normalizer: Uthmani & Imlaei canonicalizer + Isti'adhah / Basmalah filter
   ├── Verified Quran Corpus: 114 Surahs, 6,236 Ayat (from Quran.com API v4, zero hallucination)
   └── Context-Aware Sequential Fuzzy Matcher (sequential bias, long-ayah windowing, Mutasyabihat hysteresis)
   │
   ▼  { surah, ayah, confidence, surah_changed }
Extension Service Worker ──► quran.com Tab Content Script
   ├── Auto-navigates to https://quran.com/{surah} on Surah change
   ├── Smoothly center-scrolls & highlights active verse ([data-verse-key="S:A"] + Mushaf word fallback)
   └── Respects manual scrolling (8s cooldown + floating "Reciting S:A — Re-sync" pill)
```

---

## Project Structure

```
quran-sync/
├── README.md
├── backend/
│   ├── requirements.txt
│   ├── app/
│   │   ├── config.py          # Environment-configurable settings (QURAN_SYNC_*)
│   │   ├── normalizer.py      # Arabic normalizer + Isti'adhah/Basmalah helpers
│   │   ├── corpus.py          # Verified 114-Surah / 6,236-Ayah corpus + inverted index + title hint parser
│   │   ├── matcher.py         # Stateful Context-Aware Sequential Fuzzy Matcher
│   │   ├── asr.py             # Whisper ASR engine (transformers / faster-whisper / mock)
│   │   └── main.py            # FastAPI server (/health, /api/match-text, /ws/sync)
│   ├── data/
│   │   └── quran_corpus.json  # Cached verified corpus (fetched from Quran.com API v4)
│   ├── scripts/
│   │   ├── fetch_corpus.py    # Download & verify the 6,236-ayah corpus
│   │   ├── convert_to_ct2.py  # One-command Whisper -> CTranslate2 int8 converter
│   │   └── test_audio.py      # Offline test harness against real Quran recitation audio
│   └── tests/
│       ├── test_normalizer.py # Arabic normalizer & formula edge-case tests
│       ├── test_matcher.py    # Sequential matcher, Mutasyabihat, long-ayah, playlist switch tests
│       └── test_api.py        # FastAPI REST & WebSocket protocol tests
└── extension/
    ├── manifest.json          # Chrome & Edge Manifest V3
    ├── icons/                 # 16x16, 48x48, 128x128 PNG icons
    ├── background/
    │   └── service-worker.js  # State machine, tab binding, tabCapture, offscreen & routing
    ├── offscreen/
    │   ├── offscreen.html
    │   ├── offscreen.js       # Tab audio capture + speaker passthrough + WebSocket streamer
    │   └── pcm-processor.js   # AudioWorkletProcessor (16 kHz mono PCM sliding window + VAD)
    ├── content/
    │   ├── quran-sync.js      # quran.com DOM locator, smooth scroll, highlight, cooldown pill, SPA watcher
    │   ├── quran-sync.css
    │   └── youtube-context.js # YouTube SPA title/URL watcher -> optional surah_hint
    └── popup/
        ├── popup.html
        ├── popup.css
        └── popup.js           # Live status, Start/Pause, Lock Surah, Auto-Navigate controls
```

---

## Setup on Windows

### 1. Set Up the Local Python Backend

Open PowerShell in the `quran-sync` folder:

```powershell
# Create virtual environment (Python 3.12 recommended)
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1

# Install dependencies (CPU PyTorch + Transformers + FastAPI + RapidFuzz)
pip install -r backend\requirements.txt
```

> **Tip:** If you have an NVIDIA CUDA GPU, install the CUDA build of `torch` from [pytorch.org](https://pytorch.org/get-started/locally/) for even lower latency (<150 ms/chunk).

### 2. Fetch the Verified Quran Corpus (One-Time)

```powershell
python backend\scripts\fetch_corpus.py
```

This downloads and verifies all **114 Surahs and 6,236 Ayat** from the official Quran.com API v4 into `backend\data\quran_corpus.json`.

### 3. (Recommended for CPU) Convert Whisper to CTranslate2 `int8`

Convert `tarteel-ai/whisper-base-ar-quran` to CTranslate2 `int8` format (`72.9 MB`) for **~4.6× faster CPU inference** (~0.99s/chunk vs ~4.57s/chunk in PyTorch Transformers):

```powershell
backend\.venv\Scripts\python.exe backend\scripts\convert_to_ct2.py
```

The script automatically generates `tokenizer.json` (which `faster-whisper` requires) and saves the quantized model to `backend\models\whisper-base-ar-quran-ct2`.

### 4. Run the Local ASR Server

**One-click launcher (recommended — auto-selects `faster-whisper` CT2 `int8` if converted):**

- Double-click **`start-quran-sync.bat`** directly from Windows File Explorer, or run in PowerShell:

```powershell
.\start.ps1
```

Optional flags (supported by both `start.ps1` and `start-quran-sync.bat`): `-Port 8765`, `-LazyLoad`, `-Engine transformers`, `-Reload`.

**Or launch manually (`faster-whisper` + CTranslate2 `int8`):**

```powershell
$env:QURAN_SYNC_ASR_ENGINE = "faster-whisper"
$env:QURAN_SYNC_ASR_MODEL = "backend\models\whisper-base-ar-quran-ct2"
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8765
```

**Default PyTorch Transformers mode:**

```powershell
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8765
```

The first time an audio chunk arrives (if not using the converted local model), `tarteel-ai/whisper-base-ar-quran` (~290 MB) will be downloaded and cached locally by HuggingFace. To preload the model at startup instead of lazily on first audio, set:

```powershell
$env:QURAN_SYNC_ASR_LAZY_LOAD = "false"
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8765
```

You can verify the server is running by visiting `http://127.0.0.1:8765/health`.

---

## Install the Unpacked Extension (Microsoft Edge or Google Chrome)

1. Open **`edge://extensions`** (in Microsoft Edge) or **`chrome://extensions`** (in Google Chrome).
2. Enable **Developer mode** (toggle in the left sidebar on Edge, or top-right on Chrome).
3. Click **Load unpacked**.
4. Select the `quran-sync\extension` folder.
5. Pin **Quran Sync** to your browser toolbar.

---

## Verify Live Sync (YouTube + Quran.com)

1. Ensure the local backend is running on `http://127.0.0.1:8765`.
2. Open a YouTube Quran recitation video or playlist (e.g., *Surah Al-Kahf — Sheikh Mishary Rashid Alafasy*) in one tab.
3. Open `https://quran.com` in a second tab (side-by-side or in a second window).
4. Switch to the YouTube tab, click the **Quran Sync** extension icon, confirm the badge says **Backend Online** (or **ASR Ready**), and click **Start Sync**.
5. Play the YouTube recitation:
   - You will continue hearing YouTube normally.
   - Within ~2–4 seconds, the popup shows the detected `Surah:Ayah` + confidence badge.
   - The `quran.com` tab automatically navigates to the active Surah and smoothly scrolls & highlights each verse as it is recited.
   - If you manually scroll `quran.com` to read another verse, auto-scroll pauses for 8 seconds and shows a floating **"Reciting S:A — Re-sync"** pill.
   - **Keyboard shortcuts:** Press **`Alt+Shift+Q`** to start/pause sync, or **`Alt+Shift+R`** to immediately re-sync and scroll `quran.com` to the active verse (customizable at `edge://extensions/shortcuts` or `chrome://extensions/shortcuts`).

---

## Running Tests & Offline Audio Verification

```powershell
# Run the full unit & WebSocket integration test suite
backend\.venv\Scripts\pytest.exe backend\tests -v

# Run the offline end-to-end Whisper ASR + Matcher test on real Surah Al-Kahf (18:1-18:3) audio
backend\.venv\Scripts\python.exe backend\scripts\test_audio.py --hint "Surah Al-Kahf"

# Or test against your own local audio file (.mp3 / .wav)
backend\.venv\Scripts\python.exe backend\scripts\test_audio.py --file path\to\recitation.mp3
```

---

## Configuration (Environment Variables)

All settings use the `QURAN_SYNC_` prefix (or `backend/.env`):

| Variable | Default | Description |
|---|---|---|
| `QURAN_SYNC_HOST` | `127.0.0.1` | Server bind host |
| `QURAN_SYNC_PORT` | `8765` | Server bind port |
| `QURAN_SYNC_ASR_ENGINE` | `transformers` | `transformers` (default), `faster-whisper`, or `mock` |
| `QURAN_SYNC_ASR_MODEL` | `tarteel-ai/whisper-base-ar-quran` | HuggingFace model ID or CTranslate2 model path |
| `QURAN_SYNC_ASR_DEVICE` | `auto` | `auto`, `cpu`, or `cuda` |
| `QURAN_SYNC_ASR_LAZY_LOAD` | `true` | Set `false` to preload Whisper at server startup |
| `QURAN_SYNC_MIN_RMS_THRESHOLD` | `0.008` | Silence / VAD gating threshold |
