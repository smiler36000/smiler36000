"""AI Editing Assistant: runs parsed instructions against the real services.

Flow for every message:
  parse (rule-based, local)  ->  resolve which clips  ->  validate  ->
  execute (DB edit with undo snapshot, or a queued job)  ->  verify  ->  reply.

Rules this module keeps:
* An edit is reported "done" only after the saved clip state is read back
  from the database and matches.  Renders, thumbnails, packages and analysis
  are reported "queued" with their job ids; the activity feed reports their
  real status and checks finished files exist.
* Source videos are never modified (renders write new files; edits are
  stored settings).  Every edit saves a snapshot first, so it can be undone.
* Nothing is invented: titles, descriptions and tags come from the clip
  transcript (studio.analysis); music is only a file the user added.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from app.database import (AssistantMessage, AssistantSession, AssistantTask, Clip, ClipRevision, Export,
                          ProcessingJob, Project, UrlImport, Video, YouTubePackage)
from app.services import perf
from app.services.assistant import delivery, editing
from app.services.assistant.parser import parse
from app.settings_store import load_settings
from app.utils.job_manager import job_manager

logger = logging.getLogger(__name__)

ACTIVE_JOB = ("pending", "transcribing", "analysing")
RENDER_FIELDS = ("start_time", "end_time", "caption_settings", "edit_settings", "reframe_x", "caption_words")

PRESETS: Dict[str, Dict[str, Any]] = {
    "podcast": {
        "label": "professional podcast",
        "plan": {"aspect": "9:16", "reframe": "auto", "captions": True, "normalize_audio": True, "fades": True,
                 "tighten": {"remove_pauses": True, "max_pause": 0.6, "remove_fillers": True}},
        "captions": {"style": "podcast", "position": "bottom", "highlight_keywords": True},
    },
    "short": {
        "label": "YouTube Short",
        "plan": {"aspect": "9:16", "reframe": "auto", "captions": True, "normalize_audio": True, "fades": False,
                 "tighten": {"remove_pauses": True, "max_pause": 0.45, "remove_fillers": True}},
        "captions": {"style": "highlight", "position": "middle", "uppercase": True, "highlight_keywords": True},
    },
    "energetic": {
        "label": "energetic",
        "plan": {"aspect": "9:16", "reframe": "auto", "captions": True, "normalize_audio": True, "fades": False,
                 "tighten": {"remove_pauses": True, "max_pause": 0.3, "remove_fillers": True}},
        "captions": {"style": "pop", "position": "middle", "uppercase": True, "highlight_keywords": True,
                     "size": "large"},
        "music": True,
    },
    "educational": {
        "label": "clean educational",
        "plan": {"aspect": "9:16", "reframe": "auto", "captions": True, "normalize_audio": True, "fades": True,
                 "tighten": {"remove_pauses": True, "max_pause": 0.8, "remove_fillers": True}},
        "captions": {"style": "clean", "position": "bottom", "box_background": True, "highlight_keywords": False},
    },
}

HELP = (
    "Things I can do on this video (each one is a real edit or job, and I tell you when it's verified):\n"
    "• Find clips: \"find 15 clips\", \"find 10 more clips\", \"give me the best 5 first and continue the rest\"\n"
    "• Format: \"make all clips vertical\", \"square\", \"keep the speaker in frame\", \"move the crop left\"\n"
    "• Captions: \"add animated captions\", \"karaoke captions at the top\", \"bigger captions\", \"remove captions\"\n"
    "• Styles: \"make this a professional podcast clip\", \"edit it like a YouTube Short\", \"energetic\", \"educational\"\n"
    "• Audio & pacing: \"remove silences\", \"remove filler words\", \"normalise the audio\", \"add fades\", "
    "\"add background music\" (your own uploaded track)\n"
    "• Length: \"shorten clip 3 to 30 seconds\", \"trim 2 seconds from the start\"\n"
    "• Thumbnails: \"create thumbnails for every clip\", \"change the thumbnail text to …\", \"use another frame\", "
    "\"bigger text\", \"darker background\", \"more professional\"\n"
    "• Text: \"give me titles for clip 2\", \"change the title of clip 1 to …\", \"write descriptions and hashtags\"\n"
    "• Output: \"export all clips\", \"prepare clips 1-3 for YouTube\"\n"
    "• Speed: \"use fast mode\", \"use high quality\", \"balanced\"\n"
    "• History: \"undo\", \"show history\", \"restore version 2\", \"status\"\n"
    "I understand these phrasings with local rules (no paid AI); if I don't recognise something I'll say so."
)


# ---------------------------------------------------------------- helpers

class Problem(Exception):
    """A validation failure that is reported to the user as-is."""


def _state(session: AssistantSession) -> Dict[str, Any]:
    return dict(session.state or {})


def _save_state(db, session: AssistantSession, st: Dict[str, Any]) -> None:
    session.state = st
    db.commit()


def session_mode(session: AssistantSession) -> str:
    return _state(session).get("mode") or load_settings().processing_mode


def sync(db, session: AssistantSession) -> None:
    """Adopt the project of a finished YouTube import started from the chat."""
    st = _state(session)
    imp_id = st.get("import_id")
    if imp_id and not session.project_id:
        imp = db.get(UrlImport, imp_id)
        if imp is not None and imp.project_id:
            session.project_id = imp.project_id
            db.commit()
    if st.get("active_clip_id"):
        c = db.get(Clip, st["active_clip_id"])
        if c is None or (session.project_id and c.project_id != session.project_id):
            st.pop("active_clip_id", None)
            _save_state(db, session, st)


def _clips(db, session) -> List[Clip]:
    if not session.project_id:
        return []
    return editing.ranked_clips(db, session.project_id)


def resolve_targets(db, session, targets: Dict[str, Any], active_clip_id: Optional[int]) -> Tuple[List[Clip], str]:
    clips = _clips(db, session)
    if not clips:
        raise Problem("There are no clips in this video yet. Say \"find 10 clips\" to look for some.")
    kind = targets.get("kind")
    if kind == "all":
        return clips, "all clips"
    if kind == "top":
        n = int(targets.get("n") or 1)
        return clips[:n], f"the top {min(n, len(clips))} clips"
    if kind == "ranks":
        bad = [r for r in targets["ranks"] if r < 1 or r > len(clips)]
        if bad:
            raise Problem(f"There is no clip {bad[0]} (this video has {len(clips)} clips).")
        picked = [clips[r - 1] for r in dict.fromkeys(targets["ranks"])]
        return picked, _label(clips, picked)
    if kind == "last":
        ids = _state(session).get("last_clip_ids") or []
        picked = [c for c in clips if c.id in ids]
        if picked:
            return picked, _label(clips, picked)
    by_id = {c.id: c for c in clips}
    active = by_id.get(active_clip_id) if active_clip_id else None
    if kind == "active" and active is None:
        active = by_id.get(_state(session).get("active_clip_id"))
    if kind in ("active", "last", "default") and not targets.get("plural") and active is not None:
        return [active], _label(clips, [active])
    if kind == "active" and len(clips) > 1:
        raise Problem("Which clip? Select one below or say e.g. \"clip 2\".")
    return clips, "all clips"


def _label(all_clips: List[Clip], picked: List[Clip]) -> str:
    ranks = [editing.rank_of(all_clips, c.id) for c in picked]
    if len(ranks) == 1:
        return f"clip {ranks[0]}"
    return "clips " + ", ".join(str(r) for r in ranks)


def _has_render(db, clip: Clip) -> bool:
    return db.query(Export.id).filter(Export.clip_id == clip.id, Export.status.in_(
        ("completed", "pending", "processing"))).first() is not None


def _rerender(db, session, clips: List[Clip]) -> List[int]:
    """Clips that already have a video file get it re-rendered with the edit."""
    todo = [c for c in clips if _has_render(db, c)]
    if not todo:
        return []
    res = delivery.queue_renders(db, todo, session_mode(session))
    from_plan_waiting = [e for _c, e in res["reused"]
                         if (db.get(Export, e).options or {}).get("from_plan")]
    return [e for _c, e in res["queued"]] + from_plan_waiting


def _edit(db, session, clips: List[Clip], label: str, apply, check) -> Dict[str, Any]:
    """Snapshot -> apply -> commit -> read back -> verify; re-render if needed."""
    group = editing.new_group()
    editing.record(db, session.id, group, clips, label)
    before = {c.id: editing.snapshot(c) for c in clips}
    for c in clips:
        apply(c)
    db.commit()
    failed = []
    for c in clips:
        db.refresh(c)
        if not check(c):
            failed.append(c.id)
    if failed:
        editing.restore_group(db, group)
        db.commit()
        raise Problem("The change didn't save correctly, so I put the clips back as they were.")
    changed = [c for c in clips if any(before[c.id].get(f) != getattr(c, f) for f in RENDER_FIELDS)]
    renders = _rerender(db, session, changed)
    return {"group": group, "renders": renders}


def _result(action, status, summary, clips=None, **refs) -> Dict[str, Any]:
    return {"action": action, "status": status, "summary": summary,
            "clips": [c.id for c in (clips or [])], "refs": {k: v for k, v in refs.items() if v}}


def _render_note(renders: List[int]) -> str:
    if not renders:
        return ""
    return (f" {len(renders)} clip{'s' if len(renders) != 1 else ''} that already had a video file "
            f"{'are' if len(renders) != 1 else 'is'} queued to re-render with this change.")


def _need_project(session) -> None:
    if not session.project_id:
        raise Problem("Choose a video first: pick one from My Videos, or paste a YouTube link "
                      "(only videos you own or have permission to use).")


# ---------------------------------------------------------------- executors

def do_help(db, session, a, active):
    return _result("help", "info", HELP)


def do_status(db, session, a, active):
    return _result("status", "info", status_text(db, session))


def status_text(db, session) -> str:
    sync(db, session)
    lines = []
    st = _state(session)
    if st.get("import_id"):
        imp = db.get(UrlImport, st["import_id"])
        if imp is not None and imp.status not in ("completed",):
            lines.append(f"YouTube retrieval: {imp.status} {imp.progress or 0}% — {imp.message or ''}")
    if not session.project_id:
        return "\n".join(lines) or "No video chosen yet."
    jobs = (db.query(ProcessingJob).filter(ProcessingJob.project_id == session.project_id)
            .order_by(ProcessingJob.id.desc()).limit(1).all())
    for j in jobs:
        if j.status in ACTIVE_JOB:
            lines.append(f"Clip analysis: {j.status} {j.progress or 0}% — {j.message or ''}")
        elif j.status == "failed":
            lines.append(f"Last clip analysis failed: {j.message}")
    clips = _clips(db, session)
    ids = [c.id for c in clips]
    if ids:
        ex = db.query(Export).filter(Export.clip_id.in_(ids)).order_by(Export.id.desc()).all()
        waiting = sum(1 for e in ex if e.status == "pending")
        running = sum(1 for e in ex if e.status == "processing")
        latest: Dict[int, Export] = {}
        for e in ex:
            latest.setdefault(e.clip_id, e)
        import os
        ready = sum(1 for e in latest.values() if e.status == "completed" and os.path.isfile(e.export_path))
        lines.append(f"{len(clips)} clips; {ready} with a finished video file"
                     + (f"; {running} rendering, {waiting} waiting" if running or waiting else ""))
    tasks = (db.query(AssistantTask).filter(AssistantTask.session_id == session.id,
                                            AssistantTask.status.in_(("pending", "processing"))).all())
    for t in tasks:
        lines.append(f"{t.kind.capitalize()}: {t.status} {t.progress}% — {t.message or ''}")
    pk = (db.query(YouTubePackage).filter(YouTubePackage.clip_id.in_(ids or [-1]),
                                          YouTubePackage.status.in_(("pending", "processing"))).count())
    if pk:
        lines.append(f"{pk} YouTube package{'s' if pk != 1 else ''} being prepared")
    lines.append(f"Processing mode: {perf.mode(session_mode(session))['label']}")
    return "\n".join(lines)


def do_about(db, session, a, active):
    _need_project(session)
    from app.services.studio.analysis import analyse
    from app.database import Transcript
    project = db.get(Project, session.project_id)
    videos = db.query(Video).filter(Video.project_id == project.id).all()
    text = " ".join((t.text or "") for v in videos for t in db.query(Transcript).filter(Transcript.video_id == v.id))
    if not text.strip():
        raise Problem("This video hasn't been transcribed yet, so I can't tell what it's about. Say \"find clips\" first.")
    res = analyse(text[:20000], text, {})
    an = res["analysis"]
    dur = sum(v.duration or 0 for v in videos)
    kws = ", ".join(an.get("keywords") or []) or "—"
    msg = (f"“{project.source_title or project.name}” ({int(dur // 60)} min {int(dur % 60)} s).\n"
           f"Main topic (from the transcript): {an.get('main_topic') or '—'}\nKeywords: {kws}")
    if an.get("best_hook"):
        msg += f"\nA strong line: “{an['best_hook']}”"
    msg += "\n(Extracted from the transcript with local rules — not a full understanding of the video.)"
    return _result("about", "info", msg)


def do_select(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    st = _state(session)
    st["active_clip_id"] = clips[0].id
    _save_state(db, session, st)
    return _result("select", "done", f"Now working on {label}: “{clips[0].title}” "
                                     f"({clips[0].duration:.0f} s). {editing.describe_plan(clips[0])}.", clips[:1])


def do_set_mode(db, session, a, active):
    m = a["params"]["mode"]
    st = _state(session)
    st["mode"] = m
    _save_state(db, session, st)
    db.refresh(session)
    if _state(session).get("mode") != m:
        raise Problem("Couldn't save the processing mode.")
    cfg = perf.mode(m)
    return _result("set_mode", "done", f"Processing mode set to {cfg['label']}: {cfg['note']}")


def do_find_clips(db, session, a, active):
    _need_project(session)
    p = a["params"]
    project = db.get(Project, session.project_id)
    if not db.query(Video.id).filter(Video.project_id == project.id).first():
        raise Problem("This project has no video yet.")
    running = (db.query(ProcessingJob).filter(ProcessingJob.project_id == project.id,
                                              ProcessingJob.status.in_(ACTIVE_JOB)).first())
    if running:
        raise Problem(f"Clips are already being found for this video (job {running.id}, {running.progress}%).")
    count = p.get("count") or (10 if p.get("more") else load_settings().max_clips)
    count = max(1, min(50, int(count)))
    mode = session_mode(session)
    opts = {"clip_count": count, "keep_existing": bool(p.get("more")), "processing_mode": mode,
            "auto_render": count if p.get("render") else 0, "first_batch": 5, "session_id": session.id}
    from app.services.pipeline import process_options
    job = ProcessingJob(project_id=project.id, job_type="analysis", status="pending", progress=0,
                        message="Waiting in queue", options=opts)
    db.add(job)
    project.status = "queued"
    db.commit()
    db.refresh(job)
    process_options[job.id] = dict(opts)
    job_manager.submit("process", job.id)
    msg = (f"Looking for up to {count} {'more ' if p.get('more') else ''}clips ({perf.mode(mode)['label']} mode). "
           "I'll only keep moments that score well and don't overlap; if fewer qualify I'll tell you why.")
    if p.get("render"):
        msg += " The best 5 will be rendered first so you can watch them while the rest continue."
    return _result("find_clips", "queued", msg, jobs=[job.id])


def _unrendered(db, clips: List[Clip]) -> List[Clip]:
    return [c for c in clips if not _has_render(db, c)]


def do_render_top(db, session, a, active):
    _need_project(session)
    n = int(a["params"].get("n") or 5)
    clips = _clips(db, session)
    if not clips:
        return do_find_clips(db, session, {"params": {"count": max(n, 10) if a["params"].get("rest") else n,
                                                       "render": True}}, active)
    mode = session_mode(session)
    first = delivery.queue_renders(db, _unrendered(db, clips[:n]), mode)["queued"]
    rest = []
    if a["params"].get("rest"):
        rest = delivery.queue_renders(db, _unrendered(db, clips[n:]), mode)["queued"]
    ids = [e for _c, e in first + rest]
    if not ids:
        return _result("render_top", "info", f"The top {n} clips already have video files (or are rendering).")
    msg = f"Rendering the top {min(n, len(clips))} clips first ({len(first)} queued)."
    if rest:
        msg += f" The other {len(rest)} follow in the background, in rank order."
    return _result("render_top", "queued", msg, clips[:n], exports=ids)


def do_render_rest(db, session, a, active):
    _need_project(session)
    todo = _unrendered(db, _clips(db, session))
    if not todo:
        return _result("render_rest", "info", "Every clip already has a video file or is rendering.")
    ids = [e for _c, e in delivery.queue_renders(db, todo, session_mode(session))["queued"]]
    return _result("render_rest", "queued", f"Rendering the remaining {len(ids)} clips in the background.", todo, exports=ids)


def do_render(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    res = delivery.queue_renders(db, clips, session_mode(session))
    ids = [e for _c, e in res["queued"]]
    msg = f"Rendering {label} ({perf.mode(session_mode(session))['label']} mode)."
    if res["skipped"]:
        msg += f" {len(res['skipped'])} already had a render waiting, which will include the latest edits."
    if not ids:
        return _result("render", "info", msg, clips)
    return _result("render", "queued", msg, clips, exports=ids)


def _music_choice(session) -> Optional[Dict[str, Any]]:
    m = _state(session).get("music")
    if not m:
        return None
    from app.config import MUSIC_DIR
    if not (MUSIC_DIR / m["upload"]).is_file():
        return None
    return m


def do_style_preset(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    pr = PRESETS[a["params"]["preset"]]
    music = _music_choice(session) if pr.get("music") else None
    plan_changes = dict(pr["plan"])
    if music:
        plan_changes["music"] = {"upload": music["upload"], "volume": 0.12}

    def apply(c):
        editing.update_plan(c, plan_changes)
        editing.update_captions(c, pr["captions"])

    def check(c):
        plan = c.edit_settings or {}
        return plan.get("aspect") == plan_changes["aspect"] and (c.caption_settings or {}).get("style") == pr["captions"]["style"]

    r = _edit(db, session, clips, f"{pr['label'].capitalize()} style", apply, check)
    cap = pr["captions"]
    parts = [f"9:16 with speaker framing", f"{cap['style']} captions ({cap['position']})",
             f"pauses over {plan_changes['tighten']['max_pause']} s and filler words removed", "audio levelled"]
    if plan_changes.get("fades"):
        parts.append("fade in/out")
    if pr.get("music"):
        parts.append("your background music at low volume" if music else
                     "no music (add a track you have the rights to with the music button, then say \"add background music\")")
    msg = f"Applied the {pr['label']} style to {label}: " + "; ".join(parts) + "."
    if not r["renders"]:
        msg += " Say \"export\" to render it."
    return _result("style_preset", "done", msg + _render_note(r["renders"]), clips, exports=r["renders"], group=r["group"])


def _plan_edit(action, label_fn, changes_fn, check_fn=None):
    def run(db, session, a, active):
        clips, label = resolve_targets(db, session, a["targets"], active)
        changes = changes_fn(a["params"], session)
        r = _edit(db, session, clips, label_fn(a["params"]),
                  lambda c: editing.update_plan(c, changes),
                  check_fn or (lambda c: all((c.edit_settings or {}).get(k) == v if not isinstance(v, dict) else
                                             all(((c.edit_settings or {}).get(k) or {}).get(kk) == vv for kk, vv in v.items())
                                             for k, v in changes.items())))
        msg = f"{label_fn(a['params'])} — applied to {label}." + _render_note(r["renders"])
        return _result(action, "done", msg, clips, exports=r["renders"], group=r["group"])
    return run


do_set_aspect = _plan_edit("set_aspect", lambda p: f"Aspect ratio {p['aspect']}"
                           + (" (vertical)" if p["aspect"] == "9:16" else ""),
                           lambda p, s: {"aspect": p["aspect"]})
do_set_reframe = _plan_edit("set_reframe", lambda p: {
    "auto": "Framing: follow the speaker's face (face detection on sampled frames; centre crop when no face is found)",
    "center": "Framing: centre crop", "split": "Framing: split screen for two people (9:16)"}[p["mode"]],
    lambda p, s: {"reframe": p["mode"]})
do_remove_pauses = _plan_edit("remove_pauses", lambda p: "Remove pauses longer than 0.5 s" if p["on"] else "Keep pauses",
                              lambda p, s: {"tighten": {"remove_pauses": bool(p["on"]), "max_pause": 0.5}})
do_remove_fillers = _plan_edit("remove_fillers", lambda p: "Remove filler words (um, uh…)",
                               lambda p, s: {"tighten": {"remove_fillers": True}})
do_normalize_audio = _plan_edit("normalize_audio", lambda p: "Audio levelled to −14 LUFS (two-pass loudness normalisation)",
                                lambda p, s: {"normalize_audio": bool(p["on"])})
do_fades = _plan_edit("fades", lambda p: "Fade in/out" if p["on"] else "No fades",
                      lambda p, s: {"fades": bool(p["on"])})
do_captions_off = _plan_edit("captions_off", lambda p: "Captions turned off", lambda p, s: {"captions": False})


def do_nudge_crop(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    step = -0.1 if a["params"]["direction"] == "left" else 0.1
    targets = {c.id: round(max(0.0, min(1.0, (0.5 if c.reframe_x is None else c.reframe_x) + step)), 3) for c in clips}

    def apply(c):
        c.reframe_x = targets[c.id]
        editing.update_plan(c, {"reframe": "manual"})

    r = _edit(db, session, clips, f"Move crop {a['params']['direction']}", apply,
              lambda c: abs((c.reframe_x or 0) - targets[c.id]) < 1e-6 and (c.edit_settings or {}).get("reframe") == "manual")
    xs = ", ".join(f"{int(v * 100)}%" for v in list(targets.values())[:3])
    return _result("nudge_crop", "done", f"Moved the crop {a['params']['direction']} on {label} (crop centre at {xs} of the width)."
                   + _render_note(r["renders"]), clips, exports=r["renders"], group=r["group"])


def do_captions(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    from app.services.video.subtitles import CaptionOptions
    p = dict(a["params"])
    cap: Dict[str, Any] = {k: p[k] for k in ("style", "position", "uppercase", "highlight_keywords", "box_background", "outline")
                           if k in p}
    size_word = p.get("size")

    def apply(c):
        editing.update_plan(c, {"captions": True})
        ch = dict(cap)
        if size_word:
            cur = CaptionOptions.from_dict(c.caption_settings or {}).to_dict()
            sizes = ["small", "medium", "large"]
            cs = cur.get("size") if cur.get("size") in sizes else "medium"
            ch["size"] = sizes[min(2, sizes.index(cs) + 1)] if size_word == "large" else sizes[max(0, sizes.index(cs) - 1)]
        editing.update_captions(c, ch)

    def check(c):
        cs = c.caption_settings or {}
        return (c.edit_settings or {}).get("captions") is True and all(cs.get(k) == v for k, v in cap.items())

    r = _edit(db, session, clips, "Captions", apply, check)
    desc = []
    if "style" in cap:
        desc.append(f"{cap['style']} style" + (" (each word lights up as it's spoken)" if cap["style"] in ("highlight", "karaoke", "pop") else ""))
    if "position" in cap:
        desc.append(f"at the {cap['position']}")
    if size_word:
        desc.append("bigger" if size_word == "large" else "smaller")
    if cap.get("uppercase"):
        desc.append("uppercase")
    if cap.get("highlight_keywords"):
        desc.append("key words highlighted")
    if cap.get("box_background"):
        desc.append("on a box background")
    msg = f"Captions on for {label}" + (": " + ", ".join(desc) if desc else "") + "." + _render_note(r["renders"])
    return _result("captions", "done", msg, clips, exports=r["renders"], group=r["group"])


def do_music(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    if not a["params"].get("on"):
        r = _edit(db, session, clips, "Remove music", lambda c: editing.update_plan(c, {"music": None}),
                  lambda c: not (c.edit_settings or {}).get("music"))
        return _result("music", "done", f"Background music removed from {label}." + _render_note(r["renders"]),
                       clips, exports=r["renders"], group=r["group"])
    m = _music_choice(session)
    if not m:
        return _result("music", "needs_input",
                       "ClipPilot doesn't include a music library, so I can only use a track you add. Use the "
                       "♪ Music button to upload an MP3/WAV/M4A you own or have a licence for, then ask again.")
    vol = float(a["params"].get("volume") or 0.13)
    val = {"upload": m["upload"], "volume": vol}
    r = _edit(db, session, clips, "Background music", lambda c: editing.update_plan(c, {"music": val}),
              lambda c: (c.edit_settings or {}).get("music") == val)
    return _result("music", "done", f"Added “{m.get('name', 'your track')}” under {label} at {int(vol * 100)}% volume "
                                    "(it loops if shorter than the clip and fades out at the end)." + _render_note(r["renders"]),
                   clips, exports=r["renders"], group=r["group"])


def do_trim(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    p = a["params"]
    bounds = {}
    for c in clips:
        if a["action"] == "trim":
            try:
                bounds[c.id] = editing.trim_edges(db, c, p.get("from_start", 0.0), p.get("from_end", 0.0))
            except ValueError as e:
                raise Problem(str(e))
        else:
            dur = c.end_time - c.start_time
            target = p.get("target") or (dur - p["by"] if p.get("by") else dur * p.get("factor", 0.75))
            if target < 5:
                raise Problem("Clips can't be shorter than 5 seconds.")
            bounds[c.id] = editing.shorten(db, c, target)
    unchanged = [c for c in clips if bounds[c.id] == (c.start_time, c.end_time)]
    if len(unchanged) == len(clips):
        return _result(a["action"], "info", f"{label.capitalize()} is already that short — nothing to trim.", clips)
    r = _edit(db, session, clips, "Trim" if a["action"] == "trim" else "Shorten",
              lambda c: editing.set_bounds(c, *bounds[c.id]),
              lambda c: abs(c.start_time - bounds[c.id][0]) < 0.01 and abs(c.end_time - bounds[c.id][1]) < 0.01)
    lens = ", ".join(f"{c.duration:.1f} s" for c in clips[:5])
    msg = (f"{'Trimmed' if a['action'] == 'trim' else 'Shortened'} {label} → {lens}"
           f"{' (ending on a sentence end where possible, never mid-word)' if a['action'] == 'shorten' else ''}.")
    return _result(a["action"], "done", msg + _render_note(r["renders"]), clips, exports=r["renders"], group=r["group"])


def do_thumbnails(db, session, a, active, revise: bool = False):
    clips, label = resolve_targets(db, session, a["targets"], active)
    params = {"clip_ids": [c.id for c in clips], "op": "revise" if revise else "create",
              "label": "Thumbnail change" if revise else "Thumbnails"}
    if revise:
        params["changes"] = a["params"]["changes"]
    else:
        params["style"] = a["params"].get("style") or "bold"
    t = delivery.queue_task(db, session.id, "thumbnails", params)
    st = _state(session)
    st["last_topic"] = "thumbnail"
    _save_state(db, session, st)
    if revise:
        ch = a["params"]["changes"]
        what = [f"text “{ch['text']}”" if ch.get("text") else None, "another real frame" if ch.get("next_frame") else None,
                "bigger text" if (ch.get("size_factor") or 1) > 1 else "smaller text" if ch.get("size_factor") else None,
                "darker background" if ch.get("darker") else None, "brighter background" if ch.get("brighter") else None,
                "punchier bold layout with more contrast" if ch.get("attractive") else None,
                "cleaner, more professional layout" if ch.get("professional") else None,
                f"{ch['style']} style" if ch.get("style") else None]
        msg = f"Updating the thumbnail for {label}: " + ", ".join(w for w in what if w) + "."
    else:
        msg = (f"Making {params['style']} thumbnails (1280×720) for {label}, from the best real frames of each clip "
               "and words actually spoken in it.")
    return _result("thumbnail_revise" if revise else "thumbnails", "queued", msg, clips, tasks=[t.id])


def do_thumbnail_revise(db, session, a, active):
    return do_thumbnails(db, session, a, active, revise=True)


def _analysed(db, clip) -> Dict[str, Any]:
    from app.services.studio.package import run_analysis
    st = clip.studio or {}
    if not st.get("generated"):
        try:
            st = run_analysis(db, clip)
        except ValueError as e:
            raise Problem(str(e))
    return st


def do_titles(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    out = []
    all_clips = _clips(db, session)
    for c in clips[:10]:
        st = _analysed(db, c)
        g = st["generated"]
        ideas = list(dict.fromkeys((g.get("titles_shorts") or [])[:3] + (g.get("titles_long") or [])[:2]))
        out.append(f"Clip {editing.rank_of(all_clips, c.id)}:\n" + "\n".join(f"  {i}. {t}" for i, t in enumerate(ideas, 1)))
    more = f"\n(+{len(clips) - 10} more clips — open Creator Studio for those)" if len(clips) > 10 else ""
    return _result("titles", "info", "Title ideas, built from what's said in each clip:\n" + "\n".join(out) + more
                   + "\nTo use one: \"change the title of clip N to …\".", clips)


def do_set_title(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    if len(clips) != 1:
        raise Problem("Which clip should get that title? Say e.g. \"change the title of clip 2 to …\".")
    title = " ".join(a["params"]["title"].split())[:100]
    if len(title) < 2:
        raise Problem("That title is empty.")
    from app.services.studio.package import save_selection

    def apply(c):
        c.title = title
        sel = save_selection(db, c, {"title_shorts": title, "title_long": title})
        return sel

    r = _edit(db, session, clips, "Title", apply,
              lambda c: c.title == title and ((c.studio or {}).get("selected") or {}).get("title_shorts") == title)
    return _result("set_title", "done", f"Title of {label} is now “{title}”.", clips, group=r["group"])


def do_descriptions(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    group = editing.new_group()
    editing.record(db, session.id, group, clips, "Descriptions")
    db.commit()
    first = None
    for c in clips:
        st = _analysed(db, c)
        first = first or (st.get("selected") or {}).get("description")
    preview = (first or "")[:400]
    return _result("descriptions", "done",
                   f"Descriptions are ready for {label} (from the clip transcript; your edits are kept). "
                   f"Edit them in Creator Studio.\n\n{preview}{'…' if first and len(first) > 400 else ''}",
                   clips, group=group)


def do_tags(db, session, a, active):
    clips, label = resolve_targets(db, session, a["targets"], active)
    group = editing.new_group()
    editing.record(db, session.id, group, clips, "Tags")
    db.commit()
    lines = []
    all_clips = _clips(db, session)
    for c in clips[:6]:
        sel = (_analysed(db, c).get("selected") or {})
        lines.append(f"Clip {editing.rank_of(all_clips, c.id)}: {' '.join(sel.get('hashtags') or [])}\n"
                     f"  tags: {', '.join((sel.get('tags') or [])[:10])}")
    return _result("tags", "done", f"Hashtags and tags for {label} (only words from the transcript):\n" + "\n".join(lines),
                   clips, group=group)


def do_package(db, session, a, active):
    import shutil
    from app.config import EXPORTS_DIR, MIN_FREE_BYTES
    clips, label = resolve_targets(db, session, a["targets"], active)
    if shutil.disk_usage(str(EXPORTS_DIR.parent)).free < MIN_FREE_BYTES:
        raise Problem("Not enough free space on D: (keep at least 1 GB free).")
    mode = session_mode(session)
    ids, skipped = [], 0
    for c in clips:
        if db.query(YouTubePackage).filter(YouTubePackage.clip_id == c.id,
                                           YouTubePackage.status.in_(("pending", "processing"))).first():
            skipped += 1
            continue
        o = editing.export_options(c, mode)
        preset = {"9:16": "shorts", "16:9": "standard", "1:1": "square"}.get(o["aspect_ratio"], "shorts")
        options = {"burn_captions": bool(o["burn_subtitles"]), "captions": None,
                   "reframe": o["reframe"], "tighten": o["tighten"], "normalize_audio": bool(o["normalize_audio"]),
                   "quality": o["video_quality"], "thumbnail_style": "bold"}
        pkg = YouTubePackage(clip_id=c.id, status="pending", progress=0, message="Waiting in queue",
                             preset=preset, options=options)
        db.add(pkg)
        db.commit()
        db.refresh(pkg)
        job_manager.submit("youtube_package", pkg.id)
        ids.append(pkg.id)
    if not ids:
        return _result("package", "info", f"{label.capitalize()} already {'has a package' if len(clips) == 1 else 'have packages'} being prepared.")
    msg = (f"Preparing upload-ready YouTube packages for {label}: video, thumbnail, title, description, tags, "
           "SRT/VTT captions and a checklist, in exports\\youtube. (You upload them yourself — "
           "ClipPilot has no YouTube publishing connection.)")
    if skipped:
        msg += f" {skipped} already had one in progress."
    return _result("package", "queued", msg, clips, packages=ids)


def do_undo(db, session, a, active):
    g = (db.query(ClipRevision).filter(ClipRevision.session_id == session.id, ClipRevision.undone.is_(False))
         .order_by(ClipRevision.id.desc()).first())
    if g is None:
        return _result("undo", "info", "There's nothing to undo in this conversation.")
    return _undo_groups(db, session, [g.group_id], f"Undid “{g.label}”")


def _undo_groups(db, session, groups: List[str], what: str):
    ids = set()
    before = {}
    for grp in groups:
        for r in db.query(ClipRevision).filter(ClipRevision.group_id == grp):
            c = db.get(Clip, r.clip_id)
            if c is not None and c.id not in before:
                before[c.id] = editing.snapshot(c)
    for grp in groups:
        ids.update(editing.restore_group(db, grp))
    db.commit()
    clips = [db.get(Clip, i) for i in ids]
    clips = [c for c in clips if c is not None]
    changed = [c for c in clips if any(before.get(c.id, {}).get(f) != getattr(c, f) for f in RENDER_FIELDS)]
    renders = _rerender(db, session, changed)
    all_clips = _clips(db, session)
    return _result("undo", "done", f"{what} on {_label(all_clips, clips) if clips else 'no clips'}. "
                                   "Your original video was never changed." + _render_note(renders),
                   clips, exports=renders)


def do_restore(db, session, a, active):
    hist = list(reversed(editing.history(db, session.id, 500)))      # oldest first
    n = int(a["params"]["n"])
    if n < 0 or n > len(hist):
        raise Problem(f"There are {len(hist)} versions in the history; say \"show history\" to see them.")
    later = [h["group_id"] for h in hist[n:] if not h["undone"]][::-1]   # newest first
    if not later:
        return _result("restore", "info", f"You're already at version {n}.")
    return _undo_groups(db, session, later, f"Restored version {n} ({len(later)} later change{'s' if len(later) != 1 else ''} undone)")


def do_history(db, session, a, active):
    hist = list(reversed(editing.history(db, session.id, 500)))
    if not hist:
        return _result("history", "info", "No edits yet in this conversation.")
    all_clips = _clips(db, session)
    by_id = {c.id: c for c in all_clips}
    lines = ["0. Original"]
    for i, h in enumerate(hist, 1):
        clips = [by_id[c] for c in h["clips"] if c in by_id]
        lines.append(f"{i}. {h['label']} — {_label(all_clips, clips) if clips else 'deleted clips'}"
                     + (" (undone)" if h["undone"] else ""))
    return _result("history", "info", "Edit history (say \"restore version N\" to go back):\n" + "\n".join(lines[-30:]))


def do_import_video(db, session, a, active):
    from app.services.retrieval import inspect_source
    from app.services.url_policy import UrlImportBlocked, check_url_import
    try:
        check_url_import()
    except UrlImportBlocked as e:
        raise Problem(str(e))
    p = a["params"]
    data = inspect_source(p["url"], True)
    if not data.get("valid") or not data.get("retrievable"):
        raise Problem(data.get("error") or data.get("message") or "That YouTube video can't be retrieved.")
    meta = data.get("metadata") or {}
    vid = (data.get("youtube") or {}).get("video") or {}
    title = meta.get("title") or vid.get("title") or "this video"
    dur = vid.get("duration") or meta.get("duration")
    st = _state(session)
    st["pending"] = {"type": "import", "url": p["url"], "clip_count": p.get("clip_count"), "render": p.get("render", True),
                     "title": title}
    _save_state(db, session, st)
    d = f" ({int(dur // 60)} min {int(dur % 60)} s)" if isinstance(dur, (int, float)) and dur else ""
    n = p.get("clip_count") or load_settings().max_clips
    return _result("import_video", "needs_input",
                   f"Found “{title}”{d} on YouTube. Only retrieve videos you own or have permission to use. "
                   f"Reply \"yes\" to retrieve it to D: and find up to {n} clips, or \"no\" to cancel.")


def do_confirm(db, session, a, active):
    st = _state(session)
    pend = st.get("pending")
    if not pend:
        return _result("confirm", "info", "There's nothing waiting for confirmation.")
    if pend["type"] != "import":
        raise Problem("Unknown confirmation.")
    from app.services.retrieval import prepare_import
    from app.services.retrieval.base import ProviderUnavailable, RetrievalError
    from app.services.url_policy import UrlImportBlocked, check_url_import
    try:
        check_url_import()
        info = prepare_import(pend["url"], permission_confirmed=True)
    except (ProviderUnavailable, RetrievalError, UrlImportBlocked) as e:
        raise Problem(str(e))
    if db.query(UrlImport).filter(UrlImport.url == info["url"],
                                  UrlImport.status.in_(("pending", "downloading", "checking"))).first():
        raise Problem("This video is already being retrieved.")
    n = max(1, min(50, int(pend.get("clip_count") or load_settings().max_clips)))
    mode = session_mode(session)
    imp = UrlImport(url=info["url"], host=info["host"], kind=info["kind"], site=info["site"], provider=info["provider"],
                    retrieval_method=info["method"], permission_confirmed=True, status="pending", auto_analyze=True,
                    retrieval_mode="auto", message="Waiting in the import queue",
                    analysis_options={"clip_count": n, "processing_mode": mode,
                                      "auto_render": n if pend.get("render", True) else 0, "first_batch": 5,
                                      "session_id": session.id})
    db.add(imp)
    db.commit()
    db.refresh(imp)
    from app.utils.job_manager import import_manager
    import_manager.submit("url_import", imp.id)
    st.pop("pending", None)
    st["import_id"] = imp.id
    session.project_id = None
    st.pop("active_clip_id", None)
    _save_state(db, session, st)
    return _result("confirm", "queued", f"Retrieving “{pend['title']}”. When it has passed validation I'll transcribe it "
                                        f"and look for up to {n} clips ({perf.mode(mode)['label']} mode)"
                   + ("; the best 5 are rendered first." if pend.get("render", True) else "."), imports=[imp.id])


def do_cancel_pending(db, session, a, active):
    st = _state(session)
    st.pop("pending", None)
    _save_state(db, session, st)
    return _result("cancel_pending", "done", "OK, cancelled. Nothing was downloaded.")


EXECUTORS = {
    "help": do_help, "status": do_status, "about": do_about, "select": do_select, "set_mode": do_set_mode,
    "find_clips": do_find_clips, "render_top": do_render_top, "render_rest": do_render_rest, "render": do_render,
    "style_preset": do_style_preset, "set_aspect": do_set_aspect, "set_reframe": do_set_reframe,
    "nudge_crop": do_nudge_crop, "captions_off": do_captions_off, "captions": do_captions,
    "remove_pauses": do_remove_pauses, "remove_fillers": do_remove_fillers, "normalize_audio": do_normalize_audio,
    "music": do_music, "fades": do_fades, "trim": do_trim, "shorten": do_trim,
    "thumbnails": do_thumbnails, "thumbnail_revise": do_thumbnail_revise,
    "titles": do_titles, "set_title": do_set_title, "descriptions": do_descriptions, "tags": do_tags,
    "package": do_package, "undo": do_undo, "restore": do_restore, "history": do_history,
    "import_video": do_import_video, "confirm": do_confirm, "cancel_pending": do_cancel_pending,
}


# ---------------------------------------------------------------- entry point

def handle(db, session: AssistantSession, text: str, active_clip_id: Optional[int] = None) -> AssistantMessage:
    text = (text or "").strip()[:2000]
    if not text:
        raise Problem("Type an instruction.")
    sync(db, session)
    db.add(AssistantMessage(session_id=session.id, role="user", text=text))
    db.commit()
    st = _state(session)
    if active_clip_id:
        st["active_clip_id"] = active_clip_id
        _save_state(db, session, st)
    actions = parse(text, {"pending": st.get("pending"), "last_topic": st.get("last_topic")})
    results: List[Dict[str, Any]] = []
    if not actions:
        results.append(_result("unknown", "info",
                               "I didn't recognise an editing instruction there. I work with local rules (no paid AI), "
                               "so I understand things like \"make all clips vertical\", \"add karaoke captions\", "
                               "\"shorten clip 2 to 30 seconds\" or \"create thumbnails\". Say \"help\" for the full list."))
    for a in actions:
        fn = EXECUTORS.get(a["action"])
        try:
            if fn is None:
                raise Problem(f"I can't do “{a['action']}” yet.")
            r = fn(db, session, a, active_clip_id or _state(session).get("active_clip_id"))
        except Problem as e:
            db.rollback()
            r = _result(a["action"], "failed", str(e))
        except Exception as e:                       # report, never pretend
            logger.exception("Assistant action %s failed", a["action"])
            db.rollback()
            r = _result(a["action"], "failed", f"That didn't work: {str(e)[:300]}")
        results.append(r)
        if r["clips"] and r["action"] not in ("select",):
            st = _state(session)
            st["last_clip_ids"] = r["clips"]
            if r["action"] not in ("thumbnails", "thumbnail_revise"):
                st["last_topic"] = "edit" if r["status"] in ("done", "queued") else st.get("last_topic")
            _save_state(db, session, st)
        # A failure stops later steps that may depend on it
        if r["status"] == "failed" and len(actions) > 1:
            later = len(actions) - actions.index(a) - 1
            if later:
                results.append(_result("stopped", "info", f"I stopped there and didn't do the remaining {later} step(s)."))
            break
    reply = "\n\n".join(r["summary"] for r in results)
    msg = AssistantMessage(session_id=session.id, role="assistant", text=reply, actions=results)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg
