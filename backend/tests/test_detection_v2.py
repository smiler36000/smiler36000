"""Phase 3 detection v2 tests (synthetic transcripts, no models needed)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.ai.clip_detection.v2 import build_sentences, detect_v2  # noqa: E402
from app.settings_store import LENGTH_PRESETS, Settings  # noqa: E402

CFG = Settings().detection_config()


def words_from(sentences, rate=2.5, gap=0.3):
    """Timed words for a list of sentence strings."""
    out, t = [], 0.0
    for s in sentences:
        for w in s.split():
            out.append({"word": " " + w, "start": round(t, 2), "end": round(t + 1 / rate * 0.8, 2)})
            t += 1 / rate
        t += gap
    return out


TALK = [
    "Why do most people fail at learning new skills?",
    "The truth is they practice what feels comfortable.",
    "Real learning happens at the edge of what you can do.",
    "Ten focused minutes beats an hour of easy repetition.",
    "And that is something most coaches never mention.",
    "So you should change how you practice today.",
    "Here's the thing about sleep and memory.",
    "Your brain stores new skills while you sleep.",
    "Students who slept remembered almost twice as much.",
    "That's why late night cramming backfires.",
    "In conclusion, practice smart, rest well, and teach others.",
    "Try it for one week and see what happens.",
]


class SentenceTests(unittest.TestCase):
    def test_split_on_punctuation_and_pauses(self):
        w = words_from(["Hello there.", "How are you?"]) + [{"word": " after", "start": 30.0, "end": 30.4}]
        s = build_sentences(w)
        self.assertEqual([x["text"] for x in s], ["Hello there.", "How are you?", "after"])

    def test_long_run_on_is_split(self):
        s = build_sentences(words_from([" ".join(["word"] * 100)]))
        self.assertTrue(all(len(x["words"]) <= 45 for x in s))


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.words = words_from(TALK)
        self.clips = detect_v2(self.words, CFG)
        self.sentence_starts = {round(s["start"], 2) for s in build_sentences(self.words)}
        self.sentence_ends = {round(s["end"], 2) for s in build_sentences(self.words)}

    def test_clips_start_and_end_on_sentence_boundaries(self):
        self.assertTrue(self.clips)
        for c in self.clips:
            self.assertIn(c["start_time"], self.sentence_starts)
            self.assertIn(c["end_time"], self.sentence_ends)

    def test_durations_within_limits(self):
        for c in self.clips:
            self.assertGreaterEqual(c["duration"], CFG["min_clip_duration"])
            self.assertLessEqual(c["duration"], CFG["max_clip_duration"])

    def test_no_mid_thought_starts_when_alternatives_exist(self):
        for c in self.clips:
            self.assertNotIn(c["text"].split()[0].lower(), {"and", "so", "but"})

    def test_reasons_present_and_explain_hooks(self):
        self.assertTrue(all(c["details"]["reasons"] for c in self.clips))
        all_reasons = [r for c in self.clips for r in c["details"]["reasons"]]
        self.assertTrue(any("question" in r or "opening" in r for r in all_reasons))

    def test_no_weak_filler(self):
        best = self.clips[0]["score"]
        self.assertTrue(all(c["score"] >= 0.4 * best for c in self.clips))

    def test_exclude_ranges_respected(self):
        first = self.clips[0]
        again = detect_v2(self.words, CFG, exclude=[(first["start_time"], first["end_time"])])
        for c in again:
            overlap = min(c["end_time"], first["end_time"]) - max(c["start_time"], first["start_time"])
            self.assertLessEqual(max(0, overlap), 0.3 * min(c["duration"], first["duration"]) + 1e-6)

    def test_short_preset(self):
        cfg = {**CFG, **{k: v for k, v in LENGTH_PRESETS["short"].items() if k != "label"}}
        for c in detect_v2(self.words, cfg):
            self.assertLessEqual(c["duration"], 30)

    def test_dead_air_penalised(self):
        slow = words_from(TALK, gap=3.0)          # long silences between sentences
        clips = detect_v2(slow, {**CFG, "max_clip_duration": 90})
        self.assertTrue(any("pauses" in r for c in clips for r in c["details"]["reasons"]))

    def test_empty(self):
        self.assertEqual(detect_v2([], CFG), [])


if __name__ == "__main__":
    unittest.main()
