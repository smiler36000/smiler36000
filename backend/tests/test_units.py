"""Unit tests (standard library only, no server or network needed).

Run from the backend folder:
    .\\venv\\Scripts\\python.exe -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.sources.youtube import YouTubeLinkError, parse_youtube_url  # noqa: E402
from app.services.ai.clip_detection import detect_clips, text_for_range  # noqa: E402

VID = "dQw4w9WgXcQ"


class YouTubeLinkTests(unittest.TestCase):
    def test_accepted_forms(self):
        for url in [
            f"https://www.youtube.com/watch?v={VID}",
            f"https://youtube.com/watch?v={VID}&t=42s",
            f"youtube.com/watch?v={VID}",
            f"https://m.youtube.com/watch?v={VID}",
            f"https://youtu.be/{VID}",
            f"https://youtu.be/{VID}?si=abc",
            f"https://www.youtube.com/shorts/{VID}",
            f"https://www.youtube.com/live/{VID}",
            f"https://www.youtube.com/embed/{VID}",
        ]:
            with self.subTest(url=url):
                r = parse_youtube_url(url)
                self.assertEqual(r["video_id"], VID)
                self.assertEqual(r["canonical_url"], f"https://www.youtube.com/watch?v={VID}")

    def test_playlist_param_is_ignored_but_flagged(self):
        r = parse_youtube_url(f"https://www.youtube.com/watch?v={VID}&list=PL123")
        self.assertEqual(r["video_id"], VID)
        self.assertTrue(r["playlist_ignored"])

    def test_rejected_forms(self):
        for url, fragment in [
            ("", "Paste"),
            ("https://www.youtube.com/playlist?list=PL123", "playlist"),
            ("https://www.youtube.com/@somechannel", "channel"),
            ("https://www.youtube.com/channel/UC123", "channel"),
            ("https://www.youtube.com/", "channel"),
            ("https://vimeo.com/12345", "isn't a YouTube link"),
            ("https://evil.example/watch?v=" + VID, "isn't a YouTube link"),
            ("https://www.youtube.com/watch?v=short", "valid video ID"),
            ("https://www.youtube.com/watch", "valid video ID"),
            ("ftp://youtube.com/watch?v=" + VID, "http"),
        ]:
            with self.subTest(url=url):
                with self.assertRaises(YouTubeLinkError) as ctx:
                    parse_youtube_url(url)
                self.assertIn(fragment, str(ctx.exception))


class TranscriptTextTests(unittest.TestCase):
    words = [{"word": w, "start": i * 1.0, "end": i * 1.0 + 0.8} for i, w in
             enumerate([" One", " two", " three", " four", " five."])]
    segments = [{"start": 0.0, "end": 4.8, "text": "One two three four five."}]

    def test_word_level_range(self):
        # Trimmed to 1.0-3.0 s: only "two three" (midpoints 1.4, 2.4) are inside
        self.assertEqual(text_for_range(self.segments, 1.0, 3.0, words=self.words), "two three")

    def test_segment_fallback_without_words(self):
        self.assertEqual(text_for_range(self.segments, 1.0, 3.0), "One two three four five.")


class DetectionExcludeTests(unittest.TestCase):
    segs = [{"start": i * 4.0, "end": i * 4.0 + 3.8, "text": f"Sentence number {i}."} for i in range(50)]

    def test_new_clips_avoid_kept_ranges(self):
        kept = [(52.0, 84.0)]
        clips = detect_clips(self.segs, exclude=kept)
        self.assertTrue(clips)
        for c in clips:
            overlap = min(c["end_time"], 84.0) - max(c["start_time"], 52.0)
            self.assertLessEqual(max(0.0, overlap) / min(c["duration"], 32.0), 0.3)

    def test_limit(self):
        self.assertEqual(detect_clips(self.segs, limit=0), [])
        self.assertLessEqual(len(detect_clips(self.segs, limit=2)), 2)


if __name__ == "__main__":
    unittest.main()
