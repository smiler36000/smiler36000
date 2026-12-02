"""Phase 2 reframing logic tests (synthetic detections, no video needed)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.vision.reframe import (  # noqa: E402
    MAX_PAN_PER_SECOND,
    SAMPLE_FPS,
    Face,
    ReframeAnalysis,
    crop_path,
    from_cache,
    to_cache,
    two_person_positions,
)

CROP = 0.316  # 9:16 crop of a 16:9 source


def analysis(xs, cuts=(), two=False):
    """xs: face centre per sample (None = no face)."""
    a = ReframeAnalysis(duration=len(xs) / SAMPLE_FPS, src_width=1920, src_height=1080, scene_starts=[0.0, *cuts])
    for i, x in enumerate(xs):
        a.times.append(i / SAMPLE_FPS)
        if two:
            a.faces.append([Face(0.25, 0.4, 0.1, 0.9), Face(0.75, 0.4, 0.1, 0.9)])
        else:
            a.faces.append([] if x is None else [Face(x, 0.4, 0.1, 0.9)])
    return a


class CropPathTests(unittest.TestCase):
    def test_no_faces_is_centre(self):
        path = crop_path(analysis([None] * 20), CROP)
        self.assertTrue(all(abs(x - 0.5) < 1e-9 for _t, x in path))

    def test_still_subject_gives_fixed_crop(self):
        path = crop_path(analysis([0.30, 0.31, 0.30, 0.32, 0.31] * 4), CROP)
        self.assertEqual(len({round(x, 6) for _t, x in path}), 1)
        self.assertAlmostEqual(path[0][1], 0.31, delta=0.02)

    def test_moving_subject_is_speed_limited_and_clamped(self):
        xs = [0.2] * 8 + [0.9] * 20          # subject jumps right
        path = crop_path(analysis(xs), CROP)
        step = MAX_PAN_PER_SECOND / SAMPLE_FPS + 1e-9
        for (_t0, a), (_t1, b) in zip(path, path[1:]):
            self.assertLessEqual(abs(b - a), step)
        self.assertTrue(all(CROP / 2 - 1e-9 <= x <= 1 - CROP / 2 + 1e-9 for _t, x in path))
        self.assertGreater(path[-1][1], 0.75)

    def test_scene_cut_resets_without_panning(self):
        xs = [0.2] * 12 + [0.8] * 12
        path = crop_path(analysis(xs, cuts=(3.0,)), CROP)
        before = [x for t, x in path if t < 3.0]
        after = [x for t, x in path if t >= 3.0]
        self.assertAlmostEqual(before[-1], 0.2, delta=0.02)
        self.assertAlmostEqual(after[0], 0.8, delta=0.02)   # jumps at the cut, no slow pan

    def test_gaps_filled_with_last_known(self):
        path = crop_path(analysis([0.3, None, None, 0.3, 0.3, None] * 3), CROP)
        self.assertTrue(all(abs(x - 0.3) < 0.03 for _t, x in path))

    def test_no_crop_needed(self):
        self.assertEqual(crop_path(analysis([0.2] * 5), 1.0), [(0.0, 0.5)])


class TwoPersonTests(unittest.TestCase):
    def test_two_people_detected(self):
        pos = two_person_positions(analysis([0] * 12, two=True))
        self.assertIsNotNone(pos)
        self.assertAlmostEqual(pos[0], 0.25, delta=0.01)
        self.assertAlmostEqual(pos[1], 0.75, delta=0.01)

    def test_single_person_not_split(self):
        self.assertIsNone(two_person_positions(analysis([0.5] * 12)))


class CacheTests(unittest.TestCase):
    def test_round_trip(self):
        a = analysis([0.3, None, 0.4], cuts=(0.5,))
        b = from_cache(to_cache(a))
        self.assertEqual(b.times, a.times)
        self.assertEqual(b.scene_starts, a.scene_starts)
        self.assertEqual([len(f) for f in b.faces], [len(f) for f in a.faces])


if __name__ == "__main__":
    unittest.main()
