"""Per-clip edit plans, render options, snapshots (undo) and trimming.

A clip's *edit plan* (clips.edit_settings) is what a render of that clip
will use: aspect, framing, captions on/off, pause/filler removal, audio
levelling, background music, fades.  Caption *style* stays in
clips.caption_settings (the existing caption system).  Nothing here touches
the source video: renders are new files and edits are stored settings.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from app.database import Clip, ClipRevision, Export
from app.services import perf
from app.settings_store import load_settings

ASPECTS = ("9:16", "16:9", "1:1")
SNAPSHOT_FIELDS = ("start_time", "end_time", "duration", "title", "caption_settings", "edit_settings",
                   "thumbnail_spec", "studio", "reframe_x", "user_edited", "caption_words")


# ---------------------------------------------------------------- ranking

def ranked_clips(db, project_id: int) -> List[Clip]:
    """Visible clips of a project, best first.  Their position is the number
    the assistant and the UI use ("clip 3")."""
    rows = (db.query(Clip).filter(Clip.project_id == project_id, Clip.status != "rejected")
            .order_by(Clip.score.desc(), Clip.start_time).all())
    return rows


def rank_of(clips: List[Clip], clip_id: int) -> Optional[int]:
    for i, c in enumerate(clips, 1):
        if c.id == clip_id:
            return i
    return None


# ---------------------------------------------------------------- edit plan

def edit_plan(clip: Clip) -> Dict[str, Any]:
    return dict(clip.edit_settings or {})


def update_plan(clip: Clip, changes: Dict[str, Any]) -> Dict[str, Any]:
    plan = edit_plan(clip)
    for k, v in changes.items():
        if isinstance(v, dict) and isinstance(plan.get(k), dict):
            plan[k] = {**plan[k], **v}
        else:
            plan[k] = v
    clip.edit_settings = plan
    return plan


def update_captions(clip: Clip, changes: Dict[str, Any]) -> Dict[str, Any]:
    from app.services.video.subtitles import CaptionOptions
    merged = {**(clip.caption_settings or {}), **changes}
    clip.caption_settings = {k: v for k, v in CaptionOptions.from_dict(merged).to_dict().items() if k in merged}
    return clip.caption_settings


def export_options(clip: Clip, mode_name: Optional[str] = None, overrides: Optional[Dict] = None) -> Dict[str, Any]:
    """Render options for this clip: Settings <- processing mode <- edit plan <- overrides."""
    s = load_settings()
    m = perf.mode(mode_name or s.processing_mode)
    plan = edit_plan(clip)
    opts: Dict[str, Any] = {
        "aspect_ratio": plan.get("aspect") or s.aspect_ratio,
        "burn_subtitles": plan["captions"] if "captions" in plan else s.burn_subtitles,
        "video_quality": m["export_quality"],
        "resolution": m["export_resolution"],
        "reframe": plan.get("reframe") or m["default_reframe"] or s.reframe_mode,
        "normalize_audio": plan["normalize_audio"] if "normalize_audio" in plan else (m["normalize_audio"] and s.normalize_audio),
        "tighten": plan.get("tighten") or {"remove_pauses": s.remove_pauses, "max_pause": s.max_pause,
                                           "remove_fillers": s.remove_fillers},
        "fades": bool(plan.get("fades")),
    }
    if plan.get("music"):
        opts["music"] = plan["music"]
    if opts["reframe"] == "manual" and clip.reframe_x is None:
        opts["reframe"] = "auto"
    opts.update(overrides or {})
    return opts


def describe_plan(clip: Clip) -> str:
    plan = edit_plan(clip)
    cap = clip.caption_settings or {}
    parts = []
    if plan.get("aspect"):
        parts.append(plan["aspect"])
    if plan.get("reframe"):
        parts.append(f"framing {plan['reframe']}")
    if "captions" in plan:
        parts.append(f"captions {'on' if plan['captions'] else 'off'}" + (f" ({cap.get('style')})" if plan["captions"] and cap.get("style") else ""))
    t = plan.get("tighten") or {}
    if t.get("remove_pauses"):
        parts.append("pauses removed")
    if t.get("remove_fillers"):
        parts.append("fillers removed")
    if plan.get("normalize_audio"):
        parts.append("audio levelled")
    if plan.get("music"):
        parts.append("music")
    if plan.get("fades"):
        parts.append("fades")
    return ", ".join(parts) or "default settings"


# ---------------------------------------------------------------- snapshots / undo

def snapshot(clip: Clip) -> Dict[str, Any]:
    return {f: getattr(clip, f) for f in SNAPSHOT_FIELDS}


def new_group() -> str:
    return uuid.uuid4().hex[:16]


def record(db, session_id: Optional[int], group: str, clips: List[Clip], label: str) -> None:
    """Save the current state of `clips` so this edit can be undone."""
    for c in clips:
        db.add(ClipRevision(session_id=session_id, group_id=group, clip_id=c.id, label=label[:200],
                            snapshot=snapshot(c)))


def restore_group(db, group: str) -> List[int]:
    """Put every clip of a revision group back to its saved state."""
    revs = db.query(ClipRevision).filter(ClipRevision.group_id == group).all()
    changed = []
    for r in revs:
        clip = db.get(Clip, r.clip_id)
        if clip is None:
            continue
        for f, v in (r.snapshot or {}).items():
            if f in SNAPSHOT_FIELDS:
                setattr(clip, f, v)
        changed.append(clip.id)
        r.undone = True
    return changed


def history(db, session_id: int, limit: int = 50) -> List[Dict[str, Any]]:
    rows = (db.query(ClipRevision).filter(ClipRevision.session_id == session_id)
            .order_by(ClipRevision.id.desc()).limit(500).all())
    groups: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        g = groups.setdefault(r.group_id, {"group_id": r.group_id, "label": r.label, "clips": [],
                                           "undone": r.undone, "created_at": r.created_at.isoformat() if r.created_at else None})
        g["clips"].append(r.clip_id)
    return list(groups.values())[:limit]


# ---------------------------------------------------------------- trimming

def clip_words(db, clip: Clip) -> List[Dict[str, Any]]:
    from app.services.captions import caption_words_for, words_in_clip
    words, _s, _e = caption_words_for(db, clip)
    return words_in_clip(words, clip.start_time, clip.end_time)


def shorten(db, clip: Clip, target: float) -> tuple:
    """New (start, end) of about `target` seconds that ends on a sentence end
    when one is within reach (otherwise on a word end).  Never cuts a word."""
    target = max(5.0, float(target))
    if clip.end_time - clip.start_time <= target + 0.3:
        return clip.start_time, clip.end_time
    words = clip_words(db, clip)
    limit = clip.start_time + target
    inside = [w for w in words if w["end"] <= limit + 0.05]
    if not inside:
        return clip.start_time, round(limit, 2)
    sentence_ends = [w for w in inside if str(w["word"]).strip().endswith((".", "!", "?"))
                     and w["end"] >= clip.start_time + 0.6 * target]
    end = (sentence_ends[-1] if sentence_ends else inside[-1])["end"]
    return clip.start_time, round(min(clip.end_time, end + 0.25), 2)


def trim_edges(db, clip: Clip, from_start: float = 0.0, from_end: float = 0.0) -> tuple:
    """Remove seconds from the start/end, snapped outward to word boundaries."""
    words = clip_words(db, clip)
    start, end = clip.start_time + max(0.0, from_start), clip.end_time - max(0.0, from_end)
    if from_start > 0 and words:
        nxt = [w for w in words if w["start"] >= start - 0.05]
        start = (nxt[0]["start"] - 0.1) if nxt else start
    if from_end > 0 and words:
        prev = [w for w in words if w["end"] <= end + 0.05]
        end = (prev[-1]["end"] + 0.2) if prev else end
    if end - start < 3.0:
        raise ValueError("That would leave less than 3 seconds of the clip.")
    return round(max(start, 0.0), 2), round(end, 2)


def set_bounds(clip: Clip, start: float, end: float) -> None:
    clip.start_time, clip.end_time = start, end
    clip.duration = round(end - start, 2)
    clip.user_edited = True


def latest_export(db, clip_id: int) -> Optional[Export]:
    return db.query(Export).filter(Export.clip_id == clip_id).order_by(Export.id.desc()).first()
