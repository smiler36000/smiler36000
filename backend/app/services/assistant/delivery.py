"""Queueing renders and assistant tasks on the single job worker.

The worker runs one job at a time (8 GB RAM), first in, first out, so
queueing the best clips first means they finish first and each one is
available as soon as its file is written; the rest follow in the
background.  Completed renders are never undone by later failures.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

from app.config import EXPORTS_DIR
from app.database import AssistantTask, Clip, Export
from app.utils.job_manager import job_manager

logger = logging.getLogger(__name__)
ACTIVE = ("pending", "processing")


def running_export(db, clip_id: int) -> Optional[Export]:
    return (db.query(Export).filter(Export.clip_id == clip_id, Export.status.in_(ACTIVE)).first())


def queue_render(db, clip: Clip, options: Dict) -> Optional[Export]:
    """Queue one render.  If a render of this clip is already *waiting*, it
    is reused (it reads the clip's edit plan when it starts, so it will
    include this edit) and None is returned.  A render that is already
    running keeps going and a fresh one is queued after it."""
    waiting = db.query(Export).filter(Export.clip_id == clip.id, Export.status == "pending").first()
    if waiting is not None:
        return None
    export = Export(clip_id=clip.id, export_path=str(EXPORTS_DIR / f"clip_{clip.id}.mp4"), status="pending",
                    progress=0, message="Waiting in queue", options=dict(options))
    db.add(export)
    db.commit()
    db.refresh(export)
    job_manager.submit("export", export.id)
    return export


def queue_renders(db, clips: List[Clip], mode: Optional[str] = None, overrides: Optional[Dict] = None) -> Dict:
    from app.services.assistant.editing import export_options
    queued, skipped, reused = [], [], []
    for c in clips:
        opts = export_options(c, mode, overrides)
        if not overrides:
            opts["from_plan"], opts["mode"] = True, mode
        e = queue_render(db, c, opts)
        if e:
            queued.append((c.id, e.id))
        else:
            skipped.append(c.id)
            w = db.query(Export).filter(Export.clip_id == c.id, Export.status == "pending").first()
            if w is not None:
                reused.append((c.id, w.id))
    # reused: renders already waiting for these clips (they read the latest plan when they start)
    return {"queued": queued, "skipped": skipped, "reused": reused}


def queue_task(db, session_id: Optional[int], kind: str, params: Dict) -> AssistantTask:
    task = AssistantTask(session_id=session_id, kind=kind, params=params, status="pending", progress=0,
                         message="Waiting in queue")
    db.add(task)
    db.commit()
    db.refresh(task)
    job_manager.submit("assistant_task", task.id)
    return task


def queue_progressive(db, project_id: int, opts: Dict) -> Dict:
    """After analysis: render the top clips first, make thumbnails, then the rest."""
    from app.services.assistant.editing import ranked_clips
    clips = ranked_clips(db, project_id)
    if opts.get("new_clip_ids"):
        wanted = set(opts["new_clip_ids"])
        clips = [c for c in clips if c.id in wanted]
    n_render = int(opts.get("auto_render") or 0)
    first = int(opts.get("first_batch") or 5)
    mode = opts.get("processing_mode")
    sid = opts.get("session_id")
    out: Dict = {"renders": [], "task": None}
    if n_render:
        out["renders"] += queue_renders(db, clips[:min(first, n_render)], mode)["queued"]
    if opts.get("auto_thumbnails"):
        t = queue_task(db, sid, "thumbnails", {"clip_ids": [c.id for c in (clips[:n_render] if n_render else clips)],
                                               "op": "create", "style": opts.get("thumbnail_style") or "bold"})
        out["task"] = t.id
    if n_render > first:
        out["renders"] += queue_renders(db, clips[first:n_render], mode)["queued"]
    if sid:
        from app.database import AssistantSession
        s = db.get(AssistantSession, sid)
        if s is not None:
            st = dict(s.state or {})
            st["progressive"] = {"renders": [e for _c, e in out["renders"]], "task": out["task"]}
            s.state = st
            db.commit()
    return out
