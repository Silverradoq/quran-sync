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

    def test_cross_ayah_boundary_spanning_window_advances_to_next_ayah(
        self, corpus: QuranCorpus
    ) -> None:
        """A sliding audio window straddling the end of 18:1 and start of 18:2
        should trigger boundary-span scoring and advance cleanly to 18:2.
        """
        matcher = SequentialAyahMatcher(corpus)
        v1 = corpus.get_verse(18, 1)
        v2 = corpus.get_verse(18, 2)
        assert v1 is not None and v2 is not None

        r1 = matcher.match(v1.text_arabic)
        assert (r1.surah, r1.ayah) == (18, 1)

        # Tail of 18:1 + head of 18:2
        spanning_chunk = " ".join(v1.words[-4:] + v2.words[:5])
        r2 = matcher.match(spanning_chunk)
        assert r2.status == "matched"
        assert (r2.surah, r2.ayah) == (18, 2)
        assert r2.ayah_changed is True

    def test_short_verse_with_extra_word_and_whisper_typo_noise(
        self, corpus: QuranCorpus
    ) -> None:
        """Short verses with an extra trailing word (q_len > v_len) or minor ASR
        character noise should still match accurately.
        """
        matcher = SequentialAyahMatcher(corpus)
        matcher.set_surah_hint("Surah Al-Ikhlas")

        # 112:1 ("قل هو الله أحد") + trailing spillover word from 112:2 ("الله")
        r1 = matcher.match("قل هو الله أحد الله")
        assert r1.status == "matched"
        assert (r1.surah, r1.ayah) == (112, 1)

        # Slight ASR typo in 112:3 ("لم يلد ولم يولد" -> "لم يلد ولم يلد")
        r3 = matcher.match("لم يلد ولم يلد")
        assert r3.status == "matched"
        assert (r3.surah, r3.ayah) == (112, 3)

    def test_cross_surah_hysteresis_pending_then_confirmed_and_reset(
        self, corpus: QuranCorpus
    ) -> None:
        """Short cross-Surah verses (< cross_surah_instant_min_words) must require
        two consecutive agreeing chunks to switch, and reset if a conflicting chunk arrives.
        """
        matcher = SequentialAyahMatcher(corpus)
        assert (matcher.match(corpus.get_verse(18, 1).text_arabic).surah) == 18  # type: ignore[union-attr]

        # First short chunk from Surah 113 (4 words) -> pending, still on 18:1
        p1 = matcher.match(corpus.get_verse(113, 1).text_arabic)  # type: ignore[union-attr]
        assert p1.status == "pending_surah_switch"
        assert (p1.surah, p1.ayah) == (18, 1)
        assert p1.surah_changed is False

        # Conflicting chunk back in Surah 18 clears the pending jump
        stay = matcher.match(corpus.get_verse(18, 2).text_arabic)  # type: ignore[union-attr]
        assert stay.status == "matched"
        assert (stay.surah, stay.ayah) == (18, 2)

        # Now two consecutive agreeing short chunks from Surah 113 confirm the switch
        p2 = matcher.match(corpus.get_verse(113, 1).text_arabic)  # type: ignore[union-attr]
        assert p2.status == "pending_surah_switch"
        assert (p2.surah, p2.ayah) == (18, 2)

        confirmed = matcher.match(corpus.get_verse(113, 2).text_arabic)  # type: ignore[union-attr]
        assert confirmed.status == "matched"
        assert (confirmed.surah, confirmed.ayah) == (113, 2)
        assert confirmed.surah_changed is True

    def test_end_of_surah_natural_transition_and_ambiguous_initial_muqattaat(
        self, corpus: QuranCorpus
    ) -> None:
        """End-of-Surah progression (112:4 -> 113:1 -> 113:2) and ambiguous initial
        Muqatta'at ('الم' across Surahs 2/3/29-32 and 'حم' across Surahs 40-46)
        without vs with a Surah hint.
        """
        # Ambiguous initial short verses without hint wait in pending_surah_switch
        for muqattaat in ("الم", "حم"):
            m_no_hint = SequentialAyahMatcher(corpus)
            r_ambig = m_no_hint.match(muqattaat)
            assert r_ambig.status == "pending_surah_switch"
            assert r_ambig.surah is None
            assert r_ambig.reason.startswith("ambiguous_initial_short_verse")

        # With hint=2 (Al-Baqarah), 'الم' locks immediately onto 2:1
        m_baqarah = SequentialAyahMatcher(corpus)
        m_baqarah.set_surah_hint(2)
        r_baqarah = m_baqarah.match("الم")
        assert r_baqarah.status == "matched"
        assert (r_baqarah.surah, r_baqarah.ayah) == (2, 1)

        # With hint=40 (Ghafir), 'حم' locks immediately onto 40:1
        m_hint = SequentialAyahMatcher(corpus)
        m_hint.set_surah_hint(40)
        r_hint = m_hint.match("حم")
        assert r_hint.status == "matched"
        assert (r_hint.surah, r_hint.ayah) == (40, 1)

        # Natural transition from end of Surah 112 into Surah 113
        m_seq = SequentialAyahMatcher(corpus)
        assert (m_seq.match(corpus.get_verse(112, 3).text_arabic).ayah) == 3  # type: ignore[union-attr]
        assert (m_seq.match(corpus.get_verse(112, 4).text_arabic).ayah) == 4  # type: ignore[union-attr]
        r_next1 = m_seq.match(corpus.get_verse(113, 1).text_arabic)  # type: ignore[union-attr]
        assert r_next1.status == "pending_surah_switch"
        r_next2 = m_seq.match(corpus.get_verse(113, 2).text_arabic)  # type: ignore[union-attr]
        assert r_next2.status == "matched"
        assert (r_next2.surah, r_next2.ayah) == (113, 2)
        assert r_next2.surah_changed is True

    def test_basmalah_fatihah_embedded_27_30_and_closing_formula(
        self, corpus: QuranCorpus
    ) -> None:
        """Pure Basmalah matches 1:1 only when hinted/locked on Al-Fatihah;
        27:30 matches normally; closing and combined-only formulas are ignored.
        """
        # Hint = 1 -> pure Basmalah matches 1:1
        m_fatihah = SequentialAyahMatcher(corpus)
        m_fatihah.set_surah_hint(1)
        r_1_1 = m_fatihah.match("بسم الله الرحمن الرحيم")
        assert r_1_1.status == "matched"
        assert (r_1_1.surah, r_1_1.ayah) == (1, 1)
        assert r_1_1.reason == "fatihah_basmalah"

        # Locked = 1 -> pure Basmalah also matches 1:1
        m_locked = SequentialAyahMatcher(corpus)
        m_locked.set_locked_surah(1)
        r_locked = m_locked.match("بسم الله الرحمن الرحيم")
        assert r_locked.status == "matched"
        assert (r_locked.surah, r_locked.ayah) == (1, 1)

        # Surah An-Naml 27:30 contains Basmalah inside the verse and must match 27:30
        m_naml = SequentialAyahMatcher(corpus)
        r_naml = m_naml.match("إنه من سليمان وإنه بسم الله الرحمن الرحيم")
        assert r_naml.status == "matched"
        assert (r_naml.surah, r_naml.ayah) == (27, 30)

        # Closing formula and combined-only Isti'adhah+Basmalah preserve current position
        r_close = m_naml.match("صدق الله العظيم")
        assert r_close.status == "formula_ignored"
        assert r_close.formula == "sadaqallah"
        assert (r_close.surah, r_close.ayah) == (27, 30)

        r_both = m_naml.match("أعوذ بالله من الشيطان الرجيم بسم الله الرحمن الرحيم")
        assert r_both.status == "formula_ignored"
        assert r_both.formula == "istiadhah_basmalah"
        assert (r_both.surah, r_both.ayah) == (27, 30)

    def test_cross_surah_mutasyabihat_stays_in_active_surah_and_handles_fast_skip(
        self, corpus: QuranCorpus
    ) -> None:
        """Identical verses shared across different Surahs (e.g. 2:5 == 31:5)
        must remain anchored in the active Surah rather than jumping across Surahs.
        Also verify fast-skip (delta=2) around repeated verses in Surah Al-Qamar (54:17 -> 54:22).
        """
        # Anchor in Surah Luqman (31:3 -> 31:4), then recite 31:5 (identical to 2:5)
        m_luqman = SequentialAyahMatcher(corpus)
        for a in (3, 4):
            res = m_luqman.match(corpus.get_verse(31, a).text_arabic)  # type: ignore[union-attr]
            assert (res.surah, res.ayah) == (31, a)

        shared_verse = corpus.get_verse(31, 5)
        assert shared_verse is not None
        assert shared_verse.text_normalized == corpus.get_verse(2, 5).text_normalized  # type: ignore[union-attr]
        res_5 = m_luqman.match(shared_verse.text_arabic)
        assert res_5.status == "matched"
        assert (res_5.surah, res_5.ayah) == (31, 5)
        assert res_5.surah_changed is False

        # Anchor in Surah Al-Baqarah (2:3 -> 2:4), same text must stay in Surah 2 (2:5)
        m_baqarah = SequentialAyahMatcher(corpus)
        for a in (3, 4):
            res = m_baqarah.match(corpus.get_verse(2, a).text_arabic)  # type: ignore[union-attr]
            assert (res.surah, res.ayah) == (2, a)
        res_b5 = m_baqarah.match(shared_verse.text_arabic)
        assert res_b5.status == "matched"
        assert (res_b5.surah, res_b5.ayah) == (2, 5)
        assert res_b5.surah_changed is False

        # Fast skip (delta=2) into repeated verse in Surah Al-Qamar: 54:15 -> skip 54:16 -> 54:17
        m_qamar = SequentialAyahMatcher(corpus)
        m_qamar.set_surah_hint(54)
        assert (m_qamar.match(corpus.get_verse(54, 15).text_arabic).ayah) == 15  # type: ignore[union-attr]
        r_17 = m_qamar.match(corpus.get_verse(54, 17).text_arabic)  # type: ignore[union-attr]
        assert r_17.status == "matched"
        assert (r_17.surah, r_17.ayah) == (54, 17)

    def test_same_surah_distant_noisy_jump_is_suppressed_while_genuine_seek_works(
        self, corpus: QuranCorpus
    ) -> None:
        """Low-confidence noisy Whisper hallucinations (e.g. 56-65%) must NOT jump
        erratically to distant verses inside the same Surah, while a clear genuine
        YouTube seek (high confidence long verse) still re-anchors cleanly.
        """
        matcher = SequentialAyahMatcher(corpus)
        matcher.anchor(3, 200)

        # Garbled/noisy text loosely resembling words from Surah 3 should NOT jump away from 3:200
        noisy = matcher.match("بحق بشك بالايمان والذين كفروا")
        assert noisy.status == "low_confidence"
        assert (noisy.surah, noisy.ayah) == (3, 200)

        # Genuine seek to 3:185 (clear long verse) should re-anchor cleanly
        v_185 = corpus.get_verse(3, 185)
        assert v_185 is not None
        seek = matcher.match(" ".join(v_185.words[:8]))
        assert seek.status == "matched"
        assert (seek.surah, seek.ayah) == (3, 185)

    def test_same_surah_identical_verse_prefers_forward_proximity_not_earlier_index(
        self, corpus: QuranCorpus
    ) -> None:
        """Surah Al-Ma'idah 5:10 and 5:86 are word-for-word identical
        ('والذين كفروا وكذبوا باياتنا اولئك اصحاب الجحيم').
        When anchored near 5:82..5:85, reciting this verse must pick 5:86 (or wait),
        NEVER jumping 75 verses backward to 5:10!
        """
        v_86 = corpus.get_verse(5, 86)
        v_10 = corpus.get_verse(5, 10)
        assert v_86 is not None and v_10 is not None
        assert v_86.text_normalized == v_10.text_normalized

        # Anchored at 5:85 -> must match 5:86 directly
        m1 = SequentialAyahMatcher(corpus)
        m1.anchor(5, 85)
        r1 = m1.match(v_86.text_arabic)
        assert r1.status == "matched"
        assert (r1.surah, r1.ayah) == (5, 86)

        # Even if anchored 4 verses earlier at 5:82 -> forward proximity must prefer 5:86 over 5:10
        # and NEVER jump backward to 5:10!
        m2 = SequentialAyahMatcher(corpus)
        m2.anchor(5, 82)
        r2 = m2.match(v_86.text_arabic)
        assert (r2.surah, r2.ayah) != (5, 10)
        # Next verse 5:87 confirms cleanly at 5:87
        v_87 = corpus.get_verse(5, 87)
        assert v_87 is not None
        r3 = m2.match(v_87.text_arabic)
        assert r3.status == "matched"
        assert (r3.surah, r3.ayah) == (5, 87)

    def test_early_next_ayah_head_advance_and_upcoming_ayah_prescroll(
        self, corpus: QuranCorpus
    ) -> None:
        """1) Reaching the closing words of verse A emits upcoming_ayah = A+1 for pre-scroll.
        2) As soon as the tail of the chunk contains the first 2 words of A+1 (even while
           most of the chunk is still the end of A), advance immediately to A+1.
        """
        matcher = SequentialAyahMatcher(corpus)
        v1 = corpus.get_verse(18, 1)
        v2 = corpus.get_verse(18, 2)
        assert v1 is not None and v2 is not None

        # Anchor on 18:1 -> closing words of 18:1 should emit upcoming_ayah = 2
        r1 = matcher.match(v1.text_arabic)
        assert (r1.surah, r1.ayah) == (18, 1)
        assert r1.upcoming_ayah == 2

        # Chunk is 5 closing words of 18:1 + only the first 2 opening words of 18:2
        early_chunk = " ".join(v1.words[-5:] + v2.words[:2])
        r2 = matcher.match(early_chunk)
        assert r2.status == "matched"
        assert (r2.surah, r2.ayah) == (18, 2)
        assert r2.reason == "early_next_ayah_head"

    def test_al_araf_7_181_183_does_not_jump_to_7_159_or_al_qalam_68_44(
        self, corpus: QuranCorpus
    ) -> None:
        """Regression test for real Taraweeh recording:
        - 7:181 (7 words) shares 5 words with 7:159 (8 words): 'أمة يهدون بالحق وبه يعدلون'
        - 7:182 (8 words) shares 4 words with 68:44 (9 words): 'سنستدرجهم من حيث لا يعلمون'
        - 7:183 is word-for-word identical to 68:45: 'وأملي لهم إن كيدي متين'
        Partial chunks of 7:181, 7:182, and 7:183 must NEVER jump to 7:159 or 68:44/45!
        """
        matcher = SequentialAyahMatcher(corpus)
        matcher.anchor(7, 180)

        # Partial 5-word tail of 7:181 (shared with 7:159) -> must match 7:181, NOT 7:159
        r1 = matcher.match("أمة يهدون بالحق وبه يعدلون")
        assert r1.status == "matched"
        assert (r1.surah, r1.ayah) == (7, 181)

        # Partial 5-word tail of 7:182 (shared with 68:44) -> must match 7:182, NOT 68:44
        r2 = matcher.match("بآياتنا سنستدرجهم من حيث لا يعلمون")
        assert r2.status == "matched"
        assert (r2.surah, r2.ayah) == (7, 182)

        # Identical verse 7:183 == 68:45 -> must stay in Surah 7 at 7:183, NOT 68:45
        r3 = matcher.match("وأملي لهم إن كيدي متين")
        assert r3.status == "matched"
        assert (r3.surah, r3.ayah) == (7, 183)

    def test_parallel_adjacent_verses_8_65_vs_8_66_stays_on_8_65_until_8_66_starts(
        self, corpus: QuranCorpus
    ) -> None:
        """Regression test for real Taraweeh recording of Surah Al-Anfal 8:65 vs 8:66:
        Both verses contain parallel wording ('وإن يكن منكم مائة ... يغلبوا').
        While still in the middle of 8:65, stay locked on 8:65 (even with a 1-letter
        Whisper slip like 'فإن يكن'), then advance cleanly when 8:66 actually begins.
        Also verify Ash-Sharh 94:5 -> 94:6 still transitions cleanly.
        """
        matcher = SequentialAyahMatcher(corpus)
        matcher.anchor(8, 65)

        # Mid-verse chunk of 8:65 sharing parallel wording with 8:66
        r_mid = matcher.match("مئتين وإن يكن منكم مئة يغلبوا")
        assert r_mid.status == "matched"
        assert (r_mid.surah, r_mid.ayah) == (8, 65)

        # Even with a slight Whisper prefix slip ("فإن" instead of "وإن")
        r_slip = matcher.match("فإن يكن منكم مئة يغلبوا")
        assert r_slip.status == "matched"
        assert (r_slip.surah, r_slip.ayah) == (8, 65)

        # Actual opening of 8:66 -> advances immediately to 8:66
        r_next = matcher.match("الآن خفف الله عنكم وعلم أن فيكم ضعفا")
        assert r_next.status == "matched"
        assert (r_next.surah, r_next.ayah) == (8, 66)

        # Adjacent near-identical verses 94:5 -> 94:6 still advance cleanly
        m_sharh = SequentialAyahMatcher(corpus)
        m_sharh.anchor(94, 5)
        r_94_6 = m_sharh.match("إن مع العسر يسرا")
        assert r_94_6.status == "matched"
        assert (r_94_6.surah, r_94_6.ayah) == (94, 6)
