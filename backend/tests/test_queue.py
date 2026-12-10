"""Phase B: persistent job queue, fairness, retries, resume after restart,
and per-user limits. In-memory database; runners are small fakes that
update an Export row the way the real ones do."""

import os
import sys
import threading
import time
import unittest
from datetime import timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import config  # noqa: E402
from app import database as D  # noqa: E402
from app.services import quotas as Q  # noqa: E402
from app.utils import job_manager as JM  # noqa: E402
from app.utils import system  # noqa: E402


class QueueBase(unittest.TestCase):
    FILE_DB = False      # threads need a real file (one in-memory connection can't be shared)

    def setUp(self):
        if self.FILE_DB:
            import tempfile
            folder = config.TEMP_DIR / "tests"
            folder.mkdir(parents=True, exist_ok=True)
            fd, path = tempfile.mkstemp(suffix=".db", dir=str(folder))
            os.close(fd)
            eng = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 30})
            self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        else:
            eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(eng.dispose)

        @event.listens_for(eng, "connect")
        def _fk(conn, _rec):
            conn.execute("PRAGMA foreign_keys=ON")

        D.Base.metadata.create_all(eng)
        self.Session = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
        p = mock.patch.object(D, "SessionLocal", self.Session)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(JM, "RETRY_DELAYS", (0, 0))
        p.start()
        self.addCleanup(p.stop)
        with self.Session() as db:
            self.alice = D.User(username="alice", role="user")
            self.bob = D.User(username="bob", role="user")
            self.admin = D.User(username="owner", role="admin")
            db.add_all([self.alice, self.bob, self.admin])
            db.commit()
        self.clip = {u.id: self._clip(u.id) for u in (self.alice, self.bob, self.admin)}
        self.ran = []
        self.behaviour = {}           # export id -> list of outcomes, one per attempt
        self.m = JM.JobManager("test", lane="heavy", slots=1)
        self.m.register("export", self._runner, model=D.Export,
                        owner=lambda db, i: db.get(D.Project, db.get(D.Clip, db.get(D.Export, i).clip_id).project_id).owner_id)

    def _clip(self, uid):
        db = self.Session()
        db.info["user_id"] = uid
        p = D.Project(name="p", storage_path="x")
        db.add(p); db.commit()
        v = D.Video(project_id=p.id, filename="v", original_path="v", storage_path="v", duration=600, file_size=1)
        db.add(v); db.commit()
        c = D.Clip(project_id=p.id, video_id=v.id, start_time=0, end_time=5, duration=5, score=1, title="c")
        db.add(c); db.commit()
        db.close()
        return c.id

    def export(self, uid):
        with self.Session() as db:
            e = D.Export(clip_id=self.clip[uid], export_path="e.mp4", status="pending", progress=0, message="Waiting in queue")
            db.add(e); db.commit()
            return e.id

    def _runner(self, export_id, cancel):
        self.ran.append(export_id)
        outcomes = self.behaviour.get(export_id, ["ok"])
        outcome = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
        if outcome == "raise":
            raise MemoryError()
        with self.Session() as db:
            e = db.get(D.Export, export_id)
            if cancel.is_set():
                e.status, e.message = "cancelled", "Cancelled by user"
            elif outcome == "ok":
                e.status, e.progress = "completed", 100
            else:
                e.status, e.message = "failed", outcome
            db.commit()

    def step(self):
        """Run the next job the way a worker thread would. Returns its item id."""
        with self.m._cv:
            job = self.m._claim()
        if job is None:
            return None
        self.m._run(*job)
        return job[2]

    def row(self, item_id):
        with self.Session() as db:
            return db.query(D.QueuedJob).filter(D.QueuedJob.item_id == item_id).order_by(D.QueuedJob.id.desc()).first()

    def item(self, export_id):
        with self.Session() as db:
            return db.get(D.Export, export_id)


class QueueTests(QueueBase):
    def test_submit_is_stored_and_runs(self):
        e = self.export(self.alice.id)
        self.m.submit("export", e)
        r = self.row(e)
        self.assertEqual((r.status, r.owner_id, r.lane, r.max_attempts), ("queued", self.alice.id, "heavy", 3))
        self.assertEqual(self.step(), e)
        self.assertEqual(self.row(e).status, "done")
        self.assertEqual(self.item(e).status, "completed")
        self.assertIsNone(self.step())

    def test_users_take_turns(self):
        a = [self.export(self.alice.id) for _ in range(3)]
        b = self.export(self.bob.id)
        for e in a + [b]:
            self.m.submit("export", e)
        order = [self.step() for _ in range(4)]
        self.assertEqual(order, [a[0], b, a[1], a[2]])

    def test_running_owner_waits_for_others(self):
        self.m.slots = 2
        a1, a2 = self.export(self.alice.id), self.export(self.alice.id)
        b1 = self.export(self.bob.id)
        for e in (a1, a2, b1):
            self.m.submit("export", e)
        with self.m._cv:
            first = self.m._claim()
            second = self.m._claim()
        self.assertEqual((first[2], second[2]), (a1, b1))   # bob before alice's 2nd while hers runs

    def test_temporary_failure_is_retried(self):
        e = self.export(self.alice.id)
        self.behaviour[e] = ["Connection reset by peer", "ok"]
        self.m.submit("export", e)
        self.step()
        r = self.row(e)
        self.assertEqual((r.status, r.attempts), ("queued", 1))
        it = self.item(e)
        self.assertEqual(it.status, "pending")
        self.assertIn("Retrying in 0 s (attempt 2 of 3)", it.message)
        self.step()
        self.assertEqual((self.row(e).status, self.row(e).attempts), ("done", 2))
        self.assertEqual(self.item(e).status, "completed")

    def test_retry_waits_for_back_off(self):
        e = self.export(self.alice.id)
        self.behaviour[e] = ["timed out", "ok"]
        with mock.patch.object(JM, "RETRY_DELAYS", (30, 120)):
            self.m.submit("export", e)
            self.step()
            self.assertIsNone(self.step())         # not before 30 s
            self.assertIn("Retrying in 30 s", self.item(e).message)

    def test_bad_input_is_not_retried(self):
        e = self.export(self.alice.id)
        self.behaviour[e] = ["'x.mp4' has no audio track to transcribe"]
        self.m.submit("export", e)
        self.step()
        self.assertEqual((self.row(e).status, self.row(e).attempts), ("failed", 1))
        self.assertEqual(self.item(e).status, "failed")
        self.assertIsNone(self.step())

    def test_crash_retries_then_gives_up_with_a_clear_message(self):
        e = self.export(self.alice.id)
        self.behaviour[e] = ["raise"]
        self.m.submit("export", e)
        for _ in range(3):
            self.step()
        r = self.row(e)
        self.assertEqual((r.status, r.attempts), ("failed", 3))
        self.assertIn("MemoryError", r.last_error)
        it = self.item(e)
        self.assertEqual(it.status, "failed")
        self.assertIn("Something went wrong", it.message)
        self.assertEqual(self.ran, [e, e, e])

    def test_cancel_while_waiting(self):
        e = self.export(self.alice.id)
        self.m.submit("export", e)
        self.assertTrue(self.m.cancel("export", e))
        self.step()
        self.assertEqual(self.item(e).status, "cancelled")
        self.assertEqual(self.row(e).status, "cancelled")
        self.assertFalse(self.m.cancel("export", 99999))

    def test_resume_after_restart(self):
        running, waiting = self.export(self.alice.id), self.export(self.bob.id)
        self.m.submit("export", running)
        self.m.submit("export", waiting)
        with self.m._cv:
            self.m._claim()                       # "running" when the server stopped
        with self.Session() as db:
            db.get(D.Export, running).status = "processing"
            db.commit()
        fresh = JM.JobManager("test", lane="heavy")   # new process
        fresh.register("export", self._runner, model=D.Export)
        resumed = fresh.recover(resume=True)
        self.assertEqual(sorted(resumed), sorted([("export", running), ("export", waiting)]))
        it = self.item(running)
        self.assertEqual((it.status, it.progress), ("pending", 0))
        self.assertIn("Resuming after a server restart", it.message)
        self.assertEqual(self.row(running).last_error, "Interrupted by a server restart")
        self.m = fresh
        self.step(); self.step()
        self.assertEqual({self.item(running).status, self.item(waiting).status}, {"completed"})

    def test_no_resume_in_desktop_mode(self):
        e = self.export(self.alice.id)
        self.m.submit("export", e)
        fresh = JM.JobManager("test", lane="heavy")
        fresh.register("export", self._runner, model=D.Export)
        self.assertEqual(fresh.recover(resume=False), [])
        self.assertEqual(self.row(e).status, "failed")
        from app.services import pipeline
        with mock.patch.object(pipeline, "SessionLocal", self.Session):
            pipeline.recover_interrupted_jobs([])
        self.assertIn("Interrupted", self.item(e).message)

    def test_resume_skips_finished_or_deleted_items(self):
        done, gone = self.export(self.alice.id), self.export(self.alice.id)
        self.m.submit("export", done)
        self.m.submit("export", gone)
        with self.Session() as db:
            db.get(D.Export, done).status = "cancelled"
            db.delete(db.get(D.Export, gone))
            db.commit()
        fresh = JM.JobManager("test", lane="heavy")
        fresh.register("export", self._runner, model=D.Export)
        self.assertEqual(fresh.recover(resume=True), [])
        self.assertEqual(self.row(done).status, "cancelled")
        self.assertEqual(self.row(gone).status, "cancelled")

    def test_resume_gives_up_after_max_attempts(self):
        e = self.export(self.alice.id)
        self.m.submit("export", e)
        with self.Session() as db:
            r = db.query(D.QueuedJob).first()
            r.status, r.attempts = "running", 3
            db.commit()
        fresh = JM.JobManager("test", lane="heavy")
        fresh.register("export", self._runner, model=D.Export)
        self.assertEqual(fresh.recover(resume=True), [])
        self.assertEqual(self.row(e).status, "failed")

    def test_waiting_messages_show_place_and_estimate(self):
        a, b, c = (self.export(self.alice.id) for _ in range(3))
        for e in (a, b, c):
            self.m.submit("export", e)
        with self.m._cv:
            self.m._claim()                      # a is running
        self.m.refresh_messages()
        self.assertIn("Next in queue", self.item(b).message)
        self.assertIn("Waiting in queue: 1 job ahead", self.item(c).message)
        jobs = self.m.owner_jobs(self.alice.id)
        self.assertEqual([(j["item_id"], j["state"], j["position"]) for j in jobs],
                         [(a, "running", 0), (b, "waiting", 1), (c, "waiting", 2)])
        self.assertGreater(jobs[2]["eta_seconds"], jobs[1]["eta_seconds"])
        self.assertEqual(self.m.owner_jobs(self.bob.id), [])

    def test_estimate_uses_recent_run_times(self):
        with self.Session() as db:
            now = JM.utcnow()
            for _ in range(3):
                db.add(D.QueuedJob(lane="heavy", kind="export", item_id=0, status="done",
                                   started_at=now - timedelta(seconds=600), finished_at=now))
            db.commit()
            self.assertAlmostEqual(self.m._durations(db)["export"], 600, delta=1)

    def test_transient_classification(self):
        for msg in ("", None, "MemoryError", "Connection reset", "HTTP Error 503: x", "database is locked"):
            self.assertTrue(JM.is_transient(msg), msg)
        for msg in ("The file has no audio track", "Not a readable video file", "This video is private"):
            self.assertFalse(JM.is_transient(msg), msg)

    def test_heavy_slots_follow_cpu_and_ram(self):
        cases = [(2, 12, 1), (4, 24, 2), (8, 8, 1), (1, 64, 1), (16, 64, 8)]
        for cpus, gb, want in cases:
            with mock.patch.object(system, "cpu_count", return_value=cpus), \
                    mock.patch.object(system, "total_ram_bytes", return_value=gb * 1024 ** 3):
                self.assertEqual(system.auto_heavy_slots(), want, (cpus, gb))
        self.assertIsNotNone(system.total_ram_bytes())
        self.assertIsNotNone(system.available_ram_bytes())

    def test_ram_guard_holds_second_heavy_job(self):
        self.m.slots, self.m.ram_guard = 2, True
        a, b = self.export(self.alice.id), self.export(self.bob.id)
        self.m.submit("export", a)
        self.m.submit("export", b)
        with mock.patch.object(system, "available_ram_bytes", return_value=100 * 1024 ** 2):
            with self.m._cv:
                self.assertIsNotNone(self.m._claim())     # the first always starts
                self.assertIsNone(self.m._claim())        # not a 2nd with 100 MB free


class WorkerThreadTests(QueueBase):
    FILE_DB = True

    def test_worker_threads_run_jobs(self):
        e = self.export(self.alice.id)
        self.m.start()
        self.addCleanup(self.m.stop)
        self.m.submit("export", e)
        for _ in range(100):
            if self.item(e).status == "completed" and not self.m.is_busy():
                break
            time.sleep(0.05)
        self.assertEqual(self.item(e).status, "completed")
        self.assertFalse(self.m.is_busy())


class LimitTests(QueueBase):
    def setUp(self):
        super().setUp()
        for name, value in (("LIMITS_ENABLED", True), ("MAX_QUEUED_JOBS", 3), ("DAILY_PROCESSING_MINUTES", 15),
                            ("STORAGE_QUOTA_GB", 1), ("MAX_UPLOAD_MB", 500), ("MAX_VIDEO_MINUTES", 30)):
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.m.admission = Q.admission
        for name in ("job_manager", "import_manager", "light_manager"):
            p = mock.patch.object(JM, name, self.m if name == "job_manager" else JM.JobManager(name, lane=name))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(Q, "storage_used", return_value=0)
        self.storage = p.start()
        self.addCleanup(p.stop)

    def test_queue_cap_per_user(self):
        ids = [self.export(self.alice.id) for _ in range(4)]
        for e in ids[:3]:
            self.m.submit("export", e)
        with self.assertRaises(JM.QueueRejected) as cm:
            self.m.submit("export", ids[3])
        self.assertEqual(cm.exception.status_code, 429)
        self.assertIn("3 jobs waiting or running", cm.exception.detail)
        it = self.item(ids[3])
        self.assertEqual(it.status, "failed")
        self.assertIn("limit is 3", it.message)
        self.assertIsNone(self.row(ids[3]))
        self.m.submit("export", self.export(self.bob.id))          # bob isn't affected

    def test_admins_are_exempt(self):
        for _ in range(5):
            self.m.submit("export", self.export(self.admin.id))
        self.assertEqual(self.m.waiting_count(self.admin.id), 5)

    def test_storage_quota(self):
        self.storage.return_value = 2 * 1024 ** 3
        e = self.export(self.alice.id)
        with self.assertRaises(JM.QueueRejected) as cm:
            self.m.submit("export", e)
        self.assertEqual(cm.exception.status_code, 507)
        self.assertIn("storage is full: 2.00 GB of 1.00 GB", cm.exception.detail)

    def test_daily_analysis_minutes(self):
        self.m.register("process", lambda i, c: None, model=D.ProcessingJob)
        with self.Session() as db:
            pid = db.get(D.Clip, self.clip[self.alice.id]).project_id
            j1 = D.ProcessingJob(project_id=pid, job_type="analysis", status="pending")
            db.add(j1); db.commit()
        self.m.submit("process", j1.id, owner_id=self.alice.id)    # 10 of 15 minutes
        with self.Session() as db:
            j2 = D.ProcessingJob(project_id=pid, job_type="analysis", status="pending")
            db.add(j2); db.commit()
        with self.assertRaises(JM.QueueRejected) as cm:
            self.m.submit("process", j2.id, owner_id=self.alice.id)
        self.assertIn("Daily analysis limit reached: 10 minutes of 15 minutes", cm.exception.detail)
        with self.Session() as db:
            db.get(D.ProcessingJob, j1.id).status = "failed"        # failed runs don't count
            db.get(D.ProcessingJob, j2.id).status = "pending"
            db.commit()
        self.m.submit("process", j2.id, owner_id=self.alice.id)

    def test_upload_and_duration_limits(self):
        self.assertEqual(Q.max_upload_bytes(self.alice.id), 500 * 1024 ** 2)
        self.assertEqual(Q.max_upload_bytes(self.admin.id), config.MAX_VIDEO_SIZE)
        with self.assertRaises(Exception) as cm:
            Q.check_upload_progress(self.alice.id, 501 * 1024 ** 2)
        self.assertEqual(cm.exception.status_code, 413)
        Q.check_video_duration(self.alice.id, 30 * 60)
        with self.assertRaises(Exception) as cm:
            Q.check_video_duration(self.alice.id, 45 * 60)
        self.assertIn("up to 30 minutes", cm.exception.detail)

    def test_whisper_models(self):
        with mock.patch.object(config, "ALLOWED_WHISPER_MODELS", ["tiny", "base"]):
            self.assertEqual(Q.allowed_whisper_model("small"), "base")
            self.assertEqual(Q.allowed_whisper_model("tiny"), "tiny")
            with self.assertRaises(Exception):
                Q.check_whisper_setting("small")
            Q.check_whisper_setting("base")

    def test_desktop_mode_has_no_limits(self):
        with mock.patch.object(config, "LIMITS_ENABLED", False):
            self.assertEqual(Q.max_upload_bytes(self.alice.id), config.MAX_VIDEO_SIZE)
            self.assertEqual(Q.allowed_whisper_model("small"), "small")
            Q.check_video_duration(self.alice.id, 5 * 3600)
            self.storage.return_value = 100 * 1024 ** 3
            for _ in range(5):
                self.m.submit("export", self.export(self.alice.id))

    def test_usage_summary(self):
        self.m.submit("export", self.export(self.alice.id))
        u = Q.usage(self.alice.id)
        self.assertTrue(u["limits_enabled"])
        self.assertEqual((u["storage_quota"], u["max_queued_jobs"], u["jobs_active"]), (1024 ** 3, 3, 1))
        self.assertEqual(u["jobs"][0]["state"], "waiting")

    def test_rate_limiter(self):
        r = Q.RateLimiter()
        self.assertTrue(all(r.hit("u1", 5) is None for _ in range(5)))
        wait = r.hit("u1", 5)
        self.assertTrue(1 <= wait <= 60)
        self.assertIsNone(r.hit("u2", 5))                     # per user
        with mock.patch.object(Q.time, "monotonic", return_value=time.monotonic() + 61):
            self.assertIsNone(r.hit("u1", 5))                 # window slides


if __name__ == "__main__":
    unittest.main()
