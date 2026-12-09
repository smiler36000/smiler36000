"""Accounts and data isolation (unit level, in-memory database).

Two users, each with a project, video, transcript, job, clip, export,
package, revision, assistant session/message/task and URL import. Every
model is checked through each user's session: they see only their own rows,
can't load, update or delete the other user's rows by id, and new rows get
the right owner."""

import os
import sys
import unittest
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import database as D  # noqa: E402
from app.services import accounts as A  # noqa: E402

MODELS = [D.Project, D.Video, D.VideoSegment, D.Transcript, D.ProcessingJob, D.Clip, D.Export,
          D.YouTubePackage, D.ClipRevision, D.AssistantSession, D.AssistantMessage, D.AssistantTask, D.UrlImport]


class Base(unittest.TestCase):
    def setUp(self):
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(eng, "connect")
        def _fk(conn, _rec):
            conn.execute("PRAGMA foreign_keys=ON")

        D.Base.metadata.create_all(eng)
        self.Session = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
        for target in (A, D):
            p = mock.patch.object(target, "SessionLocal", self.Session)
            p.start()
            self.addCleanup(p.stop)
        with self.Session() as db:
            self.alice = D.User(username="alice", password_hash=A.hash_password("alice-password-1"), role="user")
            self.bob = D.User(username="bob", password_hash=A.hash_password("bob-password-12"), role="user")
            db.add_all([self.alice, self.bob])
            db.commit()
        self.rows = {self.alice.id: self._seed(self.alice.id, "A"), self.bob.id: self._seed(self.bob.id, "B")}

    def user_db(self, uid):
        db = self.Session()
        db.info["user_id"] = uid
        self.addCleanup(db.close)
        return db

    def _seed(self, uid, tag):
        db = self.user_db(uid)              # created through the user's own session: owner set automatically
        p = D.Project(name="Same name", storage_path="x")
        db.add(p); db.commit()
        v = D.Video(project_id=p.id, filename="v", original_path="v", storage_path="v", duration=10, file_size=1)
        db.add(v); db.commit()
        seg = D.VideoSegment(video_id=v.id, offset=0, start=0, end=5, path="s")
        t = D.Transcript(project_id=p.id, video_id=v.id, text=f"secret {tag}", language="en", duration=10)
        j = D.ProcessingJob(project_id=p.id, job_type="analysis", status="completed")
        c = D.Clip(project_id=p.id, video_id=v.id, start_time=0, end_time=5, duration=5, score=1, title=f"clip {tag}")
        db.add_all([seg, t, j, c]); db.commit()
        e = D.Export(clip_id=c.id, export_path="e.mp4", status="completed")
        pk = D.YouTubePackage(clip_id=c.id, status="completed", progress=100, preset="shorts")
        rv = D.ClipRevision(group_id="g", clip_id=c.id, label="x", snapshot={})
        s = D.AssistantSession(project_id=p.id, state={})
        db.add_all([e, pk, rv, s]); db.commit()
        m = D.AssistantMessage(session_id=s.id, role="user", text="hi")
        tk = D.AssistantTask(session_id=None, kind="thumbnails")
        imp = D.UrlImport(url="https://example.com/v.mp4", host="example.com", kind="own")
        db.add_all([m, tk, imp]); db.commit()
        return {D.Project: p.id, D.Video: v.id, D.VideoSegment: seg.id, D.Transcript: t.id, D.ProcessingJob: j.id,
                D.Clip: c.id, D.Export: e.id, D.YouTubePackage: pk.id, D.ClipRevision: rv.id,
                D.AssistantSession: s.id, D.AssistantMessage: m.id, D.AssistantTask: tk.id, D.UrlImport: imp.id}


class IsolationTests(Base):
    def test_owner_set_on_create(self):
        with self.Session() as db:   # unfiltered
            for uid, rows in self.rows.items():
                for model in (D.Project, D.AssistantSession, D.AssistantTask, D.UrlImport):
                    self.assertEqual(db.get(model, rows[model]).owner_id, uid, model.__name__)

    def test_same_project_name_for_two_users(self):
        with self.Session() as db:
            self.assertEqual(db.query(D.Project).filter(D.Project.name == "Same name").count(), 2)

    def test_each_user_sees_only_own_rows(self):
        for uid, rows in self.rows.items():
            db = self.user_db(uid)
            for model in MODELS:
                ids = [x.id for x in db.query(model)]
                self.assertEqual(ids, [rows[model]], f"{model.__name__} for user {uid}")

    def test_get_by_id_of_other_user_is_none(self):
        a, b = self.alice.id, self.bob.id
        db = self.user_db(b)
        for model in MODELS:
            self.assertIsNone(db.get(model, self.rows[a][model]), model.__name__)
            self.assertIsNotNone(db.get(model, self.rows[b][model]), model.__name__)

    def test_bulk_update_and_delete_cannot_touch_other_user(self):
        a, b = self.alice.id, self.bob.id
        db = self.user_db(b)
        n = db.query(D.Clip).update({D.Clip.title: "hacked"}, synchronize_session=False)
        db.query(D.Export).filter(D.Export.id == self.rows[a][D.Export]).delete(synchronize_session=False)
        db.commit()
        self.assertEqual(n, 1)                         # only bob's own clip
        with self.Session() as raw:
            self.assertEqual(raw.get(D.Clip, self.rows[a][D.Clip]).title, "clip A")
            self.assertIsNotNone(raw.get(D.Export, self.rows[a][D.Export]))

    def test_counts_and_joins_are_filtered(self):
        from sqlalchemy import func
        db = self.user_db(self.bob.id)
        self.assertEqual(db.query(func.count(D.Clip.id)).scalar(), 1)
        joined = db.query(D.Export).join(D.Clip, D.Clip.id == D.Export.clip_id).all()
        self.assertEqual([e.id for e in joined], [self.rows[self.bob.id][D.Export]])

    def test_unique_name_is_per_owner(self):
        from app.api.projects import unique_project_name
        self.assertEqual(unique_project_name(self.user_db(self.bob.id), "Same name"), "Same name (2)")
        self.assertEqual(unique_project_name(self.user_db(self.bob.id), "Only alice has this"), "Only alice has this")
        with self.Session() as raw:
            self.assertEqual(unique_project_name(raw, "Same name", self.alice.id), "Same name (2)")

    def test_background_task_inherits_owner_from_session(self):
        with self.Session() as raw:     # a job has no signed-in user
            t = D.AssistantTask(session_id=self.rows[self.alice.id][D.AssistantSession], kind="thumbnails")
            raw.add(t); raw.commit()
            self.assertEqual(t.owner_id, self.alice.id)

    def test_job_session_sees_everything(self):
        with self.Session() as raw:
            self.assertEqual(raw.query(D.Clip).count(), 2)

    def test_project_delete_of_other_user_404(self):
        from fastapi import HTTPException
        from app.api.projects import delete_project
        with self.assertRaises(HTTPException) as e:
            delete_project(self.rows[self.alice.id][D.Project], db=self.user_db(self.bob.id))
        self.assertEqual(e.exception.status_code, 404)


class AccountTests(Base):
    def test_password_hash_roundtrip(self):
        h = A.hash_password("correct horse battery")
        self.assertTrue(h.startswith("scrypt$"))
        self.assertTrue(A.verify_password("correct horse battery", h))
        self.assertFalse(A.verify_password("wrong", h))
        self.assertFalse(A.verify_password("anything", None))
        self.assertNotEqual(h, A.hash_password("correct horse battery"))   # salted

    def test_login_logout_and_token_storage(self):
        token, user = A.login("Alice", "alice-password-1", "1.2.3.4")
        self.assertEqual(user.username, "alice")
        self.assertEqual(A.user_for_token(token).id, self.alice.id)
        with self.Session() as db:
            self.assertEqual(db.query(D.AuthSession).filter(D.AuthSession.token_hash == token).count(), 0)  # only a hash
        A.logout(token)
        self.assertIsNone(A.user_for_token(token))

    def test_wrong_password_and_throttle(self):
        for _ in range(A.FAIL_LIMIT):
            with self.assertRaises(A.AccountError) as e:
                A.login("alice", "nope-nope-nope", "9.9.9.9")
            self.assertEqual(e.exception.status, 401)
        with self.assertRaises(A.AccountError) as e:
            A.login("alice", "alice-password-1", "9.9.9.9")        # right password, but throttled
        self.assertEqual(e.exception.status, 429)
        A.login("alice", "alice-password-1", "8.8.8.8")            # other address unaffected

    def test_expired_session_rejected(self):
        token, _ = A.login("alice", "alice-password-1", "1.1.1.1")
        with self.Session() as db:
            s = db.query(D.AuthSession).one()
            s.expires_at = A.now() - timedelta(seconds=1)
            db.commit()
        self.assertIsNone(A.user_for_token(token))

    def test_disabled_user_cannot_sign_in_or_use_session(self):
        token, _ = A.login("alice", "alice-password-1", "1.1.1.2")
        with self.Session() as db:
            db.get(D.User, self.alice.id).disabled = True
            db.commit()
        self.assertIsNone(A.user_for_token(token))
        with self.assertRaises(A.AccountError):
            A.login("alice", "alice-password-1", "1.1.1.3")

    def test_invite_single_use_and_expiry(self):
        with self.Session() as db:
            code, _ = A.create_invite(db, self.alice.id, "for carol", days=7)
            code2, inv2 = A.create_invite(db, None, "old", days=1)
            inv2.expires_at = A.now() - timedelta(minutes=1)
            db.commit()
        token, carol = A.register(code, "carol", "carol-password-1", "2.2.2.2")
        self.assertEqual(carol.role, "user")
        self.assertEqual(A.user_for_token(token).username, "carol")
        with self.assertRaises(A.AccountError):
            A.register(code, "dave", "dave-password-12", "2.2.2.3")       # used
        with self.assertRaises(A.AccountError):
            A.register(code2, "erin", "erin-password-12", "2.2.2.4")      # expired
        with self.assertRaises(A.AccountError):
            A.register("made-up", "frank", "frank-password-1", "2.2.2.5")

    def test_credential_rules(self):
        for name, pw in (("ab", "long-enough-pw"), ("Has Space", "long-enough-pw"), ("okname", "short"),
                         ("samesame12", "samesame12")):
            with self.assertRaises(A.AccountError):
                A.check_new_credentials(name, pw)
        self.assertEqual(A.check_new_credentials("  Carol_1 ", "long-enough-pw"), "carol_1")

    def test_password_change_ends_other_sessions(self):
        t1, _ = A.login("alice", "alice-password-1", "3.3.3.3")
        t2, _ = A.login("alice", "alice-password-1", "3.3.3.4")
        A.change_password(self.alice.id, "alice-password-1", "a-new-password-9", keep_token=t1)
        self.assertIsNotNone(A.user_for_token(t1))
        self.assertIsNone(A.user_for_token(t2))
        A.login("alice", "a-new-password-9", "3.3.3.5")


class BrandKitTests(unittest.TestCase):
    def test_kits_are_per_owner(self):
        import tempfile
        from pathlib import Path
        from app.services import brand
        with tempfile.TemporaryDirectory(dir=os.environ.get("TEMP")) as tmp, \
                mock.patch.object(brand, "KITS_PATH", Path(tmp) / "kits.json"), \
                mock.patch.object(brand, "BRAND_DIR", Path(tmp)), \
                mock.patch("app.database.owner_user_id", return_value=1):
            a = brand.create_kit("Alice kit", 7)
            b = brand.create_kit("Bob kit", 8)
            old = brand.create_kit("Old kit")                 # pre-accounts kits -> built-in admin
            self.assertEqual([k["id"] for k in brand.list_kits(7)], [a["id"]])
            self.assertIsNone(brand.get_kit(a["id"], 8))
            self.assertEqual(brand.get_kit(b["id"], 8)["name"], "Bob kit")
            self.assertEqual(brand.kit_owner(old), 1)


class DesktopModeTests(unittest.TestCase):
    def test_loopback_detection(self):
        from app.api.auth import _is_loopback
        for host in ("127.0.0.1", "::1", "localhost", "127.5.5.5"):
            self.assertTrue(_is_loopback(host), host)
        for host in ("192.168.1.20", "10.0.0.2", "8.8.8.8", None, "example.com"):
            self.assertFalse(_is_loopback(host), host)


if __name__ == "__main__":
    unittest.main()
