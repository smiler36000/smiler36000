"""Export gallery tests: all projects returned (no four-project cap), filters,
search, sort, per-clip hashtags/thumbnails, hashtag editing, bulk export,
zip contents, and deleting projects/clips that have undo snapshots or
YouTube package records (foreign keys on, like the real database)."""

import io
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api import gallery as g  # noqa: E402
from app.database import (AssistantMessage, AssistantSession, Base, Clip, ClipRevision, Export, Project,  # noqa: E402
                          Video, YouTubePackage)


class GalleryTests(unittest.TestCase):
    def setUp(self):
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(eng, "connect")
        def _fk(conn, _rec):
            conn.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(eng)
        self.db = sessionmaker(bind=eng)()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = datetime(2026, 11, 1, tzinfo=timezone.utc)
        self.projects, self.clips = [], {}
        for i in range(7):                       # more than four projects, oldest first
            p = Project(name=f"Project {i}", storage_path="x", created_at=base + timedelta(days=i))
            self.db.add(p)
            self.db.commit()
            v = Video(project_id=p.id, filename="v.mp4", original_path="v", storage_path="v", duration=100, file_size=1)
            self.db.add(v)
            self.db.commit()
            self.projects.append(p)
            for k in range(2 if i else 0):       # project 0 has no clips yet
                c = Clip(project_id=p.id, video_id=v.id, start_time=k * 30, end_time=k * 30 + 20, duration=20,
                         score=50 + k, title=f"P{i} clip {k}",
                         social_metadata={"hashtags": [f"#Topic{i}{k}"], "description": f"About {i}-{k}"})
                self.db.add(c)
                self.db.commit()
                self.clips[(i, k)] = c
        # Creator Studio selection wins over clip metadata
        c = self.clips[(1, 0)]
        c.studio = {"selected": {"hashtags": ["#StudioTag"], "description": "Studio description", "title_shorts": "YT title"}}
        # a finished export with a real file, a failed one, a running one
        self.mp4 = os.path.join(self.tmp.name, "clip.mp4")
        with open(self.mp4, "wb") as f:
            f.write(b"0" * 2048)
        with open(self.mp4[:-4] + ".srt", "w") as f:
            f.write("1\n00:00:00,000 --> 00:00:01,000\nhi\n")
        self.db.add(Export(clip_id=self.clips[(2, 0)].id, export_path=self.mp4, status="completed"))
        self.db.add(Export(clip_id=self.clips[(3, 0)].id, export_path="missing.mp4", status="failed", message="boom"))
        self.db.add(Export(clip_id=self.clips[(4, 0)].id, export_path="x.mp4", status="processing", progress=40))
        self.db.commit()

    def get(self, **kw):
        args = dict(q=None, status="all", sort="newest", project_id=None, limit=None, offset=0)
        args.update(kw)
        return g.gallery(db=self.db, **args)

    def test_all_projects_returned_newest_first(self):
        r = self.get()
        self.assertEqual(r["total_projects"], 7)
        self.assertEqual([p["id"] for p in r["projects"]], [p.id for p in reversed(self.projects)])
        self.assertIn(self.projects[0].id, [p["id"] for p in r["projects"]])          # oldest, no clips
        r = self.get(sort="oldest")
        self.assertEqual(r["projects"][0]["id"], self.projects[0].id)

    def test_paging_is_opt_in(self):
        self.assertEqual(len(self.get()["projects"]), 7)
        r = self.get(limit=4, offset=4)
        self.assertEqual(len(r["projects"]), 3)
        self.assertEqual(r["total_projects"], 7)

    def test_status_filters(self):
        ids = lambda st: {c["id"] for p in self.get(status=st)["projects"] for c in p["clips"]}  # noqa: E731
        self.assertEqual(ids("completed"), {self.clips[(2, 0)].id})
        self.assertEqual(ids("failed"), {self.clips[(3, 0)].id})
        self.assertEqual(ids("processing"), {self.clips[(4, 0)].id})
        self.assertNotIn(self.clips[(2, 0)].id, ids("ready"))
        r = self.get()
        self.assertEqual(r["counts"]["completed"], 1)
        self.assertEqual(r["counts"]["all"], 12)
        with self.assertRaises(HTTPException):
            self.get(status="bogus")

    def test_search_matches_hashtags_titles_projects(self):
        r = self.get(q="#topic51")
        self.assertEqual([(p["id"], [c["id"] for c in p["clips"]]) for p in r["projects"]],
                         [(self.projects[5].id, [self.clips[(5, 1)].id])])
        r = self.get(q="project 3")
        self.assertEqual([p["id"] for p in r["projects"]], [self.projects[3].id])
        self.assertEqual(len(r["projects"][0]["clips"]), 2)
        self.assertEqual(self.get(q="nothing-like-this")["projects"], [])

    def test_assets_belong_to_their_clip(self):
        cards = {c["id"]: c for p in self.get()["projects"] for c in p["clips"]}
        self.assertEqual(cards[self.clips[(1, 0)].id]["hashtags"], ["#StudioTag"])
        self.assertEqual(cards[self.clips[(1, 0)].id]["hashtag_source"], "creator_studio")
        self.assertEqual(cards[self.clips[(1, 0)].id]["description"], "Studio description")
        self.assertEqual(cards[self.clips[(6, 1)].id]["hashtags"], ["#Topic61"])
        self.assertEqual(cards[self.clips[(6, 1)].id]["hashtag_source"], "clip_metadata")
        self.assertIsNone(cards[self.clips[(6, 1)].id]["thumbnail_url"])           # none: placeholder, not a stand-in
        done = cards[self.clips[(2, 0)].id]
        self.assertTrue(done["files"][0]["file_exists"])

    def test_thumbnail_is_the_clips_own_file(self):
        from app.services.studio import thumbnails as th
        c = self.clips[(5, 0)]
        with mock.patch.object(th, "clip_dir", lambda cid: __import__("pathlib").Path(self.tmp.name) / f"clip_{cid}"):
            d = th.clip_dir(c.id)
            d.mkdir()
            (d / "thumb_abc.jpg").write_bytes(b"jpg")
            c.thumbnail_spec = {"_file": "thumb_abc.jpg", "layers": []}
            self.db.commit()
            cards = {x["id"]: x for p in self.get()["projects"] for x in p["clips"]}
            self.assertIn(f"/clips/{c.id}/thumbnail.jpg?v=thumb_abc.jpg", cards[c.id]["thumbnail_url"])
            self.assertIsNone(cards[self.clips[(5, 1)].id]["thumbnail_url"])

    def test_edit_hashtags_both_sources(self):
        r = g.save_hashtags(self.clips[(1, 0)].id, g.Hashtags(hashtags=["New Tag", "#second", "#second"]), db=self.db)
        self.assertEqual(r["hashtags"], ["#NewTag", "#second"])
        r = g.save_hashtags(self.clips[(6, 0)].id, g.Hashtags(hashtags=["#Edited"]), db=self.db)
        self.db.refresh(self.clips[(6, 0)])
        self.assertEqual(self.clips[(6, 0)].social_metadata["hashtags"], ["#Edited"])
        cards = {x["id"]: x for p in self.get()["projects"] for x in p["clips"]}
        self.assertEqual(cards[self.clips[(6, 0)].id]["hashtags"], ["#Edited"])

    def test_bulk_export_across_projects_skips_running(self):
        ids = [self.clips[(5, 0)].id, self.clips[(6, 1)].id, self.clips[(4, 0)].id]
        with mock.patch("app.api.exports.job_manager.submit") as submit, \
                mock.patch.object(g.shutil, "disk_usage", return_value=mock.Mock(free=10**12)):
            r = g.export_clips(g.ClipIds(clip_ids=ids), db=self.db)
        self.assertEqual([q["clip_id"] for q in r["queued"]], ids[:2])
        self.assertEqual(r["skipped"][0]["clip_id"], ids[2])
        self.assertEqual(submit.call_count, 2)

    def test_zip_has_the_right_files(self):
        with mock.patch.object(g, "TEMP_DIR", __import__("pathlib").Path(self.tmp.name)):
            resp = g.download_zip(clip_ids=f"{self.clips[(2, 0)].id},{self.clips[(6, 0)].id}", project_id=None,
                                  completed=False, videos_only=False, db=self.db)
            with zipfile.ZipFile(resp.path) as z:
                names = z.namelist()
                txt = z.read(next(n for n in names if n.startswith(f"{self.clips[(6, 0)].id}_"))).decode()
            os.remove(resp.path)
        self.assertTrue(any(n.endswith("/clip.mp4") for n in names))
        self.assertTrue(any(n.endswith("/clip.srt") for n in names))
        self.assertIn("#Topic60", txt)
        with self.assertRaises(HTTPException):     # nothing to download for a clip-less project
            g.download_zip(clip_ids=None, project_id=self.projects[0].id, completed=False, videos_only=False, db=self.db)

    def test_project_delete_with_snapshots_and_packages(self):
        from app.api.projects import delete_project
        p = self.projects[6]
        c = self.clips[(6, 0)]
        self.db.add(ClipRevision(session_id=None, group_id="g", clip_id=c.id, label="x", snapshot={}))
        self.db.add(YouTubePackage(clip_id=c.id, status="completed", progress=100, preset="shorts"))
        s = AssistantSession(project_id=p.id, state={})
        self.db.add(s)
        self.db.commit()
        self.db.add(AssistantMessage(session_id=s.id, role="user", text="hi"))
        self.db.commit()
        delete_project(p.id, db=self.db)
        self.assertIsNone(self.db.get(Project, p.id))
        self.assertEqual(self.db.query(ClipRevision).count(), 0)
        self.assertEqual(self.db.query(AssistantSession).count(), 0)

    def test_clip_delete_blocked_while_packaging(self):
        from app.api.clips import delete_clip
        c = self.clips[(5, 1)]
        self.db.add(YouTubePackage(clip_id=c.id, status="processing", progress=10, preset="shorts"))
        self.db.commit()
        with self.assertRaises(HTTPException) as e:
            delete_clip(c.id, db=self.db)
        self.assertEqual(e.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
