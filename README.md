<div align="center">

# Quran Sync

**Real-time YouTube Quran recitation → automatic `quran.com` navigation, scrolling & verse highlighting.**

[![Manifest V3](https://img.shields.io/badge/Chrome%20%26%20Edge-Manifest%20V3-10b981?style=flat-square)](https://developer.chrome.com/docs/extensions/develop/migrate/what-is-mv3)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-WebSocket-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![100% Local](https://img.shields.io/badge/Privacy-100%25%20Local%20ASR-0f172a?style=flat-square)](#privacy)
[![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)](LICENSE)

</div>

---

**Quran Sync** listens directly to live Quran recitation playing in a YouTube tab—with **no microphone required** and **zero muting**—and automatically navigates, smoothly scrolls, and highlights the exact Surah and Ayah on an open [`quran.com`](https://quran.com) tab in real time.

> All speech recognition runs **100% locally on your computer** using [`tarteel-ai/whisper-base-ar-quran`](https://huggingface.co/tarteel-ai/whisper-base-ar-quran) (quantized to CTranslate2 `int8` for ~1s CPU latency) matched against the verified **114-Surah, 6,236-Ayah** Quran corpus.

---

## Demo

<!-- Replace this placeholder with a real recording/GIF:
     1. Drop a screenshot or GIF at docs/demo.gif
     2. Uncomment the line below and remove this comment block -->
<!-- ![Quran Sync live demo: YouTube recitation synced with quran.com](docs/demo.gif) -->

> **Demo Preview:** Place YouTube and `quran.com` side-by-side, click **Start Sync** (or press `Alt+Shift+Q`), and watch `quran.com` follow along verse-by-verse—including **Translation view**, **Reading (Mushaf) view**, long verses, and **multi-Surah playlists**.

---

## Features

- **Direct Tab Audio Capture (No Mic Needed):** Captures YouTube tab audio via Chrome/Edge MV3 `tabCapture` + Offscreen Document while routing audio straight back to your speakers so playback sounds completely normal.
- **Translation & Reading (Mushaf) View Support:** Highlights full verse cards in Translation view and exact word-by-word spans across multi-line verses in Mushaf view without breaking page layout or dark/light themes.
- **Playlist Auto-Navigation & Virtualized Seeking:** Automatically switches Surahs when a YouTube playlist advances, and jumps straight to mid-Surah verses (`?startingVerse=`) even when far off-screen in `quran.com`'s virtualized list.
- **Verified Zero-Hallucination Corpus:** Matches Whisper output against all **114 Surahs and 6,236 Ayat** from Quran.com API v4 with dedicated Arabic normalization (Uthmani + Imlaei).
- **Context-Aware Sequential Matcher:**
  - Sequential bias (`A`, `A+1`, `A+2`, `A-1`) handles repeats, pauses, and fast reciters cleanly.
  - Sliding-window sub-matching tracks long verses (e.g., *Ayat al-Kursi* `2:255`, *Al-Baqarah* `2:282`) without jumping early.
  - Forward-proximity & uniqueness guards prevent *Mutasyabihat* (repeated verses like `5:86` vs `5:10` or *Surah Ar-Rahman*) and *Isti'adhah* / *Basmalah* from causing false jumps.
- **Never Fights Manual Scrolling:** Scrolling `quran.com` manually pauses auto-scroll for 8 seconds and shows a floating **"Reciting S:A — Re-sync"** pill.
- **Popup Controls & Global Shortcuts:** Live `Surah:Ayah` + confidence badge, **Lock Current Surah**, **Auto-Navigate**, **Manual Jump / Re-anchor**, **Reset**, and global keyboard shortcuts (`Alt+Shift+Q`, `Alt+Shift+R`).

---

## Quick Start (Windows)

### Prerequisites
- **Google Chrome** or **Microsoft Edge**
- **Python 3.11 or 3.12** ([python.org](https://www.python.org/downloads/)) — check *"Add python.exe to PATH"* during install
- *(Optional, faster installs)* [`uv`](https://docs.astral.sh/uv/)

### 1. Clone & Install Backend Dependencies

```powershell
git clone https://github.com/Silverradoq/quran-sync.git
cd quran-sync

# Create virtual environment
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r backend\requirements.txt
```

> **Tip (NVIDIA GPU):** Install the CUDA build of PyTorch from [pytorch.org](https://pytorch.org/get-started/locally/) for <150 ms/chunk latency.
>
> **Note:** The verified 6,236-ayah corpus (`backend/data/quran_corpus.json`) is already bundled. To re-fetch or verify it from Quran.com API v4, run `python backend\scripts\fetch_corpus.py`.

### 2. Convert Whisper to Fast CPU Format (`int8` — Recommended)

Converts `tarteel-ai/whisper-base-ar-quran` (~290 MB) into a `72.9 MB` CTranslate2 `int8` model for **~4.6× faster CPU inference**:

```powershell
backend\.venv\Scripts\python.exe backend\scripts\convert_to_ct2.py
```

### 3. Start the Local Backend

Double-click **`start-quran-sync.bat`** in File Explorer, or run in PowerShell:

```powershell
.\start.ps1
```

Wait until you see `Application startup complete.` (verify anytime at `http://127.0.0.1:8765/health`).

> **Optional flags** (supported by both `start.ps1` and `start-quran-sync.bat`):
> `-Port 8765` · `-LazyLoad` · `-Engine transformers` · `-Reload`

### 4. Load the Extension in Edge or Chrome

1. Open **`edge://extensions`** (Microsoft Edge) or **`chrome://extensions`** (Google Chrome).
2. Enable **Developer mode**.
3. Click **Load unpacked** and select the **`extension`** folder inside `quran-sync`.
4. Pin **Quran Sync** to your browser toolbar.

---

## How to Use

1. Start the backend (`start-quran-sync.bat` or `.\start.ps1`).
2. Open a **YouTube** Quran recitation video or playlist in one tab, and open **[`https://quran.com`](https://quran.com)** in another tab (side-by-side or separate windows).
3. On the **YouTube tab**, click the **Quran Sync** extension icon, confirm the badge says **ASR Ready**, and click **Start Sync** (or press **`Alt+Shift+Q`**).
4. Press **Play** on YouTube — `quran.com` will automatically navigate, scroll, and highlight each verse as it is recited.

### Keyboard Shortcuts

| Windows / Linux | macOS | Action |
|---|---|---|
| `Alt+Shift+Q` | `Ctrl+Shift+Q` | Start or Pause live Quran Sync |
| `Alt+Shift+R` | `Ctrl+Shift+R` | Instantly re-sync & scroll `quran.com` to the active verse |

*(Customize shortcuts anytime at `edge://extensions/shortcuts` or `chrome://extensions/shortcuts`.)*

---

## Performance Benchmarks (CPU)

Measured on real Surah Al-Kahf (`18:1`–`18:3`, 4s sliding window / 2s stride):

| Engine | Model Size | Avg Latency / Chunk | Verse Sequence Accuracy |
|---|---|---|---|
| PyTorch `transformers` | ~290 MB | ~4,570 ms | `['18:1', '18:2', '18:3']` (100%) |
| **`faster-whisper` CT2 `int8`** | **72.9 MB** | **~994 ms (~4.6× faster)** | **`['18:1', '18:2', '18:3']` (100%)** |

---

## Architecture

```
YouTube Tab (Audio + Title Hint)
   │
   ▼  chrome.tabCapture.getMediaStreamId() + MV3 Offscreen Document
AudioContext (speaker passthrough + AudioWorklet 16 kHz mono PCM, 4s window / 1.5s stride + RMS VAD)
   │
   ▼  WebSocket ws://127.0.0.1:8765/ws/sync
Local Python FastAPI Backend
   ├── ASR Engine: tarteel-ai/whisper-base-ar-quran (faster-whisper CT2 int8 or transformers)
   ├── Arabic Normalizer: Uthmani & Imlaei canonicalizer + Isti'adhah / Basmalah filter
   ├── Verified Quran Corpus: 114 Surahs, 6,236 Ayat (Quran.com API v4)
   └── Context-Aware Sequential Fuzzy Matcher (sequential bias, long-ayah windowing, Mutasyabihat guard)
   │
   ▼  { surah, ayah, confidence, surah_changed }
Extension Service Worker ──► quran.com Tab Content Script
   ├── Auto-navigates to https://quran.com/{surah}?startingVerse={ayah} on Surah change or distant seek
   ├── Smoothly center-scrolls & highlights active verse (Translation card + Mushaf word spans)
   └── Respects manual scrolling (8s cooldown + floating "Reciting S:A — Re-sync" pill)
```

---

## Project Structure

```
quran-sync/
├── README.md
├── LICENSE
├── start.ps1                     # One-command PowerShell launcher (auto-selects CT2 int8)
├── start-quran-sync.bat          # Double-click Windows File Explorer launcher
├── backend/
│   ├── requirements.txt
│   ├── pyproject.toml
│   ├── .env.example              # Configurable QURAN_SYNC_* environment variables
│   ├── app/
│   │   ├── config.py             # Settings (model, device, thresholds)
│   │   ├── normalizer.py         # Arabic normalizer + Isti'adhah/Basmalah helpers
│   │   ├── corpus.py             # Verified 114-Surah / 6,236-Ayah corpus + inverted index + title hint parser
│   │   ├── matcher.py            # Stateful Context-Aware Sequential Fuzzy Matcher
│   │   ├── asr.py                # Whisper ASR engine (faster-whisper / transformers / mock)
│   │   └── main.py               # FastAPI server (/health, /api/match-text, /ws/sync)
│   ├── data/
│   │   └── quran_corpus.json     # Verified 6,236-ayah corpus
│   ├── scripts/
│   │   ├── fetch_corpus.py       # Download & verify corpus from Quran.com API v4
│   │   ├── convert_to_ct2.py     # Convert Whisper model to CTranslate2 int8 + tokenizer.json
│   │   └── test_audio.py         # Offline verification harness on real recitation audio
│   └── tests/
│       ├── test_normalizer.py    # Arabic normalizer & formula edge-case tests
│       ├── test_matcher.py       # Sequential, Mutasyabihat, long-ayah, distant-jump & playlist tests
│       ├── test_asr.py           # PCM conversion, RMS VAD & engine tests
│       └── test_api.py           # FastAPI REST & WebSocket protocol tests
└── extension/
    ├── manifest.json             # Chrome & Edge Manifest V3 + global shortcuts
    ├── icons/                    # 16×16, 48×48, 128×128 PNG icons
    ├── background/
    │   └── service-worker.js     # State machine, tab binding, tabCapture, slug/DOM detection & routing
    ├── offscreen/
    │   ├── offscreen.html
    │   ├── offscreen.js          # Tab audio capture + speaker passthrough + WebSocket streamer
    │   └── pcm-processor.js      # AudioWorkletProcessor (16 kHz mono PCM sliding window + VAD)
    ├── content/
    │   ├── quran-sync.js         # Translation & Mushaf DOM locator, virtualized seeker, smooth scroll & pill
    │   ├── quran-sync.css        # Non-intrusive verse/word highlight & floating pill styles
    │   └── youtube-context.js    # YouTube SPA title/URL watcher -> optional surah_hint
    └── popup/
        ├── popup.html
        ├── popup.css
        └── popup.js              # Live status, Start/Pause, Manual Jump/Reset, Lock Surah & Auto-Navigate
```

---

## Configuration

All settings use the `QURAN_SYNC_` prefix (via environment variables or `backend/.env` — see [backend/.env.example](backend/.env.example)):

| Variable | Default | Description |
|---|---|---|
| `QURAN_SYNC_HOST` | `127.0.0.1` | Server bind host |
| `QURAN_SYNC_PORT` | `8765` | Server bind port |
| `QURAN_SYNC_ASR_ENGINE` | `transformers` | `faster-whisper` (recommended with CT2), `transformers`, or `mock` |
| `QURAN_SYNC_ASR_MODEL` | `tarteel-ai/whisper-base-ar-quran` | HuggingFace model ID or local CTranslate2 model folder |
| `QURAN_SYNC_ASR_DEVICE` | `auto` | `auto`, `cpu`, or `cuda` |
| `QURAN_SYNC_ASR_LAZY_LOAD` | `true` | Set `false` to preload Whisper at startup (`start.ps1` sets `false`) |
| `QURAN_SYNC_MIN_RMS_THRESHOLD` | `0.008` | Silence / VAD gating threshold |

---

## Running Tests & Offline Audio Verification

```powershell
# Run the full unit & WebSocket integration test suite
backend\.venv\Scripts\pytest.exe backend\tests -v

# Run offline Whisper ASR + Matcher benchmark on Surah Al-Kahf (18:1-18:3)
backend\.venv\Scripts\python.exe backend\scripts\test_audio.py --hint "Surah Al-Kahf"

# Test against your own local recitation file (.mp3 / .wav)
backend\.venv\Scripts\python.exe backend\scripts\test_audio.py --file path\to\recitation.mp3
```

---

## Privacy

- Tab audio is captured **only** while you explicitly activate **Start Sync**.
- Audio chunks are streamed strictly to your own local server (`ws://127.0.0.1:8765/ws/sync`) and are **never recorded to disk or sent to any external server**.
- Extension host permissions are strictly scoped to `https://www.youtube.com/*` and `https://quran.com/*`.

---

## Credits & License

- Quranic Arabic ASR model: [`tarteel-ai/whisper-base-ar-quran`](https://huggingface.co/tarteel-ai/whisper-base-ar-quran) by Tarteel AI
- Verified Quranic text corpus: [Quran.com API v4](https://api-docs.quran.foundation/)
- Licensed under the [MIT License](LICENSE).
