"""Phase 5 metadata tests (offline generator + local-AI output guard; no model needed)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.ai.llm import clean_ai_output  # noqa: E402
from app.services.ai.metadata import clean_title, generate_offline, hashtag, keywords  # noqa: E402

CLIP = ("So why do most people fail at learning new skills? The truth is they practice what feels comfortable. "
        "Real learning happens at the edge of what you can do. Ten focused minutes on your weakest skill beats an hour "
        "of comfortable repetition. That's why deliberate practice works.")
VIDEO = CLIP + " Welcome back to the channel. Today we talk about sleep and memory and how NASA studies it."


class OfflineTests(unittest.TestCase):
    def test_titles_from_clip_and_cleaned(self):
        m = generate_offline(CLIP, VIDEO)
        self.assertTrue(1 <= len(m["titles"]) <= 3)
        self.assertFalse(any(t.lower().startswith(("so ", "and ", "but ")) for t in m["titles"]))
        self.assertTrue(all(len(t) <= 71 for t in m["titles"]))
        # extracted, not invented: every title's words come from the clip
        clip_words = set(w.strip(".,?!").lower() for w in CLIP.split())
        for t in m["titles"]:
            words = [w.strip(".,?!…").lower() for w in t.split()]
            self.assertTrue(all(w in clip_words for w in words if w), t)

    def test_question_preferred_as_title(self):
        self.assertTrue(generate_offline(CLIP, VIDEO)["titles"][0].endswith("?"))

    def test_description_capitalised_and_bounded(self):
        d = generate_offline(CLIP, VIDEO)["description"]
        self.assertTrue(d[:1].isupper())
        self.assertLessEqual(len(d), 221)

    def test_hashtags_shape(self):
        tags = generate_offline(CLIP, VIDEO)["hashtags"]
        self.assertLessEqual(len(tags), 5)
        for t in tags:
            self.assertRegex(t, r"^#[A-Za-z0-9]{2,24}$")

    def test_keywords_do_not_cross_sentences(self):
        kws = keywords("I love space. Travel is fun. Space travel is hard. Space travel matters.", "")
        self.assertNotIn("space travel is", kws)
        self.assertIn("space travel", kws)

    def test_helpers(self):
        self.assertEqual(hashtag("earth's surface"), "#EarthSurface")
        self.assertEqual(hashtag("12345"), "")
        # leading connectors ("So,", "and", "then") are all stripped
        self.assertEqual(clean_title("So, and then we went home."), "We went home")


class AIGuardTests(unittest.TestCase):
    TRANSCRIPT = "I spent 355 days on the station and I meditate every day"

    def test_invented_numbers_dropped(self):
        out = clean_ai_output({"titles": ["355 days in space", "My 2 years in orbit"], "description": "He spent 500 days up there.",
                               "hashtags": ["#Space"]}, self.TRANSCRIPT)
        self.assertEqual(out["titles"], ["355 days in space"])
        self.assertEqual(out["description"], "")

    def test_bad_types_and_duplicates(self):
        out = clean_ai_output({"titles": [None, 5, "Same", "same"], "description": 42, "hashtags": ["mental health", "#ok!", 7]}, self.TRANSCRIPT)
        self.assertEqual(out["titles"], ["Same"])
        self.assertEqual(out["description"], "")
        self.assertEqual(out["hashtags"], ["#MentalHealth", "#ok"])

    def test_empty(self):
        self.assertEqual(clean_ai_output({}, self.TRANSCRIPT), {"titles": [], "description": "", "hashtags": []})


if __name__ == "__main__":
    unittest.main()
