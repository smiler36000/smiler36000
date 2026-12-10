"""Phase C: things that differ on a Linux server, checked on any computer by
acting as Linux (fonts, program names, memory meter), plus personal vs
server-wide settings."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import config  # noqa: E402
from app import database as D  # noqa: E402
from app import settings_store as S  # noqa: E402
from app.services import fonts as F  # noqa: E402


class LinuxFonts(unittest.TestCase):
    def setUp(self):
        for target, name, value in ((F, "IS_WINDOWS", False),):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        F._system_index.cache_clear()
        self.addCleanup(F._system_index.cache_clear)
        p = mock.patch.object(F, "_system_index", return_value={})     # a bare server: no system fonts
        p.start()
        self.addCleanup(p.stop)

    def test_bundled_fonts_are_complete_and_licensed(self):
        for files in F.THUMBNAIL_FONTS.values():
            bundled = [f for f in files if (F.BUNDLED_DIR / f).is_file()]
            self.assertTrue(bundled, files)                          # every name has a free stand-in
        for f in F.BUNDLED_DIR.glob("*.ttf"):
            self.assertGreater(f.stat().st_size, 10_000)
        self.assertEqual(len(list(F.BUNDLED_DIR.glob("OFL-*.txt"))), 5)

    def test_only_free_fonts_are_offered_on_linux(self):
        self.assertEqual(F.thumbnail_font_names(),
                         ["Anton", "Archivo Black", "Bebas Neue", "Poppins Black", "Poppins Bold", "Comic Neue"])
        self.assertEqual(F.caption_font_names(), F.FREE_CAPTION_FONTS)

    def test_windows_names_saved_earlier_still_render(self):
        self.assertTrue(F.thumbnail_font_file("Impact").endswith("Anton-Regular.ttf"))
        self.assertTrue(F.thumbnail_font_file("Segoe UI Black").endswith("Poppins-Black.ttf"))
        self.assertTrue(F.thumbnail_font_file("Georgia Bold").endswith("Poppins-Bold.ttf"))
        self.assertTrue(F.thumbnail_font_file("no such font").endswith("ArchivoBlack-Regular.ttf"))
        from PIL import ImageFont
        for name in F.THUMBNAIL_FONTS:
            ImageFont.truetype(F.thumbnail_font_file(name), 40)          # every one loads

    def test_installed_system_fonts_are_preferred(self):
        with mock.patch.object(F, "_system_index", return_value={"liberationsans-bold.ttf": "/usr/share/fonts/x/LiberationSans-Bold.ttf"}):
            self.assertEqual(F.thumbnail_font_file("Arial Bold"), "/usr/share/fonts/x/LiberationSans-Bold.ttf")

    def test_caption_families_on_linux(self):
        self.assertEqual(F.caption_family("Impact"), "Anton")
        self.assertEqual(F.caption_family("Arial"), "Liberation Sans")
        self.assertEqual(F.caption_family("Segoe UI Semibold"), "Poppins")
        self.assertEqual(F.caption_family("Bebas Neue"), "Bebas Neue")
        from app.services.video import subtitles
        self.assertIn("Impact", subtitles._KNOWN_FONTS)        # a saved Windows choice isn't thrown away

    def test_fontsdir(self):
        rel = F.fontsdir_for(str(config.TEMP_DIR))
        self.assertNotIn("\\", rel)
        self.assertTrue((Path(config.TEMP_DIR) / rel).resolve() == F.BUNDLED_DIR.resolve())


class WindowsFontsUnchanged(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_desktop_keeps_its_fonts(self):
        names = F.thumbnail_font_names()
        self.assertEqual(names[:2], ["Impact", "Arial Black"])
        self.assertTrue(F.thumbnail_font_file("Impact").lower().endswith("impact.ttf"))
        self.assertEqual(F.caption_family("Impact"), "Impact")
        self.assertEqual(F.caption_font_names()[:3], ["Arial", "Arial Black", "Segoe UI"])


class LinuxPrograms(unittest.TestCase):
    def test_tool_lookup_order(self):
        bundled = Path(config.__file__)                       # any existing file
        missing = Path("Z:/nope/ffmpeg")
        with mock.patch.dict(os.environ, {"X_TOOL": str(bundled)}):
            self.assertEqual(config._tool("X_TOOL", missing, "ffmpeg"), bundled.resolve())
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("X_TOOL", None)
            self.assertEqual(config._tool("X_TOOL", bundled, "ffmpeg"), bundled)
            with mock.patch.object(config.shutil, "which", return_value="/usr/bin/ffmpeg"):
                self.assertEqual(config._tool("X_TOOL", missing, "ffmpeg"), Path("/usr/bin/ffmpeg"))
            with mock.patch.object(config.shutil, "which", return_value=None):
                self.assertEqual(config._tool("X_TOOL", missing, "ffmpeg"), missing)

    def test_llama_server_lookup(self):
        from app.services.ai import llm
        with mock.patch.dict(os.environ, {"CLIPPILOT_LLAMA_SERVER": str(Path(config.__file__))}):
            self.assertEqual(llm.server_exe(), Path(config.__file__))
        with mock.patch.dict(os.environ, {"CLIPPILOT_LLAMA_SERVER": ""}), \
                mock.patch.object(llm, "LLM_DIR", Path("Z:/nowhere")), \
                mock.patch("shutil.which", return_value="/usr/local/bin/llama-server"):
            self.assertEqual(llm.server_exe(), Path("/usr/local/bin/llama-server"))

    def test_memory_meter_on_linux(self):
        from app.services import perf
        status = "Name:\tpython\nVmRSS:\t  204800 kB\n"
        with mock.patch.object(perf.sys, "platform", "linux"), \
                mock.patch("builtins.open", mock.mock_open(read_data=status)):
            self.assertEqual(perf.process_memory_bytes(), 204800 * 1024)

    def test_system_memory_on_linux(self):
        from app.utils import system
        meminfo = "MemTotal:       12000000 kB\nMemFree:  100 kB\nMemAvailable:    9000000 kB\n"
        with mock.patch.object(system.sys, "platform", "linux"), \
                mock.patch("builtins.open", mock.mock_open(read_data=meminfo)):
            self.assertEqual(system.total_ram_bytes(), 12000000 * 1024)
            self.assertEqual(system.available_ram_bytes(), 9000000 * 1024)

    def test_open_folder_is_desktop_only(self):
        from fastapi import HTTPException
        from app.api import studio
        pkg = mock.Mock(folder=str(config.TEMP_DIR))
        with mock.patch.object(studio, "_package", return_value=pkg), \
                mock.patch.object(config, "AUTH_ENABLED", True), \
                mock.patch.object(studio.os, "startfile", create=True) as start:
            with self.assertRaises(HTTPException) as cm:
                studio.open_package_folder(1, db=None)
            self.assertEqual(cm.exception.status_code, 409)
            start.assert_not_called()


class PersonalSettings(unittest.TestCase):
    def setUp(self):
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        D.Base.metadata.create_all(eng)
        self.addCleanup(eng.dispose)
        self.Session = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
        p = mock.patch.object(D, "SessionLocal", self.Session)
        p.start()
        self.addCleanup(p.stop)
        self.server = S.Settings(whisper_model="tiny", max_clips=5, aspect_ratio="9:16")
        p = mock.patch.object(S, "load_server_settings", side_effect=lambda: self.server.model_copy())
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(config, "AUTH_ENABLED", True)
        p.start()
        self.addCleanup(p.stop)
        with self.Session() as db:
            self.alice, self.bob = D.User(username="alice", role="user"), D.User(username="bob", role="user")
            db.add_all([self.alice, self.bob])
            db.commit()

    def test_each_user_has_their_own(self):
        S.save_user_prefs(self.alice.id, {"max_clips": 12, "aspect_ratio": "1:1"})
        a, b = S.load_settings(self.alice.id), S.load_settings(self.bob.id)
        self.assertEqual((a.max_clips, a.aspect_ratio), (12, "1:1"))
        self.assertEqual((b.max_clips, b.aspect_ratio), (5, "9:16"))        # server defaults
        self.assertEqual(S.load_settings(None).max_clips, 5)

    def test_server_fields_cant_be_personal(self):
        S.save_user_prefs(self.alice.id, {"whisper_model": "small", "detect_speakers": True})
        a = S.load_settings(self.alice.id)
        self.assertEqual((a.whisper_model, a.detect_speakers), ("tiny", False))

    def test_invalid_preferences_are_refused(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            S.save_user_prefs(self.alice.id, {"min_clip_duration": 100, "max_clip_duration": 20})
        self.assertEqual(S.user_prefs(self.alice.id), {})

    def test_owner_comes_from_the_request_or_job(self):
        S.save_user_prefs(self.alice.id, {"max_clips": 9})
        token = S.set_settings_owner(self.alice.id)
        try:
            self.assertEqual(S.load_settings().max_clips, 9)
        finally:
            S.reset_settings_owner(token)
        self.assertEqual(S.load_settings().max_clips, 5)

    def test_desktop_mode_ignores_preferences(self):
        S.save_user_prefs(self.alice.id, {"max_clips": 9})
        with mock.patch.object(config, "AUTH_ENABLED", False):
            self.assertEqual(S.load_settings(self.alice.id).max_clips, 5)


if __name__ == "__main__":
    unittest.main()
