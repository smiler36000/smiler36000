"""Clip detection service for ClipPilot AI.

Intelligent candidate clip detection system that analyzes transcripts
and identifies potentially interesting segments for short-form videos.
"""

import logging
from typing import List, Dict, Any, Optional

from app.database import get_db, Clip, Project, Video, Transcript

logger = logging.getLogger(__name__)


# Scoring configuration - configurable by user
SCORING_CONFIG = {
    "min_clip_duration": 15,  # Minimum seconds
    "default_target_duration": 30,  # Default target in seconds
    "max_clip_duration": 60,  # Maximum seconds
    "max_clips_per_video": 5,  # Maximum recommended clips
    "hook_weight": 15,  # Strong opening hooks
    "question_weight": 10,  # Questions and curiosity
    "excitement_weight": 12,  # Exciting statements
    "surprise_weight": 12,  # Surprising statements
    "storytelling_weight": 10,  # Storytelling
    "reaction_weight": 8,  # Reactions and emphasis
    "emotional_weight": 8,  # Emotional language
    "completeness_weight": 5,  # Complete conversational ideas
    "ending_weight": 10,  # Strong endings
    "context_weight": 5,  # Context completeness
}


class ClipDetectionService:
    """Service for detecting candidate clips from video transcripts."""

    def __init__(self):
        self.config = SCORING_CONFIG

    def _analyze_text_for_hooks(self, text: str) -> float:
        """Score for strong opening/hooks-like patterns."""
        score = 0.0
        text_lower = text.lower()

        # Strong opening phrases
        hook_phrases = [
            "today we",
            "in this video",
            "i'm going to",
            "let me show you",
            "you won't believe",
            "shocking",
            "amazing",
        ]
        for phrase in hook_phrases:
            if phrase in text_lower:
                score += self.config["hook_weight"]

        return min(score, 25.0)  # Cap at 25

    def _analyze_text_for_questions(self, text: str) -> float:
        """Score for questions and curiosity patterns."""
        score = 0.0
        text_lower = text.lower()

        # Question patterns
        question_starters = [
            "what",
            "why",
            "how",
            "when",
            "who",
            "where",
        ]
        for word in question_starters:
            if f"{word} " in text_lower or f"{word}?" in text_lower:
                score += self.config["question_weight"]
                break

        # Actual question marks
        if "?" in text:
            score += self.config["question_weight"]

        return min(score, 20.0)

    def _analyze_text_for_excitement(self, text: str) -> float:
        """Score for exciting statements."""
        score = 0.0
        text_lower = text.lower()

        # Excitement markers
        excitement_words = [
            "unbelievable",
            "incredible",
            "extraordinary",
            "unprecedented",
            "mind-blowing",
            "awesome",
            "fantastic",
        ]
        for word in excitement_words:
            if word in text_lower:
                score += self.config["excitement_weight"]
                break

        return min(score, 25.0)

    def _analyze_text_for_surprise(self, text: str) -> float:
        """Score for surprising statements."""
        score = 0.0
        text_lower = text.lower()

        # Surprise markers
        surprise_words = [
            "surprisingly",
            "shockingly",
            "unexpectedly",
            "actually",
            "frankly",
            "believe it or not",
        ]
        for word in surprise_words:
            if word in text_lower:
                score += self.config["surprise_weight"]
                break

        return min(score, 25.0)

    def _analyze_text_for_storytelling(self, text: str) -> float:
        """Score for storytelling patterns."""
        score = 0.0
        text_lower = text.lower()

        # Storytelling markers
        storytelling_words = [
            "then",
            "so",
            "after that",
            "next",
            "finally",
            "eventually",
        ]
        count = sum(1 for word in storytelling_words if f" {word} " in text_lower)
        score = count * 3
        return min(score, 20.0)

    def _analyze_text_for_reactions(self, text: str) -> float:
        """Score for reactions and emphasis."""
        score = 0.0
        text_lower = text.lower()

        # Reaction markers
        reaction_words = [
            "wow",
            "oh",
            "no way",
            "really",
            "seriously",
            "literally",
        ]
        for word in reaction_words:
            if word in text_lower:
                score += self.config["reaction_weight"]
                break

        return min(score, 20.0)

    def _analyze_text_for_emotional(self, text: str) -> float:
        """Score for emotional language."""
        score = 0.0
        text_lower = text.lower()

        # Emotional words
        emotional_words = [
            "love",
            "hate",
            "anger",
            "joy",
            "sad",
            "terrible",
            "amazing",
            "great",
        ]
        count = sum(1 for word in emotional_words if word in text_lower)
        score = count * 2
        return min(score, 20.0)

    def _analyze_text_for_completeness(self, text: str) -> float:
        """Score for complete conversational ideas."""
        score = 0.0
        text_lower = text.lower()

        # Complete sentences end with punctuation
        sentences = [s.strip() for s in text_lower.replace("?", ".").replace("!", ".").split(".") if s.strip()]
        # Score based on having clear beginning and end
        if sentences:
            first = sentences[0]
            last = sentences[-1]
            # Check for proper start and end
            if first and last:
                score = self.config["completeness_weight"]

        return score

    def _analyze_text_for_ending(self, text: str) -> float:
        """Score for strong endings."""
        score = 0.0
        text_lower = text.lower()

        # Strong ending phrases
        ending_phrases = [
            "in conclusion",
            "to summarize",
            "finally",
            "ultimately",
            "to recap",
        ]
        for phrase in ending_phrases:
            if phrase in text_lower:
                score += self.config["ending_weight"]
                break

        # Check if text ends with strong word
        if text.strip().endswith((".", "!", "?")):
            score += self.config["ending_weight"] // 2

        return min(score, 25.0)

    def score_clip(
        self,
        segment: Dict[str, Any],
        transcript_segments: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Score a clip segment based on various signals.

        Args:
            segment: Clip segment with start/end times
            transcript_segments: Full transcript segments

        Returns:
            Dict with score (0-100) and breakdown
        """
        text = segment.get("text", "").lower()
        start = segment.get("start", 0)
        end = segment.get("end", 0)

        # Base duration score
        duration = end - start
        duration_score = 0.0

        if self.config["min_clip_duration"] <= duration <= self.config["max_clip_duration"]:
            # Target range 30-45s is ideal
            if self.config["default_target_duration"] <= duration <= 45:
                duration_score = 25.0  # Ideal range
            else:
                duration_score = 15.0  # Acceptable range
        elif duration < self.config["min_clip_duration"]:
            duration_score = 5.0  # Too short
        else:
            duration_score = 0.0  # Too long

        # Text-based scoring
        text_score = 0.0
        text_score += self._analyze_text_for_hooks(text)
        text_score += self._analyze_text_for_questions(text)
        text_score += self._analyze_text_for_excitement(text)
        text_score += self._analyze_text_for_surprise(text)
        text_score += self._analyze_text_for_storytelling(text)
        text_score += self._analyze_text_for_reactions(text)
        text_score += self._analyze_text_for_emotional(text)
        text_score += self._analyze_text_for_completeness(text)
        text_score += self._analyze_text_for_ending(text)

        # Context completeness score
        context_score = self._score_context(start, end, transcript_segments)
        # Normalize context to 0-10 range
        context_score = min(context_score, 10.0)

        # Total score
        total_score = min(duration_score + text_score + context_score, 100.0)

        return {
            "score": round(total_score, 1),
            "duration_score": round(duration_score, 1),
            "text_score": round(text_score, 1),
            "context_score": round(context_score, 1),
            "breakdown": {
                "duration": duration_score,
                "hooks": self._analyze_text_for_hooks(text),
                "questions": self._analyze_text_for_questions(text),
                "excitement": self._analyze_text_for_excitement(text),
                "surprise": self._analyze_text_for_surprise(text),
                "storytelling": self._analyze_text_for_storytelling(text),
                "reactions": self._analyze_text_for_reactions(text),
                "emotional": self._analyze_text_for_emotional(text),
                "completeness": self._analyze_text_for_completeness(text),
                "ending": self._analyze_text_for_ending(text),
            },
        }

    def _score_context(
        self,
        clip_start: float,
        clip_end: float,
        transcript_segments: List[Dict[str, Any]],
    ) -> float:
        """
        Score the context completeness around a clip.

        Ensures clips have enough context to make sense independently.
        """
        score = 0.0

        # Find surrounding transcript segments
        before_text = ""
        after_text = ""

        for seg in transcript_segments:
            if seg.get("end", 0) <= clip_start:
                before_text = seg.get("text", "")
            elif seg.get("start", 0) >= clip_end:
                after_text = seg.get("text", "")
                break

        # Check for surrounding context
        if before_text and after_text:
            score += 5.0  # Good context on both sides
        elif before_text or after_text:
            score += 2.0  # Some context

        # Check that clip doesn't start at very beginning without setup
        if clip_start > 30:  # Clip starts after 30s, good context
            score += 3.0

        return score

    async def detect_clips(
        self,
        project_id: int,
        db,
    ) -> List[Dict[str, Any]]:
        """
        Detect candidate clips from a project's transcript.

        Args:
            project_id: The project ID
            db: Database session

        Returns:
            List of clip dicts with start/end times and scores
        """
        # Get transcript
        transcript = db.query(Transcript).filter(Transcript.project_id == project_id).first()
        if not transcript or not transcript.segments:
            logger.warning("No transcript found for clip detection")
            return []

        segments = transcript.segments

        # Generate candidate clips based on sentence boundaries
        # and score them
        candidates = []

        # Group segments into potential clip candidates
        # Use a sliding window approach
        window_size = 3  # Number of segments per candidate
        min_duration = self.config["min_clip_duration"]
        max_duration = self.config["max_clip_duration"]

        for i in range(len(segments)):
            # Try different window sizes
            for window in range(1, min(window_size + 1, len(segments) - i + 1)):
                candidate_segments = segments[i:i + window]

                # Calculate combined text
                combined_text = " ".join(s.get("text", "") for s in candidate_segments)

                # Calculate segment bounds
                clip_start = min(s.get("start", 0) for s in candidate_segments)
                clip_end = max(s.get("end", 0) for s in candidate_segments)
                duration = clip_end - clip_start

                # Check duration bounds
                if duration < min_duration:
                    continue
                if duration > max_duration:
                    # Still consider if it's not too far over
                    if duration <= max_duration * 1.5:
                        pass  # Still consider with penalty
                    else:
                        continue

                # Score the candidate
                score_result = self.score_clip(
                    {"start": clip_start, "end": clip_end, "text": combined_text},
                    segments,
                )

                # Only include clips with reasonable scores
                if score_result["score"] >= 30.0:
                    candidates.append({
                        "start_time": round(clip_start, 1),
                        "end_time": round(clip_end, 1),
                        "duration": round(duration, 1),
                        "text": combined_text,
                        "score": score_result["score"],
                        "breakdown": score_result["breakdown"],
                    })

        # Sort by score (descending) and take top N
        candidates.sort(key=lambda x: x["score"], reverse=True)
        candidates = candidates[:self.config["max_clips_per_video"]]

        # If no candidates scored well, return the highest-scoring ones
        if not candidates and segments:
            # Fallback: create clips from the highest-scoring segments
            for i, seg in enumerate(segments[:5]):
                candidates.append({
                    "start_time": round(seg.get("start", 0), 1),
                    "end_time": round(seg.get("end", 0), 1),
                    "duration": round(seg.get("end", 0) - seg.get("start", 0), 1),
                    "text": seg.get("text", ""),
                    "score": round(50.0 - (i * 5), 1),  # Default moderate scores
                    "breakdown": {
                        "duration": 15.0,
                        "hooks": 0.0,
                        "questions": 0.0,
                        "excitement": 0.0,
                        "surprise": 0.0,
                        "storytelling": 0.0,
                        "reactions": 0.0,
                        "emotional": 0.0,
                        "completeness": 0.0,
                        "ending": 0.0,
                    },
                })

        logger.info(f"Detected {len(candidates)} candidate clips")
        return candidates