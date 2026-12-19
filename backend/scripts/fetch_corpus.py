"""CLI script to fetch and verify the 114-Surah, 6,236-Ayah Quran corpus."""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running directly as `python scripts/fetch_corpus.py`
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings
from app.corpus import QuranCorpus, fetch_and_save_corpus


def main() -> None:
    print(f"Fetching verified Quran corpus to {settings.corpus_path} ...")
    path = fetch_and_save_corpus(settings.corpus_path)
    corpus = QuranCorpus.load(path, auto_fetch=False)
    print(
        f"Verified corpus ready: {len(corpus.surahs)} Surahs, "
        f"{len(corpus.ordered_verses)} Ayat saved at {path}"
    )
    sample = corpus.get_verse(18, 1)
    if sample:
        print(f"Sample 18:1 -> {sample.text_arabic}")


if __name__ == "__main__":
    main()
