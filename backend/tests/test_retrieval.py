"""YouTube-only retrieval tests (no network, no real downloads).

Covers link forms, non-YouTube rejection, the permission gate, eligibility
rules (live / DRM / login / too long), error wording, the download job's
FFprobe gate and temp clean-up.  yt-dlp is mocked; the live download is in
tests/e2e_youtube.py.
"""

import asyncio
import io
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import HTTPException, UploadFile  # noqa: E402

from app.api.sources import UrlRequest, ValidateRequest, check_url, validate_youtube  # noqa: E402
from app.services.retrieval import inspect_source, prepare_import, provider_catalog  # noqa: E402
from app.services.retrieval.base import RetrievalError  # noqa: E402
from app.services.sources import youtube as youtube_mod  # noqa: E402
from app.services.sources import youtube_download as yd  # noqa: E402

VID = "dQw4w9WgXcQ"
READY = {"available": True, "version": "test", "reason": None}


def run(coro):
    return asyncio.run(coro)


def fake_info(**over):
    info = {
        "id": VID, "title": "A permitted video", "channel": "Example Channel", "duration": 300,
        "thumbnail": "https://i.ytimg.com/vi/x/hq.jpg", "license": "Creative Commons Attribution license (reuse allowed)",
        "availability": "public", "live_status": "not_live",
        "formats": [
            {"format_id": "136", "vcodec": "avc1", "acodec": "none", "height": 720, "filesize": 40_000_000},
            {"format_id": "140", "vcodec": "none", "acodec": "mp4a", "filesize": 5_000_000},
        ],
    }
    info.update(over)
    return info


class ProviderCatalogTests(unittest.TestCase):
    def test_only_youtube_is_offered(self):
        with patch.object(yd, "retrieval_status", return_value=READY):
            catalog = provider_catalog()
        self.assertEqual([p["id"] for p in catalog], ["youtube"])
        yt = catalog[0]
        self.assertTrue(yt["retrievable"])
        self.assertFalse(yt["metadata_only"])
        self.assertTrue(yt["requires_permission"])
        self.assertEqual(yt["max_height"], yd.YOUTUBE_MAX_HEIGHT)

    def test_catalog_reports_missing_tools_honestly(self):
        with patch.object(yd, "retrieval_status", return_value={"available": False, "reason": "missing"}):
            self.assertFalse(provider_catalog()[0]["retrievable"])


class YouTubeInspectTests(unittest.TestCase):
    def test_accepted_link_forms(self):
        for url in [
            f"https://www.youtube.com/watch?v={VID}",
            f"https://youtu.be/{VID}",
            f"https://www.youtube.com/shorts/{VID}",
            f"https://www.youtube.com/embed/{VID}",
        ]:
            with self.subTest(url=url), patch.object(yd, "retrieval_status", return_value=READY), \
                    patch.object(yd, "inspect", return_value=yd.summarise(fake_info())) as insp:
                data = inspect_source(url)
                insp.assert_called_once_with(f"https://www.youtube.com/watch?v={VID}")
                self.assertTrue(data["valid"])
                self.assertTrue(data["retrievable"])
                self.assertTrue(data["needs_permission"])
                self.assertFalse(data["youtube"]["content_retrieved"])
                self.assertEqual(data["youtube"]["video"]["title"], "A permitted video")
                self.assertTrue(data["youtube"]["video"]["reuse_licence"])

    def test_non_youtube_links_are_rejected_with_a_clear_message(self):
        for url in [
            "https://vimeo.com/123456",
            "https://www.dropbox.com/s/abc/video.mp4?dl=1",
            "https://drive.google.com/file/d/abc/view",
            "https://archive.org/details/example",
            "https://example.com/video.mp4",
            "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        ]:
            with self.subTest(url=url):
                data = inspect_source(url, lookup=False)
                self.assertFalse(data["valid"])
                self.assertFalse(data["retrievable"])
                self.assertIn("Only YouTube", data["error"])

    def test_invalid_youtube_pages_are_explained(self):
        cases = [
            ("https://www.youtube.com/playlist?list=PL123", "playlist"),
            ("https://www.youtube.com/@somechannel", "channel"),
            ("https://www.youtube.com/watch?v=short", "valid video ID"),
        ]
        for url, fragment in cases:
            with self.subTest(url=url):
                data = inspect_source(url, lookup=False)
                self.assertFalse(data["valid"])
                self.assertIn(fragment, data["error"])

    def test_lookup_false_does_not_call_youtube(self):
        with patch.object(yd, "retrieval_status", return_value=READY), patch.object(yd, "inspect") as insp:
            data = inspect_source(f"https://youtu.be/{VID}", lookup=False)
        insp.assert_not_called()
        self.assertTrue(data["valid"])

    def test_youtube_errors_are_reported_not_hidden(self):
        with patch.object(yd, "retrieval_status", return_value=READY), \
                patch.object(yd, "inspect", side_effect=yd.YouTubeRetrievalError("This video is private.")):
            data = inspect_source(f"https://youtu.be/{VID}")
        self.assertTrue(data["valid"])
        self.assertFalse(data["retrievable"])
        self.assertIn("private", data["error"])

    def test_missing_tools_are_reported(self):
        with patch.object(yd, "retrieval_status", return_value={"available": False, "reason": "Deno missing"}):
            data = inspect_source(f"https://youtu.be/{VID}")
        self.assertFalse(data["retrievable"])
        self.assertIn("Deno missing", data["error"])


class EligibilityTests(unittest.TestCase):
    def test_normal_video_is_retrievable(self):
        s = yd.summarise(fake_info(license=None))
        self.assertTrue(s["retrievable"])
        self.assertFalse(s["reuse_licence"])
        self.assertEqual(s["licence"], "Standard YouTube License")
        self.assertEqual(s["estimated_bytes"], 45_000_000)

    def test_blocked_cases(self):
        cases = {
            "live": fake_info(is_live=True, live_status="is_live"),
            "upcoming": fake_info(live_status="is_upcoming"),
            "drm": fake_info(formats=[{"format_id": "1", "vcodec": "avc1", "has_drm": True}]),
            "login": fake_info(availability="needs_auth"),
            "members": fake_info(availability="subscriber_only"),
            "too long": fake_info(duration=4 * 3600),
            "too big": fake_info(formats=[{"vcodec": "avc1", "acodec": "none", "height": 720,
                                           "filesize": 3 * 1024 ** 3}]),
        }
        for name, info in cases.items():
            with self.subTest(name):
                s = yd.summarise(info)
                self.assertFalse(s["retrievable"])
                self.assertTrue(s["blockers"])

    def test_format_is_capped(self):
        self.assertIn(f"height<={yd.YOUTUBE_MAX_HEIGHT}", yd.format_selector())


class FriendlyErrorTests(unittest.TestCase):
    def test_messages(self):
        cases = {
            "ERROR: [youtube] x: Private video. Sign in if you've been granted access": "private",
            "ERROR: [youtube] x: Sign in to confirm your age": "age-restricted",
            "ERROR: [youtube] x: Sign in to confirm you're not a bot": "doesn't bypass",
            "ERROR: [youtube] x: Video unavailable": "unavailable",
            "ERROR: [youtube] x: Join this channel to get access to members-only content": "members-only",
            "ERROR: unable to download: HTTP Error 429: Too Many Requests": "rate-limiting",
            "ERROR: <urlopen error [Errno 11001] getaddrinfo failed>": "Network",
            "ERROR: This video is DRM protected": "DRM",
        }
        for raw, frag in cases.items():
            with self.subTest(raw):
                self.assertIn(frag, yd.friendly_error(raw))


class PrepareImportTests(unittest.TestCase):
    def test_permission_is_required(self):
        with patch.object(yd, "retrieval_status", return_value=READY):
            with self.assertRaises(RetrievalError) as ctx:
                prepare_import(f"https://youtu.be/{VID}")
            self.assertIn("permission", str(ctx.exception))
            info = prepare_import(f"https://www.youtube.com/shorts/{VID}?feature=share", permission_confirmed=True)
        self.assertEqual(info["url"], f"https://www.youtube.com/watch?v={VID}")
        self.assertEqual(info["provider"], "youtube")
        self.assertEqual(info["method"], "yt_dlp_public")

    def test_non_youtube_link_is_refused(self):
        with self.assertRaises(RetrievalError) as ctx:
            prepare_import("https://vimeo.com/123", permission_confirmed=True)
        self.assertIn("Only YouTube", str(ctx.exception))

    def test_tools_missing_refuses(self):
        with patch.object(yd, "retrieval_status", return_value={"available": False, "reason": "no yt-dlp"}):
            with self.assertRaises(RetrievalError):
                prepare_import(f"https://youtu.be/{VID}", permission_confirmed=True)


class EndpointShapeTests(unittest.TestCase):
    def test_validate_endpoint(self):
        with patch.object(yd, "retrieval_status", return_value=READY):
            out = run(validate_youtube(ValidateRequest(url=f"https://youtu.be/{VID}", lookup=False)))
        self.assertTrue(out["valid"])
        self.assertEqual(out["video_id"], VID)
        self.assertEqual(out["canonical_url"], f"https://www.youtube.com/watch?v={VID}")
        self.assertTrue(out["retrievable"])
        self.assertFalse(out["content_retrieved"])

    def test_validate_endpoint_rejects_non_youtube(self):
        out = run(validate_youtube(ValidateRequest(url="https://vimeo.com/1", lookup=False)))
        self.assertFalse(out["valid"])
        self.assertIn("Only YouTube", out["error"])

    def test_check_endpoint(self):
        with patch.object(yd, "retrieval_status", return_value=READY):
            out = run(check_url(UrlRequest(url=f"https://www.youtube.com/watch?v={VID}", lookup=False)))
        self.assertTrue(out["valid"])
        self.assertEqual(out["provider"], "youtube")


class DownloadCleanupTests(unittest.TestCase):
    """yt-dlp is replaced by a fake that writes files, so no network is used."""

    def _fake_ydl(self, behaviour):
        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=False):
                work = Path(self.opts["paths"]["home"])
                (work / "video.f136.mp4.part").write_bytes(b"x" * 10)
                for hook in self.opts["progress_hooks"]:
                    hook({"status": "downloading", "filename": "a", "downloaded_bytes": 10, "total_bytes": 20})
                return behaviour(work)
        return FakeYDL

    def test_success_returns_merged_file_and_cancel_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(yd, "TEMP_DIR", Path(tmp)), \
                patch.object(yd, "retrieval_status", return_value=READY), patch.object(yd, "_base_options", return_value={}):
            import yt_dlp

            def ok(work):
                (work / "video.mp4").write_bytes(b"\x00" * 100)
                return fake_info()
            with patch.object(yt_dlp, "YoutubeDL", self._fake_ydl(ok)):
                seen = []
                res = yd.download("https://www.youtube.com/watch?v=" + VID, lambda d, t: seen.append((d, t)), lambda: False)
            self.assertTrue(res["path"].endswith("video.mp4"))
            self.assertEqual(res["bytes"], 100)
            self.assertEqual(seen[0], (10, 20))
            yd.cleanup(res["work_dir"])
            self.assertEqual(list(Path(tmp).iterdir()), [])

            # Cancel during download: the private work folder is removed
            with patch.object(yt_dlp, "YoutubeDL", self._fake_ydl(ok)):
                with self.assertRaises(yd.RetrievalCancelled):
                    yd.download("https://www.youtube.com/watch?v=" + VID, lambda d, t: None, lambda: True)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_youtube_error_is_mapped_and_cleaned(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(yd, "TEMP_DIR", Path(tmp)), \
                patch.object(yd, "retrieval_status", return_value=READY), patch.object(yd, "_base_options", return_value={}):
            import yt_dlp

            def fail(work):
                raise yt_dlp.utils.DownloadError("ERROR: [youtube] x: Video unavailable")
            with patch.object(yt_dlp, "YoutubeDL", self._fake_ydl(fail)):
                with self.assertRaises(yd.YouTubeRetrievalError) as ctx:
                    yd.download("https://www.youtube.com/watch?v=" + VID, lambda d, t: None, lambda: False)
            self.assertIn("unavailable", str(ctx.exception))
            self.assertEqual(list(Path(tmp).iterdir()), [])


class OwnerUploadGuardTests(unittest.TestCase):
    """The owner path requires an explicit confirmation when a YouTube link
    is attached.  The checks run before any file/DB work."""

    def _upload(self, **kwargs):
        from app.api.upload import upload_video

        file = UploadFile(filename="owner.mp4", file=io.BytesIO(b""))
        params = {"file": file, "db": None}
        params.update(kwargs)
        return run(upload_video(**params))

    def test_source_link_without_confirmation_is_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            self._upload(source_url=f"https://youtu.be/{VID}", owner_confirmed=False)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("Confirm", ctx.exception.detail)

    def test_non_youtube_source_link_is_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            self._upload(source_url="https://vimeo.com/1", owner_confirmed=True)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("Source link", ctx.exception.detail)


class OEmbedRetryTests(unittest.TestCase):
    def setUp(self):
        youtube_mod._cache.clear()

    def test_transient_failure_is_retried(self):
        err = urllib.error.HTTPError("u", 429, "rate limited", {}, None)
        with patch.object(youtube_mod, "_oembed_once", side_effect=[err, err, {"title": "T", "author_name": "C"}]):
            with patch.object(youtube_mod.time, "sleep"):
                out = youtube_mod.fetch_oembed(VID)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["attempts"], 3)
        self.assertEqual(out["title"], "T")

    def test_private_video_is_not_retried(self):
        err = urllib.error.HTTPError("u", 403, "forbidden", {}, None)
        with patch.object(youtube_mod, "_oembed_once", side_effect=err) as once:
            with patch.object(youtube_mod.time, "sleep"):
                out = youtube_mod.fetch_oembed(VID)
        self.assertEqual(once.call_count, 1)
        self.assertEqual(out["status"], "private_or_restricted")

    def test_network_failure_is_retried_then_reported(self):
        with patch.object(youtube_mod, "_oembed_once", side_effect=OSError("offline")):
            with patch.object(youtube_mod.time, "sleep"):
                out = youtube_mod.fetch_oembed(VID)
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["attempts"], youtube_mod.OEMBED_ATTEMPTS)


if __name__ == "__main__":
    unittest.main()
