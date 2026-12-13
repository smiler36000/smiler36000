"""YouTube link forms and the inspection cache (no network).

Every current way of sharing one YouTube video must resolve to the same
canonical watch URL; the import job must reuse the details the link check
just read instead of running a second 15-30 s yt-dlp extraction.
"""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.retrieval import inspect_source, prepare_import  # noqa: E402
from app.services.sources import youtube_download as yd  # noqa: E402
from app.services.sources.youtube import YouTubeLinkError, parse_youtube_url  # noqa: E402

VID = "BgxklT94W0I"
CANON = f"https://www.youtube.com/watch?v={VID}"
READY = {"available": True, "version": "test", "reason": None}


class LinkFormTests(unittest.TestCase):
    FORMS = [
        f"https://www.youtube.com/watch?v={VID}",
        f"https://youtube.com/watch?v={VID}",
        f"https://m.youtube.com/watch?v={VID}",
        f"https://music.youtube.com/watch?v={VID}&feature=share",
        f"https://www.youtube.com/watch?v={VID}&t=42s",
        f"https://www.youtube.com/watch?v={VID}&list=PLabc&index=3",
        f"https://www.youtube.com/watch?feature=shared&v={VID}",
        f"https://www.youtube.com/watch?v={VID}#t=10",
        f"https://youtu.be/{VID}",
        f"https://youtu.be/{VID}?si=AbCdEf123",
        f"https://youtu.be/{VID}?t=30",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://youtube.com/shorts/{VID}?si=x1",
        f"https://www.youtube.com/live/{VID}?si=x2",
        f"https://www.youtube.com/embed/{VID}?start=3",
        f"https://www.youtube-nocookie.com/embed/{VID}",
        f"https://www.youtube.com/v/{VID}",
        f"http://www.youtube.com/watch?v={VID}",
        f"www.youtube.com/watch?v={VID}",
        f"youtube.com/watch?v={VID}",
        f"youtu.be/{VID}",
        f"m.youtube.com/watch?v={VID}",
        f"  https://YOUTU.BE/{VID}  ",
        f"https://www.youtube.com./watch?v={VID}",
    ]

    def test_every_share_form_resolves_to_the_canonical_url(self):
        for url in self.FORMS:
            with self.subTest(url=url):
                self.assertEqual(parse_youtube_url(url)["canonical_url"], CANON)
                data = inspect_source(url, lookup=False)
                self.assertTrue(data["valid"], data.get("error"))

    def test_prepare_accepts_scheme_less_links(self):
        with patch.object(yd, "retrieval_status", return_value=READY):
            info = prepare_import(f"youtube.com/shorts/{VID}", permission_confirmed=True)
        self.assertEqual(info["url"], CANON)

    def test_flags(self):
        self.assertTrue(parse_youtube_url(f"https://www.youtube.com/shorts/{VID}")["is_short"])
        self.assertTrue(parse_youtube_url(f"https://www.youtube.com/watch?v={VID}&list=PL1")["playlist_ignored"])

    def test_still_rejected(self):
        for url in [
            "https://www.youtube.com/playlist?list=PL123",
            "https://www.youtube.com/@channel",
            "https://www.youtube.com/watch?v=tooShort",
            "https://youtube.com.evil.example/watch?v=" + VID,
            "https://www.youtube-nocookie.com.evil.example/embed/" + VID,
            "ftp://youtube.com/watch?v=" + VID,
        ]:
            with self.subTest(url=url):
                self.assertFalse(inspect_source(url, lookup=False)["valid"])
        with self.assertRaises(YouTubeLinkError):
            parse_youtube_url("https://www.youtube.com/watch?v=tooShort")


class InspectCacheTests(unittest.TestCase):
    def setUp(self):
        yd._inspect_cache.clear()

    def tearDown(self):
        yd._inspect_cache.clear()

    def test_second_inspection_reuses_the_summary(self):
        summary = {"duration": 300, "estimated_bytes": 1, "retrievable": True, "blockers": []}
        with patch.object(yd, "_inspect_uncached", return_value=summary) as real:
            self.assertEqual(yd.inspect(CANON), summary)
            self.assertEqual(yd.inspect(CANON)["duration"], 300)
            real.assert_called_once()
            yd.inspect(CANON, use_cache=False)
            self.assertEqual(real.call_count, 2)

    def test_cached_copy_cannot_be_mutated_by_callers(self):
        with patch.object(yd, "_inspect_uncached", return_value={"duration": 1, "blockers": []}):
            yd.inspect(CANON)["duration"] = 999
            self.assertEqual(yd.inspect(CANON)["duration"], 1)

    def test_failures_are_not_cached(self):
        with patch.object(yd, "_inspect_uncached", side_effect=yd.YouTubeRetrievalError("Network problem")) as real:
            for _ in range(2):
                with self.assertRaises(yd.YouTubeRetrievalError):
                    yd.inspect(CANON)
        self.assertEqual(real.call_count, 2)

    def test_entries_expire(self):
        with patch.object(yd, "_inspect_uncached", return_value={"duration": 5, "blockers": []}) as real, \
                patch.object(yd.time, "monotonic", side_effect=[0.0, yd.INSPECT_TTL + 1, yd.INSPECT_TTL + 2]):
            yd.inspect(CANON)
            yd.inspect(CANON)
        self.assertEqual(real.call_count, 2)


class SectionFetchTests(unittest.TestCase):
    """Clip sections of long (audio-first) videos are fetched with FFmpeg."""

    def setUp(self):
        yd._http_caps.clear()
        yd._streams_cache.clear()

    def tearDown(self):
        yd._http_caps.clear()
        yd._streams_cache.clear()

    def _caps(self, help_text):
        class R:
            stdout = help_text
        return patch("subprocess.run", return_value=R())

    def test_bounded_requests_when_ffmpeg_supports_them(self):
        with self._caps("  -request_size      <int64>  ...\n  -reconnect_on_network_error <boolean> ...\n"):
            args = yd._input_args()
        self.assertIn("-request_size", args)
        self.assertEqual(args[args.index("-request_size") + 1], str(yd.SECTION_REQUEST_BYTES))
        self.assertIn("-rw_timeout", args)
        self.assertIn("-reconnect_on_network_error", args)

    def test_older_ffmpeg_falls_back_to_plain_requests(self):
        with self._caps("  -reconnect  <boolean> ...\n"):
            args = yd._input_args()
        self.assertNotIn("-request_size", args)
        self.assertNotIn("-reconnect_on_network_error", args)
        self.assertIn("-rw_timeout", args)          # a stall still ends instead of hanging
        self.assertIn("-reconnect", args)

    def test_error_text_hides_stream_urls(self):
        err = ("[https @ 0x1] HTTP error 403 Forbidden\n"
               "https://rr3---sn-abc.googlevideo.com/videoplayback?expire=1&sig=AE0s2&lsig=xyz: Server returned 403 Forbidden\n")
        text = yd.ffmpeg_error_text(err)
        self.assertNotIn("googlevideo", text)
        self.assertNotIn("sig=", text)
        self.assertIn("403", text)
        self.assertIn("fresh link", yd.section_error(text))
        self.assertIn("Network problem", yd.section_error("<stream>: Connection timed out"))
        self.assertTrue(yd.ffmpeg_error_text(""))

    def test_stream_links_are_reused_then_dropped_after_a_failure(self):
        streams = {"video": {"url": "u", "headers": {}}, "audio": None, "height": 720}
        with patch.object(yd, "_section_streams_uncached", return_value=streams) as real:
            yd.section_streams(CANON)
            yd.section_streams(CANON)
            self.assertEqual(real.call_count, 1)
            yd.forget_streams(CANON)
            yd.section_streams(CANON)
            self.assertEqual(real.call_count, 2)

    def test_failed_section_forgets_the_links(self):
        from types import SimpleNamespace
        from app.services import media_source

        video = SimpleNamespace(id=987654, media_mode="audio_first", source_url=CANON, duration=600)
        yd._streams_cache[CANON] = (yd.time.monotonic(), {"video": {"url": "u", "headers": {}}, "audio": None})
        with patch.object(media_source, "covering", return_value=None),                 patch.object(yd, "fetch_section", side_effect=yd.YouTubeRetrievalError("HTTP 403")),                 patch.object(media_source, "video_dir") as vdir:
            vdir.return_value.mkdir = lambda **kw: None
            vdir.return_value.__truediv__ = lambda self, name: name
            with self.assertRaises(yd.YouTubeRetrievalError):
                media_source.fetch_ranges(None, video, [(10.0, 40.0)])
        self.assertNotIn(CANON, yd._streams_cache)


class QueueMessageRaceTests(unittest.TestCase):
    """A queue-position message must never overwrite a job that already started."""

    def test_running_item_keeps_its_progress_message(self):
        import tempfile
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from app.database import Base, UrlImport
        from app.utils import job_manager as jm

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            from sqlalchemy.pool import NullPool
            engine = create_engine(f"sqlite:///{tmp}/q.db", poolclass=NullPool)
            Base.metadata.create_all(engine)
            Session = sessionmaker(bind=engine)
            with Session() as db:
                db.add(UrlImport(id=1, url=CANON, host="www.youtube.com", kind="own", status="pending",
                               message="Waiting in the import queue"))
                db.commit()
            mgr = jm.JobManager("test-import", lane="test")
            mgr.register("url_import", lambda i, c: None, model=UrlImport)
            plan = [{"row_id": 1, "kind": "url_import", "item_id": 1, "owner_id": None, "state": "waiting",
                     "position": 1, "eta_seconds": 0, "run_after": None}]

            real_session = Session

            class Racing:
                """The worker claims the import between the read and the write."""
                def __init__(self):
                    self.s = real_session()
                    orig_get = self.s.get

                    def get(model, ident):
                        item = orig_get(model, ident)
                        with real_session() as other:
                            row = other.get(UrlImport, 1)
                            row.status, row.message = "downloading", "Downloading from YouTube"
                            other.commit()
                        return item
                    self.s.get = get

                def __getattr__(self, name):
                    return getattr(self.s, name)

            with patch.object(mgr, "_plan", return_value=plan), patch("app.database.SessionLocal", Racing):
                mgr.refresh_messages()
            with Session() as db:
                row = db.get(UrlImport, 1)
                self.assertEqual(row.status, "downloading")
                self.assertEqual(row.message, "Downloading from YouTube")
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
