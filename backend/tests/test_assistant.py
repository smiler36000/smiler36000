"""AI Editing Assistant tests: command parsing, verified edits, undo/restore,
render queueing (dedupe, progressive order, edits picked up by waiting
renders), processing modes.  Uses an in-memory database; no jobs run."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.database import (AssistantSession, Base, Clip, ClipRevision, Export, ProcessingJob, Project,  # noqa: E402
                          Video)
from app.services import perf  # noqa: E402
from app.services.assistant import delivery, editing, engine  # noqa: E402
from app.services.assistant.parser import parse  # noqa: E402


def acts(text, ctx=None):
    return [(a["action"], a["params"], a["targets"]) for a in parse(text, ctx or {})]


class ParserTests(unittest.TestCase):
    def test_brief_examples(self):
        self.assertEqual(acts("Find 15 interesting clips from this video.")[0][:2],
                         ("find_clips", {"count": 15, "more": False, "render": True}))
        self.assertEqual(acts("Make all clips vertical.")[0][0:2], ("set_aspect", {"aspect": "9:16"}))
        self.assertEqual(acts("Make all clips vertical.")[0][2]["kind"], "all")
        self.assertEqual(acts("Add animated captions.")[0][:2], ("captions", {"style": "highlight"}))
        self.assertEqual(acts("Create thumbnails for every clip.")[0][0], "thumbnails")
        self.assertEqual(acts("Make the thumbnails more attractive.")[0][1], {"changes": {"attractive": True}})
        a = acts("Give me the best 5 clips first and continue the rest in the background")[0]
        self.assertEqual(a[:2], ("render_top", {"n": 5, "rest": True}))

    def test_presets(self):
        for text, preset in [("Make this look like a professional podcast clip.", "podcast"),
                             ("Edit this like a YouTube Short.", "short"),
                             ("Make it energetic and engaging.", "energetic"),
                             ("Give it a clean educational style.", "educational")]:
            self.assertEqual(acts(text)[0][:2], ("style_preset", {"preset": preset}), text)

    def test_thumbnail_follow_ups_use_context(self):
        ctx = {"last_topic": "thumbnail"}
        self.assertEqual(acts("Use another frame", ctx)[0][1], {"changes": {"next_frame": True}})
        self.assertEqual(acts("Make the text bigger", ctx)[0][1], {"changes": {"size_factor": 1.25}})
        self.assertEqual(acts("Use a darker background", ctx)[0][1], {"changes": {"darker": True}})
        self.assertEqual(acts("Change the thumbnail text to SECRET TO SPEED")[0][1],
                         {"changes": {"text": "SECRET TO SPEED"}})
        # without the context these are not thumbnail edits
        self.assertNotIn("thumbnail_revise", [a[0] for a in acts("Use another frame")])

    def test_durations_are_not_clip_numbers(self):
        a = acts("shorten clip 3 to 30 seconds")[0]
        self.assertEqual(a[0], "shorten")
        self.assertEqual(a[1], {"target": 30.0})
        self.assertEqual(a[2], {"kind": "ranks", "ranks": [3]})
        a = acts("trim 2 seconds from the start of clip 1")[0]
        self.assertEqual(a[:2], ("trim", {"from_start": 2.0, "from_end": 0.0}))
        self.assertEqual(a[2]["ranks"], [1])

    def test_url_digits_not_clip_count(self):
        a = acts("https://www.youtube.com/watch?v=abc123 find 20 clips")[0]
        self.assertEqual(a[0], "import_video")
        self.assertEqual(a[1]["clip_count"], 20)
        a = acts("https://youtu.be/x9y8z7")[0]
        self.assertIsNone(a[1]["clip_count"])

    def test_multi_step_order_and_targets(self):
        r = acts("make all clips vertical and add karaoke captions at the top")
        self.assertEqual([x[0] for x in r], ["set_aspect", "captions"])
        self.assertEqual(r[1][1], {"style": "karaoke", "position": "top"})
        self.assertEqual(acts("prepare clips 1-3 for youtube")[0][2]["ranks"], [1, 2, 3])
        self.assertEqual(acts("export the top 3")[0][2], {"kind": "top", "n": 3})

    def test_misc(self):
        self.assertEqual(acts("Undo")[0][0], "undo")
        self.assertEqual(acts("restore version 2")[0][:2], ("restore", {"n": 2}))
        self.assertEqual(acts("Use high quality for final exports")[0][:2], ("set_mode", {"mode": "high"}))
        self.assertEqual(acts("change the title of clip 1 to My new title")[0][1], {"title": "My new title"})
        self.assertEqual([a[0] for a in acts("write descriptions and hashtags for all clips")], ["descriptions", "tags"])
        self.assertEqual(acts("hello there"), [])
        self.assertEqual(acts("yes", {"pending": {"type": "import"}})[0][0], "confirm")
        self.assertEqual(acts("no thanks", {"pending": {"type": "import"}})[0][0], "cancel_pending")


WORDS = []
_t = 10.0
for sent in ["This is the first sentence here.", "Another full sentence follows now.",
             "Here comes a third one for testing.", "And a fourth sentence to finish."] * 3:
    for w in sent.split():
        WORDS.append({"word": w, "start": round(_t, 2), "end": round(_t + 0.4, 2)})
        _t += 0.5
    _t += 0.6


class DbCase(unittest.TestCase):
    def setUp(self):
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(eng)
        self.db = sessionmaker(bind=eng)()
        p = Project(name="t", storage_path="x")
        self.db.add(p)
        self.db.commit()
        v = Video(project_id=p.id, filename="v.mp4", original_path="v", storage_path="v", duration=120, file_size=1)
        self.db.add(v)
        self.db.commit()
        self.clips = []
        for i, (s, e, score) in enumerate([(10, 40.5, 90), (45, 70, 80), (75, 100, 70)]):
            c = Clip(project_id=p.id, video_id=v.id, start_time=s, end_time=e, duration=e - s, score=score,
                     title=f"Clip {i}", caption_words=WORDS)
            self.db.add(c)
            self.clips.append(c)
        self.db.commit()
        self.s = AssistantSession(project_id=p.id, state={})
        self.db.add(self.s)
        self.db.commit()
        self.p = p
        self.submit = mock.patch("app.utils.job_manager.job_manager.submit").start()
        mock.patch("app.utils.job_manager.import_manager.submit").start()
        self.addCleanup(mock.patch.stopall)

    def say(self, text, active=None):
        return engine.handle(self.db, self.s, text, active)


class EngineTests(DbCase):
    def test_edit_verified_and_undo(self):
        m = self.say("make all clips vertical")
        r = m.actions[0]
        self.assertEqual(r["status"], "done")
        for c in self.clips:
            self.db.refresh(c)
            self.assertEqual(c.edit_settings["aspect"], "9:16")
        self.assertEqual(self.db.query(ClipRevision).count(), 3)
        m = self.say("undo")
        self.assertEqual(m.actions[0]["status"], "done")
        for c in self.clips:
            self.db.refresh(c)
            self.assertFalse((c.edit_settings or {}).get("aspect"))

    def test_default_target_is_active_clip(self):
        m = self.say("add karaoke captions at the top", active=self.clips[1].id)
        self.assertEqual(m.actions[0]["clips"], [self.clips[1].id])
        self.db.refresh(self.clips[1])
        self.assertEqual(self.clips[1].caption_settings["style"], "karaoke")
        self.assertEqual(self.clips[1].caption_settings["position"], "top")
        self.assertIsNone(self.clips[0].caption_settings)

    def test_ranks_follow_score(self):
        m = self.say("make clip 3 square")
        self.assertEqual(m.actions[0]["clips"], [self.clips[2].id])

    def test_shorten_ends_on_sentence(self):
        m = self.say("shorten clip 1 to 15 seconds")
        self.assertEqual(m.actions[0]["status"], "done", m.text)
        c = self.clips[0]
        self.db.refresh(c)
        self.assertLessEqual(c.duration, 15.5)
        last = [w for w in WORDS if w["end"] <= c.end_time][-1]
        self.assertTrue(last["word"].endswith("."), last)
        self.assertTrue(c.user_edited)

    def test_trim_too_much_fails_and_stops_later_steps(self):
        m = self.say("trim 29 seconds from the start of clip 1. make it vertical")
        self.assertEqual(m.actions[0]["status"], "failed")
        self.assertEqual(m.actions[1]["action"], "stopped")
        self.db.refresh(self.clips[0])
        self.assertEqual(self.clips[0].start_time, 10)
        self.assertFalse((self.clips[0].edit_settings or {}).get("aspect"))

    def test_bad_clip_number(self):
        m = self.say("make clip 9 vertical")
        self.assertEqual(m.actions[0]["status"], "failed")
        self.assertIn("no clip 9", m.text)

    def test_restore_version(self):
        self.say("make all clips vertical")
        self.say("add karaoke captions to all clips")
        self.say("remove silences from all clips")
        self.say("restore version 1")
        for c in self.clips:
            self.db.refresh(c)
            self.assertEqual(c.edit_settings.get("aspect"), "9:16")
            self.assertFalse(c.edit_settings.get("captions"))
            self.assertFalse((c.edit_settings.get("tighten") or {}).get("remove_pauses"))
        hist = self.say("show history").text
        self.assertIn("(undone)", hist)

    def test_style_preset(self):
        m = self.say("edit clip 2 like a youtube short")
        self.assertEqual(m.actions[0]["status"], "done")
        c = self.clips[1]
        self.db.refresh(c)
        self.assertEqual(c.edit_settings["aspect"], "9:16")
        self.assertTrue(c.edit_settings["tighten"]["remove_pauses"])
        self.assertEqual(c.caption_settings["style"], "highlight")

    def test_music_requires_upload(self):
        m = self.say("add background music to all clips")
        self.assertEqual(m.actions[0]["status"], "needs_input")
        self.assertFalse(any((c.edit_settings or {}).get("music") for c in self.clips))

    def test_edit_rerenders_only_clips_with_a_video(self):
        self.db.add(Export(clip_id=self.clips[0].id, export_path="x.mp4", status="completed"))
        self.db.commit()
        m = self.say("make all clips square")
        self.assertEqual(len(m.actions[0]["refs"]["exports"]), 1)
        new = self.db.query(Export).filter(Export.status == "pending").all()
        self.assertEqual([e.clip_id for e in new], [self.clips[0].id])
        self.assertTrue(new[0].options["from_plan"])
        # a title change doesn't trigger a render
        self.say("change the title of clip 1 to Better title")
        self.assertEqual(self.db.query(Export).filter(Export.status == "pending").count(), 1)

    def test_find_clips_queues_job_with_options(self):
        m = self.say("find 15 clips")
        self.assertEqual(m.actions[0]["status"], "queued")
        job = self.db.query(ProcessingJob).one()
        self.assertEqual(job.options["clip_count"], 15)
        self.assertEqual(job.options["auto_render"], 15)
        self.assertFalse(job.options["keep_existing"])
        m = self.say("find 10 more clips")
        self.assertEqual(m.actions[0]["status"], "failed")      # one analysis at a time
        self.assertIn("already", m.text)

    def test_mode_used_for_renders(self):
        self.say("use fast mode")
        self.say("export clip 1")
        e = self.db.query(Export).one()
        self.assertEqual(e.options["resolution"], "720")
        self.assertEqual(e.options["video_quality"], "low")
        self.assertEqual(e.options["mode"], "fast")

    def test_unknown(self):
        m = self.say("what's the weather")
        self.assertEqual(m.actions[0]["action"], "unknown")


class DeliveryTests(DbCase):
    def test_dedupe_waiting_but_not_running(self):
        c = self.clips[0]
        e1 = delivery.queue_render(self.db, c, {})
        self.assertIsNotNone(e1)
        self.assertIsNone(delivery.queue_render(self.db, c, {}))       # still waiting: reused
        e1.status = "processing"
        self.db.commit()
        self.assertIsNotNone(delivery.queue_render(self.db, c, {}))    # running: queue a fresh one

    def test_progressive_order(self):
        more = []
        for i in range(7):
            cl = Clip(project_id=self.p.id, video_id=self.clips[0].video_id, start_time=200 + i * 30,
                      end_time=220 + i * 30, duration=20, score=50 - i, title=f"x{i}")
            self.db.add(cl)
            more.append(cl)
        self.db.commit()
        out = delivery.queue_progressive(self.db, self.p.id, {"auto_render": 8, "first_batch": 3,
                                                               "auto_thumbnails": True, "session_id": self.s.id})
        kinds = [c.args[0] for c in self.submit.call_args_list]
        self.assertEqual(kinds, ["export"] * 3 + ["assistant_task"] + ["export"] * 5)
        ranked = editing.ranked_clips(self.db, self.p.id)
        order = [self.db.get(Export, e).clip_id for _c, e in out["renders"]]
        self.assertEqual(order, [c.id for c in ranked[:8]])


class ExportFromPlanTests(DbCase):
    def test_waiting_render_uses_latest_plan(self):
        from app.services import pipeline
        c = self.clips[0]
        self.say("export clip 1")
        e = self.db.query(Export).one()
        self.say("make clip 1 square")           # edit while the render is waiting
        self.assertEqual(self.db.query(Export).count(), 1)
        tmp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
        tmp.write(b"0" * 4096)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        seen = {}

        def fake_export(clip_id, **kw):
            seen.update(kw)
            return tmp.name

        with mock.patch.object(pipeline, "SessionLocal", return_value=self.db), \
                mock.patch.object(pipeline, "export_clip", side_effect=fake_export), \
                mock.patch.object(self.db, "close"):
            import threading
            pipeline.run_export_job(e.id, threading.Event())
        self.db.refresh(e)
        self.assertEqual(e.status, "completed", e.message)
        self.assertEqual(seen["aspect"], "1:1")
        self.assertIsNotNone(e.render_seconds)


class ModeTests(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(perf.mode("fast")["beam_size"], 1)
        self.assertEqual(perf.mode("high")["beam_size"], 5)
        self.assertEqual(perf.mode("nonsense")["label"], "Balanced")

    def test_sampler(self):
        with tempfile.TemporaryDirectory() as d:
            with perf.ResourceSampler([d]) as s:
                with s.stage("x"):
                    with open(os.path.join(d, "f"), "wb") as f:
                        f.write(b"0" * 10000)
            out = s.summary()
            self.assertIn("x", out["stages"])
            self.assertGreater(out["peak_memory_mb"], 1)


if __name__ == "__main__":
    unittest.main()
