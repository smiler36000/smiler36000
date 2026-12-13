"""YouTube Publishing Studio tests.

SIMULATED: every Google / YouTube response here comes from FakeGoogle, an
httpx2.MockTransport that imitates the documented behaviour of Google's
OAuth and YouTube Data API v3 endpoints (resumable uploads with 308 /
Range, 404 for an expired session, quotaExceeded, thumbnails.set...).
Nothing is sent to Google and no real channel is involved; a real upload
needs the owner's Google Cloud OAuth client and a channel (YOUTUBE_STUDIO.md).

In-memory database (StaticPool); files in ClipPilotData/temp/tests.
"""

import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx2  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import config  # noqa: E402
from app import database as D  # noqa: E402
from app.api import youtube as api  # noqa: E402
from app.services.accounts import CurrentUser  # noqa: E402
from app.services.studio import thumbnails as th  # noqa: E402
from app.services.youtube import crypto, google, publisher as pb, quota  # noqa: E402

UPLOAD_ID = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=SESSION"


class FakeGoogle:
    """SIMULATED Google endpoints (stateful)."""

    def __init__(self):
        self.calls = []                 # (method, path)
        self.sessions = 0               # resumable sessions started (videos.insert calls)
        self.received = bytearray()     # bytes the "server" stored for the current session
        self.bytes_put = 0              # every byte sent in chunk PUTs (to prove nothing is re-sent)
        self.size = None
        self.session_alive = True
        self.cut_after = None           # simulate a dropped connection once this many bytes are stored
        self.force_private = False
        self.insert_error = None        # (status, reason)
        self.thumb_error = None
        self.refresh_error = None
        self.granted = f"{google.SCOPE_UPLOAD} {google.SCOPE_READONLY}"
        self.thumbs = 0
        self.revoked = []
        self.last_resource = None
        self.channel_items = [{"id": "UC_alice", "snippet": {"title": "Alice Channel",
                                                             "thumbnails": {"default": {"url": "https://yt3.example/a.jpg"}}}}]

    def _err(self, status, reason, message="error"):
        return httpx2.Response(status, json={"error": {"code": status, "message": message,
                                                       "errors": [{"reason": reason, "message": message}]}})

    def handler(self, req: httpx2.Request) -> httpx2.Response:
        url = urlparse(str(req.url))
        self.calls.append((req.method, url.path))
        if url.netloc == "oauth2.googleapis.com" and url.path == "/token":
            form = parse_qs(req.content.decode())
            if form["grant_type"][0] == "authorization_code":
                if form["code"][0] != "good-code":
                    return httpx2.Response(400, json={"error": "invalid_grant", "error_description": "Bad code"})
                return httpx2.Response(200, json={"access_token": "ACCESS-1", "refresh_token": "REFRESH-SECRET-1",
                                                  "expires_in": 3599, "scope": self.granted, "token_type": "Bearer"})
            if self.refresh_error:
                return httpx2.Response(400, json={"error": self.refresh_error})
            return httpx2.Response(200, json={"access_token": "ACCESS-2", "expires_in": 3599, "scope": self.granted})
        if url.netloc == "oauth2.googleapis.com" and url.path == "/revoke":
            self.revoked.append(parse_qs(req.content.decode())["token"][0])
            return httpx2.Response(200)
        if url.path == "/youtube/v3/channels":
            return httpx2.Response(200, json={"items": self.channel_items})
        if url.path == "/youtube/v3/videos" and req.method == "GET":
            return httpx2.Response(200, json={"items": [{"id": "VID123", "status": {"privacyStatus": "public",
                                                                                    "uploadStatus": "processed"},
                                                         "processingDetails": {"processingStatus": "succeeded"}}]})
        if url.path == "/upload/youtube/v3/videos" and req.method == "POST":
            assert "uploadType=resumable" in str(req.url)
            assert req.headers["authorization"].startswith("Bearer ")
            if self.insert_error:
                return self._err(*self.insert_error)
            self.sessions += 1
            self.size = int(req.headers["x-upload-content-length"])
            self.received = bytearray()
            self.session_alive = True
            self.last_resource = json.loads(req.content)
            return httpx2.Response(200, headers={"Location": UPLOAD_ID + str(self.sessions)})
        if url.path == "/upload/youtube/v3/videos" and req.method == "PUT":
            if not self.session_alive or not str(req.url).endswith(str(self.sessions)):
                return httpx2.Response(404, json={"error": {"code": 404, "message": "Session expired"}})
            cr = req.headers["content-range"]
            if cr.startswith("bytes */"):
                return self._state()
            first = int(cr.split(" ")[1].split("-")[0])
            assert first == len(self.received), f"chunk starts at {first}, server has {len(self.received)}"
            body = req.content
            self.bytes_put += len(body)
            if self.cut_after is not None and len(self.received) + len(body) > self.cut_after:
                keep = self.cut_after - len(self.received)
                self.received += body[:keep]
                self.cut_after = None
                raise httpx2.ConnectError("connection dropped", request=req)
            self.received += body
            return self._state()
        if url.path == "/upload/youtube/v3/thumbnails/set":
            if self.thumb_error:
                return self._err(*self.thumb_error)
            self.thumbs += 1
            return httpx2.Response(200, json={"items": [{"default": {"url": "https://i.ytimg.com/x.jpg"}}]})
        return httpx2.Response(404, json={"error": {"code": 404, "message": f"unexpected {url.path}"}})

    def _state(self):
        if len(self.received) >= self.size:
            asked = self.last_resource["status"]["privacyStatus"]
            return httpx2.Response(201, json={"id": "VID123", "status": {
                "privacyStatus": "private" if self.force_private else asked, "uploadStatus": "uploaded"}})
        h = {"Range": f"bytes=0-{len(self.received) - 1}"} if self.received else {}
        return httpx2.Response(308, headers=h)


class Base(unittest.TestCase):
    def setUp(self):
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(eng.dispose)

        @event.listens_for(eng, "connect")
        def _fk(conn, _rec):
            conn.execute("PRAGMA foreign_keys=ON")

        D.Base.metadata.create_all(eng)
        self.Session = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
        for target in (D, api):
            p = mock.patch.object(target, "SessionLocal", self.Session)
            p.start()
            self.addCleanup(p.stop)
        self.tmp = tempfile.mkdtemp(dir=str(config.TEMP_DIR))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for obj, name, val in ((config, "YOUTUBE_DIR", _p(self.tmp, "youtube")), (th, "STUDIO_DIR", _p(self.tmp, "studio")),
                               (config, "GOOGLE_CLIENT_ID", "client-id.apps.googleusercontent.com"),
                               (config, "GOOGLE_CLIENT_SECRET", "client-secret"),
                               (config, "TOKEN_KEY", "A" * 43), (google, "CHUNK", 256 * 1024),
                               (pb, "BACKOFF", ()), (pb, "THUMB_WAIT_POLLS", 1), (pb, "THUMB_WAIT_SECONDS", 0),
                               (config, "YOUTUBE_DAILY_UPLOADS", 100), (config, "YOUTUBE_DAILY_UNITS", 10000)):
            p = mock.patch.object(obj, name, val)
            p.start()
            self.addCleanup(p.stop)
        crypto.reset_key_cache()
        self.addCleanup(crypto.reset_key_cache)
        self.fake = FakeGoogle()
        google.set_transport(httpx2.MockTransport(self.fake.handler))
        self.addCleanup(google.set_transport, None)
        self.submitted = []
        p = mock.patch.object(api.publish_manager, "submit", lambda kind, i, owner_id=None: self.submitted.append((kind, i)))
        p.start()
        self.addCleanup(p.stop)
        with self.Session() as db:
            self.alice = D.User(username="alice", role="user")
            self.bob = D.User(username="bob", role="user")
            db.add_all([self.alice, self.bob])
            db.commit()
        self.ua = CurrentUser(id=self.alice.id, username="alice", role="user")
        self.ub = CurrentUser(id=self.bob.id, username="bob", role="user")

    def udb(self, uid):
        db = self.Session()
        db.info["user_id"] = uid
        self.addCleanup(db.close)
        return db

    def make_clip(self, uid, size=700_000, name="p"):
        db = self.udb(uid)
        p = D.Project(name=f"{name}-{uid}-{os.urandom(3).hex()}", storage_path="x")
        db.add(p); db.commit()
        v = D.Video(project_id=p.id, filename="v", original_path="v", storage_path="v", duration=60, file_size=1)
        db.add(v); db.commit()
        c = D.Clip(project_id=p.id, video_id=v.id, start_time=0, end_time=20, duration=20, score=1, title="Real clip title")
        db.add(c); db.commit()
        path = os.path.join(self.tmp, f"clip_{c.id}_9x16.mp4")
        with open(path, "wb") as f:
            f.write(os.urandom(size))
        e = D.Export(clip_id=c.id, export_path=path, status="completed", progress=100)
        db.add(e); db.commit()
        pb.save_draft(db, c, {"title": "My title", "description": "About the topic", "hashtags": ["#Topic"],
                              "tags": ["topic", "two words"], "privacy": "public", "category_id": "27"})
        return c.id, e.id

    def connect(self, user):
        db = self.udb(user.id)
        state = None
        with mock.patch.object(api.secrets, "token_urlsafe", return_value=f"state-{user.id}-{os.urandom(4).hex()}"):
            out = api.connect(api.ConnectBody(origin=None), _Req(), db=db, user=user)
        state = parse_qs(urlparse(out["url"]).query)["state"][0]
        return state, out

    def connected(self, user):
        state, _ = self.connect(user)
        dest, params = api.complete_oauth(user, state, "good-code", "")
        self.assertEqual(params, {"connected": "1"})

    def png(self, w=1280, h=720, fmt="PNG"):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (w, h), (200, 30, 30)).save(buf, fmt)
        return buf.getvalue()

    def publish(self, user, clip_ids):
        return api.publish(api.PublishBody(clip_ids=clip_ids, confirm=True), db=self.udb(user.id), user=user)

    def pub(self, pid):
        with self.Session() as db:
            return db.get(D.YouTubePublication, pid)

    def run_job(self, pid, cancel=None):
        pb.run_publish_job(pid, cancel or threading.Event())
        return self.pub(pid)


def _p(*a):
    from pathlib import Path
    return Path(*a)


class _Req:
    """Enough of a Starlette request for _return_origin()."""
    class url:  # noqa: N801
        scheme = "http"
    headers = {"host": "127.0.0.1:8000"}


# ---------------------------------------------------------------- crypto

class CryptoTests(Base):
    def test_round_trip_and_random_nonce(self):
        a, b = crypto.encrypt("REFRESH-SECRET"), crypto.encrypt("REFRESH-SECRET")
        self.assertNotEqual(a, b)
        self.assertNotIn("REFRESH", a)
        self.assertEqual(crypto.decrypt(a), "REFRESH-SECRET")

    @unittest.skipIf(crypto._aesgcm_class() is None, "cryptography package not installed (AES-GCM path)")
    def test_aes_gcm_v2(self):
        t = crypto.encrypt("REFRESH-SECRET")
        self.assertTrue(t.startswith("v2:"))
        self.assertEqual(crypto.decrypt(t), "REFRESH-SECRET")
        raw = bytearray(crypto.base64.urlsafe_b64decode(t[3:]))
        raw[15] ^= 1
        with self.assertRaises(crypto.TokenCryptoError):
            crypto.decrypt("v2:" + crypto.base64.urlsafe_b64encode(bytes(raw)).decode())
        with self.assertRaises(crypto.TokenCryptoError):
            crypto.decrypt(t, key=b"x" * 32)
        old = crypto.encrypt("legacy", prefer_v2=False)            # stdlib values stay readable
        self.assertTrue(old.startswith("v1:"))
        self.assertEqual(crypto.decrypt(old), "legacy")

    def test_tampering_and_wrong_key_refused(self):
        t = crypto.encrypt("secret-token", prefer_v2=False)
        raw = bytearray(crypto.base64.urlsafe_b64decode(t[3:]))
        raw[20] ^= 1
        with self.assertRaises(crypto.TokenCryptoError):
            crypto.decrypt("v1:" + crypto.base64.urlsafe_b64encode(bytes(raw)).decode())
        with self.assertRaises(crypto.TokenCryptoError):
            crypto.decrypt(t, key=b"x" * 32)

    def test_key_file_generated_once(self):
        with mock.patch.object(config, "TOKEN_KEY", ""), mock.patch.object(config, "SECRETS_DIR", _p(self.tmp, "secrets")):
            crypto.reset_key_cache()
            t = crypto.encrypt("abc")
            k1 = (_p(self.tmp, "secrets") / "token.key").read_text()
            crypto.reset_key_cache()
            self.assertEqual(crypto.decrypt(t), "abc")
            self.assertEqual((_p(self.tmp, "secrets") / "token.key").read_text(), k1)

    def test_tokens_stored_encrypted_and_never_returned(self):
        self.connected(self.ua)
        with self.Session() as db:
            c = db.query(D.YouTubeConnection).one()
            self.assertNotIn("REFRESH-SECRET-1", c.refresh_token_enc)
            self.assertNotIn("ACCESS-1", c.access_token_enc)
            self.assertEqual(crypto.decrypt(c.refresh_token_enc), "REFRESH-SECRET-1")
        out = json.dumps(api.status(db=self.udb(self.alice.id)), default=str)
        out += json.dumps(api.library(db=self.udb(self.alice.id)), default=str)
        for secret in ("REFRESH-SECRET-1", "ACCESS-1", "client-secret", "v1:", "v2:"):
            self.assertNotIn(secret, out)


# ---------------------------------------------------------------- OAuth

class OAuthTests(Base):
    def test_authorization_url_minimum_scopes(self):
        _state, out = self.connect(self.ua)
        q = parse_qs(urlparse(out["url"]).query)
        self.assertEqual(set(q["scope"][0].split()), {google.SCOPE_UPLOAD, google.SCOPE_READONLY})
        self.assertEqual(q["access_type"], ["offline"])
        self.assertEqual(q["redirect_uri"], ["http://127.0.0.1:8000/api/youtube/oauth/callback"])

    def test_only_state_hash_stored(self):
        state, _ = self.connect(self.ua)
        with self.Session() as db:
            row = db.query(D.YouTubeOAuthState).one()
            self.assertEqual(row.state_hash, crypto.sha256_hex(state))
            self.assertNotEqual(row.state_hash, state)

    def test_success_stores_channel(self):
        self.connected(self.ua)
        st = api.status(db=self.udb(self.alice.id))
        self.assertEqual(st["connection"]["channel_title"], "Alice Channel")
        self.assertEqual(st["connection"]["channel_thumbnail"], "https://yt3.example/a.jpg")

    def test_unknown_state_rejected(self):
        self.connect(self.ua)
        _d, params = api.complete_oauth(self.ua, "forged-state", "good-code", "")
        self.assertIn("youtube_error", params)
        self.assertNotIn(("POST", "/token"), self.fake.calls)

    def test_state_single_use(self):
        state, _ = self.connect(self.ua)
        self.assertEqual(api.complete_oauth(self.ua, state, "good-code", "")[1], {"connected": "1"})
        self.assertIn("youtube_error", api.complete_oauth(self.ua, state, "good-code", "")[1])

    def test_expired_state(self):
        state, _ = self.connect(self.ua)
        with self.Session() as db:
            db.query(D.YouTubeOAuthState).update({"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)})
            db.commit()
        self.assertIn("expired", api.complete_oauth(self.ua, state, "good-code", "")[1]["youtube_error"])

    def test_csrf_other_user_cannot_complete(self):
        """bob's browser lands on a callback with alice's state (or vice versa): nothing is connected."""
        state, _ = self.connect(self.ua)
        _d, params = api.complete_oauth(self.ub, state, "good-code", "")
        self.assertIn("different ClipPilot account", params["youtube_error"])
        with self.Session() as db:
            self.assertEqual(db.query(D.YouTubeConnection).count(), 0)
        self.assertNotIn(("POST", "/token"), self.fake.calls)

    def test_not_signed_in(self):
        state, _ = self.connect(self.ua)
        self.assertIn("Sign in", api.complete_oauth(None, state, "good-code", "")[1]["youtube_error"])

    def test_missing_scope_revoked(self):
        self.fake.granted = google.SCOPE_READONLY
        state, _ = self.connect(self.ua)
        params = api.complete_oauth(self.ua, state, "good-code", "")[1]
        self.assertIn("both permissions", params["youtube_error"])
        self.assertIn("REFRESH-SECRET-1", self.fake.revoked)

    def test_user_cancelled(self):
        state, _ = self.connect(self.ua)
        self.assertIn("cancelled", api.complete_oauth(self.ua, state, "", "access_denied")[1]["youtube_error"])

    def test_disconnect_revokes_and_wipes(self):
        self.connected(self.ua)
        api.disconnect(db=self.udb(self.alice.id))
        self.assertIn("REFRESH-SECRET-1", self.fake.revoked)
        with self.Session() as db:
            c = db.query(D.YouTubeConnection).one()
            self.assertEqual(c.status, "disconnected")
            self.assertIsNone(c.refresh_token_enc)

    def test_redirect_target_limited(self):
        req = _Req()
        self.assertEqual(api._return_origin(req, "https://evil.example"), "")
        self.assertEqual(api._return_origin(req, "http://127.0.0.1:8000"), "http://127.0.0.1:8000")

    def test_revoked_refresh_token_needs_reconnect(self):
        self.connected(self.ua)
        cid, _ = self.make_clip(self.alice.id)
        pid = self.publish(self.ua, [cid])["queued"][0]["id"]
        with self.Session() as db:
            db.query(D.YouTubeConnection).update({"access_expires_at": datetime.now(timezone.utc)})
            db.commit()
        self.fake.refresh_error = "invalid_grant"
        p = self.run_job(pid)
        self.assertEqual((p.status, p.error_code), ("failed", "reconnect"))
        self.assertEqual(self.fake.sessions, 0)
        with self.Session() as db:
            self.assertEqual(db.query(D.YouTubeConnection).one().status, "needs_reconnect")


# ---------------------------------------------------------------- uploads

class UploadTests(Base):
    def setUp(self):
        super().setUp()
        self.connected(self.ua)
        self.cid, self.eid = self.make_clip(self.alice.id)

    def test_requires_confirmation(self):
        with self.assertRaises(api.HTTPException) as e:
            api.publish(api.PublishBody(clip_ids=[self.cid]), db=self.udb(self.alice.id), user=self.ua)
        self.assertEqual(e.exception.status_code, 400)
        self.assertEqual(self.submitted, [])

    def test_full_upload_in_chunks(self):
        out = self.publish(self.ua, [self.cid])
        self.assertEqual(len(out["queued"]), 1)
        p = self.run_job(out["queued"][0]["id"])
        self.assertEqual(p.status, "completed", p.message)
        self.assertEqual(p.video_id, "VID123")
        self.assertEqual(self.fake.sessions, 1)
        self.assertEqual(self.fake.bytes_put, 700_000)
        self.assertIsNone(p.upload_session_enc)
        res = self.fake.last_resource
        self.assertEqual(res["status"], {"privacyStatus": "public", "selfDeclaredMadeForKids": False})
        self.assertEqual(res["snippet"]["categoryId"], "27")
        self.assertIn("#Topic", res["snippet"]["description"])
        self.assertEqual(res["snippet"]["tags"], ["topic", "two words"])

    def test_resume_after_interruption(self):
        """Connection drops mid-upload; the retry asks Google how far it got and sends only the rest."""
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        self.fake.cut_after = 300_000
        p = self.run_job(pid)
        self.assertEqual(p.status, "failed")
        self.assertIn("temporar", p.message)              # the queue retries it automatically
        self.assertIsNotNone(p.upload_session_enc)        # session kept for resuming
        self.assertNotIn("upload_id", p.upload_session_enc)
        api.retry(pid, db=self.udb(self.alice.id))
        p = self.run_job(pid)
        self.assertEqual(p.status, "completed", p.message)
        self.assertEqual(self.fake.sessions, 1)           # no second videos.insert
        self.assertEqual(bytes(self.fake.received), open(p.file_path, "rb").read())
        # bytes sent twice: only the part of the dropped chunk the server never stored
        self.assertLess(self.fake.bytes_put, 700_000 + google.CHUNK)

    def test_expired_session_starts_new(self):
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        self.fake.cut_after = 300_000
        self.run_job(pid)
        self.fake.session_alive = False                   # Google forgot the session (404)
        p = self.run_job(pid)                             # sees the 404 and starts a fresh session
        self.assertEqual(p.status, "completed", p.message)
        self.assertEqual(self.fake.sessions, 2)
        self.assertIsNone(p.upload_session_enc)

    def test_session_expiring_mid_upload(self):
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        orig = self.fake._state

        def expire_after_first_chunk():
            r = orig()
            self.fake.session_alive = False
            return r
        with mock.patch.object(self.fake, "_state", expire_after_first_chunk):
            p = self.run_job(pid)
        self.assertEqual(p.status, "failed")
        self.assertIn("temporary", p.message)
        self.assertIsNone(p.upload_session_enc)
        p = self.run_job(pid)
        self.assertEqual(p.status, "completed", p.message)
        self.assertEqual(self.fake.sessions, 2)

    def test_duplicate_prevented(self):
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        again = self.publish(self.ua, [self.cid])
        self.assertEqual(again["queued"], [])
        self.assertIn("Already being published", again["skipped"][0]["reason"])
        self.run_job(pid)
        again = self.publish(self.ua, [self.cid, self.cid])
        self.assertEqual(again["queued"], [])
        self.assertEqual(again["skipped"][0]["video_id"], "VID123")
        self.assertEqual(self.fake.sessions, 1)
        with self.Session() as db:
            self.assertEqual(db.query(D.YouTubePublication).count(), 1)

    def test_rerun_after_video_exists_never_reuploads(self):
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        self.run_job(pid)
        with self.Session() as db:
            db.query(D.YouTubePublication).update({"status": "failed"})
            db.commit()
        api.retry(pid, db=self.udb(self.alice.id))
        p = self.run_job(pid)
        self.assertEqual(p.status, "completed")
        self.assertEqual(self.fake.sessions, 1)

    def test_local_quota_exhausted(self):
        with self.Session() as db:
            db.add(D.YouTubeQuota(day=quota.pacific_day(), uploads_used=100, units_used=0))
            db.commit()
        with self.assertRaises(api.HTTPException) as e:
            self.publish(self.ua, [self.cid])
        self.assertEqual(e.exception.status_code, 429)
        self.assertIn("midnight Pacific", e.exception.detail)
        self.assertEqual(self.fake.sessions, 0)

    def test_quota_runs_out_between_queue_and_upload(self):
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        with self.Session() as db:
            db.add(D.YouTubeQuota(day=quota.pacific_day(), uploads_used=100, units_used=0))
            db.commit()
        p = self.run_job(pid)
        self.assertEqual((p.status, p.error_code), ("failed", "quota_uploads"))
        self.assertEqual(self.fake.sessions, 0)

    def test_google_quota_exceeded(self):
        self.fake.insert_error = (403, "quotaExceeded")
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        p = self.run_job(pid)
        self.assertEqual((p.status, p.error_code), ("failed", "quotaExceeded"))
        self.assertIn("midnight Pacific", p.message)
        from app.utils.job_manager import is_transient
        self.assertFalse(is_transient(p.message))          # not retried pointlessly
        with self.Session() as db:
            self.assertTrue(db.get(D.YouTubeQuota, quota.pacific_day()).units_exhausted)

    def test_upload_limit_exceeded(self):
        self.fake.insert_error = (400, "uploadLimitExceeded")
        p = self.run_job(self.publish(self.ua, [self.cid])["queued"][0]["id"])
        self.assertEqual(p.error_code, "uploadLimitExceeded")
        self.assertEqual(quota.summary(self.Session())["uploads_left"], 0)

    def test_privacy_downgrade_detected(self):
        self.fake.force_private = True
        p = self.run_job(self.publish(self.ua, [self.cid])["queued"][0]["id"])
        self.assertEqual((p.status, p.privacy, p.privacy_result), ("completed", "public", "private"))
        self.assertIn("set it to private", p.message)
        self.assertTrue(api.status(db=self.udb(self.alice.id))["connection"]["privacy_locked"])

    def test_bulk_continues_after_one_failure(self):
        cid2, _ = self.make_clip(self.alice.id)
        out = self.publish(self.ua, [self.cid, cid2])
        os.remove(self.pub(out["queued"][0]["id"]).file_path)          # first one's file is gone
        p1 = self.run_job(out["queued"][0]["id"])
        p2 = self.run_job(out["queued"][1]["id"])
        self.assertEqual((p1.status, p2.status), ("failed", "completed"))
        self.assertIn("moved or deleted", p1.message)

    def test_unrendered_clip_skipped(self):
        db = self.udb(self.alice.id)
        db.query(D.Export).update({"status": "failed"})
        db.commit()
        out = self.publish(self.ua, [self.cid])
        self.assertEqual(out["queued"], [])
        self.assertIn("Render", out["skipped"][0]["reason"])

    def test_cancel_then_retry_resumes(self):
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        ev = threading.Event()
        orig = google.put_chunk

        def put_then_cancel(*a, **k):
            r = orig(*a, **k)
            ev.set()
            return r
        with mock.patch.object(google, "put_chunk", put_then_cancel):
            p = self.run_job(pid, ev)
        self.assertEqual(p.status, "cancelled")
        api.retry(pid, db=self.udb(self.alice.id))
        p = self.run_job(pid)
        self.assertEqual(p.status, "completed")
        self.assertEqual(self.fake.sessions, 1)


# ---------------------------------------------------------------- thumbnails

class ThumbnailTests(Base):
    def setUp(self):
        super().setUp()
        self.connected(self.ua)
        self.cid, _ = self.make_clip(self.alice.id)
        self.db = self.udb(self.alice.id)
        self.clip = self.db.get(D.Clip, self.cid)

    def test_validation(self):
        with self.assertRaises(pb.ThumbnailRejected):
            pb.validate_image(b"GIF89a....")
        with self.assertRaises(pb.ThumbnailRejected):
            pb.validate_image(b"\xff\xd8\xff" + b"0" * (2 * 1024 * 1024))
        with self.assertRaises(pb.ThumbnailRejected):
            pb.validate_image(self.png(320, 180))
        with self.assertRaises(pb.ThumbnailRejected):              # PNG header, not a PNG
            pb.validate_image(b"\x89PNG\r\n\x1a\n" + b"junk" * 100)
        mime, ext, w, h, warn = pb.validate_image(self.png(1280, 720))
        self.assertEqual((mime, ext, warn), ("image/png", "png", []))
        self.assertTrue(pb.validate_image(self.png(1000, 1000))[4])   # not 16:9: warning, still allowed
        self.assertEqual(pb.validate_image(self.png(1280, 720, "JPEG"))[0], "image/jpeg")

    def test_upload_route_rejects_oversize(self):
        class F:
            filename = "big.jpg"

            async def read(self, n):
                return b"\xff\xd8\xff" + b"0" * n
        import asyncio
        with self.assertRaises(api.HTTPException) as e:
            asyncio.run(api.thumb_upload(self.cid, F(), db=self.db))
        self.assertIn("2 MB", e.exception.detail)

    def test_thumbnail_set_after_upload(self):
        pb.store_thumbnail(self.db, self.clip, self.png(), "upload")
        p = self.run_job(self.publish(self.ua, [self.cid])["queued"][0]["id"])
        self.assertEqual((p.status, p.thumbnail_status), ("completed", "uploaded"))
        order = [c for c in self.fake.calls if c[1].startswith("/upload/")]
        self.assertEqual(order[0], ("POST", "/upload/youtube/v3/videos"))
        self.assertEqual(order[-1], ("POST", "/upload/youtube/v3/thumbnails/set"))

    def test_thumbnail_failure_reported_separately(self):
        pb.store_thumbnail(self.db, self.clip, self.png(), "upload")
        self.fake.thumb_error = (403, "forbidden")
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        p = self.run_job(pid)
        self.assertEqual((p.status, p.video_id, p.thumbnail_status), ("completed", "VID123", "failed"))
        self.assertIn("verified", p.thumbnail_message)
        self.assertEqual(self.fake.thumbs, 0)
        # retry only the thumbnail: no second video upload
        self.fake.thumb_error = None
        api.retry_thumbnail(pid, db=self.udb(self.alice.id))
        self.assertEqual(self.submitted[-1], ("youtube_thumbnail", pid))
        pb.run_thumbnail_job(pid, threading.Event())
        p = self.pub(pid)
        self.assertEqual(p.thumbnail_status, "uploaded")
        self.assertEqual(self.fake.sessions, 1)

    def test_thumbnail_not_marked_uploaded_without_confirmation(self):
        pb.store_thumbnail(self.db, self.clip, self.png(), "upload")
        with mock.patch.object(google, "set_thumbnail", return_value={}):
            p = self.run_job(self.publish(self.ua, [self.cid])["queued"][0]["id"])
        self.assertEqual(p.thumbnail_status, "failed")

    def test_thumbnail_snapshot_per_publication(self):
        pb.store_thumbnail(self.db, self.clip, self.png(), "upload")
        pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]
        p = self.pub(pid)
        self.assertTrue(p.thumbnail_file.startswith(str(config.YOUTUBE_DIR)))
        self.assertTrue(os.path.isfile(p.thumbnail_file))


# ---------------------------------------------------------------- isolation

class IsolationTests(Base):
    def setUp(self):
        super().setUp()
        self.connected(self.ua)
        self.cid, _ = self.make_clip(self.alice.id)
        self.pid = self.publish(self.ua, [self.cid])["queued"][0]["id"]

    def test_bob_sees_nothing(self):
        db = self.udb(self.bob.id)
        self.assertIsNone(api.status(db=db)["connection"])
        self.assertEqual(api.publications(db=db), [])
        self.assertEqual(api.library(db=db)["clips"], [])
        for fn, args in ((api.publication, (self.pid,)), (api.retry, (self.pid,)), (api.cancel, (self.pid,)),
                         (api.retry_thumbnail, (self.pid,)), (api.get_draft, (self.cid,)),
                         (api.publication_thumbnail, (self.pid,)), (api.thumb_file, (self.cid,))):
            with self.assertRaises(api.HTTPException) as e:
                fn(*args, db=db)
            self.assertEqual(e.exception.status_code, 404, fn.__name__)

    def test_bob_cannot_publish_alice_clip(self):
        self.connected(self.ub)
        self.fake.channel_items = [{"id": "UC_bob", "snippet": {"title": "Bob"}}]
        out = self.publish(self.ub, [self.cid])
        self.assertEqual(out["queued"], [])
        self.assertEqual(out["skipped"][0]["reason"], "Clip not found.")

    def test_bob_cannot_use_alice_connection(self):
        with self.assertRaises(api.HTTPException) as e:
            self.publish(self.ub, [self.cid])
        self.assertEqual(e.exception.status_code, 409)       # bob has no connection of his own

    def test_job_refuses_mismatched_owner(self):
        """Even if a row were tampered with, the job checks owners before calling Google."""
        with self.Session() as db:
            db.query(D.YouTubePublication).update({"owner_id": self.bob.id})
            db.commit()
        calls = len(self.fake.calls)
        p = self.run_job(self.pid)
        self.assertEqual((p.status, p.error_code), ("failed", "ownership"))
        self.assertEqual(len(self.fake.calls), calls)


# ---------------------------------------------------------------- quota clock

class QuotaClockTests(unittest.TestCase):
    def test_pacific_day(self):
        utc = timezone.utc
        self.assertEqual(quota.pacific_day(datetime(2026, 1, 15, 7, 59, tzinfo=utc)), "2026-01-14")   # PST
        self.assertEqual(quota.pacific_day(datetime(2026, 1, 15, 8, 0, tzinfo=utc)), "2026-01-15")
        self.assertEqual(quota.pacific_day(datetime(2026, 7, 15, 6, 59, tzinfo=utc)), "2026-07-14")   # PDT
        self.assertEqual(quota.pacific_day(datetime(2026, 7, 15, 7, 0, tzinfo=utc)), "2026-07-15")

    def test_resets_at_is_next_pacific_midnight(self):
        r = quota.resets_at(datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc))
        self.assertEqual(r, datetime(2026, 7, 16, 7, 0, tzinfo=timezone.utc))
        r = quota.resets_at(datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc))
        self.assertEqual(r, datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
