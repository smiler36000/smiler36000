"""Phase 1 caption engine tests (no server needed)."""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.video.subtitles import (  # noqa: E402
    CAPTION_STYLES,
    CaptionOptions,
    build_ass,
    build_events,
    caption_cues,
    chunk_words,
    to_srt,
    to_vtt,
)

WORDS = [
    {"word": w, "start": 10 + i * 0.4, "end": 10 + i * 0.4 + 0.35}
    for i, w in enumerate("Today we share the 3 biggest mistakes. Never repeat them".split())
]


class OptionsTests(unittest.TestCase):
    def test_invalid_values_fall_back(self):
        o = CaptionOptions.from_dict({"style": "nope", "position": "side", "size": "huge",
                                      "text_color": "red", "accent_color": "#12345G", "words_per_line": 99, "junk": 1})
        self.assertEqual((o.style, o.position, o.size), ("clean", "bottom", "medium"))
        self.assertEqual(o.text_color, "#FFFFFF")
        self.assertEqual(o.accent_color, "#FFD400")
        self.assertEqual(o.words_per_line, 8)


class StyleTests(unittest.TestCase):
    def test_every_style_renders_events(self):
        for style in CAPTION_STYLES:
            with self.subTest(style=style):
                ass = build_ass(10, 15, 1080, 1920, words=WORDS, options={"style": style})
                self.assertIsNotNone(ass)
                self.assertIn("Dialogue:", ass)
                self.assertIn("PlayResX: 1080", ass)

    def test_highlight_one_event_per_word(self):
        events = build_events(WORDS, 10, CaptionOptions.from_dict({"style": "highlight"}))
        self.assertEqual(len(events), len(WORDS))
        # exactly one coloured word in each event
        for _a, _b, text in events:
            self.assertEqual(text.count("{\\c&H"), 2)  # switch to accent, switch back

    def test_pop_has_animation(self):
        events = build_events(WORDS, 10, CaptionOptions.from_dict({"style": "pop"}))
        self.assertTrue(all("\\t(" in t for _a, _b, t in events))

    def test_bold_is_uppercase(self):
        events = build_events(WORDS, 10, CaptionOptions.from_dict({"style": "bold", "highlight_keywords": False}))
        self.assertTrue(all(re.sub(r"\{[^}]*\}", "", t).isupper() for _a, _b, t in events))

    def test_keywords_coloured(self):
        on = " ".join(t for *_x, t in build_events(WORDS, 10, CaptionOptions.from_dict({"style": "clean"})))
        off = " ".join(t for *_x, t in build_events(WORDS, 10, CaptionOptions.from_dict({"style": "clean", "highlight_keywords": False})))
        self.assertIn("{\\c", on)       # "3", "biggest", "Never" are keywords
        self.assertNotIn("{\\c", off)

    def test_times_relative_and_in_range(self):
        events = build_events(WORDS, 10, CaptionOptions())
        self.assertAlmostEqual(events[0][0], 0.0, places=2)
        self.assertTrue(all(0 <= a < b <= 5 for a, b, _t in events))

    def test_no_speech_returns_none(self):
        self.assertIsNone(build_ass(100, 110, 1080, 1920, words=WORDS))

    def test_braces_cannot_inject_ass_tags(self):
        evil = [{"word": "{\\fs200}hi", "start": 0, "end": 0.5}]
        ass = build_ass(0, 1, 1080, 1920, words=evil, options={"highlight_keywords": False})
        self.assertNotIn("{\\fs200}", ass)


class ChunkAndFileTests(unittest.TestCase):
    def test_chunks_break_at_sentence_end(self):
        """A caption never continues past the end of a sentence (it may also
        break earlier, e.g. at the 2.5 s maximum on screen)."""
        for chunk in chunk_words(WORDS, 10):
            self.assertFalse(any(w["word"].endswith(".") for w in chunk[:-1]), [w["word"] for w in chunk])
        self.assertTrue(any(c[-1]["word"] == "mistakes." for c in chunk_words(WORDS, 10)))

    def test_word_cut_by_trim_is_excluded(self):
        cues = caption_cues(WORDS, 10.2, 11.0)  # first word's midpoint (10.175) is before 10.2
        self.assertFalse(cues[0][2].startswith("Today"))

    def test_srt_and_vtt(self):
        cues = caption_cues(WORDS, 10, 15)
        srt, vtt = to_srt(cues), to_vtt(cues)
        self.assertTrue(srt.startswith("1\n00:00:00,000 --> "))
        self.assertTrue(vtt.startswith("WEBVTT\n\n00:00:00.000 --> "))
        self.assertEqual(srt.count(" --> "), len(cues))


if __name__ == "__main__":
    unittest.main()
