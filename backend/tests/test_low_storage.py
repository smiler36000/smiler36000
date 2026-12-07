"""Low-storage (audio-first) processing: unit tests without network.

Range merging, section lookup and local-time mapping, mode choice, the
streaming loudness pass and windowed transcription stitching.
"""

import os
import sys
import tempfile
import threading
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from app.services import media_source as ms  # noqa: E402
from app.services.ai.transcription import service as ts  # noqa: E402
from app.services.sources import url_jobs  # noqa: E402
from app.services.sources import youtube_download as yd  # noqa: E402


def write_wav(path, seconds, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * 16000)) / 16000.0
    a = (0.3 * np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(t / 3))) + 0.01 * rng.standard_normal(t.size)
    pcm = (np.clip(a, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm.tobytes())


class MergeRangeTests(unittest.TestCase):
    def test_pad_merge_and_clamp(self):
        self.assertEqual(ms.merge_ranges([(100, 140), (150, 190), (400, 430)], 500, pad=30, gap=20),
                         [(70, 220), (370, 460)])
        self.assertEqual(ms.merge_ranges([(5, 20)], 30, pad=30), [(0.0, 30)])
        self.assertEqual(ms.merge_ranges([], 100), [])


class SourceTests(unittest.TestCase):
    def test_local_time_mapping(self):
        src = ms.Source("x.mp4", offset=95.88, start=100.0, end=160.0, mode="audio_first")
        self.assertAlmostEqual(src.local(130.0), 34.12, places=2)
        self.assertEqual(src.local(10.0), 0.0)

    def test_full_mode_uses_storage_path(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            path = f.name
        try:
            video = SimpleNamespace(id=1, media_mode=None, storage_path=path, duration=300)
            src = ms.resolve(None, video, 10, 20)
            self.assertEqual((src.path, src.offset, src.mode), (path, 0.0, "full"))
        finally:
            os.remove(path)

    def test_audio_first_uses_covering_section(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            path = f.name
        try:
            video = SimpleNamespace(id=2, media_mode="audio_first", storage_path="a.m4a", duration=3600,
                                    source_url="https://www.youtube.com/watch?v=x")
            seg = SimpleNamespace(path=path, offset=595.9, start=600.0, end=700.0)
            with patch.object(ms, "covering", return_value=seg), patch.object(ms, "fetch_ranges") as fetch:
                src = ms.resolve(None, video, 620, 660)
            fetch.assert_not_called()
            self.assertEqual(src.mode, "audio_first")
            self.assertAlmostEqual(src.local(620), 24.1, places=2)
        finally:
            os.remove(path)

    def test_missing_section_is_fetched_then_resolved(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            path = f.name
        try:
            video = SimpleNamespace(id=3, media_mode="audio_first", storage_path="a.m4a", duration=3600,
                                    source_url="https://www.youtube.com/watch?v=x")
            seg = SimpleNamespace(path=path, offset=1000, start=1000, end=1100)
            with patch.object(ms, "covering", side_effect=[None, seg]), patch.object(ms, "fetch_ranges") as fetch:
                src = ms.resolve(None, video, 1030, 1060)
            fetch.assert_called_once()
            (_db, _v, ranges), _kw = fetch.call_args
            self.assertTrue(ranges[0][0] <= 1030 and ranges[0][1] >= 1060)
            self.assertEqual(src.path, path)
        finally:
            os.remove(path)

    def test_unfetchable_section_is_reported(self):
        video = SimpleNamespace(id=4, media_mode="audio_first", storage_path="a.m4a", duration=3600,
                                source_url="https://www.youtube.com/watch?v=x")
        with patch.object(ms, "covering", return_value=None), \
                patch.object(ms, "fetch_ranges", side_effect=yd.YouTubeRetrievalError("network")):
            with self.assertRaises(ms.MediaUnavailable):
                ms.resolve(None, video, 10, 20)


class ModeChoiceTests(unittest.TestCase):
    def _imp(self, mode="auto"):
        return SimpleNamespace(retrieval_mode=mode, url="https://www.youtube.com/watch?v=x")

    def test_explicit_modes(self):
        self.assertEqual(url_jobs.choose_mode(self._imp("full"), threading.Event()), "full")
        self.assertEqual(url_jobs.choose_mode(self._imp("audio_first"), threading.Event()), "audio_first")

    def test_auto_by_length_and_size(self):
        with patch.object(yd, "inspect", return_value={"duration": 300, "estimated_bytes": 40e6}):
            self.assertEqual(url_jobs.choose_mode(self._imp(), threading.Event()), "full")
        with patch.object(yd, "inspect", return_value={"duration": 3600, "estimated_bytes": 40e6}):
            self.assertEqual(url_jobs.choose_mode(self._imp(), threading.Event()), "audio_first")
        with patch.object(yd, "inspect", return_value={"duration": 300, "estimated_bytes": 400e6}):
            self.assertEqual(url_jobs.choose_mode(self._imp(), threading.Event()), "audio_first")

    def test_selectors(self):
        self.assertTrue(yd.audio_format_selector().startswith("ba"))
        self.assertIn("protocol=https", yd.section_format_selector())


class StreamingAudioTests(unittest.TestCase):
    def test_envelope_streaming_matches_in_memory(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.wav")
            write_wav(p, 130.3)
            whole = ts.audio_envelope(ts._load_wav_16k(p))
            self.assertEqual(ts.envelope_streaming(p), whole)
            self.assertAlmostEqual(ts.wav_seconds(p), 130.3, places=2)
            part = ts._load_wav_slice(p, 60.0, 10.0)
            self.assertEqual(len(part), 160000)
            self.assertTrue(np.allclose(part, ts._load_wav_16k(p)[960000:1120000]))


class _FakeModel:
    """Emits a 10-second segment every 10 s of the audio it's given."""

    def __init__(self):
        self.calls = []

    def transcribe(self, audio, **kw):
        n = len(audio) / 16000.0
        self.calls.append(n)
        segs = []
        t = 0.0
        while t + 10 <= n + 1e-6:
            words = [SimpleNamespace(word=" w", start=t + 1, end=t + 2)]
            segs.append(SimpleNamespace(start=t, end=t + 10, text=f"seg {t:.0f}", words=words))
            t += 10
        return iter(segs), SimpleNamespace(language="en", duration=n)


class ChunkedTranscriptionTests(unittest.TestCase):
    def test_windows_are_stitched_without_gaps_or_duplicates(self):
        fake = _FakeModel()
        with tempfile.TemporaryDirectory() as d, \
                patch.object(ts, "TEMP_AUDIO_DIR", __import__("pathlib").Path(d)), \
                patch.object(ts, "CHUNK_SECONDS", 100), patch.object(ts, "CHUNK_THRESHOLD_SECONDS", 150), \
                patch.object(ts, "extract_audio_wav", side_effect=lambda src, dst: write_wav(dst, 400)), \
                patch.object(ts.TranscriptionService, "_get_model", return_value=fake):
            out = ts.TranscriptionService("tiny").transcribe("ignored.m4a")
            self.assertEqual(os.listdir(d), [])            # temp WAV removed
        self.assertGreater(len(fake.calls), 1)             # really windowed
        self.assertTrue(all(c <= 100.01 for c in fake.calls))
        starts = [s["start"] for s in out["segments"]]
        self.assertEqual(starts, sorted(set(starts)))      # no duplicates, in order
        for a, b in zip(out["segments"], out["segments"][1:]):
            self.assertLessEqual(a["end"], b["start"] + 1e-6)
        self.assertGreaterEqual(out["segments"][-1]["end"], 390)
        self.assertEqual(len(out["audio_features"]["db"]), 1600)


if __name__ == "__main__":
    unittest.main()
