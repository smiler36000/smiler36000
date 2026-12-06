"""YouTube-only retrieval tests (no network, no real downloads).

Covers the honest behaviour required after the YouTube-only conversion:
valid link forms, non-YouTube rejection, metadata-only status, the refusal
to retrieve media, official owner routes, and the owner-file upload guard.
"""

import asyncio
import io
import os
import sys
import unittest
import urllib.error
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import HTTPException, UploadFile  # noqa: E402

from app.api.sources import UrlRequest, ValidateRequest, check_url, validate_youtube  # noqa: E402
from app.services.retrieval import inspect_source, prepare_import, provider_catalog  # noqa: E402
from app.services.retrieval.base import ProviderUnavailable, RetrievalError  # noqa: E402
from app.services.sources import youtube as youtube_mod  # noqa: E402

VID = "dQw4w9WgXcQ"
OK_META = {
    "status": "ok",
    "title": "A real public video",
    "author_name": "Example Channel",
    "author_url": "https://www.youtube.com/@example",
    "message": None,
    "attempts": 1,
}


def run(coro):
    return asyncio.run(coro)


class ProviderCatalogTests(unittest.TestCase):
    def test_only_youtube_is_offered(self):
        catalog = provider_catalog()
        self.assertEqual([p["id"] for p in catalog], ["youtube"])
        yt = catalog[0]
        self.assertEqual(yt["name"], "YouTube")
        self.assertFalse(yt["retrievable"])
        self.assertTrue(yt["metadata_only"])
        self.assertTrue(yt["owner_file_required"])
        methods = {m["id"] for m in yt["authorized_methods"]}
        self.assertIn("official_metadata", methods)
        self.assertIn("owner_studio_download", methods)
        self.assertIn("owner_google_takeout", methods)


class YouTubeInspectTests(unittest.TestCase):
    def test_accepted_link_forms_are_valid_but_not_retrievable(self):
        for url in [
            f"https://www.youtube.com/watch?v={VID}",
            f"https://youtu.be/{VID}",
            f"https://www.youtube.com/shorts/{VID}",
            f"https://www.youtube.com/embed/{VID}",
        ]:
            with self.subTest(url=url):
                with patch("app.services.retrieval.providers.youtube.fetch_oembed", return_value=OK_META):
                    data = inspect_source(url)
                self.assertTrue(data["valid"])
                self.assertFalse(data["retrievable"])
                self.assertFalse(data["ok"])
                yt = data["youtube"]
                self.assertEqual(yt["video_id"], VID)
                self.assertTrue(yt["metadata_retrieved"])
                self.assertFalse(yt["content_retrieved"])
                self.assertEqual(yt["content_status"], "unavailable_by_platform_policy")
                self.assertTrue(yt["owner_file_required"])
                self.assertFalse(yt["automatic_retrieval"])
                self.assertIn("studio_video", yt["official_links"])
                self.assertIn("takeout", yt["official_links"])

    def test_non_youtube_links_are_rejected_with_a_clear_message(self):
        for url in [
            "https://vimeo.com/123456",
            "https://www.dropbox.com/s/abc/video.mp4?dl=1",
            "https://drive.google.com/file/d/abc/view",
            "https://archive.org/details/example",
            "https://example.com/video.mp4",
        ]:
            with self.subTest(url=url):
                data = inspect_source(url, lookup=False)
                self.assertFalse(data["valid"])
                self.assertFalse(data["retrievable"])
                self.assertEqual(data["provider"], "unsupported")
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

    def test_metadata_failure_does_not_invalidate_the_link(self):
        failed = {"status": "unavailable", "title": None, "author_name": None,
                  "author_url": None, "message": "offline", "attempts": 3}
        with patch("app.services.retrieval.providers.youtube.fetch_oembed", return_value=failed):
            data = inspect_source(f"https://youtu.be/{VID}")
        self.assertTrue(data["valid"])
        self.assertFalse(data["retrievable"])
        yt = data["youtube"]
        self.assertFalse(yt["metadata_retrieved"])
        self.assertFalse(yt["content_retrieved"])
        self.assertEqual(yt["metadata_status"], "unavailable")

    def test_lookup_false_does_not_call_youtube(self):
        with patch("app.services.retrieval.providers.youtube.fetch_oembed") as fetch:
            data = inspect_source(f"https://youtu.be/{VID}", lookup=False)
        fetch.assert_not_called()
        self.assertTrue(data["valid"])
        self.assertIsNone(data["youtube"]["metadata"])


class PrepareImportTests(unittest.TestCase):
    def test_media_retrieval_is_always_refused(self):
        with self.assertRaises(ProviderUnavailable) as ctx:
            prepare_import(f"https://youtu.be/{VID}", permission_confirmed=True)
        self.assertIn("YouTube does not provide the video file", str(ctx.exception))
        self.assertTrue(ctx.exception.details["owner_file_required"])
        self.assertFalse(ctx.exception.details["content_retrieved"])

    def test_non_youtube_link_is_refused(self):
        with self.assertRaises(RetrievalError) as ctx:
            prepare_import("https://vimeo.com/123")
        self.assertIn("Only YouTube", str(ctx.exception))


class EndpointShapeTests(unittest.TestCase):
    def test_validate_endpoint(self):
        out = run(validate_youtube(ValidateRequest(url=f"https://youtu.be/{VID}", lookup=False)))
        self.assertTrue(out["valid"])
        self.assertEqual(out["video_id"], VID)
        self.assertEqual(out["canonical_url"], f"https://www.youtube.com/watch?v={VID}")
        self.assertFalse(out["retrievable"])
        self.assertFalse(out["automatic_retrieval"])
        self.assertFalse(out["content_retrieved"])
        self.assertTrue(out["owner_file_required"])
        self.assertIn("studio_video", out["links"])
        self.assertIn("takeout", out["links"])

    def test_validate_endpoint_rejects_non_youtube(self):
        out = run(validate_youtube(ValidateRequest(url="https://vimeo.com/1", lookup=False)))
        self.assertFalse(out["valid"])
        self.assertIn("Only YouTube", out["error"])

    def test_check_endpoint_reports_metadata_only(self):
        out = check_url(UrlRequest(url=f"https://www.youtube.com/watch?v={VID}", lookup=False))
        self.assertTrue(out["valid"])
        self.assertFalse(out["retrievable"])
        self.assertEqual(out["provider"], "youtube")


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
