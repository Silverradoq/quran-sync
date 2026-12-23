"""Unit tests for Arabic text normalization (Uthmani vs Whisper Imlaei edge cases)."""

from __future__ import annotations

import pytest

from app.normalizer import (
    is_basmalah,
    is_closing_formula,
    is_istiadhah,
    normalize_arabic,
    strip_leading_recitation_formulas,
    tokenize_arabic,
)


class TestNormalizeArabic:
    def test_strips_tashkeel_and_harakat(self) -> None:
        uthmani = "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ"
        imlaei = "بسم الله الرحمن الرحيم"
        assert normalize_arabic(uthmani) == normalize_arabic(imlaei)
        assert normalize_arabic(uthmani) == "بسم الله الرحمن الرحيم"

    def test_unifies_alef_forms(self) -> None:
        assert normalize_arabic("أَإِآٱ") == "اااا"
        assert normalize_arabic("إِيَّاكَ نَعْبُدُ وَإِيَّاكَ نَسْتَعِينُ") == "اياك نعبد واياك نستعين"
        assert normalize_arabic("آل عمران") == "ال عمران"

    def test_unifies_ta_marbuta_and_alef_maksura(self) -> None:
        assert normalize_arabic("الصلاة والزكاة") == "الصلاه والزكاه"
        assert normalize_arabic("هُدًى لِّلْمُتَّقِينَ") == "هدي للمتقين"
        assert normalize_arabic("عيسى وموسى") == "عيسي وموسي"

    def test_unifies_hamza_variants(self) -> None:
        # Whisper often drops standalone hamza or uses different hamza carriers
        assert normalize_arabic("الْمُؤْمِنُونَ") == "المومنون"
        assert normalize_arabic("شَيْءٍ") == "شي"
        assert normalize_arabic("السَّمَاءِ") == normalize_arabic("السما")
        assert normalize_arabic("بِئْسَ") == "بيس"

    def test_strips_waqf_symbols_tatweel_and_quranic_marks(self) -> None:
        # Contains waqf signs (ۖ ۗ ۘ ۚ), rub el hizb (۞), sajdah (۩), end of ayah (۝), tatweel (ـ)
        text = "۞ ذَٰلِكَ ٱلْكِتَـٰبُ لَا رَيْبَ ۛ فِيهِ ۛ هُدًى ۖ لِّلْمُتَّقِينَ ۝٢"
        norm = normalize_arabic(text)
        assert "ۛ" not in norm
        assert "ۖ" not in norm
        assert "۞" not in norm
        assert "۝" not in norm
        assert "ـ" not in norm
        assert norm == "ذلك الكتب لا ريب فيه هدي للمتقين"

    def test_strips_punctuation_digits_and_latin(self) -> None:
        text = "18:1 الْحَمْدُ لِلَّهِ (Al-Kahf) ... 123!"
        assert normalize_arabic(text) == "الحمد لله"

    def test_empty_and_whitespace(self) -> None:
        assert normalize_arabic("") == ""
        assert normalize_arabic("   \n\t  ") == ""
        assert tokenize_arabic("قُلْ هُوَ اللَّهُ أَحَدٌ") == ["قل", "هو", "الله", "احد"]

    def test_unifies_farsi_urdu_and_extended_alef_variants(self) -> None:
        # Farsi Yeh (ی \u06CC) -> ي, Keheh (ک \u06A9) -> ك, Alef wavy hamza (ٲ \u0672, ٳ \u0673) -> ا
        assert normalize_arabic("کتاب یوسف ٲحمد ٳبراهيم") == "كتاب يوسف احمد ابراهيم"

    def test_strips_zero_width_markers_and_bom(self) -> None:
        text = "\ufeffبِسْمِ\u200b ٱللَّهِ\u200c\u200d\u200f ٱلرَّحْمَـٰنِ"
        assert normalize_arabic(text) == "بسم الله الرحمن"


class TestRecitationFormulas:
    @pytest.mark.parametrize(
        "text",
        [
            "أعوذ بالله من الشيطان الرجيم",
            "أَعُوذُ بِاللَّهِ مِنَ الشَّيْطَانِ الرَّجِيمِ",
            "اعوذ بالله السميع العليم من الشيطان الرجيم",
            "اعوذ بالله من الشيطان",
        ],
    )
    def test_detects_istiadhah(self, text: str) -> None:
        assert is_istiadhah(normalize_arabic(text)) is True

    @pytest.mark.parametrize(
        "text",
        [
            "بسم الله الرحمن الرحيم",
            "بِسْمِ ٱللَّهِ ٱلرَّحْمَـٰنِ ٱلرَّحِيمِ",
            "بسم الله الرحمن",
        ],
    )
    def test_detects_basmalah(self, text: str) -> None:
        assert is_basmalah(normalize_arabic(text)) is True

    def test_does_not_misclassify_long_verse_as_basmalah(self) -> None:
        # Surah An-Naml 27:30 contains Basmalah inside a longer verse
        verse = normalize_arabic("إنه من سليمان وإنه بسم الله الرحمن الرحيم")
        assert is_basmalah(verse) is False

    def test_detects_closing_formula(self) -> None:
        assert is_closing_formula(normalize_arabic("صدق الله العظيم")) is True
        assert (
            is_closing_formula(
                normalize_arabic("صدق الله العظيم وبلغ رسوله الكريم ونحن على ذلك")
            )
            is False
        )

    def test_strips_leading_istiadhah_and_basmalah(self) -> None:
        combined = normalize_arabic(
            "أعوذ بالله من الشيطان الرجيم بسم الله الرحمن الرحيم قل هو الله أحد"
        )
        rem, had_ist, had_bas = strip_leading_recitation_formulas(combined)
        assert had_ist is True
        assert had_bas is True
        assert rem == "قل هو الله احد"

    def test_strips_leading_basmalah_only(self) -> None:
        combined = normalize_arabic("بسم الله الرحمن الرحيم الحمد لله رب العالمين")
        rem, had_ist, had_bas = strip_leading_recitation_formulas(combined)
        assert had_ist is False
        assert had_bas is True
        assert rem == "الحمد لله رب العالمين"

    def test_strips_varied_istiadhah_prefix_and_formula_only_input(self) -> None:
        varied = normalize_arabic(
            "أعوذ بالله من الشيطان اللعين الرجيم قل هو الله أحد"
        )
        rem, had_ist, had_bas = strip_leading_recitation_formulas(varied)
        assert had_ist is True
        assert had_bas is False
        assert rem == "قل هو الله احد"

        only_formulas = normalize_arabic(
            "أعوذ بالله من الشيطان الرجيم بسم الله الرحمن الرحيم"
        )
        rem2, had_ist2, had_bas2 = strip_leading_recitation_formulas(only_formulas)
        assert had_ist2 is True
        assert had_bas2 is True
        assert rem2 == ""
