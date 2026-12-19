"""Arabic text normalizer for bridging Uthmani Quran script and Whisper Imlaei ASR output."""

from __future__ import annotations

import re

# Unicode ranges to strip:
# - \u0610-\u061A: Arabic honorifics/annotation signs
# - \u064B-\u065F: Harakat / Tashkeel (fatha, damma, kasra, shadda, sukun, maddah, etc.)
# - \u0670: Superscript Alef (dagger alef)
# - \u06D6-\u06ED: Quranic annotation marks (waqf / pause signs, small high letters, sajdah, rub el hizb)
# - \u0640: Tatweel (kashida)
# - \u200B-\u200F, \uFEFF: Zero-width joiners/markers & BOM
_STRIP_DIACRITICS_RE = re.compile(
    r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640\u200B-\u200F\uFEFF]"
)

# Keep only basic Arabic letters (\u0621-\u064A) and spaces after character unification
_NON_ARABIC_RE = re.compile(r"[^\u0621-\u064A\s]+")
_MULTI_SPACE_RE = re.compile(r"\s+")

# Character unification table:
# - Alef variants (أ إ آ ٱ) -> ا
# - Ta Marbuta (ة) -> ه
# - Alef Maksura & Farsi Yeh (ى ی) -> ي
# - Waw with Hamza (ؤ) -> و
# - Yeh with Hamza (ئ) -> ي
# - Standalone Hamza (ء) -> removed (Whisper frequently omits/alters standalone hamza)
_CHAR_MAP = str.maketrans(
    {
        "\u0622": "\u0627",  # آ -> ا
        "\u0623": "\u0627",  # أ -> ا
        "\u0625": "\u0627",  # إ -> ا
        "\u0671": "\u0627",  # ٱ (Alef Wasla) -> ا
        "\u0672": "\u0627",  # ٲ -> ا
        "\u0673": "\u0627",  # ٳ -> ا
        "\u0629": "\u0647",  # ة -> ه
        "\u0649": "\u064A",  # ى -> ي
        "\u06CC": "\u064A",  # ی (Farsi Yeh) -> ي
        "\u0624": "\u0648",  # ؤ -> و
        "\u0626": "\u064A",  # ئ -> ي
        "\u0621": "",        # ء -> ""
        "\u06A9": "\u0643",  # ک (Keheh) -> ك
    }
)

# Normalized forms of common recitation opening/closing formulas
ISTIADHAH_PATTERNS = (
    "اعوذ بالله من الشيطان الرجيم",
    "اعوذ بالله السميع العليم من الشيطان الرجيم",
    "اعوذ بالله العظيم من الشيطان الرجيم",
)

BASMALAH_NORM = "بسم الله الرحمن الرحيم"
SADAQALLAH_NORM = "صدق الله العظيم"


def normalize_arabic(text: str) -> str:
    """Normalize Uthmani or Imlaei Arabic text into canonical plain Arabic.

    - Strips tashkeel/diacritics, dagger alef, waqf/Quranic pause symbols, tatweel.
    - Unifies Alef variants (أ إ آ ٱ -> ا), Ta Marbuta (ة -> ه),
      Alef Maksura (ى -> ي), and Hamza carriers (ؤ -> و, ئ -> ي, ء -> '').
    - Strips punctuation, digits, and non-Arabic characters.
    - Collapses whitespace.
    """
    if not text:
        return ""
    cleaned = _STRIP_DIACRITICS_RE.sub("", text)
    cleaned = cleaned.translate(_CHAR_MAP)
    cleaned = _NON_ARABIC_RE.sub(" ", cleaned)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def tokenize_arabic(text: str) -> list[str]:
    """Normalize Arabic text and split into word tokens."""
    norm = normalize_arabic(text)
    return norm.split() if norm else []


def is_istiadhah(normalized_text: str) -> bool:
    """Return True if normalized text is solely Isti'adhah (A'udhubillah)."""
    if not normalized_text:
        return False
    tokens = normalized_text.split()
    if len(tokens) > 8:
        return False
    if any(p in normalized_text for p in ISTIADHAH_PATTERNS):
        return True
    # Handle slight Whisper variations like "اعوذ بالله من الشيطان"
    if "اعوذ" in tokens and "الشيطان" in tokens and len(tokens) <= 6:
        return True
    return False


def is_basmalah(normalized_text: str) -> bool:
    """Return True if normalized text is solely Basmalah (Bismillahir Rahmanir Rahim)."""
    if not normalized_text:
        return False
    if normalized_text == BASMALAH_NORM:
        return True
    tokens = normalized_text.split()
    if len(tokens) <= 5 and tokens[:2] == ["بسم", "الله"] and (
        "الرحمن" in tokens or "الرحيم" in tokens
    ):
        return True
    return False


def is_closing_formula(normalized_text: str) -> bool:
    """Return True if normalized text is a non-Quranic closing like Sadaqallahul Azim."""
    if not normalized_text:
        return False
    return SADAQALLAH_NORM in normalized_text and len(normalized_text.split()) <= 5


def strip_leading_recitation_formulas(normalized_text: str) -> tuple[str, bool, bool]:
    """Strip leading Isti'adhah and/or Basmalah from a normalized transcript chunk.

    Returns:
        (remaining_text, had_istiadhah, had_basmalah)
    """
    remaining = normalized_text.strip()
    had_istiadhah = False
    had_basmalah = False

    # Strip leading Isti'adhah
    for pattern in ISTIADHAH_PATTERNS:
        if remaining.startswith(pattern):
            remaining = remaining[len(pattern):].strip()
            had_istiadhah = True
            break

    if not had_istiadhah:
        # Handle partial/slightly varied Isti'adhah prefix ending with "الرجيم"
        m = re.match(r"^اعوذ بالله(?:\s+\S+){0,4}\s+الرجيم\b", remaining)
        if m:
            remaining = remaining[m.end():].strip()
            had_istiadhah = True

    # Strip leading Basmalah
    if remaining.startswith(BASMALAH_NORM):
        remaining = remaining[len(BASMALAH_NORM):].strip()
        had_basmalah = True
    else:
        m = re.match(r"^بسم الله الرحمن(?:\s+الرحيم)?\b", remaining)
        if m:
            remaining = remaining[m.end():].strip()
            had_basmalah = True

    return remaining, had_istiadhah, had_basmalah
