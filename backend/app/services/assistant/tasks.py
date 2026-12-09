"""Assistant batch work on the job worker: thumbnails for one or many clips.

op "create": a new design per clip (best real frame + spoken words, style).
op "revise": change the existing design (create one first if missing):
    text="..."        new headline
    size_factor=1.25  bigger / smaller text
    darker / brighter background
    next_frame        the next-best real frame of the clip
    style="clean"     re-layout in another style, keeping the text
    attractive        punchier: bold style, more contrast and saturation

Every result is verified: the JPEG file must exist and be readable before
the clip's thumbnail_spec is updated.  The state before the change is saved
as a revision (undo).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from typing import Any, Dict, List

from app.database import AssistantTask, Clip, SessionLocal, Video
from app.utils.job_manager import utcnow

logger = logging.getLogger(__name__)


def thumb_file_for(clip_id: int, spec: Dict[str, Any]) -> str:
    from app.services.studio import thumbnails as th
    key = hashlib.sha1(json.dumps({k: v for k, v in spec.items() if not k.startswith("_")}, sort_keys=True,
                                  default=str).encode()).hexdigest()[:10]
    return str(th.clip_dir(clip_id) / f"thumb_{key}.jpg")


def render_and_save(clip: Clip, spec: Dict[str, Any]) -> Dict[str, Any]:
    """Render, write the file, check it, then return the spec with _file set."""
    from PIL import Image
    from app.services.studio.package import thumbnail_bytes
    data, _mime, warnings = thumbnail_bytes(spec, clip.id, "jpg")
    path = thumb_file_for(clip.id, spec)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    with Image.open(path) as im:          # verification: a real 1280x720 image
        if im.size != (1280, 720):
            raise RuntimeError(f"Thumbnail has the wrong size {im.size}")
    return {**spec, "_file": os.path.basename(path), "_warnings": warnings}


def _text_layer(spec):
    return next((l for l in spec.get("layers", []) if l.get("type") == "text"), None)


def revise(db, clip: Clip, video: Video, spec: Dict[str, Any], ch: Dict[str, Any]) -> Dict[str, Any]:
    from app.services.studio import package as pk
    from app.services.studio import thumbnails as th
    spec = json.loads(json.dumps(spec))
    current_text = (_text_layer(spec) or {}).get("text", "")
    if ch.get("style") or ch.get("attractive") or ch.get("professional"):
        style = ch.get("style") or ("bold" if ch.get("attractive") else "clean")
        frame = spec.get("background", {}).get("frame")
        spec = pk.auto_thumbnail_spec(db, clip, video, style, ch.get("text") or current_text, frame)
        if ch.get("attractive"):
            spec["background"]["contrast"] = min(1.6, spec["background"].get("contrast", 1.0) + 0.15)
            spec["background"]["saturation"] = min(1.8, spec["background"].get("saturation", 1.0) + 0.2)
            t = _text_layer(spec)
            if t:
                t["size"] = min(170, int(t.get("size", 110) * 1.1))
    if ch.get("next_frame"):
        cands = sorted(th.candidate_frames(db, clip, video), key=lambda c: -c["score"])
        names = [c["file"] for c in cands]
        cur = spec.get("background", {}).get("frame")
        nxt = names[(names.index(cur) + 1) % len(names)] if cur in names else names[0]
        pick = next(c for c in cands if c["file"] == nxt)
        spec["background"].update(type="frame", frame=nxt, time=pick["time"], upload=None,
                                  focus_x=pick["faces"][0]["x"] if pick["faces"] else 0.5,
                                  focus_y=pick["faces"][0]["y"] if pick["faces"] else 0.5)
    if ch.get("text"):
        t = _text_layer(spec)
        if t:
            t["text"] = ch["text"]
        else:
            spec["layers"].append({"type": "text", "text": ch["text"], "x": 0.05, "y": 0.6, "max_width": 0.6,
                                   "size": 110, "font": "Impact", "color": "#FFFFFF", "outline": 8,
                                   "outline_color": "#000000", "shadow": True, "background": None,
                                   "padding": 16, "align": "left", "uppercase": True, "rotation": 0})
    if ch.get("size_factor"):
        for l in spec["layers"]:
            if l.get("type") == "text":
                l["size"] = max(40, min(200, int(l.get("size", 100) * float(ch["size_factor"]))))
                l["max_width"] = min(0.95, l.get("max_width", 0.5) * (1.15 if ch["size_factor"] > 1 else 1.0))
    if ch.get("darker"):
        bg = spec["background"]
        bg["brightness"] = max(0.4, round(bg.get("brightness", 1.0) - 0.2, 2))
        if spec.get("overlay", {}).get("type", "none") == "none":
            spec["overlay"] = {"type": "darken", "strength": 0.3, "color": "#000000"}
        else:
            spec["overlay"]["strength"] = min(0.95, spec["overlay"].get("strength", 0.5) + 0.15)
    if ch.get("brighter"):
        bg = spec["background"]
        bg["brightness"] = min(1.6, round(bg.get("brightness", 1.0) + 0.15, 2))
    return spec


def run_assistant_task(task_id: int, cancel: threading.Event) -> None:
    db = SessionLocal()
    try:
        task = db.get(AssistantTask, task_id)
        if task is None:
            return
        task.status, task.message = "processing", "Starting"
        db.commit()
        p = dict(task.params or {})
        if task.kind != "thumbnails":
            raise ValueError(f"Unknown task {task.kind}")
        from app.services.assistant import editing
        from app.services.studio import package as pk
        ids: List[int] = list(p.get("clip_ids") or [])
        done, failed = [], []
        group = p.get("group") or editing.new_group()
        for n, cid in enumerate(ids, 1):
            if cancel.is_set():
                raise InterruptedError()
            clip = db.get(Clip, cid)
            video = db.get(Video, clip.video_id) if clip else None
            if clip is None or video is None:
                failed.append({"clip_id": cid, "error": "clip missing"})
                continue
            task.progress = int(100 * (n - 1) / max(1, len(ids)))
            task.message = f"Thumbnail {n} of {len(ids)}"
            db.commit()
            try:
                editing.record(db, task.session_id, group, [clip], p.get("label") or "Thumbnails")
                if p.get("op") == "revise" and clip.thumbnail_spec:
                    spec = revise(db, clip, video, clip.thumbnail_spec, p.get("changes") or {})
                elif p.get("op") == "revise":
                    spec = pk.auto_thumbnail_spec(db, clip, video, (p.get("changes") or {}).get("style") or "bold")
                    spec = revise(db, clip, video, spec, p.get("changes") or {})
                else:
                    spec = pk.auto_thumbnail_spec(db, clip, video, p.get("style") or "bold",
                                                  (p.get("changes") or {}).get("text"))
                spec = render_and_save(clip, spec)
                clip.thumbnail_spec = spec
                db.commit()
                done.append({"clip_id": cid, "file": spec["_file"], "warnings": spec.get("_warnings", [])})
            except Exception as e:     # one clip failing never loses the others
                db.rollback()
                logger.warning(f"Thumbnail for clip {cid} failed: {e}")
                failed.append({"clip_id": cid, "error": str(e)[:300]})
        task.result = {"done": done, "failed": failed, "group": group}
        task.status = "completed" if done or not ids else "failed"
        task.progress = 100
        task.message = f"{len(done)} thumbnail(s) made" + (f", {len(failed)} failed" if failed else "")
        task.completed_at = utcnow()
        db.commit()
    except Exception as e:
        cancelled = isinstance(e, InterruptedError) or cancel.is_set()
        if not cancelled:
            logger.exception(f"Assistant task {task_id} failed")
        db.rollback()
        task = db.get(AssistantTask, task_id)
        if task is not None:
            task.status = "cancelled" if cancelled else "failed"
            task.message = "Cancelled by user" if cancelled else str(e)[:500]
            task.completed_at = utcnow()
            db.commit()
    finally:
        db.close()
