"""Context-aware sequential fuzzy matcher for real-time Quran recitation tracking."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from rapidfuzz import fuzz

from .config import settings
from .corpus import QuranCorpus, VerseRecord
from .normalizer import (
    is_basmalah,
    is_closing_formula,
    is_istiadhah,
    normalize_arabic,
    strip_leading_recitation_formulas,
)

MatchStatus = Literal[
    "matched",
    "pending_surah_switch",
    "formula_ignored",
    "low_confidence",
    "empty",
]


@dataclass(slots=True)
class MatchResult:
    status: MatchStatus
    surah: int | None
    ayah: int | None
    surah_name: str | None = None
    surah_name_arabic: str | None = None
    confidence: float = 0.0
    raw_score: float = 0.0
    surah_changed: bool = False
    ayah_changed: bool = False
    transcript_raw: str = ""
    transcript_normalized: str = ""
    formula: str | None = None
    reason: str = ""
    upcoming_ayah: int | None = None

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "surah": self.surah,
            "ayah": self.ayah,
            "verse_key": f"{self.surah}:{self.ayah}" if self.surah and self.ayah else None,
            "surah_name": self.surah_name,
            "surah_name_arabic": self.surah_name_arabic,
            "confidence": round(self.confidence, 3),
            "raw_score": round(self.raw_score, 3),
            "surah_changed": self.surah_changed,
            "ayah_changed": self.ayah_changed,
            "upcoming_ayah": self.upcoming_ayah,
            "transcript": self.transcript_raw,
            "formula": self.formula,
            "reason": self.reason,
        }


@dataclass(slots=True)
class _CandidateScore:
    verse: VerseRecord
    raw_score: float
    biased_score: float
    span_boundary: bool = False


class SequentialAyahMatcher:
    """Stateful per-session matcher with sequential bias, long-ayah windowing,
    Basmalah/Isti'adhah filtering, and Mutasyabihat/cross-Surah jump hysteresis.
    """

    def __init__(
        self,
        corpus: QuranCorpus,
        *,
        min_confidence: float = settings.min_match_confidence,
        cross_surah_min_confidence: float = settings.cross_surah_min_confidence,
        cross_surah_confirm_chunks: int = settings.cross_surah_confirm_chunks,
        cross_surah_instant_confidence: float = settings.cross_surah_instant_confidence,
        cross_surah_instant_min_words: int = settings.cross_surah_instant_min_words,
    ) -> None:
        self.corpus = corpus
        self.min_confidence = min_confidence
        self.cross_surah_min_confidence = cross_surah_min_confidence
        self.cross_surah_confirm_chunks = cross_surah_confirm_chunks
        self.cross_surah_instant_confidence = cross_surah_instant_confidence
        self.cross_surah_instant_min_words = cross_surah_instant_min_words

        # Session state
        self.current_surah: int | None = None
        self.current_ayah: int | None = None
        self.locked_surah: int | None = None
        self.surah_hint: int | None = None
        self._hint_fresh: bool = False
        self.last_matched_words: list[str] = []
        self.confidence_history: deque[float] = deque(maxlen=10)

        # Cross-Surah hysteresis: (target_surah, last_ayah, consecutive_count)
        self._pending_jump: tuple[int, int, int] | None = None

    def reset(self) -> None:
        """Reset tracking state (e.g., when user restarts sync)."""
        self.current_surah = None
        self.current_ayah = None
        self.last_matched_words = []
        self.confidence_history.clear()
        self._pending_jump = None
        self._hint_fresh = False

    def set_surah_hint(self, hint: int | str | None) -> int | None:
        """Set a soft Surah hint (int 1..114 or YouTube title string).

        Never hard-locks to the hint if the audio clearly matches another Surah.
        """
        resolved: int | None
        if isinstance(hint, int):
            resolved = hint if 1 <= hint <= 114 else None
        elif isinstance(hint, str):
            resolved = self.corpus.resolve_surah_hint(hint)
        else:
            resolved = None

        if resolved != self.surah_hint:
            self.surah_hint = resolved
            self._hint_fresh = resolved is not None
            self._pending_jump = None
        return resolved

    def set_locked_surah(self, surah: int | None) -> None:
        """Lock matching to a specific Surah (user toggle), or None to unlock."""
        if surah is not None and not (1 <= surah <= 114):
            raise ValueError(f"Invalid surah number: {surah}")
        self.locked_surah = surah
        self._pending_jump = None

    def anchor(self, surah: int, ayah: int = 1) -> MatchResult:
        """Manually anchor the matcher to a verified (surah, ayah) position."""
        surah_info = self.corpus.get_surah(surah)
        if surah_info is None:
            raise ValueError(f"Invalid surah number: {surah} (expected 1..114)")
        verse = self.corpus.get_verse(surah, ayah)
        if verse is None:
            raise ValueError(
                f"Invalid ayah {ayah} for Surah {surah} ({surah_info.name_simple} has {surah_info.verses_count} Ayat)"
            )

        prev_surah = self.current_surah
        prev_ayah = self.current_ayah
        self.current_surah = surah
        self.current_ayah = ayah
        self.last_matched_words = []
        self._pending_jump = None
        self._hint_fresh = False
        if self.locked_surah is not None and self.locked_surah != surah:
            self.locked_surah = surah

        return MatchResult(
            status="matched",
            surah=surah,
            ayah=ayah,
            surah_name=surah_info.name_simple,
            surah_name_arabic=surah_info.name_arabic,
            confidence=1.0,
            raw_score=1.0,
            surah_changed=prev_surah != surah,
            ayah_changed=(prev_surah != surah) or (prev_ayah != ayah),
            reason="manual_anchor",
        )

    def match(self, transcript: str) -> MatchResult:
        """Match an ASR transcript chunk against the verified Quran corpus."""
        norm = normalize_arabic(transcript)
        if not norm or len(norm) < 2:
            return MatchResult(
                status="empty",
                surah=self.current_surah,
                ayah=self.current_ayah,
                transcript_raw=transcript,
                transcript_normalized=norm,
                reason="empty_transcript",
            )

        if is_closing_formula(norm):
            return MatchResult(
                status="formula_ignored",
                surah=self.current_surah,
                ayah=self.current_ayah,
                transcript_raw=transcript,
                transcript_normalized=norm,
                formula="sadaqallah",
                reason="closing_formula_ignored",
            )

        # Handle pure Isti'adhah / Basmalah without falsely jumping to 1:1
        if is_istiadhah(norm):
            return MatchResult(
                status="formula_ignored",
                surah=self.current_surah,
                ayah=self.current_ayah,
                transcript_raw=transcript,
                transcript_normalized=norm,
                formula="istiadhah",
                reason="istiadhah_ignored",
            )

        if is_basmalah(norm):
            # Only treat pure Basmalah as 1:1 if explicitly locked or hinted on Al-Fatihah
            if self.locked_surah == 1 or (self.current_surah is None and self.surah_hint == 1):
                return self._commit_match(
                    self.corpus.get_verse(1, 1),  # type: ignore[arg-type]
                    raw_score=1.0,
                    confidence=0.95,
                    transcript_raw=transcript,
                    transcript_norm=norm,
                    reason="fatihah_basmalah",
                )
            return MatchResult(
                status="formula_ignored",
                surah=self.current_surah,
                ayah=self.current_ayah,
                transcript_raw=transcript,
                transcript_normalized=norm,
                formula="basmalah",
                reason="basmalah_ignored",
            )

        # Strip leading Isti'adhah / Basmalah if followed by actual verse words
        stripped, had_istiadhah, had_basmalah = strip_leading_recitation_formulas(norm)
        if (had_istiadhah or had_basmalah) and not stripped:
            return MatchResult(
                status="formula_ignored",
                surah=self.current_surah,
                ayah=self.current_ayah,
                transcript_raw=transcript,
                transcript_normalized=norm,
                formula="istiadhah_basmalah" if (had_istiadhah and had_basmalah) else (
                    "basmalah" if had_basmalah else "istiadhah"
                ),
                reason="leading_formula_only",
            )

        query_text = stripped if stripped else norm
        query_words = query_text.split()
        if not query_words:
            return MatchResult(
                status="empty",
                surah=self.current_surah,
                ayah=self.current_ayah,
                transcript_raw=transcript,
                transcript_normalized=norm,
                reason="no_words_after_strip",
            )

        # Fast boundary check: if the chunk spans end(A) + first 2-3 words of (A+1),
        # advance to A+1 immediately without waiting for A+1 to dominate the full window.
        early_next = self._detect_early_next_ayah(query_words)
        if early_next is not None:
            next_v, head_sim = early_next
            self._pending_jump = None
            return self._commit_match(
                next_v,
                raw_score=head_sim,
                confidence=min(1.0, head_sim),
                transcript_raw=transcript,
                transcript_norm=query_text,
                reason="early_next_ayah_head",
            )

        # Build candidate pool
        candidates = self._gather_candidates(query_words)
        if not candidates:
            return MatchResult(
                status="low_confidence",
                surah=self.current_surah,
                ayah=self.current_ayah,
                transcript_raw=transcript,
                transcript_normalized=query_text,
                reason="no_candidates",
            )

        # Score all candidates
        scored = [self._score_candidate(v, query_text, query_words) for v in candidates]
        scored.sort(key=lambda c: (c.biased_score, c.raw_score), reverse=True)
        best = scored[0]

        if best.raw_score < self.min_confidence:
            return MatchResult(
                status="low_confidence",
                surah=self.current_surah,
                ayah=self.current_ayah,
                confidence=best.raw_score,
                raw_score=best.raw_score,
                transcript_raw=transcript,
                transcript_normalized=query_text,
                reason="below_min_confidence",
            )

        # Check ambiguity across different Surahs using TRUE max raw_score (not first entry)
        best_other_surah_raw = max(
            (cand.raw_score for cand in scored if cand.verse.surah != best.verse.surah),
            default=0.0,
        )
        surah_margin = best.raw_score - best_other_surah_raw

        # Case 1: Initial lock (no current Surah yet)
        if self.current_surah is None:
            # Require stronger confidence (0.62) for an unanchored initial lock so noisy
            # non-Quranic hallucinations don't lock onto a random verse right after reset
            if best.raw_score < max(self.min_confidence, 0.62):
                return MatchResult(
                    status="low_confidence",
                    surah=None,
                    ayah=None,
                    confidence=best.raw_score,
                    raw_score=best.raw_score,
                    transcript_raw=transcript,
                    transcript_normalized=query_text,
                    reason="initial_lock_below_threshold",
                )
            # If very short & ambiguous across multiple Surahs (e.g. "الم") without hint/lock, wait
            if (
                len(query_words) <= 2
                and surah_margin < 0.08
                and self.locked_surah is None
                and self.surah_hint != best.verse.surah
            ):
                return self._handle_pending_jump(
                    best,
                    transcript_raw=transcript,
                    transcript_norm=query_text,
                    reason="ambiguous_initial_short_verse",
                )
            return self._commit_match(
                best.verse,
                raw_score=best.raw_score,
                confidence=min(1.0, best.raw_score),
                transcript_raw=transcript,
                transcript_norm=query_text,
                reason="initial_lock",
            )

        # Case 2: Staying in the same Surah
        if best.verse.surah == self.current_surah:
            ayah_delta = (
                abs(best.verse.ayah - self.current_ayah)
                if self.current_ayah is not None
                else 0
            )
            # Local sequential neighborhood (within +/- 3 verses): commit immediately
            if ayah_delta <= 3:
                self._pending_jump = None
                return self._commit_match(
                    best.verse,
                    raw_score=best.raw_score,
                    confidence=min(1.0, best.biased_score),
                    transcript_raw=transcript,
                    transcript_norm=query_text,
                    reason="same_surah_sequential",
                )

            # Distant within-Surah jump (> 3 verses away): gate noisy Whisper hallucinations
            # while still allowing genuine YouTube seeking to re-anchor cleanly
            if best.raw_score < self.cross_surah_min_confidence:
                return MatchResult(
                    status="low_confidence",
                    surah=self.current_surah,
                    ayah=self.current_ayah,
                    confidence=best.raw_score,
                    raw_score=best.raw_score,
                    transcript_raw=transcript,
                    transcript_normalized=query_text,
                    reason="same_surah_distant_jump_below_threshold",
                )

            # Require uniqueness within the Surah using TRUE max raw_score before allowing
            # an instant distant seek (prevents 5:10 == 5:86 or 7:159 vs 7:181 backward jumps)
            best_other_same_surah_raw = max(
                (
                    cand.raw_score
                    for cand in scored
                    if cand.verse.surah == self.current_surah
                    and cand.verse.ayah != best.verse.ayah
                ),
                default=0.0,
            )
            same_surah_margin = best.raw_score - best_other_same_surah_raw

            if (
                best.raw_score >= 0.88
                and len(query_words) >= 5
                and same_surah_margin >= 0.12
            ):
                self._pending_jump = None
                return self._commit_match(
                    best.verse,
                    raw_score=best.raw_score,
                    confidence=best.raw_score,
                    transcript_raw=transcript,
                    transcript_norm=query_text,
                    reason="same_surah_seek_instant",
                )

            return self._handle_pending_jump(
                best,
                transcript_raw=transcript,
                transcript_norm=query_text,
                reason="same_surah_seek_confirmation",
            )

        # Case 3: Candidate is in a DIFFERENT Surah (cross-Surah jump gating)
        # First check if there is a strong same-Surah local candidate that is nearly as good
        best_same_surah = next(
            (c for c in scored if c.verse.surah == self.current_surah), None
        )
        if best_same_surah and best_same_surah.raw_score >= best.raw_score - 0.05 and best_same_surah.raw_score >= 0.72:
            self._pending_jump = None
            return self._commit_match(
                best_same_surah.verse,
                raw_score=best_same_surah.raw_score,
                confidence=min(1.0, best_same_surah.biased_score),
                transcript_raw=transcript,
                transcript_norm=query_text,
                reason="prefer_current_surah_tie",
            )

        # Require higher raw confidence to switch Surahs
        required_conf = self.cross_surah_min_confidence
        if self._hint_fresh and self.surah_hint == best.verse.surah:
            required_conf = max(0.68, self.cross_surah_min_confidence - 0.06)

        if best.raw_score < required_conf:
            return MatchResult(
                status="low_confidence",
                surah=self.current_surah,
                ayah=self.current_ayah,
                confidence=best.raw_score,
                raw_score=best.raw_score,
                transcript_raw=transcript,
                transcript_normalized=query_text,
                reason="cross_surah_below_threshold",
            )

        # Unmistakable long unique verse -> allow instant switch
        if (
            best.raw_score >= self.cross_surah_instant_confidence
            and len(query_words) >= self.cross_surah_instant_min_words
            and surah_margin >= 0.15
        ):
            self._pending_jump = None
            return self._commit_match(
                best.verse,
                raw_score=best.raw_score,
                confidence=best.raw_score,
                transcript_raw=transcript,
                transcript_norm=query_text,
                reason="cross_surah_instant_unique",
            )

        # Otherwise require consecutive agreeing chunks pointing to the new Surah
        return self._handle_pending_jump(
            best,
            transcript_raw=transcript,
            transcript_norm=query_text,
            reason="cross_surah_confirmation",
        )

    def _handle_pending_jump(
        self,
        best: _CandidateScore,
        *,
        transcript_raw: str,
        transcript_norm: str,
        reason: str,
    ) -> MatchResult:
        target_surah = best.verse.surah
        target_ayah = best.verse.ayah

        if self._pending_jump and self._pending_jump[0] == target_surah:
            _, prev_ayah, count = self._pending_jump
            # Agreeing if same ayah or progressing sequentially in the new Surah
            if abs(target_ayah - prev_ayah) <= 3:
                count += 1
            else:
                count = 1
            self._pending_jump = (target_surah, target_ayah, count)
        else:
            self._pending_jump = (target_surah, target_ayah, 1)

        if self._pending_jump[2] >= self.cross_surah_confirm_chunks:
            self._pending_jump = None
            return self._commit_match(
                best.verse,
                raw_score=best.raw_score,
                confidence=best.raw_score,
                transcript_raw=transcript_raw,
                transcript_norm=transcript_norm,
                reason=f"{reason}_confirmed",
            )

        return MatchResult(
            status="pending_surah_switch",
            surah=self.current_surah,
            ayah=self.current_ayah,
            surah_name=self.corpus.get_surah(self.current_surah).name_simple
            if self.current_surah and self.corpus.get_surah(self.current_surah)
            else None,
            confidence=best.raw_score,
            raw_score=best.raw_score,
            transcript_raw=transcript_raw,
            transcript_normalized=transcript_norm,
            reason=f"{reason}_pending_{target_surah}:{target_ayah}",
        )

    def _commit_match(
        self,
        verse: VerseRecord,
        *,
        raw_score: float,
        confidence: float,
        transcript_raw: str,
        transcript_norm: str,
        reason: str,
    ) -> MatchResult:
        prev_surah = self.current_surah
        prev_ayah = self.current_ayah

        surah_changed = prev_surah != verse.surah
        ayah_changed = surah_changed or (prev_ayah != verse.ayah)

        self.current_surah = verse.surah
        self.current_ayah = verse.ayah
        self.last_matched_words = transcript_norm.split()[-12:]
        self.confidence_history.append(confidence)
        if surah_changed:
            self._hint_fresh = False

        surah_info = self.corpus.get_surah(verse.surah)
        upcoming = self._detect_upcoming_ayah(verse, transcript_norm.split())
        return MatchResult(
            status="matched",
            surah=verse.surah,
            ayah=verse.ayah,
            surah_name=surah_info.name_simple if surah_info else None,
            surah_name_arabic=surah_info.name_arabic if surah_info else None,
            confidence=min(1.0, confidence),
            raw_score=min(1.0, raw_score),
            surah_changed=surah_changed,
            ayah_changed=ayah_changed,
            transcript_raw=transcript_raw,
            transcript_normalized=transcript_norm,
            reason=reason,
            upcoming_ayah=upcoming,
        )

    def _detect_early_next_ayah(
        self, query_words: list[str]
    ) -> tuple[VerseRecord, float] | None:
        """Detect when the trailing 2-3 words of a chunk already match the opening
        words of A+1 while the prefix matches the end of A.
        """
        if self.current_surah is None or self.current_ayah is None:
            return None
        curr_v = self.corpus.get_verse(self.current_surah, self.current_ayah)
        next_v = self.corpus.get_verse(self.current_surah, self.current_ayah + 1)
        if curr_v is None or next_v is None:
            return None
        if len(query_words) < 3 or len(next_v.words) < 2:
            return None

        max_k = min(3, len(next_v.words), len(query_words) - 1)
        for k in range(max_k, 1, -1):
            query_tail = " ".join(query_words[-k:])
            next_head = " ".join(next_v.words[:k])
            head_sim = fuzz.ratio(query_tail, next_head) / 100.0
            if head_sim < 0.82:
                continue

            prefix_text = " ".join(query_words[:-k])
            curr_tail = " ".join(curr_v.words[-min(len(curr_v.words), len(query_words) + 2):])
            prefix_sim = fuzz.partial_ratio(prefix_text, curr_tail) / 100.0
            if prefix_sim >= 0.68:
                return next_v, head_sim

        return None

    def _detect_upcoming_ayah(
        self, verse: VerseRecord, query_words: list[str]
    ) -> int | None:
        """Return A+1 when the reciter has reached the closing words of verse A,
        allowing the UI to pre-scroll A+1 into view before it begins.
        """
        if len(verse.words) < 4 or len(query_words) < 2:
            return None
        next_v = self.corpus.get_verse(verse.surah, verse.ayah + 1)
        if next_v is None:
            return None

        tail_k = min(3, len(query_words), len(verse.words))
        q_tail = " ".join(query_words[-tail_k:])
        v_tail = " ".join(verse.words[-tail_k:])
        if fuzz.ratio(q_tail, v_tail) / 100.0 >= 0.78:
            return next_v.ayah
        return None

    def _gather_candidates(self, query_words: list[str]) -> list[VerseRecord]:
        pool: dict[int, VerseRecord] = {}

        # 1. Local sequential window around current position
        if self.current_surah is not None and self.current_ayah is not None:
            for delta in (-2, -1, 0, 1, 2, 3, 4, 5):
                v = self.corpus.get_verse(self.current_surah, self.current_ayah + delta)
                if v is not None:
                    pool[v.index] = v
            # Also include start of next Surah if near the end of current Surah
            s_info = self.corpus.get_surah(self.current_surah)
            if s_info and self.current_ayah >= s_info.verses_count - 1 and self.locked_surah is None:
                next_s = self.current_surah + 1
                if next_s <= 114:
                    for a in (1, 2, 3):
                        v = self.corpus.get_verse(next_s, a)
                        if v is not None:
                            pool[v.index] = v

        # 2. If locked_surah is active, only search inside locked_surah
        if self.locked_surah is not None:
            for v in self.corpus.query_candidates(
                query_words, surah_filter=self.locked_surah, top_k=30
            ):
                pool[v.index] = v
            # Ensure local window didn't include another surah
            return [v for v in pool.values() if v.surah == self.locked_surah]

        # 3. Soft hint Surah candidates (especially helpful at the start of a video)
        if self.surah_hint is not None:
            for v in self.corpus.query_candidates(
                query_words, surah_filter=self.surah_hint, top_k=15
            ):
                pool[v.index] = v
            # Also include first 3 verses of hinted Surah when just starting
            if self.current_surah is None or self._hint_fresh:
                for a in (1, 2, 3):
                    v = self.corpus.get_verse(self.surah_hint, a)
                    if v is not None:
                        pool[v.index] = v

        # 4. Global inverted index search across all 6,236 Ayat
        for v in self.corpus.query_candidates(query_words, top_k=40):
            pool[v.index] = v

        return list(pool.values())

    def _score_candidate(
        self,
        verse: VerseRecord,
        query_text: str,
        query_words: list[str],
    ) -> _CandidateScore:
        raw_score = self._compute_text_similarity(verse, query_text, query_words)
        span_boundary = False

        # Also check if query spans the boundary of (verse - 1) -> verse,
        # which happens frequently with sliding audio windows!
        if len(query_words) >= 4 and verse.ayah > 1:
            prev_v = self.corpus.get_verse(verse.surah, verse.ayah - 1)
            if prev_v is not None:
                # Check if the tail of query matches the start of `verse`
                tail_len = max(2, min(len(query_words) // 2 + 1, len(verse.words)))
                query_tail = " ".join(query_words[-tail_len:])
                verse_head = " ".join(verse.words[: min(len(verse.words), tail_len + 2)])
                tail_sim = fuzz.ratio(query_tail, verse_head) / 100.0

                prev_tail = " ".join(prev_v.words[-min(len(prev_v.words), len(query_words)):])
                combined = f"{prev_tail} {verse_head}".strip()
                combined_sim = fuzz.partial_ratio(query_text, combined) / 100.0

                if tail_sim >= 0.72 and combined_sim > raw_score:
                    raw_score = (combined_sim * 0.65) + (tail_sim * 0.35)
                    span_boundary = True

        # Apply sequential & context bias
        bias = 0.0
        if self.current_surah is not None and self.current_ayah is not None:
            if verse.surah == self.current_surah:
                delta = verse.ayah - self.current_ayah
                if delta == 0:
                    # Prefer staying on current ayah during shared/parallel phrases
                    # across adjacent verses (e.g. 8:65 vs 8:66) until A+1 clearly wins
                    bias = 0.13
                elif delta == 1:
                    bias = 0.095  # Natural next ayah
                elif delta == 2:
                    bias = 0.06  # Fast recitation skipping a chunk
                elif delta == 3:
                    bias = 0.045  # Fast recitation skipping 2 chunks
                elif delta == -1:
                    bias = 0.05  # Reciter re-reading previous ayah
                elif delta > 3:
                    # Smooth forward proximity tie-breaker (e.g. 5:86 beats 5:10 when near 5:82)
                    bias = 0.02 + 0.02 / (1.0 + (delta - 3) * 0.25)
                else:
                    # Backward distant verse gets lower tie-breaker than forward proximity
                    bias = 0.015 + 0.01 / (1.0 + abs(delta + 1) * 0.25)
        elif self.surah_hint is not None and verse.surah == self.surah_hint:
            bias = 0.06

        # If a new YouTube video hint just arrived, give a gentle tie-breaker bias
        if self._hint_fresh and self.surah_hint == verse.surah and self.current_surah != verse.surah:
            bias += 0.05

        return _CandidateScore(
            verse=verse,
            raw_score=raw_score,
            biased_score=raw_score + bias,
            span_boundary=span_boundary,
        )

    @staticmethod
    def _compute_text_similarity(
        verse: VerseRecord,
        query_text: str,
        query_words: list[str],
    ) -> float:
        """Compute length-aware similarity in [0.0, 1.0], supporting both short
        and very long verses (e.g., Ayat al-Kursi 2:255, Al-Baqarah 2:282).
        """
        v_text = verse.text_normalized
        v_words = verse.words
        q_len = len(query_words)
        v_len = len(v_words)

        if not v_text or not query_text:
            return 0.0

        # Exact match fast path
        if query_text == v_text:
            return 1.0

        # Verse longer than query chunk: always run sliding word window consistently
        # for ALL v_len > q_len (no discontinuity cliff at v_len == q_len + 2!) with a
        # small coverage bonus so matching 5/7 words (7:181) beats 5/8 (7:159) or 5/9 (68:44).
        if v_len > q_len and q_len >= 2:
            best_win = 0.0
            win_sizes = {q_len, min(v_len, q_len + 1)}
            if q_len > 2:
                win_sizes.add(q_len - 1)
            for w_size in win_sizes:
                for start in range(0, v_len - w_size + 1):
                    sub = " ".join(v_words[start : start + w_size])
                    s = fuzz.ratio(query_text, sub) / 100.0
                    if s > best_win:
                        best_win = s
                        if best_win >= 0.99:
                            break
                if best_win >= 0.99:
                    break
            coverage = q_len / v_len
            return min(1.0, best_win * (0.97 + 0.03 * coverage))

        # Normal verse length: blend exact sequence ratio + token order similarity
        full_ratio = fuzz.ratio(query_text, v_text) / 100.0
        token_ratio = fuzz.token_sort_ratio(query_text, v_text) / 100.0

        # If query is slightly longer than a short verse (e.g. contains 1 extra word from next ayah),
        # partial_ratio helps, but cap its weight so short verses don't falsely match long chunks.
        if q_len > v_len and v_len >= 2:
            # Only reward if the verse appears cleanly as a sub-window of the query
            best_sub = 0.0
            for start in range(0, q_len - v_len + 1):
                sub_q = " ".join(query_words[start : start + v_len])
                s = fuzz.ratio(sub_q, v_text) / 100.0
                if s > best_sub:
                    best_sub = s
            # Slight length penalty when query is much longer than the verse
            len_penalty = max(0.80, v_len / q_len)
            return max(full_ratio, best_sub * len_penalty)

        return (full_ratio * 0.75) + (token_ratio * 0.25)
