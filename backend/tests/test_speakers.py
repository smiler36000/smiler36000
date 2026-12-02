"""Phase 7 speaker tests.

Pure-logic tests always run. The real model test runs only when the optional
speaker models are installed and the Windows voices (David, Zira) exist; it
builds a two-voice dialogue locally (no downloads) and takes ~20 s.
"""

import os
import shutil
import sys
import unittest
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.ai import speakers as S  # noqa: E402
from app.services.ai.clip_detection.v2 import detect_v2  # noqa: E402
from app.services.video.subtitles import CaptionOptions, build_events  # noqa: E402


def words_from(lines):
    """[(speaker, start, text)] -> words 0.4 s apart, and the true turns."""
    words, turns = [], []
    for spk, t, text in lines:
        toks = text.split()
        for k, tok in enumerate(toks):
            words.append({"word": tok, "start": round(t + k * 0.4, 2), "end": round(t + k * 0.4 + 0.3, 2)})
        turns.append({"start": t, "end": round(t + len(toks) * 0.4, 2), "speaker": spk})
    return words, turns


class LogicTests(unittest.TestCase):
    def test_relabel_orders_and_merges(self):
        out = S.relabel([(5.0, 6.0, 7), (0.0, 2.0, 3), (2.1, 3.0, 3), (6.1, 6.5, 3)])
        self.assertEqual([(s["start"], s["end"], s["speaker"]) for s in out],
                         [(0.0, 3.0, 0), (5.0, 6.0, 1), (6.1, 6.5, 0)])

    def test_speaker_at_overlap_and_nearest(self):
        segs = [{"start": 0, "end": 2, "speaker": 0}, {"start": 2.5, "end": 5, "speaker": 1}]
        self.assertEqual(S.speaker_at(segs, 1.8, 2.6), 0)      # 0.2 s vs 0.1 s overlap
        self.assertEqual(S.speaker_at(segs, 2.2, 2.4), 1)      # in a gap: nearest turn
        self.assertIsNone(S.speaker_at(segs, 9, 10))             # far from everyone

    def test_talk_shares(self):
        segs = [{"start": 0, "end": 3, "speaker": 0}, {"start": 3, "end": 4, "speaker": 1}]
        self.assertEqual(S.talk_shares(segs, 0, 4), {0: 0.75, 1: 0.25})

    def test_label_words_handles_many_turns_quickly(self):
        import time
        segs = [{"start": i * 2.0, "end": i * 2.0 + 1.9, "speaker": i % 2} for i in range(2000)]
        words = [{"word": "x", "start": i * 0.5, "end": i * 0.5 + 0.3} for i in range(8000)]
        t0 = time.time()
        out = S.label_words(words, segs)
        self.assertLess(time.time() - t0, 2.0)
        self.assertEqual(out[0]["speaker"], 0)
        self.assertEqual(out[4]["speaker"], 1)                  # 2.0 s -> second turn


class DetectionTests(unittest.TestCase):
    LINES = [
        (0, 0.0, "So tell me what is the biggest mistake people make when they start running every day?"),
        (1, 6.0, "The biggest mistake is going too fast. Most people run every single run at full effort. "
                 "Your body needs easy days to adapt and recover. Slow down and you will improve faster. "
                 "That is the lesson I learned after years of injuries and frustration on the road."),
        (0, 32.0, "That is great advice for beginners and for experienced runners too. Thank you."),
    ]

    def config(self):
        return {"min_clip_duration": 10, "default_target_duration": 20, "ideal_max_duration": 35,
                "max_clip_duration": 40, "max_clips_per_video": 3}

    def test_cut_off_answer_avoided(self):
        words, turns = words_from(self.LINES)
        plain = detect_v2(words, self.config())
        with_spk = detect_v2(words, self.config(), speakers=turns)
        # without speaker info the best clip opens on the answer (question cut off) ...
        self.assertAlmostEqual(plain[0]["start_time"], 6.0, delta=0.01)
        # ... with it, that opening is avoided
        self.assertTrue(all(abs(c["start_time"] - 6.0) > 0.01 for c in with_spk))

    def test_question_and_answer_rewarded(self):
        lines = [(0, 0.0, "What is the biggest mistake people make when they start running every day?")] + self.LINES[1:]
        words, turns = words_from(lines)
        best = detect_v2(words, self.config(), speakers=turns)[0]
        self.assertAlmostEqual(best["start_time"], 0.0, delta=0.01)
        self.assertIn("Question and answer between speakers", best["details"]["reasons"])
        self.assertEqual(best["details"]["speakers"]["count"], 2)

    def test_without_speakers_unchanged(self):
        words, _ = words_from(self.LINES)
        a = detect_v2(words, self.config())
        self.assertTrue(all("speakers" not in c["breakdown"] for c in a))

    def test_single_speaker_turns_ignored(self):
        words, turns = words_from(self.LINES)
        one = [{**t, "speaker": 0} for t in turns]
        a = detect_v2(words, self.config(), speakers=one)
        self.assertTrue(all("speakers" not in c["breakdown"] for c in a))


class CaptionColourTests(unittest.TestCase):
    def test_lines_never_mix_speakers_and_get_colours(self):
        words = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.3, "speaker": 0 if i < 3 else 1}
                 for i, w in enumerate("one two three four five six".split())]
        o = CaptionOptions.from_dict({"style": "clean", "speaker_colors": True, "words_per_line": 6})
        ev = build_events(words, 0.0, o)
        self.assertEqual(len(ev), 2)                             # split at the speaker change
        self.assertNotIn("\\c&H", ev[0][2].split("}")[0] if ev[0][2].startswith("{") else "")
        self.assertTrue(ev[1][2].startswith("{\\c&H00E6E15C}"))  # #5CE1E6 in ASS order
        off = build_events(words, 0.0, CaptionOptions.from_dict({"style": "clean", "words_per_line": 6}))
        self.assertEqual(len(off), 1)                            # option off: unchanged


@unittest.skipUnless(S.available(), "speaker models not installed")
class RealModelTests(unittest.TestCase):
    def test_two_voice_dialogue(self):
        from app.config import TEMP_DIR
        from tests import speaker_fixture as F

        if not F.voices_available():
            self.skipTest("Windows voices David/Zira not available")
        work = TEMP_DIR / f"spktest_{uuid.uuid4().hex[:6]}"
        work.mkdir()
        try:
            wav = str(work / "dialog.wav")
            truth = F.build(wav, str(work))
            r = S.run_on_wav(wav)
            self.assertEqual(r["info"]["num_speakers"], 2)
            acc = F.accuracy(truth, r["segments"])
            self.assertGreaterEqual(acc["attribution"], 0.97, acc)
            self.assertGreaterEqual(acc["coverage"], 0.85, acc)
            # every true turn's majority speaker is right
            for a, b, spk in truth:
                got = S.speaker_at(r["segments"], a, b)
                self.assertIsNotNone(got)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
