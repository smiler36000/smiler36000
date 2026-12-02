"""Phase 0 unit tests (no server needed).

Note: the cleanup test creates and removes a few dummy files in the real
ClipPilotData temp/uploads folders (only its own "test0000" names), but the
cleanup function it calls also removes real leftovers there. Don't run these
tests while an analysis or export is in progress.

    cd backend
    .\\venv\\Scripts\\python.exe -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config  # noqa: E402
from app.services import pipeline  # noqa: E402
from app.services.estimate import STARTING_RATES, model_downloaded  # noqa: E402
from app.services.video import service as vs  # noqa: E402


class SafeWriteTests(unittest.TestCase):
    def test_failed_render_leaves_no_file(self):
        """A render that fails must leave neither the final file nor a temp file."""
        with tempfile.TemporaryDirectory(dir=str(config.CLIPPILOT_STORAGE)) as d:
            final = os.path.join(d, "out_9x16.mp4")
            before = set(os.listdir(config.TEMP_DIR))
            with self.assertRaises(Exception):
                vs.render_clip(os.path.join(d, "missing.mp4"), 0, 5, final, work_dir=str(config.TEMP_DIR))
            self.assertFalse(os.path.exists(final))
            self.assertEqual(set(os.listdir(config.TEMP_DIR)), before)

    def test_temp_output_is_on_data_drive(self):
        tmp = vs._temp_output(r"X:\somewhere\clip_1_9x16.mp4")
        self.assertTrue(tmp.startswith(str(config.TEMP_DIR)))
        self.assertTrue(tmp.endswith(".mp4"))

    def test_startup_cleanup_only_touches_own_patterns(self):
        made = [
            config.TEMP_DIR / "audio_test0000.wav",
            config.TEMP_DIR / "render_test0000.mp4",
            config.TEMP_DIR / "subs_test0000.ass",
            config.UPLOADS_DIR / "test0000.part.mp4",
        ]
        keep = config.UPLOADS_DIR / "test0000_keep.mp4"
        for f in made + [keep]:
            f.write_bytes(b"x")
        try:
            removed = pipeline.clean_leftover_files()
            for f in made:
                self.assertFalse(f.exists(), f)
                self.assertIn(str(f), removed)
            self.assertTrue(keep.exists(), "a finished upload must never be removed")
        finally:
            for f in made + [keep]:
                if f.exists():
                    f.unlink()


class EstimateTests(unittest.TestCase):
    def test_starting_rates_ordered(self):
        self.assertLess(STARTING_RATES["tiny"], STARTING_RATES["base"])
        self.assertLess(STARTING_RATES["base"], STARTING_RATES["small"])

    def test_model_downloaded_check(self):
        self.assertIsInstance(model_downloaded("tiny"), bool)
        self.assertFalse(model_downloaded("does-not-exist"))


class PathsOnDataDriveTests(unittest.TestCase):
    def test_all_storage_on_same_drive_as_data(self):
        drive = Path(config.CLIPPILOT_STORAGE).drive.upper()
        for p in [config.TEMP_DIR, config.EXPORTS_DIR, config.UPLOADS_DIR, config.MODELS_DIR, config.THUMBNAILS_DIR]:
            self.assertEqual(Path(p).drive.upper(), drive, p)
        self.assertTrue(tempfile.gettempdir().upper().startswith(drive), "Python temp files must go to the data drive")
        self.assertTrue(os.environ["HF_HOME"].upper().startswith(drive), "model cache must be on the data drive")


if __name__ == "__main__":
    unittest.main()
