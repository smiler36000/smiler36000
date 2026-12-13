"""Backend support for the redesigned UI: clip categories and caption fonts."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.ai.categories import categorise  # noqa: E402
from app.services.fonts import caption_family  # noqa: E402
from app.services.video.subtitles import FONTS, CaptionOptions, build_ass  # noqa: E402


class CategoryTests(unittest.TestCase):
    def test_each_category(self):
        self.assertIn("funny", categorise("haha hahaha (laughs) that was hilarious, just kidding"))
        self.assertIn("educational", categorise("Here's how to do it. The key is practice, for example step one."))
        self.assertIn("emotional", categorise("I cried when my dad passed away. I miss him and I'm grateful."))
        self.assertIn("storytelling", categorise("One day, years ago, when I was a kid, it happened. Then suddenly."))

    def test_plain_text_has_none(self):
        self.assertEqual(categorise("The weather is mild with some clouds and light wind."), [])
        self.assertEqual(categorise(""), [])

    def test_long_clips_normalised(self):
        filler = " ".join(["word"] * 900)
        self.assertEqual(categorise(filler + " then then then"), [])


class FontTests(unittest.TestCase):
    def test_font_used_and_validated(self):
        words = [{"word": "Hi", "start": 0, "end": 0.5}]
        ass = build_ass(0, 1, 720, 1280, words=words, options={"style": "clean", "font": "Impact"})
        # Windows writes "Impact"; Linux writes its free stand-in ("Anton")
        self.assertIn(f"Style: Caption,{caption_family('Impact')},", ass)
        self.assertIsNone(CaptionOptions.from_dict({"font": "../../evil"}).font)
        self.assertIsNone(CaptionOptions.from_dict({}).font)
        self.assertIn(f"Style: Caption,{caption_family('Arial Black')},",
                      build_ass(0, 1, 720, 1280, words=words, options={"style": "bold"}))
        self.assertIn("Arial" if os.name == "nt" else "Anton", FONTS)


if __name__ == "__main__":
    unittest.main()
