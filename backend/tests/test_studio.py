"""Creator Studio tests: analysis, thumbnails, new caption styles, package helpers.
No server needed; thumbnails render from a synthetic frame in a temp folder."""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.studio import analysis, package as pk, thumbnails as th  # noqa: E402
from app.services.video.subtitles import CaptionOptions, build_ass, build_events  # noqa: E402

CLIP = ("So the biggest mistake founders make is building before talking to users. "
        "You should talk to twenty users before you write any code. "
        "Most startups fail because nobody wants the product, not because the code is bad. "
        "Talking to users is cheap, writing code is expensive.")
VIDEO = CLIP + " Later we discuss fundraising, hiring and product market fit for early startups."


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.r = analysis.analyse(CLIP, VIDEO, {"url": "https://www.youtube.com/watch?v=abc", "title": "Talk"})

    def test_shape(self):
        for k in ("analysis", "titles_shorts", "titles_long", "thumbnail_texts", "description",
                  "tags", "hashtags", "search_phrases"):
            self.assertIn(k, self.r)
        a = self.r["analysis"]
        for k in ("main_topic", "key_message", "best_hook", "keywords", "suggested_audience"):
            self.assertIn(k, a)

    def test_title_limits(self):
        self.assertTrue(self.r["titles_shorts"])
        for t in self.r["titles_shorts"]:
            self.assertLessEqual(len(t), analysis.SHORTS_TITLE_MAX)
        for t in self.r["titles_long"]:
            self.assertLessEqual(len(t), analysis.LONG_TITLE_MAX)

    def test_nothing_invented(self):
        low = CLIP.lower()
        # Thumbnail text and search phrases are words actually spoken
        for t in self.r["thumbnail_texts"]:
            self.assertIn(t.lower(), low, t)
        for s in self.r["search_phrases"]:
            for w in s.split():
                self.assertIn(w.lower(), low, s)
        # Hook is a sentence from the clip
        hook = self.r["analysis"]["best_hook"].lower().rstrip(".")
        self.assertIn(hook[5:40], low)

    def test_description_has_credit_and_placeholder_no_fake_links(self):
        d = self.r["description"]
        self.assertIn("https://www.youtube.com/watch?v=abc", d)
        self.assertIn("[Add your links here]", d)
        urls = re.findall(r"https?://\S+", d)
        self.assertEqual(urls, ["https://www.youtube.com/watch?v=abc"])

    def test_no_source_no_credit(self):
        r = analysis.analyse(CLIP, VIDEO)
        self.assertNotIn("http", r["description"])

    def test_boilerplate_never_a_title(self):
        t = "Hey guys welcome back. " + CLIP + " Thanks for watching and see you in the next video."
        r = analysis.analyse(t, t)
        for title in r["titles_shorts"] + r["titles_long"] + [r["analysis"]["best_hook"]]:
            self.assertNotRegex(title.lower(), r"thanks for watching|welcome back")

    def test_tags_and_hashtags(self):
        self.assertLessEqual(sum(len(t) + 1 for t in self.r["tags"]), analysis.TAGS_CHAR_LIMIT)
        self.assertLessEqual(len(self.r["hashtags"]), 5)
        for h in self.r["hashtags"]:
            self.assertTrue(re.fullmatch(r"#\w+", h), h)


class PackageHelperTests(unittest.TestCase):
    def test_clean_tags(self):
        tags = pk.clean_tags(["startups", "Startups", "a,b", "", "x" * 600])
        self.assertEqual(tags[:2], ["startups", "a b"])
        self.assertLessEqual(sum(len(t) + 1 for t in tags), pk.TAGS_MAX_CHARS)

    def test_clean_hashtags(self):
        self.assertEqual(pk.clean_hashtags(["#AI", "ai", "machine learning", "#"]), ["#AI", "#machinelearning"])

    def test_presets(self):
        self.assertEqual(pk.PRESETS["shorts"]["size"], (1080, 1920))
        self.assertEqual(pk.PRESETS["standard"]["size"], (1920, 1080))
        self.assertEqual(pk.PRESETS["square"]["size"], (1080, 1080))

    def test_checklist_is_honest(self):
        txt = pk._checklist("shorts", {"video.mp4": 1}, 30.0, ["note"])
        self.assertIn("did NOT upload", txt)
        self.assertIn("- note", txt)


class ThumbnailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PIL import Image, ImageDraw
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patch = mock.patch.object(th, "STUDIO_DIR", Path(cls.tmp.name))
        cls.patch2 = mock.patch.object(th, "UPLOADS_DIR", Path(cls.tmp.name) / "uploads")
        cls.patch.start()
        cls.patch2.start()
        d = th.clip_dir(1)
        d.mkdir(parents=True)
        img = Image.new("RGB", (1280, 720), (40, 90, 160))
        ImageDraw.Draw(img).rectangle((500, 200, 780, 520), fill=(230, 180, 140))
        img.save(d / "frame_100.jpg")

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        cls.patch2.stop()
        cls.tmp.cleanup()

    def test_all_styles_render_1280x720(self):
        for style in th.STYLES:
            spec = th.style_spec(style, "frame_100.jpg", 1.0, "TALK TO USERS", [], "Startups", (1280, 720))
            img, _w = th.render(spec, 1)
            self.assertEqual(img.size, (1280, 720), style)
            for fmt in ("jpg", "png"):
                data, mime = th.encode(img, fmt)
                self.assertGreater(len(data), 1000)
                self.assertIn(fmt.replace("jpg", "jpeg"), mime)

    def test_reaction_with_face_adds_ring_and_arrow(self):
        face = [{"x": 0.5, "y": 0.5, "w": 0.2, "h": 0.4, "score": 0.9}]
        spec = th.style_spec("reaction", "frame_100.jpg", 1.0, "WOW", face, "", (1280, 720))
        kinds = [l["type"] for l in spec["layers"]]
        self.assertIn("ellipse", kinds)
        self.assertIn("arrow", kinds)
        img, _w = th.render(spec, 1)
        self.assertEqual(img.size, (1280, 720))

    def test_reaction_without_face_has_no_fake_ring(self):
        spec = th.style_spec("reaction", "frame_100.jpg", 1.0, "WOW", [], "", (1280, 720))
        self.assertNotIn("ellipse", [l["type"] for l in spec["layers"]])

    def test_readability_warning(self):
        spec = th.style_spec("clean", "frame_100.jpg", 1.0, "one two three four five six seven eight nine ten eleven",
                             [], "", (1280, 720))
        spec["layers"][-1]["size"] = 30
        _img, warnings = th.render(spec, 1)
        self.assertTrue(warnings)

    def test_upload_roundtrip_and_validation(self):
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGBA", (200, 100), (255, 0, 0, 128)).save(buf, "PNG")
        uid = th.save_upload(buf.getvalue())
        self.assertTrue(th.upload_path(uid).is_file())
        spec = th.style_spec("clean", "frame_100.jpg", 1.0, "HI", [], "", (1280, 720))
        spec["layers"].append({"type": "image", "upload": uid, "x": 0.7, "y": 0.1, "w": 0.2})
        img, warnings = th.render(spec, 1)
        self.assertEqual(warnings, [])
        with self.assertRaises(th.ThumbnailError):
            th.save_upload(b"not an image")
        with self.assertRaises(th.ThumbnailError):
            th.upload_path("../../etc")

    def test_frame_path_rejects_traversal(self):
        with self.assertRaises(th.ThumbnailError):
            th.frame_path(1, "../secret.jpg")

    def test_thumbnail_under_2mb(self):
        spec = th.style_spec("bold", "frame_100.jpg", 1.0, "TALK", [], "", (1280, 720))
        data, mime, _w = pk.thumbnail_bytes(spec, 1, "jpg")
        self.assertLessEqual(len(data), pk.THUMB_MAX_BYTES)
        self.assertEqual(mime, "image/jpeg")


WORDS = [{"word": "Hello", "start": 0.0, "end": 0.4}, {"word": "there", "start": 0.5, "end": 0.9},
         {"word": "friend", "start": 1.0, "end": 1.6}]


class NewCaptionStyleTests(unittest.TestCase):
    def test_karaoke_timing_tags(self):
        ev = build_events(WORDS, 0.0, CaptionOptions.from_dict({"style": "karaoke"}))
        self.assertEqual(len(ev), 1)
        text = ev[0][2]
        self.assertEqual(re.findall(r"\\kf(\d+)", text), ["50", "50", "60"])
        self.assertNotIn("\\\\", text)

    def test_podcast_box(self):
        ass = build_ass(0, 2, 1080, 1920, words=WORDS, segments=None,
                        options=CaptionOptions.from_dict({"style": "podcast"}))
        style = [l for l in ass.splitlines() if l.startswith("Style:")][0].split(",")
        self.assertEqual(style[15], "3")   # BorderStyle 3 = opaque box

    def test_outline_and_box_options(self):
        o = CaptionOptions.from_dict({"style": "clean", "outline": "none", "box_background": True})
        ass = build_ass(0, 2, 1080, 1920, words=WORDS, segments=None, options=o)
        self.assertIn(",3,", [l for l in ass.splitlines() if l.startswith("Style:")][0])
        bad = CaptionOptions.from_dict({"outline": "huge"})
        self.assertEqual(bad.outline, "auto")


if __name__ == "__main__":
    unittest.main()
