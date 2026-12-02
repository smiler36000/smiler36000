"""Clip detection service for ClipPilot AI.

Finds candidate short-form clips in a Whisper transcript, fully offline.

How it works:
  1. Build candidate windows from consecutive transcript segments whose
     total length falls between MIN and MAX clip duration (15-60 s).
  2. Score each window with transparent text heuristics (hooks,
     questions, excitement, storytelling, strong endings...) plus a
     duration score and a context score. Keywords match whole words only.
  3. Keep the best windows, dropping any that overlap an already chosen
     clip by more than MAX_OVERLAP.

The scores are heuristics, not a trained model. If no window qualifies
(e.g. the video has less than MIN seconds of speech) the result is an
empty list. No placeholder clips are invented.
"""

import logging
import re
from functools import lru_cache
from typing import List, Dict, Any, Iterable

from app.config import (
    MIN_CLIP_DURATION,
    MAX_CLIP_DURATION,
    DEFAULT_TARGET_DURATION,
)

logger = logging.getLogger(__name__)


# Scoring configuration
SCORING_CONFIG = {
    "min_clip_duration": MIN_CLIP_DURATION,          # Minimum seconds
    "default_target_duration": DEFAULT_TARGET_DURATION,  # Ideal lower bound
    "ideal_max_duration": 45,                        # Ideal upper bound
    "max_clip_duration": MAX_CLIP_DURATION,          # Maximum seconds
    "max_clips_per_video": 5,                        # Clips returned
    "max_overlap": 0.3,       # Max fraction of the shorter clip that may overlap
    "hook_weight": 15,
    "question_weight": 10,
    "excitement_weight": 12,
    "surprise_weight": 12,
    "storytelling_weight": 3,  # per marker
    "reaction_weight": 8,
    "emotional_weight": 2,     # per word
    "completeness_weight": 5,
    "ending_weight": 10,
}

HOOK_PHRASES = [
    "today we", "in this video", "i'm going to", "let me show you",
    "you won't believe", "here's the thing", "the secret", "the truth is",
    "nobody tells you", "the reason", "shocking", "amazing",
]
QUESTION_STARTERS = ["what", "why", "how", "when", "who", "where"]
EXCITEMENT_WORDS = [
    "unbelievable", "incredible", "extraordinary", "unprecedented",
    "mind-blowing", "awesome", "fantastic", "insane", "huge",
]
SURPRISE_WORDS = [
    "surprisingly", "shockingly", "unexpectedly", "actually", "frankly",
    "believe it or not", "turns out", "it turns out",
]
STORYTELLING_WORDS = [
    "then", "so", "after that", "next", "finally", "eventually",
    "one day", "suddenly", "remember when",
]
REACTION_WORDS = ["wow", "oh", "no way", "really", "seriously", "literally"]
EMOTIONAL_WORDS = [
    "love", "hate", "anger", "angry", "joy", "sad", "terrible", "amazing",
    "great", "scared", "afraid", "happy", "proud",
]
ENDING_PHRASES = [
    "in conclusion", "to summarize", "finally", "ultimately", "to recap",
    "that's why", "the lesson", "bottom line",
]


@lru_cache(maxsize=None)
def _phrases_re(phrases: tuple) -> re.Pattern:
    """One whole-word, case-insensitive pattern for a list of phrases
    ("so" must not match "also"). One regex per list keeps scoring fast."""
    alts = "|".join(re.escape(p) for p in sorted(phrases, key=len, reverse=True))
    return re.compile(r"(?<![\w'])(?:" + alts + r")(?![\w'])", re.IGNORECASE)


def _contains_any(text: str, phrases: Iterable[str]) -> bool:
    return _phrases_re(tuple(phrases)).search(text) is not None


def _count(text: str, phrases: Iterable[str]) -> int:
    return len(_phrases_re(tuple(phrases)).findall(text))


class ClipDetectionService:
    """Service for detecting candidate clips from video transcripts."""

    def __init__(self, config: Dict[str, Any] | None = None):
        self.config = {**SCORING_CONFIG, **(config or {})}

    # ---------------- text signals ----------------

    def _analyze_text_for_hooks(self, text: str) -> float:
        """Strong opening/hook phrases."""
        return min(_count(text, HOOK_PHRASES) * self.config["hook_weight"], 25.0)

    def _analyze_text_for_questions(self, text: str) -> float:
        """Questions and curiosity."""
        score = 0.0
        if _contains_any(text, QUESTION_STARTERS):
            score += self.config["question_weight"]
        if "?" in text:
            score += self.config["question_weight"]
        return min(score, 20.0)

    def _analyze_text_for_excitement(self, text: str) -> float:
        return float(self.config["excitement_weight"]) if _contains_any(text, EXCITEMENT_WORDS) else 0.0

    def _analyze_text_for_surprise(self, text: str) -> float:
        return float(self.config["surprise_weight"]) if _contains_any(text, SURPRISE_WORDS) else 0.0

    def _analyze_text_for_storytelling(self, text: str) -> float:
        return min(_count(text, STORYTELLING_WORDS) * self.config["storytelling_weight"], 20.0)

    def _analyze_text_for_reactions(self, text: str) -> float:
        return float(self.config["reaction_weight"]) if _contains_any(text, REACTION_WORDS) else 0.0

    def _analyze_text_for_emotional(self, text: str) -> float:
        return min(_count(text, EMOTIONAL_WORDS) * self.config["emotional_weight"], 20.0)

    def _analyze_text_for_completeness(self, text: str) -> float:
        """Starts with a capitalised word and ends on sentence punctuation."""
        stripped = text.strip()
        if stripped and stripped[0].isupper() and stripped.endswith((".", "!", "?")):
            return float(self.config["completeness_weight"])
        return 0.0

    def _analyze_text_for_ending(self, text: str) -> float:
        score = 0.0
        if _contains_any(text, ENDING_PHRASES):
            score += self.config["ending_weight"]
        if text.strip().endswith((".", "!", "?")):
            score += self.config["ending_weight"] // 2
        return min(score, 25.0)

    # ---------------- scoring ----------------

    def _duration_score(self, duration: float) -> float:
        c = self.config
        if c["min_clip_duration"] <= duration <= c["max_clip_duration"]:
            if c["default_target_duration"] <= duration <= c["ideal_max_duration"]:
                return 25.0  # ideal range
            return 15.0      # acceptable range
        return 0.0

    def _score_context(
        self,
        clip_start: float,
        clip_end: float,
        transcript_segments: List[Dict[str, Any]],
    ) -> float:
        """Reward clips that sit inside the conversation rather than at the
        very start, and that have speech on both sides (so the cut points
        are between sentences, not mid-silence)."""
        score = 0.0
        if not transcript_segments:
            return 0.0
        # Whisper segments are in time order, so only the first/last matter
        has_before = transcript_segments[0].get("end", 0) <= clip_start
        has_after = transcript_segments[-1].get("start", 0) >= clip_end
        if has_before and has_after:
            score += 5.0
        elif has_before or has_after:
            score += 2.0
        if clip_start > 30:
            score += 3.0
        return min(score, 10.0)

    def score_clip(
        self,
        segment: Dict[str, Any],
        transcript_segments: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Score a clip window (0-100) and return the breakdown."""
        text = segment.get("text", "")
        start = segment.get("start", 0.0)
        end = segment.get("end", 0.0)

        breakdown = {
            "duration": self._duration_score(end - start),
            "hooks": self._analyze_text_for_hooks(text),
            "questions": self._analyze_text_for_questions(text),
            "excitement": self._analyze_text_for_excitement(text),
            "surprise": self._analyze_text_for_surprise(text),
            "storytelling": self._analyze_text_for_storytelling(text),
            "reactions": self._analyze_text_for_reactions(text),
            "emotional": self._analyze_text_for_emotional(text),
            "completeness": self._analyze_text_for_completeness(text),
            "ending": self._analyze_text_for_ending(text),
        }
        context_score = self._score_context(start, end, transcript_segments)
        text_score = sum(v for k, v in breakdown.items() if k != "duration")
        total = min(breakdown["duration"] + text_score + context_score, 100.0)

        return {
            "score": round(total, 1),
            "duration_score": round(breakdown["duration"], 1),
            "text_score": round(text_score, 1),
            "context_score": round(context_score, 1),
            "breakdown": {**breakdown, "context": context_score},
        }

    # ---------------- detection ----------------

    def _candidate_windows(self, segments: List[Dict[str, Any]]):
        """Yield (i, j) index ranges whose span is within [min, max] seconds."""
        min_d = self.config["min_clip_duration"]
        max_d = self.config["max_clip_duration"]
        n = len(segments)
        for i in range(n):
            start = segments[i]["start"]
            for j in range(i, n):
                duration = segments[j]["end"] - start
                if duration > max_d:
                    break
                if duration >= min_d:
                    yield i, j

    @staticmethod
    def _overlap_fraction(a: Dict[str, Any], b: Dict[str, Any]) -> float:
        overlap = min(a["end_time"], b["end_time"]) - max(a["start_time"], b["start_time"])
        if overlap <= 0:
            return 0.0
        shorter = min(a["duration"], b["duration"])
        return overlap / shorter if shorter > 0 else 1.0

    @staticmethod
    def _make_title(text: str, limit: int = 60) -> str:
        """Title = the clip's first sentence (trimmed). Derived, not generated."""
        first = re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)[0]
        if len(first) <= limit:
            return first
        return first[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"

    def detect_from_segments(
        self,
        segments: List[Dict[str, Any]],
        exclude: List[tuple] | None = None,
        limit: int | None = None,
    ) -> List[Dict[str, Any]]:
        """Return up to `limit` (default max_clips_per_video) non-overlapping
        clips, best first. `exclude` is a list of (start, end) ranges that
        are already taken (e.g. clips the user kept); new clips won't
        overlap them by more than max_overlap."""
        if limit is None:
            limit = self.config["max_clips_per_video"]
        if limit <= 0:
            return []
        blocked = [
            {"start_time": s, "end_time": e, "duration": e - s} for s, e in (exclude or []) if e > s
        ]
        segments = [
            s for s in segments
            if s.get("text", "").strip() and s.get("end", 0) > s.get("start", 0)
        ]
        if not segments:
            return []

        candidates = []
        for i, j in self._candidate_windows(segments):
            window = segments[i:j + 1]
            text = " ".join(s["text"].strip() for s in window)
            start, end = window[0]["start"], window[-1]["end"]
            result = self.score_clip({"start": start, "end": end, "text": text}, segments)
            candidates.append({
                "start_time": round(start, 2),
                "end_time": round(end, 2),
                "duration": round(end - start, 2),
                "text": text,
                "title": self._make_title(text),
                "score": result["score"],
                "breakdown": result["breakdown"],
            })

        # Best first; for equal scores prefer durations nearer the target
        target = self.config["default_target_duration"]
        candidates.sort(key=lambda c: (-c["score"], abs(c["duration"] - target)))

        selected: List[Dict[str, Any]] = []
        for cand in candidates:
            if all(self._overlap_fraction(cand, s) <= self.config["max_overlap"] for s in selected + blocked):
                selected.append(cand)
                if len(selected) >= limit:
                    break

        logger.info(f"Clip detection: {len(candidates)} windows scored, {len(selected)} selected")
        return selected


def detect_clips(
    segments: List[Dict[str, Any]],
    config: Dict[str, Any] | None = None,
    exclude: List[tuple] | None = None,
    limit: int | None = None,
) -> List[Dict[str, Any]]:
    """Module-level entry point used by the processing pipeline."""
    return ClipDetectionService(config).detect_from_segments(segments, exclude=exclude, limit=limit)


def text_for_range(
    segments: List[Dict[str, Any]],
    start: float,
    end: float,
    words: List[Dict[str, Any]] | None = None,
) -> str:
    """Transcript text spoken in [start, end].

    With word timestamps, only words whose midpoint falls inside the range
    are included, so trimmed clips show exactly what is said. Older
    transcripts without word timings fall back to whole segments."""
    if words:
        inside = [
            w.get("word", "") for w in words
            if start <= (w.get("start", 0) + w.get("end", 0)) / 2 <= end
        ]
        # Whisper words carry their own leading spaces
        return "".join(inside).strip()
    return " ".join(
        s.get("text", "").strip()
        for s in segments or []
        if s.get("end", 0) > start and s.get("start", 0) < end
    ).strip()
