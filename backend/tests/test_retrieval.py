"""Tests for the modular URL retrieval layer (no network downloads)."""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.retrieval import inspect_source, prepare_import, provider_catalog  # noqa: E402
from app.services.retrieval.base import ProviderUnavailable, RetrievalError  # noqa: E402
from app.services.retrieval.providers import archive_org, youtube  # noqa: E402
from app.services.sources import url_import as ui  # noqa: E402


class ProviderCatalogTests(unittest.TestCase):
    def test_catalog_ids_and_youtube_capability(self):
        by_id = {p["id"]: p for p in provider_catalog()}
        self.assertEqual(
            set(by_id),
            {"youtube", "google_drive", "dropbox", "internet_archive", "wikimedia_commons", "direct"},
        )
        self.assertFalse(by_id["youtube"]["retrievable"])
        self.assertTrue(by_id["google_drive"]["retrievable"])
        self.assertIn("Google Drive", by_id["google_drive"]["name"])


class DirectProviderTests(unittest.TestCase):
    def test_licensed_direct_file(self):
        r = inspect_source("https://upload.wikimedia.org/wikipedia/commons/a/ab/Talk.webm", lookup=False)
        self.assertTrue(r["ok"])
        self.assertTrue(r["retrievable"])
        self.assertEqual(r["provider"], "direct")
        self.assertEqual(r["kind"], "licensed")
        self.assertEqual(r["site"], "Wikimedia Commons")

    def test_other_direct_file_needs_permission(self):
        r = inspect_source("https://media.example.com/talk.mp4", lookup=False)
        self.assertTrue(r["ok"])
        self.assertEqual(r["provider"], "direct")
        self.assertEqual(r["kind"], "own")
        self.assertTrue(r["needs_permission"])
        with self.assertRaises(RetrievalError):
            prepare_import("https://media.example.com/talk.mp4", permission_confirmed=False)
        self.assertTrue(prepare_import("https://media.example.com/talk.mp4", permission_confirmed=True)["url"].endswith("/talk.mp4"))

    def test_blocked_platform_is_clear_and_not_retrievable(self):
        r = inspect_source("https://www.tiktok.com/@someone/video/123", lookup=False)
        self.assertFalse(r["ok"])
        self.assertFalse(r["retrievable"])
        self.assertEqual(r["provider"], "tiktok")
        self.assertIn("can't be imported", r["error"])


class GoogleDriveTests(unittest.TestCase):
    def test_share_link_forms(self):
        expected = "https://drive.usercontent.google.com/download?id=1AbCdEfGhIjKlMn&export=download"
        for url in (
            "https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view?usp=sharing",
            "https://drive.google.com/open?id=1AbCdEfGhIjKlMn",
            "https://drive.google.com/uc?id=1AbCdEfGhIjKlMn&export=download",
        ):
            self.assertEqual(ui.share_link_to_direct(url), expected)

    def test_resource_key_preserved(self):
        out = ui.share_link_to_direct("https://drive.google.com/open?id=1AbCdEfGhIjKlMn&resourcekey=rk-1")
        self.assertIn("id=1AbCdEfGhIjKlMn", out)
        self.assertIn("resourcekey=rk-1", out)

    def test_provider_inspection_and_permission(self):
        r = inspect_source("https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view", lookup=False)
        self.assertEqual(r["provider"], "google_drive")
        self.assertTrue(r["needs_permission"])
        with self.assertRaises(RetrievalError):
            prepare_import("https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view", permission_confirmed=False)
        out = prepare_import("https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view", permission_confirmed=True)
        self.assertEqual(out["provider"], "google_drive")
        self.assertIn("drive.usercontent.google.com/download", out["url"])


class DropboxTests(unittest.TestCase):
    def test_direct_switch(self):
        out = ui.share_link_to_direct("https://www.dropbox.com/scl/fi/x/talk.mp4?rlkey=k&dl=0")
        self.assertTrue(out.endswith("dl=1"))
        self.assertIn("rlkey=k", out)

    def test_provider_inspection(self):
        r = inspect_source("https://www.dropbox.com/scl/fi/x/talk.mp4?rlkey=k&dl=0", lookup=False)
        self.assertEqual(r["provider"], "dropbox")
        self.assertTrue(r["needs_permission"])
        out = prepare_import("https://www.dropbox.com/scl/fi/x/talk.mp4?rlkey=k&dl=0", permission_confirmed=True)
        self.assertEqual(out["provider"], "dropbox")
        self.assertIn("dl=1", out["url"])


class YouTubeTests(unittest.TestCase):
    def test_metadata_only_never_content(self):
        meta = {"status": "ok", "title": "A talk", "author_name": "NASA", "author_url": "https://youtube.com/@NASA", "message": None}
        with patch.object(youtube, "fetch_oembed", return_value=meta):
            r = inspect_source("https://youtu.be/vsAAOuF2670", lookup=True)
        self.assertFalse(r["ok"])
        self.assertFalse(r["retrievable"])
        self.assertEqual(r["provider"], "youtube")
        self.assertEqual(r["youtube"]["metadata_status"], "ok")
        self.assertTrue(r["youtube"]["metadata_retrieved"])
        self.assertFalse(r["youtube"]["content_retrieved"])
        self.assertEqual(r["youtube"]["content_status"], "unavailable_by_policy")
        self.assertEqual(r["youtube"]["metadata"]["title"], "A talk")
        self.assertIn("studio_video", r["youtube"]["official_links"])

    def test_import_endpoint_refuses_youtube(self):
        with self.assertRaises(ProviderUnavailable):
            prepare_import("https://www.youtube.com/watch?v=vsAAOuF2670", permission_confirmed=True)

    def test_invalid_youtube_link(self):
        r = inspect_source("https://youtu.be/abc", lookup=False)
        self.assertFalse(r["ok"])
        self.assertEqual(r["provider"], "youtube")
        self.assertFalse(r["retrievable"])


class ArchiveOrgTests(unittest.TestCase):
    META = {
        "files": [
            {"name": "cover.jpg", "format": "JPEG", "size": "1000"},
            {"name": "film.mp4", "format": "h.264", "size": "2000000"},
            {"name": "film.ogv", "format": "Ogg Video", "size": "3000000"},
        ]
    }

    def test_item_page_uses_official_metadata(self):
        r = inspect_source("https://archive.org/details/test-item", lookup=False)
        self.assertEqual(r["provider"], "internet_archive")
        self.assertTrue(r["retrievable"])
        with patch.object(archive_org, "_fetch_metadata", return_value=self.META):
            direct = archive_org.prepare("https://archive.org/details/test-item")
            self.assertEqual(direct, "https://archive.org/download/test-item/film.mp4")
            out = prepare_import("https://archive.org/details/test-item", permission_confirmed=False)
        self.assertEqual(out["provider"], "internet_archive")
        self.assertIn("archive.org/download/test-item/", out["url"])

    def test_item_without_video_is_explained(self):
        with patch.object(archive_org, "_fetch_metadata", return_value={"files": [{"name": "cover.jpg"}]}):
            with self.assertRaises(RetrievalError) as cm:
                archive_org.prepare("https://archive.org/details/test-item")
        self.assertIn("no video file", str(cm.exception))


class WikimediaTests(unittest.TestCase):
    def test_file_page_uses_official_redirect(self):
        r = inspect_source("https://commons.wikimedia.org/wiki/File:Example.webm", lookup=False)
        self.assertEqual(r["provider"], "wikimedia_commons")
        self.assertTrue(r["retrievable"])
        out = prepare_import("https://commons.wikimedia.org/wiki/File:Example.webm", permission_confirmed=False)
        self.assertEqual(out["provider"], "wikimedia_commons")
        self.assertIn("Special:Redirect/file/Example.webm", out["url"])


class ShareHostSecurityTests(unittest.TestCase):
    def test_lookalike_domains_are_not_google_or_dropbox(self):
        self.assertFalse(ui._is_share_host("notgoogle.com"))
        self.assertFalse(ui._is_share_host("evil-dropbox.com"))
        self.assertTrue(ui._is_share_host("drive.google.com"))
        self.assertTrue(ui._is_share_host("www.dropbox.com"))


if __name__ == "__main__":
    unittest.main()
