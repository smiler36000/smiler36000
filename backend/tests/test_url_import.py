"""Phase 8 URL import tests: link rules, SSRF protection, redirects, content checks.

No real downloads: DNS and HTTP are replaced with fakes (one optional test
resolves a public name that points at 127.0.0.1, DNS only).
"""

import io
import os
import socket
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.sources import url_import as ui  # noqa: E402

MP4_HEAD = b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41" + b"\x00" * 64
WEBM_HEAD = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\xf7\x81\x01\x42\x82\x84webm" + b"\x00" * 64


def fake_resolver(table):
    def resolve(host, port, type=None):
        if host not in table:
            raise socket.gaierror("not found")
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
                for ip in table[host]]
    return resolve


class FakeResp:
    def __init__(self, status, headers=None, body=b""):
        self.status = status
        self.headers = dict(headers or {})
        self._body = io.BytesIO(body)

    def getheader(self, name, default=None):
        for k, v in self.headers.items():
            if k.lower() == name.lower():
                return v
        return default

    def read(self, n=-1):
        return self._body.read(n)


class FakeNet:
    """routes[(host, path)] = FakeResp. Records every (host, pinned ip) connected to."""

    def __init__(self, routes):
        self.routes = routes
        self.connected = []

    def factory(self, host, ip, timeout):
        net = self

        class Conn:
            def request(self, method, path, headers=None):
                net.connected.append((host, ip))
                self.path = path

            def getresponse(self):
                return net.routes[(host, self.path)]

            def close(self):
                pass
        return Conn()


PUBLIC = {"archive.org": ["207.241.224.2"], "ia800.us.archive.org": ["207.241.227.80"],
          "files.example-cdn.com": ["93.184.216.34"], "evil.example-cdn.com": ["127.0.0.1"],
          "mixed.example-cdn.com": ["93.184.216.34", "10.0.0.5"], "www.youtube.com": ["142.250.1.1"]}


class ClassifyTests(unittest.TestCase):
    def ok(self, url):
        return ui.classify(url)

    def bad(self, url, fragment):
        with self.assertRaises(ui.UrlImportError) as cm:
            ui.classify(url)
        self.assertIn(fragment.lower(), str(cm.exception).lower(), url)

    def test_licensed_and_own(self):
        self.assertEqual(self.ok("https://archive.org/download/item/file.mp4")["site"], "Internet Archive")
        self.assertEqual(self.ok("https://IA800.us.Archive.org/1/items/x/y.mp4")["kind"], "licensed")
        self.assertEqual(self.ok("https://upload.wikimedia.org/wikipedia/commons/a/ab/X.webm")["site"], "Wikimedia Commons")
        self.assertEqual(self.ok("https://images-assets.nasa.gov/video/x/x~orig.mp4")["kind"], "licensed")
        own = self.ok("https://dl.dropboxusercontent.com/s/abc/my%20talk.mp4?dl=1")
        self.assertEqual((own["kind"], own["site"]), ("own", None))
        self.assertEqual(self.ok("https://bücher.de/v.mp4")["host"], "xn--bcher-kva.de")

    def test_lookalike_hosts_are_not_licensed(self):
        self.assertEqual(self.ok("https://notarchive.org/v.mp4")["kind"], "own")
        self.assertEqual(self.ok("https://archive.org.evil.com/v.mp4")["kind"], "own")

    def test_scheme_and_credentials(self):
        self.bad("http://archive.org/x.mp4", "https")
        self.bad("ftp://archive.org/x.mp4", "https")
        self.bad("file:///C:/Windows/win.ini", "https")
        self.bad("javascript:alert(1)", "https")
        self.bad("https://user:pass@archive.org/x.mp4", "password")
        self.bad("https://archive.org@127.0.0.1/x.mp4", "password")
        self.bad("https://archive.org:8443/x.mp4", "port")
        self.bad("https://archive.org/a b.mp4", "spaces")
        self.bad("", "paste")
        self.bad("https://archive.org/" + "a" * 3000, "too long")

    def test_ip_and_local_hosts(self):
        for url in ("https://127.0.0.1/x.mp4", "https://[::1]/x.mp4", "https://169.254.169.254/latest/meta-data/",
                    "https://10.0.0.1/x.mp4", "https://127.1/x.mp4", "https://0x7f.1/x.mp4",
                    "https://2130706433/x.mp4", "https://[::ffff:127.0.0.1]/x.mp4"):
            with self.assertRaises(ui.UrlImportError, msg=url):
                ui.classify(url)
        for url in ("https://localhost/x.mp4", "https://foo.localhost/x.mp4", "https://nas.local/x.mp4",
                    "https://metadata.google.internal/x", "https://router.lan/x.mp4", "https://intranet/x.mp4"):
            with self.assertRaises(ui.UrlImportError, msg=url):
                ui.classify(url)

    def test_platforms_refused(self):
        for url in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ",
                    "https://m.youtube.com/shorts/abc", "https://rr3---sn.googlevideo.com/videoplayback?x=1",
                    "https://www.tiktok.com/@a/video/1", "https://www.instagram.com/reel/x/",
                    "https://scontent.cdninstagram.com/v.mp4", "https://video.fbcdn.net/v.mp4",
                    "https://x.com/a/status/1", "https://video.twimg.com/v.mp4", "https://www.twitch.tv/videos/1",
                    "https://vimeo.com/123", "https://player.vimeo.com/video/1", "https://www.dailymotion.com/video/x"):
            with self.assertRaises(ui.UrlImportError, msg=url) as cm:
                ui.classify(url)
            self.assertIn("can't be imported", str(cm.exception))
        with self.assertRaises(ui.UrlImportError) as cm:
            ui.classify("https://youtu.be/abc")
        self.assertIn("YouTube Studio", str(cm.exception))


class ResolveTests(unittest.TestCase):
    def test_private_addresses_refused(self):
        for ips in (["127.0.0.1"], ["10.1.2.3"], ["192.168.1.10"], ["172.16.0.1"], ["169.254.169.254"],
                    ["100.64.0.1"], ["0.0.0.0"], ["224.0.0.1"], ["::1"], ["fe80::1"], ["fc00::1"],
                    ["::ffff:10.0.0.1"], ["2002:7f00:0001::1"], ["93.184.216.34", "10.0.0.5"]):
            with self.assertRaises(ui.UrlImportError, msg=ips):
                ui.resolve_public("h.example-cdn.com", fake_resolver({"h.example-cdn.com": ips}))

    def test_public_addresses_ok(self):
        r = ui.resolve_public("h.example-cdn.com", fake_resolver({"h.example-cdn.com": ["93.184.216.34", "2606:4700::1111"]}))
        self.assertEqual(r, ["93.184.216.34", "2606:4700::1111"])

    def test_real_dns_name_pointing_to_loopback(self):
        try:
            socket.getaddrinfo("localtest.me", 443)
        except OSError:
            self.skipTest("no DNS")
        with self.assertRaises(ui.UrlImportError):
            ui.resolve_public("localtest.me")


class OpenTests(unittest.TestCase):
    def open(self, url, routes, allow_own=False):
        net = FakeNet(routes)
        out = ui.open_video(url, allow_own, resolver=fake_resolver(PUBLIC), connection_factory=net.factory)
        return out, net

    def test_redirects_rechecked_and_pinned(self):
        routes = {("archive.org", "/download/x/v.mp4"): FakeResp(302, {"Location": "https://ia800.us.archive.org/1/v.mp4"}),
                  ("ia800.us.archive.org", "/1/v.mp4"): FakeResp(200, {"Content-Type": "video/mp4"}, MP4_HEAD)}
        (resp, _c, final, info), net = self.open("https://archive.org/download/x/v.mp4", routes)
        self.assertEqual(resp.status, 200)
        self.assertEqual(final, "https://ia800.us.archive.org/1/v.mp4")
        self.assertEqual(net.connected, [("archive.org", "207.241.224.2"), ("ia800.us.archive.org", "207.241.227.80")])

    def test_redirect_to_private_address_blocked(self):
        routes = {("files.example-cdn.com", "/v.mp4"): FakeResp(302, {"Location": "https://evil.example-cdn.com/admin"})}
        with self.assertRaises(ui.UrlImportError) as cm:
            self.open("https://files.example-cdn.com/v.mp4", routes, allow_own=True)
        self.assertIn("private", str(cm.exception))

    def test_redirect_to_ip_or_platform_blocked(self):
        for loc in ("http://127.0.0.1/", "https://169.254.169.254/latest", "https://www.youtube.com/watch?v=x",
                    "file:///etc/passwd"):
            routes = {("files.example-cdn.com", "/v.mp4"): FakeResp(301, {"Location": loc})}
            with self.assertRaises(ui.UrlImportError, msg=loc):
                self.open("https://files.example-cdn.com/v.mp4", routes, allow_own=True)

    def test_mixed_dns_answer_blocked(self):
        with self.assertRaises(ui.UrlImportError):
            self.open("https://mixed.example-cdn.com/v.mp4", {}, allow_own=True)

    def test_licensed_redirect_elsewhere_needs_permission(self):
        routes = {("archive.org", "/v.mp4"): FakeResp(302, {"Location": "https://files.example-cdn.com/v.mp4"}),
                  ("files.example-cdn.com", "/v.mp4"): FakeResp(200, {"Content-Type": "video/mp4"}, MP4_HEAD)}
        with self.assertRaises(ui.UrlImportError) as cm:
            self.open("https://archive.org/v.mp4", routes)
        self.assertIn("permission", str(cm.exception))
        (resp, *_), _ = self.open("https://archive.org/v.mp4", routes, allow_own=True)
        self.assertEqual(resp.status, 200)

    def test_own_link_needs_confirmation(self):
        with self.assertRaises(ui.UrlImportError):
            self.open("https://files.example-cdn.com/v.mp4", {})

    def test_too_many_redirects(self):
        routes = {("files.example-cdn.com", f"/{i}"): FakeResp(302, {"Location": f"/{i + 1}"}) for i in range(10)}
        with self.assertRaises(ui.UrlImportError) as cm:
            self.open("https://files.example-cdn.com/0", routes, allow_own=True)
        self.assertIn("redirects", str(cm.exception))

    def test_error_statuses(self):
        for status, words in ((403, "login"), (404, "doesn't exist"), (429, "later"), (500, "500")):
            routes = {("files.example-cdn.com", "/v.mp4"): FakeResp(status)}
            with self.assertRaises(ui.UrlImportError) as cm:
                self.open("https://files.example-cdn.com/v.mp4", routes, allow_own=True)
            self.assertIn(words, str(cm.exception))


class ContentTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(dir=str(__import__("app.config", fromlist=["TEMP_DIR"]).TEMP_DIR))
        self.part = os.path.join(self.dir, "x.part")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_headers(self):
        self.assertEqual(ui.check_headers(FakeResp(200, {"Content-Type": "video/mp4", "Content-Length": "1000"}),
                                          10 ** 6, self.dir), (1000, "video/mp4"))
        ui.check_headers(FakeResp(200, {"Content-Type": "application/octet-stream"}), 10 ** 6, self.dir)
        for headers, words in (({"Content-Type": "text/html; charset=utf-8"}, "web page"),
                               ({"Content-Type": "image/png"}, "isn't a video"),
                               ({"Content-Type": "video/mp4", "Content-Length": str(3 * 1024 ** 3)}, "too large"),
                               ({"Content-Type": "video/mp4", "Content-Encoding": "gzip"}, "compressed")):
            with self.assertRaises(ui.UrlImportError, msg=headers) as cm:
                ui.check_headers(FakeResp(200, headers), 2 * 1024 ** 3, self.dir)
            self.assertIn(words, str(cm.exception))

    def test_sniff(self):
        self.assertEqual(ui.sniff_extension(MP4_HEAD), ".mp4")
        self.assertEqual(ui.sniff_extension(WEBM_HEAD), ".webm")
        self.assertEqual(ui.sniff_extension(b"\x00\x00\x00\x14ftypqt  "), ".mov")
        self.assertIsNone(ui.sniff_extension(b"<!DOCTYPE html><html>"))
        self.assertIsNone(ui.sniff_extension(b"PK\x03\x04zipfile......"))

    def test_download_limits_and_signature(self):
        got, ext = ui.download(FakeResp(200, body=MP4_HEAD + b"x" * 5000), self.part, 10 ** 6, None)
        self.assertEqual((got, ext), (len(MP4_HEAD) + 5000, ".mp4"))
        with self.assertRaises(ui.UrlImportError):
            ui.download(FakeResp(200, body=MP4_HEAD + b"x" * 5000), self.part, 1000, None)        # over limit
        with self.assertRaises(ui.UrlImportError):
            ui.download(FakeResp(200, body=b"<html>not a video</html>" * 10), self.part, 10 ** 6, None)
        with self.assertRaises(ui.UrlImportError):
            ui.download(FakeResp(200, body=MP4_HEAD), self.part, 10 ** 6, 10 ** 5)            # truncated
        with self.assertRaises(ui.ImportCancelled):
            ui.download(FakeResp(200, body=MP4_HEAD * 10), self.part, 10 ** 6, None, cancelled=lambda: True)

    def test_filename(self):
        self.assertEqual(ui._filename_from({"Content-Disposition": 'attachment; filename="../../evil.mp4"'}, "https://a.b/x"),
                         "evil.mp4")
        self.assertEqual(ui._filename_from({}, "https://a.b/dir/My%20Talk.mp4?x=1"), "My Talk.mp4")


if __name__ == "__main__":
    unittest.main()


class ShareLinkTests(unittest.TestCase):
    HOSTS = {"drive.usercontent.google.com": ["142.250.1.10"], "accounts.google.com": ["142.250.1.11"],
             "www.dropbox.com": ["162.125.1.18"], "uc.dropboxusercontent.com": ["162.125.1.19"]}

    def open(self, url, routes):
        net = FakeNet(routes)
        return ui.open_video(url, True, resolver=fake_resolver(self.HOSTS), connection_factory=net.factory), net

    def test_conversions_and_folders(self):
        self.assertEqual(ui.share_link_to_direct("https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view?usp=sharing"),
                         "https://drive.usercontent.google.com/download?id=1AbCdEfGhIjKlMn&export=download")
        self.assertTrue(ui.share_link_to_direct("https://www.dropbox.com/scl/fi/x/v.mp4?rlkey=k&dl=0").endswith("dl=1"))
        for folder in ("https://drive.google.com/drive/folders/1AbCdEfGhIjKl", "https://www.dropbox.com/sh/abc/def",
                       "https://www.dropbox.com/scl/fo/abc/def?rlkey=x"):
            with self.assertRaises(ui.UrlImportError) as cm:
                ui.classify(folder)
            self.assertIn("folder", str(cm.exception))

    def test_drive_large_file_page_followed(self):
        page = ('<html><form id="download-form" action="https://drive.usercontent.google.com/download" method="get">'
                '<input type="hidden" name="id" value="1AbCdEfGhIjKlMn"><input type="hidden" name="export" value="download">'
                '<input type="hidden" name="confirm" value="t"><input type="hidden" name="uuid" value="u-1"></form></html>')
        first = "/download?id=1AbCdEfGhIjKlMn&export=download"
        routes = {("drive.usercontent.google.com", first): FakeResp(200, {"Content-Type": "text/html"}, page.encode()),
                  ("drive.usercontent.google.com", "/download?id=1AbCdEfGhIjKlMn&export=download&confirm=t&uuid=u-1"):
                      FakeResp(200, {"Content-Type": "video/mp4"}, MP4_HEAD)}
        (resp, _c, final, _i), _ = self.open("https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view", routes)
        self.assertEqual(resp.status, 200)
        self.assertIn("confirm=t", final)

    def test_drive_not_shared(self):
        routes = {("drive.usercontent.google.com", "/download?id=1AbCdEfGhIjKlMn&export=download"):
                      FakeResp(302, {"Location": "https://accounts.google.com/v3/signin/identifier?continue=x"}),
                  ("accounts.google.com", "/v3/signin/identifier?continue=x"): FakeResp(200, {"Content-Type": "text/html"}, b"<html>sign in</html>")}
        with self.assertRaises(ui.UrlImportError) as cm:
            self.open("https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view", routes)
        self.assertIn("Anyone with the link", str(cm.exception))

    def test_dropbox_page_instead_of_file(self):
        routes = {("www.dropbox.com", "/scl/fi/x/v.mp4?rlkey=k&dl=1"): FakeResp(200, {"Content-Type": "text/html"}, b"<html>gone</html>")}
        with self.assertRaises(ui.UrlImportError) as cm:
            self.open("https://www.dropbox.com/scl/fi/x/v.mp4?rlkey=k&dl=0", routes)
        self.assertIn("Dropbox", str(cm.exception))
