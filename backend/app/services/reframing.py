"""Choose and prepare the reframing (crop) for a clip.

Modes:
  auto    follow the main face if faces are found in enough frames, else centre;
          9:16 only: two people side by side who BOTH talk a fair amount
          (speaker detection, >= 20 % each) -> two-person stacked layout
  center  plain centre crop (original behaviour)
  follow  follow the main face (centre for scenes without faces)
  manual  fixed crop at the position the user chose (clips.reframe_x, 0..1)
  split   two people stacked (9:16 only, needs two people side by side for
          most of the clip; otherwise falls back to follow)

The face analysis is cached on the clip (clips.reframe_cache) and reused
until the clip's boundaries or video change.
"""

import logging
from typing import Dict, Optional, Tuple

from app.config import FFMPEG_EXE
from app.database import Clip, Video
from app.services.vision import reframe as rf

logger = logging.getLogger(__name__)

MODES = ("auto", "center", "follow", "split", "manual")
AUTO_MIN_FACE_SHARE = 0.3
AUTO_SPLIT_MIN_SHARE = 0.2      # each of two speakers talks at least this much


def clip_speaker_shares(db, clip: Clip) -> Dict[int, float]:
    """Talk share per speaker inside the clip ({} if speakers weren't detected)."""
    from app.services.captions import transcript_for
    from app.services.ai.speakers import talk_shares

    t = transcript_for(db, clip)
    if t is None or not t.speaker_segments:
        return {}
    return talk_shares(t.speaker_segments, clip.start_time, clip.end_time)


def _crop_frac(aspect: str, src_w: int, src_h: int) -> float:
    num, den = (int(x) for x in aspect.split(":"))
    return min(src_w, src_h * num / den) / src_w


def source_size(db, clip: Clip, video: Video) -> Tuple[int, int]:
    """Width and height of the file the clip is rendered from."""
    from app.services.media_source import resolve
    from app.services.video.service import probe_video

    src = resolve(db, video, clip.start_time, clip.end_time)
    p = probe_video(src.path)
    return int(p.get("width") or 0), int(p.get("height") or 0)


def manual_plan(db, clip: Clip, video: Video, aspect: str, info: Dict) -> Tuple[Optional[dict], Dict]:
    """A fixed crop window centred at clip.reframe_x (default: centre)."""
    x = 0.5 if clip.reframe_x is None else max(0.0, min(1.0, float(clip.reframe_x)))
    w, h = source_size(db, clip, video)
    info["manual_x"] = x
    if not w or not h:
        info.update(used="center", note="Could not read the video size; using centre crop.")
        return None, info
    crop_frac = _crop_frac(aspect, w, h)
    info["crop_fraction"] = round(crop_frac, 4)
    if crop_frac >= 0.999:
        info.update(used="center", note="The video already has this shape; there is nothing to move sideways.")
        return None, info
    info["used"] = "manual"
    return {"mode": "follow", "path": [(0.0, x)], "src": (w, h), "duration": clip.end_time - clip.start_time}, info


def get_analysis(db, clip: Clip, video: Video) -> rf.ReframeAnalysis:
    key = {"video_id": video.id, "start": round(clip.start_time, 2), "end": round(clip.end_time, 2),
           "fps": rf.SAMPLE_FPS, "v": 1}
    cache = clip.reframe_cache or {}
    if cache.get("key") == key and cache.get("analysis"):
        return rf.from_cache(cache["analysis"])
    from app.services.media_source import resolve
    src = resolve(db, video, clip.start_time, clip.end_time)
    analysis = rf.analyse(src.path, src.local(clip.start_time), src.local(clip.end_time), str(FFMPEG_EXE))
    clip.reframe_cache = {"key": key, "analysis": rf.to_cache(analysis)}
    db.commit()
    return analysis


def plan(db, clip: Clip, video: Video, aspect: str, mode: str) -> Tuple[Optional[dict], Dict]:
    """(reframe dict for render_clip or None for centre, info for the UI)."""
    mode = mode if mode in MODES else "auto"
    info: Dict = {"requested": mode, "aspect": aspect}
    if mode == "center":
        info["used"] = "center"
        return None, info
    if mode == "manual":
        return manual_plan(db, clip, video, aspect, info)
    if not rf.detector_available():
        info.update(used="center", note="Face detector model is missing; using centre crop.")
        return None, info

    a = get_analysis(db, clip, video)
    info.update(rf.summary(a))
    crop_frac = _crop_frac(aspect, a.src_width, a.src_height)
    src = (a.src_width, a.src_height)

    if mode == "auto" and aspect == "9:16":
        shares = clip_speaker_shares(db, clip)
        talkers = [k for k, v in shares.items() if v >= AUTO_SPLIT_MIN_SHARE]
        if len(talkers) >= 2 and rf.two_person_positions(a):
            info["note"] = ("Two people talking (speaker detection) and side by side on screen: "
                            "using the two-person layout.")
            mode = "split"

    if mode == "split":
        pos = rf.two_person_positions(a) if aspect == "9:16" else None
        if pos:
            ys = [f.y for fs in a.faces for f in fs] or [0.5]
            cy = sorted(ys)[len(ys) // 2]
            info["used"] = "split"
            return {"mode": "split", "left": (pos[0], cy), "right": (pos[1], cy), "src": src}, info
        info["note"] = ("Two-person layout needs 9:16 and two people side by side for most of the clip; "
                        "following the main face instead.")
        mode = "follow"

    if mode == "auto" and a.face_share < AUTO_MIN_FACE_SHARE:
        info.update(used="center", note=f"Faces found in only {round(a.face_share * 100)}% of frames; using centre crop.")
        return None, info
    if crop_frac >= 0.999:
        info.update(used="center", note="The video already has this shape; nothing to crop horizontally.")
        return None, info

    path = rf.crop_path(a, crop_frac)
    info["used"] = "follow"
    info["path"] = [(round(t, 2), round(x, 4)) for t, x in path]
    info["crop_fraction"] = round(crop_frac, 4)
    return {"mode": "follow", "path": path, "src": src, "duration": a.duration}, info
