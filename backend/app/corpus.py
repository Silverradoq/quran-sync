"""Verified Quran text corpus (114 Surahs, 6,236 Ayat) from Quran.com API v4."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from .config import DEFAULT_CORPUS_PATH
from .normalizer import normalize_arabic

EXPECTED_SURAH_COUNT = 114
EXPECTED_AYAH_COUNT = 6236

QURAN_API_CHAPTERS_URL = "https://api.quran.com/api/v4/chapters?language=en"
QURAN_API_VERSES_URL = "https://api.quran.com/api/v4/quran/verses/imlaei_simple"

# Common English transliteration aliases that differ from Quran.com's name_simple
_EXTRA_SURAH_ALIASES: dict[int, tuple[str, ...]] = {
    1: ("fatiha", "fatihah", "alfatiha", "alfatihah"),
    2: ("baqara", "baqarah", "albaqara", "albaqarah"),
    3: ("imran", "ali imran", "aal imran", "ale imran", "al imran"),
    4: ("nisa", "nisaa", "annisa", "an nisa"),
    5: ("maida", "maidah", "almaidah"),
    6: ("anam", "anaam", "alanam"),
    7: ("araf", "aaraf", "alaraf"),
    12: ("yusuf", "yousuf", "yosef"),
    18: ("kahf", "alkahf", "al kahf"),
    19: ("maryam", "mariam"),
    20: ("taha", "ta ha"),
    36: ("yasin", "yaseen", "ya sin", "ya seen"),
    55: ("rahman", "arrahman", "ar rahman", "al rahman"),
    56: ("waqia", "waqiah", "alwaqiah", "al waqia"),
    67: ("mulk", "almulk", "al mulk"),
    78: ("naba", "annaba", "an naba"),
    87: ("ala", "aala", "al ala"),
    93: ("duha", "adduha", "ad duha"),
    94: ("sharh", "inshirah", "ash sharh", "al inshirah"),
    97: ("qadr", "alqadr", "al qadr"),
    108: ("kawthar", "kauthar", "alkawthar"),
    109: ("kafirun", "kafiroon", "alkafirun"),
    112: ("ikhlas", "ikhlaas", "alikhlas", "al ikhlas"),
    113: ("falaq", "alfalaq", "al falaq"),
    114: ("nas", "naas", "annas", "an nas"),
}

_LATIN_CLEAN_RE = re.compile(r"[^a-z0-9\s]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


def _clean_latin(text: str) -> str:
    cleaned = text.lower().replace("-", " ").replace("'", "").replace("’", "")
    cleaned = _LATIN_CLEAN_RE.sub(" ", cleaned)
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


@dataclass(frozen=True, slots=True)
class SurahInfo:
    id: int
    name_simple: str
    name_arabic: str
    verses_count: int


@dataclass(frozen=True, slots=True)
class VerseRecord:
    index: int  # 0..6235 global Mushaf index
    surah: int
    ayah: int
    verse_key: str
    text_arabic: str
    text_normalized: str
    words: tuple[str, ...]


def fetch_and_save_corpus(output_path: Path = DEFAULT_CORPUS_PATH, timeout: int = 30) -> Path:
    """Download the verified 114-Surah, 6,236-Ayah corpus from Quran.com API v4 and save locally."""
    headers = {"User-Agent": "QuranSync/1.0 (local-desktop-asr)"}

    chapters_resp = requests.get(QURAN_API_CHAPTERS_URL, headers=headers, timeout=timeout)
    chapters_resp.raise_for_status()
    chapters_raw = chapters_resp.json().get("chapters", [])

    if len(chapters_raw) != EXPECTED_SURAH_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_SURAH_COUNT} chapters from Quran.com API, got {len(chapters_raw)}"
        )

    verses_resp = requests.get(QURAN_API_VERSES_URL, headers=headers, timeout=timeout)
    verses_resp.raise_for_status()
    verses_raw = verses_resp.json().get("verses", [])

    if len(verses_raw) != EXPECTED_AYAH_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_AYAH_COUNT} verses from Quran.com API, got {len(verses_raw)}"
        )

    chapters = [
        {
            "id": int(c["id"]),
            "name_simple": str(c["name_simple"]),
            "name_arabic": str(c["name_arabic"]),
            "verses_count": int(c["verses_count"]),
        }
        for c in sorted(chapters_raw, key=lambda x: int(x["id"]))
    ]

    verses: list[dict[str, Any]] = []
    surah_counts: dict[int, int] = defaultdict(int)
    for v in verses_raw:
        verse_key = str(v["verse_key"])
        surah_str, ayah_str = verse_key.split(":")
        surah_id = int(surah_str)
        ayah_num = int(ayah_str)
        text = str(v["text_imlaei_simple"]).strip()
        if not text:
            raise ValueError(f"Empty verse text for {verse_key}")
        surah_counts[surah_id] += 1
        verses.append(
            {
                "surah": surah_id,
                "ayah": ayah_num,
                "verse_key": verse_key,
                "text": text,
            }
        )

    # Verify per-surah verse counts match chapter metadata exactly
    for ch in chapters:
        actual = surah_counts.get(ch["id"], 0)
        if actual != ch["verses_count"]:
            raise ValueError(
                f"Surah {ch['id']} verse count mismatch: expected {ch['verses_count']}, got {actual}"
            )

    payload = {
        "source": "quran.com API v4 (imlaei_simple)",
        "surah_count": len(chapters),
        "ayah_count": len(verses),
        "chapters": chapters,
        "verses": verses,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


class QuranCorpus:
    """In-memory indexed Quran corpus for sub-millisecond Ayah candidate retrieval."""

    def __init__(self, chapters: list[dict[str, Any]], verses: list[dict[str, Any]]) -> None:
        self.surahs: dict[int, SurahInfo] = {}
        self.verses: dict[tuple[int, int], VerseRecord] = {}
        self.surah_verses: dict[int, list[VerseRecord]] = defaultdict(list)
        self.ordered_verses: list[VerseRecord] = []

        # Inverted indices: normalized word / bigram -> set of global verse indices
        self.word_index: dict[str, set[int]] = defaultdict(set)
        self.bigram_index: dict[str, set[int]] = defaultdict(set)

        # Lookup tables for YouTube title -> surah_id hint resolution
        self._latin_aliases: list[tuple[str, int]] = []
        self._arabic_aliases: list[tuple[str, int]] = []

        for ch in chapters:
            info = SurahInfo(
                id=int(ch["id"]),
                name_simple=str(ch["name_simple"]),
                name_arabic=str(ch["name_arabic"]),
                verses_count=int(ch["verses_count"]),
            )
            self.surahs[info.id] = info
            self._register_surah_aliases(info)

        # Sort longer aliases first so "al imran" matches before "imran"
        self._latin_aliases.sort(key=lambda pair: len(pair[0]), reverse=True)
        self._arabic_aliases.sort(key=lambda pair: len(pair[0]), reverse=True)

        sorted_verses = sorted(verses, key=lambda v: (int(v["surah"]), int(v["ayah"])))
        for idx, v in enumerate(sorted_verses):
            surah = int(v["surah"])
            ayah = int(v["ayah"])
            text_arabic = str(v["text"])
            text_norm = normalize_arabic(text_arabic)
            words = tuple(text_norm.split())
            rec = VerseRecord(
                index=idx,
                surah=surah,
                ayah=ayah,
                verse_key=f"{surah}:{ayah}",
                text_arabic=text_arabic,
                text_normalized=text_norm,
                words=words,
            )
            self.ordered_verses.append(rec)
            self.verses[(surah, ayah)] = rec
            self.surah_verses[surah].append(rec)

            for w in set(words):
                self.word_index[w].add(idx)
            for i in range(len(words) - 1):
                self.bigram_index[f"{words[i]} {words[i + 1]}"].add(idx)

    def _register_surah_aliases(self, info: SurahInfo) -> None:
        latin_candidates = set()
        base = _clean_latin(info.name_simple)
        if base:
            latin_candidates.add(base)
            # Also without leading article "al ", "an ", "ar ", "as ", "at ", "az ", "ash ", "ad "
            parts = base.split(" ", 1)
            if len(parts) == 2 and parts[0] in {"al", "an", "ar", "as", "at", "az", "ash", "ad"}:
                if len(parts[1]) >= 3:
                    latin_candidates.add(parts[1])
                latin_candidates.add(parts[0] + parts[1])

        for extra in _EXTRA_SURAH_ALIASES.get(info.id, ()):
            cleaned = _clean_latin(extra)
            if cleaned:
                latin_candidates.add(cleaned)

        for alias in latin_candidates:
            if len(alias) >= 3:
                self._latin_aliases.append((alias, info.id))

        ar_norm = normalize_arabic(info.name_arabic)
        if ar_norm:
            self._arabic_aliases.append((ar_norm, info.id))
            if ar_norm.startswith("ال") and len(ar_norm) >= 4:
                self._arabic_aliases.append((ar_norm[2:], info.id))

    @classmethod
    def load(cls, path: Path = DEFAULT_CORPUS_PATH, auto_fetch: bool = True) -> "QuranCorpus":
        """Load the verified corpus from disk, optionally fetching it once if missing."""
        if not path.exists():
            if not auto_fetch:
                raise FileNotFoundError(
                    f"Quran corpus not found at {path}. Run scripts/fetch_corpus.py first."
                )
            fetch_and_save_corpus(path)

        data = json.loads(path.read_text(encoding="utf-8"))
        chapters = data["chapters"]
        verses = data["verses"]
        if len(chapters) != EXPECTED_SURAH_COUNT or len(verses) != EXPECTED_AYAH_COUNT:
            raise ValueError(
                f"Corrupt corpus at {path}: {len(chapters)} surahs, {len(verses)} verses"
            )
        return cls(chapters=chapters, verses=verses)

    def get_verse(self, surah: int, ayah: int) -> VerseRecord | None:
        return self.verses.get((surah, ayah))

    def get_surah(self, surah: int) -> SurahInfo | None:
        return self.surahs.get(surah)

    def get_next_verse(self, surah: int, ayah: int) -> VerseRecord | None:
        rec = self.verses.get((surah, ayah))
        if rec is None or rec.index + 1 >= len(self.ordered_verses):
            return None
        return self.ordered_verses[rec.index + 1]

    def resolve_surah_hint(self, title: str | None) -> int | None:
        """Extract an optional Surah ID (1..114) from a YouTube title or hint string.

        Supports Arabic ("سورة الكهف", "البقرة") and English transliterations
        ("Surah Al-Kahf", "Surat Yaseen", "Surah 18"). Returns None if ambiguous/not found.
        """
        if not title or not title.strip():
            return None

        # 1. Check Arabic "سورة <name>" first (highest specificity)
        ar_norm = normalize_arabic(title)
        if ar_norm:
            m = re.search(r"(?:سوره|سورة)\s+([\u0621-\u064A]+(?:\s+[\u0621-\u064A]+)?)", ar_norm)
            if m:
                phrase = m.group(1)
                for alias, surah_id in self._arabic_aliases:
                    if phrase == alias or phrase.startswith(alias + " "):
                        return surah_id

            for alias, surah_id in self._arabic_aliases:
                if len(alias) >= 4 and re.search(rf"(?:^|\s){re.escape(alias)}(?:\s|$)", ar_norm):
                    return surah_id

        # 2. Check Latin transliterations
        latin = _clean_latin(title)
        if latin:
            # Explicit "surah <number>" e.g., "surah 18"
            m_num = re.search(r"\b(?:surah|surat|sura|chapter)\s+0*(\d{1,3})\b", latin)
            if m_num:
                num = int(m_num.group(1))
                if 1 <= num <= EXPECTED_SURAH_COUNT:
                    return num

            for alias, surah_id in self._latin_aliases:
                if re.search(rf"\b{re.escape(alias)}\b", latin):
                    return surah_id

        return None

    def query_candidates(
        self,
        words: list[str],
        *,
        surah_filter: int | None = None,
        top_k: int = 40,
    ) -> list[VerseRecord]:
        """Retrieve top-K candidate verses sharing words/bigrams with the query."""
        if not words:
            return []

        scores: dict[int, float] = defaultdict(float)

        # Bigram matches carry strong disambiguating weight
        for i in range(len(words) - 1):
            bg = f"{words[i]} {words[i + 1]}"
            for idx in self.bigram_index.get(bg, ()):
                scores[idx] += 3.0

        # Single-word matches weighted inversely by document frequency (IDF-like)
        for w in set(words):
            postings = self.word_index.get(w)
            if not postings:
                continue
            weight = 1.0 / (1.0 + len(postings) / 50.0)
            for idx in postings:
                scores[idx] += weight

        q_len = len(words)

        def _rank_key(item: tuple[int, float]) -> tuple[float, int]:
            idx, sc = item
            return (sc, -abs(len(self.ordered_verses[idx].words) - q_len))

        if surah_filter is not None:
            filtered = [
                (idx, sc)
                for idx, sc in scores.items()
                if self.ordered_verses[idx].surah == surah_filter
            ]
            # If no inverted-index hit inside locked surah (e.g. slight Whisper typo),
            # fall back to scanning all verses in that surah.
            if not filtered:
                return list(self.surah_verses.get(surah_filter, ()))
            filtered.sort(key=_rank_key, reverse=True)
            return [self.ordered_verses[idx] for idx, _ in filtered[:top_k]]

        ranked = sorted(scores.items(), key=_rank_key, reverse=True)[:top_k]
        return [self.ordered_verses[idx] for idx, _ in ranked]
