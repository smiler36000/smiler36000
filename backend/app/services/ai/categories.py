"""Clip categories for the Clip Finder filters: funny, educational,
emotional, storytelling.

Honest limits: these are transparent keyword rules applied to what is said
in the clip (no AI model, no audio or image analysis). A clip can have
several categories or none. "Funny" relies mostly on laughter that Whisper
writes down ("(laughs)", "haha") and joke words, so it misses humour that
isn't marked in the transcript.
"""

import re
from typing import Dict, List

from app.services.ai.clip_detection.service import _count

RULES: Dict[str, Dict] = {
    "funny": {
        "strong": ["(laughs)", "(laughing)", "[laughter]", "(laughter)", "[laughs]", "haha", "hahaha", "lol",
                   "hilarious", "i'm kidding", "just kidding", "joke"],
        "weak": ["funny", "laugh", "laughing", "ridiculous", "silly", "crazy", "awkward", "kidding"],
    },
    "educational": {
        "strong": ["how to", "here's how", "step by step", "the key is", "the reason is", "research shows",
                   "studies show", "for example", "the trick is", "tip", "lesson", "learn", "explain"],
        "weak": ["because", "means", "why", "how", "step", "first", "second", "mistake", "important",
                 "understand", "example", "fact", "science", "method", "technique", "practice"],
    },
    "emotional": {
        "strong": ["i cried", "broke my heart", "tears", "grateful", "thank you", "i love", "i miss",
                   "proud of", "scared", "heartbroken", "means the world"],
        "weak": ["love", "heart", "feel", "felt", "sad", "happy", "afraid", "fear", "hope", "proud",
                 "family", "mom", "dad", "mother", "father", "passed away", "dream", "thank"],
    },
    "storytelling": {
        "strong": ["one day", "remember when", "when i was", "years ago", "back then", "let me tell you",
                   "true story", "long story short", "the story", "i'll never forget"],
        "weak": ["then", "after that", "suddenly", "eventually", "finally", "i was", "we were", "happened",
                 "ago", "story", "that night", "that day"],
    },
}
# strong phrase = 2 points, weak = 1; a clip needs this many points
THRESHOLD = 3


def _laughter(text: str) -> int:
    return len(re.findall(r"\b(?:ha){2,}\b|\(laugh\w*\)|\[laugh\w*\]", text, re.I))


def scores(text: str) -> Dict[str, int]:
    out = {}
    for name, rule in RULES.items():
        pts = 2 * _count(text, rule["strong"]) + _count(text, rule["weak"])
        if name == "funny":
            pts += 2 * _laughter(text)
        out[name] = pts
    return out


def categorise(text: str) -> List[str]:
    """Categories that clearly apply (best first). Normalised per 100 words so
    long clips don't qualify just by being long."""
    if not text.strip():
        return []
    words = max(1, len(text.split()))
    norm = min(1.0, 100 / words) if words > 100 else 1.0
    result = [(name, pts * norm) for name, pts in scores(text).items() if pts * norm >= THRESHOLD]
    return [name for name, _ in sorted(result, key=lambda x: -x[1])]
