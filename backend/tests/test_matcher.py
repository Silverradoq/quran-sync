"""Unit tests for the verified Quran corpus and Context-Aware Sequential Fuzzy Matcher."""

from __future__ import annotations

import pytest

from app.config import settings
from app.corpus import EXPECTED_AYAH_COUNT, EXPECTED_SURAH_COUNT, QuranCorpus
from app.matcher import SequentialAyahMatcher


@pytest.fixture(scope="module")
def corpus() -> QuranCorpus:
    return QuranCorpus.load(settings.corpus_path, auto_fetch=False)


class TestCorpusIntegrity:
    def test_has_all_114_surahs_and_6236_ayat(self, corpus: QuranCorpus) -> None:
        assert len(corpus.surahs) == EXPECTED_SURAH_COUNT
        assert len(corpus.ordered_verses) == EXPECTED_AYAH_COUNT
        assert corpus.get_surah(1).verses_count == 7  # type: ignore[union-attr]
        assert corpus.get_surah(2).verses_count == 286  # type: ignore[union-attr]
        assert corpus.get_surah(18).verses_count == 110  # type: ignore[union-attr]
        assert corpus.get_surah(114).verses_count == 6  # type: ignore[union-attr]

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("Surah Al-Kahf - Sheikh Mishary Rashid Alafasy", 18),
            ("سورة الكهف بصوت الشيخ ماهر المعيقلي", 18),
            ("Surat Yaseen Full Beautiful Recitation", 36),
            ("Surah Al-Baqarah Full", 2),
            ("Surah 67 - Al Mulk", 67),
            ("سورة الرحمن كاملة", 55),
            ("Random Lo-Fi Study Music", None),
        ],
    )
    def test_resolve_surah_hint_from_youtube_title(
        self, corpus: QuranCorpus, title: str, expected: int | None
    ) -> None:
        assert corpus.resolve_surah_hint(title) == expected


class TestSequentialMatcher:
    def test_normal_sequential_progression(self, corpus: QuranCorpus) -> None:
        matcher = SequentialAyahMatcher(corpus)
        matcher.set_surah_hint("Surah Al-Kahf - Mishary")

        for ayah in (1, 2, 3, 4):
            v = corpus.get_verse(18, ayah)
            assert v is not None
            res = matcher.match(v.text_arabic)
            assert res.status == "matched"
            assert (res.surah, res.ayah) == (18, ayah)
            assert res.confidence >= 0.80

    def test_reciter_repeating_current_and_previous_ayah(self, corpus: QuranCorpus) -> None:
        matcher = SequentialAyahMatcher(corpus)
        # Progress 18:1 -> 18:2 -> 18:3
        for ayah in (1, 2, 3):
            res = matcher.match(corpus.get_verse(18, ayah).text_arabic)  # type: ignore[union-attr]
            assert (res.surah, res.ayah) == (18, ayah)

        # Reciter repeats 18:3
        rep_same = matcher.match(corpus.get_verse(18, 3).text_arabic)  # type: ignore[union-attr]
        assert rep_same.status == "matched"
        assert (rep_same.surah, rep_same.ayah) == (18, 3)
        assert rep_same.ayah_changed is False

        # Reciter goes back and re-reads 18:2
        rep_prev = matcher.match(corpus.get_verse(18, 2).text_arabic)  # type: ignore[union-attr]
        assert rep_prev.status == "matched"
        assert (rep_prev.surah, rep_prev.ayah) == (18, 2)
        assert rep_prev.ayah_changed is True

    def test_skips_istiadhah_and_basmalah_without_jumping_to_fatihah(
        self, corpus: QuranCorpus
    ) -> None:
        matcher = SequentialAyahMatcher(corpus)
        matcher.set_surah_hint("Surah Al-Ikhlas")

        r1 = matcher.match("أعوذ بالله من الشيطان الرجيم")
        assert r1.status == "formula_ignored"
        assert r1.surah is None

        r2 = matcher.match("بسم الله الرحمن الرحيم")
        assert r2.status == "formula_ignored"
        assert r2.surah is None

        # Combined Basmalah + Ayah 112:1 should strip Basmalah and match 112:1 directly
        r3 = matcher.match("بسم الله الرحمن الرحيم قل هو الله أحد")
        assert r3.status == "matched"
        assert (r3.surah, r3.ayah) == (112, 1)

    def test_mutasyabihat_ar_rahman_repeated_verse_tracks_sequentially(
        self, corpus: QuranCorpus
    ) -> None:
        """Surah Ar-Rahman repeats 'فبأي آلاء ربكما تكذبان' 31 times (55:13, 55:16, 55:18, ...).
        Sequential bias must pick the exact next occurrence each time.
        """
        matcher = SequentialAyahMatcher(corpus)
        matcher.set_surah_hint("Surah Ar-Rahman")

        # Anchor on 55:11 -> 55:12
        for a in (11, 12):
            res = matcher.match(corpus.get_verse(55, a).text_arabic)  # type: ignore[union-attr]
            assert (res.surah, res.ayah) == (55, a)

        # First repeated verse -> must match 55:13
        res_13 = matcher.match("فبأي آلاء ربكما تكذبان")
        assert res_13.status == "matched"
        assert (res_13.surah, res_13.ayah) == (55, 13)

        # Continue 55:14 -> 55:15 -> repeated verse must match 55:16
        for a in (14, 15):
            res = matcher.match(corpus.get_verse(55, a).text_arabic)  # type: ignore[union-attr]
            assert (res.surah, res.ayah) == (55, a)

        res_16 = matcher.match("فبأي آلاء ربكما تكذبان")
        assert res_16.status == "matched"
        assert (res_16.surah, res_16.ayah) == (55, 16)

    def test_disconnected_letters_do_not_cause_erratic_surah_jump(
        self, corpus: QuranCorpus
    ) -> None:
        matcher = SequentialAyahMatcher(corpus)
        # Lock onto Surah Al-Kahf 18:1
        r1 = matcher.match(corpus.get_verse(18, 1).text_arabic)  # type: ignore[union-attr]
        assert (r1.surah, r1.ayah) == (18, 1)

        # A stray short ambiguous chunk like "الم" should NOT immediately jump to Surah 2/3/29/30/31/32
        r_ambig = matcher.match("الم")
        assert r_ambig.surah == 18
        assert r_ambig.status != "matched" or r_ambig.surah == 18

    def test_long_ayah_middle_chunk_matching_ayat_al_kursi_and_2_282(
        self, corpus: QuranCorpus
    ) -> None:
        """Long verses (2:255 Ayat al-Kursi and 2:282) should stay locked across
        beginning, middle, and ending audio chunks without prematurely jumping.
        """
        matcher = SequentialAyahMatcher(corpus)

        # Test Ayat al-Kursi (2:255)
        kursi = corpus.get_verse(2, 255)
        assert kursi is not None
        words = kursi.words
        chunk_start = " ".join(words[:10])
        chunk_mid = " ".join(words[15:26])
        chunk_end = " ".join(words[-10:])

        for chunk in (chunk_start, chunk_mid, chunk_end):
            res = matcher.match(chunk)
            assert res.status == "matched"
            assert (res.surah, res.ayah) == (2, 255)
            assert res.raw_score >= 0.85

        # Test Al-Baqarah 2:282 (longest ayah in the Quran)
        matcher.reset()
        debt_verse = corpus.get_verse(2, 282)
        assert debt_verse is not None
        d_words = debt_verse.words
        assert len(d_words) > 100
        for start_idx in (0, 35, 70, len(d_words) - 12):
            sub_chunk = " ".join(d_words[start_idx : start_idx + 12])
            res = matcher.match(sub_chunk)
            assert res.status == "matched"
            assert (res.surah, res.ayah) == (2, 282)

    def test_playlist_surah_switching_and_wrong_hint_override(
        self, corpus: QuranCorpus
    ) -> None:
        matcher = SequentialAyahMatcher(corpus)
        # Start on Surah Al-Kahf 18:1 -> 18:2
        matcher.set_surah_hint("Surah Al-Kahf")
        assert (matcher.match(corpus.get_verse(18, 1).text_arabic).surah) == 18  # type: ignore[union-attr]
        assert (matcher.match(corpus.get_verse(18, 2).text_arabic).surah) == 18  # type: ignore[union-attr]

        # Now playlist moves to Surah Al-Mulk (67), EVEN IF the YouTube title hint is still wrong!
        # Two consecutive chunks from Surah 67 should cleanly switch to Surah 67.
        r1 = matcher.match(corpus.get_verse(67, 1).text_arabic)  # type: ignore[union-attr]
        r2 = matcher.match(corpus.get_verse(67, 2).text_arabic)  # type: ignore[union-attr]
        assert r2.status == "matched"
        assert (r2.surah, r2.ayah) == (67, 2)
        assert r1.surah == 67 or r2.surah_changed is True

    def test_locked_surah_prevents_cross_surah_jump(self, corpus: QuranCorpus) -> None:
        matcher = SequentialAyahMatcher(corpus)
        matcher.set_locked_surah(18)

        r1 = matcher.match(corpus.get_verse(18, 1).text_arabic)  # type: ignore[union-attr]
        assert (r1.surah, r1.ayah) == (18, 1)

        # Even if audio from Surah 67 arrives, locked_surah=18 prevents jumping away
        r2 = matcher.match(corpus.get_verse(67, 1).text_arabic)  # type: ignore[union-attr]
        assert r2.surah == 18
        assert r2.surah_changed is False
