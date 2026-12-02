"""Phase 4 pause/filler removal tests (no video needed)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.video.tighten import TightenOptions, TimeMap, plan_cuts, remap_path, remap_words  # noqa: E402


def w(word, a, b):
    return {"word": " " + word, "start": a, "end": b}


# 10.0-20.0 clip: speech, a 2 s pause, speech, a filler, speech
WORDS = [w("Hello", 10.2, 10.6), w("there.", 10.6, 11.0),          # gap 11.0 -> 13.0
         w("This", 13.0, 13.3), w("um", 13.4, 13.7), w("works.", 13.8, 14.3),
         w("Done.", 14.4, 14.8)]


class PlanTests(unittest.TestCase):
    def test_inactive_keeps_everything(self):
        keep, st = plan_cuts(WORDS, 10, 20, TightenOptions())
        self.assertEqual(keep, [(0.0, 10.0)])
        self.assertEqual(st["removed_seconds"], 0.0)

    def test_pauses_removed_with_padding(self):
        o = TightenOptions(remove_pauses=True, max_pause=0.6, keep_pad=0.15)
        keep, st = plan_cuts(WORDS, 10, 20, o)
        self.assertGreater(st["removed_seconds"], 6)          # 2 s gap + ~5 s trailing silence
        tm = TimeMap(keep)
        # every word survives and keeps its length
        for x in WORDS:
            self.assertIsNotNone(tm.map((x["start"] + x["end"]) / 2 - 10))
        # remaining gap between "there." and "This" is 2 x pad
        gap = tm.map(13.0 - 10) - tm.map(11.0 - 10)
        self.assertAlmostEqual(gap, 0.30, delta=0.02)

    def test_short_pauses_untouched(self):
        keep, st = plan_cuts(WORDS, 10, 20, TightenOptions(remove_pauses=True, max_pause=3.0))
        self.assertEqual(st["removed_pauses"], 1)             # only the long trailing silence (> 3 s)

    def test_noisy_gap_is_kept(self):
        env = {"hop": 0.25, "db": [-20.0] * 200}              # loud everywhere = gap isn't silent
        keep, st = plan_cuts(WORDS, 10, 20, TightenOptions(remove_pauses=True, max_pause=0.6), envelope=env)
        self.assertEqual(st["removed_pauses"], 0)
        self.assertGreaterEqual(st["kept_noisy_gaps"], 1)

    def test_quiet_gap_is_cut(self):
        db = [-20.0] * 200
        for i in range(int(11.2 / 0.25), int(12.8 / 0.25)):
            db[i] = -60.0                                     # real silence inside the gap
        for i in range(int(15.0 / 0.25), 80):
            db[i] = -60.0
        keep, st = plan_cuts(WORDS, 10, 20, TightenOptions(remove_pauses=True, max_pause=0.6), envelope={"hop": 0.25, "db": db})
        self.assertGreaterEqual(st["removed_pauses"], 1)

    def test_fillers_removed_and_dropped_from_captions(self):
        keep, st = plan_cuts(WORDS, 10, 20, TightenOptions(remove_fillers=True))
        self.assertEqual(st["removed_fillers"], 1)
        out = remap_words(WORDS, 10, TimeMap(keep))
        self.assertNotIn("um", [x["word"].strip() for x in out])
        self.assertEqual(len(out), len(WORDS) - 1)


class TimeMapTests(unittest.TestCase):
    def test_mapping(self):
        tm = TimeMap([(0.0, 2.0), (5.0, 6.0)])
        self.assertEqual(tm.duration, 3.0)
        self.assertEqual(tm.map(1.0), 1.0)
        self.assertEqual(tm.map(5.5), 2.5)
        self.assertIsNone(tm.map(3.0))
        self.assertEqual(tm.map_clamped(3.0), 2.0)

    def test_words_and_path_retimed_monotonic(self):
        o = TightenOptions(remove_pauses=True, max_pause=0.6)
        keep, _ = plan_cuts(WORDS, 10, 20, o)
        tm = TimeMap(keep)
        out = remap_words(WORDS, 10, tm)
        starts = [x["start"] for x in out]
        self.assertEqual(starts, sorted(starts))
        self.assertTrue(all(0 <= x["start"] < x["end"] <= tm.duration + 1e-6 for x in out))
        path = remap_path([(t / 4, 0.5) for t in range(40)], tm)
        self.assertTrue(all(0 <= t <= tm.duration + 1e-6 for t, _x in path))


if __name__ == "__main__":
    unittest.main()
