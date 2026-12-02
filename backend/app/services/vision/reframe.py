"""Smart reframing: follow faces when cropping to 9:16 / 1:1 / 16:9.

Fully local and CPU-only:
  1. FFmpeg decodes the clip at a low frame rate (SAMPLE_FPS) and small size
     (ANALYSIS_WIDTH) and streams raw frames through a pipe, so memory stays
     flat (~0.4 MB per frame, one frame at a time).
  2. OpenCV's YuNet face detector (ONNX, ~0.2 MB, stored on D:) finds faces.
  3. Scene cuts are found by comparing colour histograms of consecutive frames.
  4. Per scene, the crop centre follows the main face: gaps are filled,
     the path is smoothed and its speed limited; if the subject hardly moves
     the crop stays still (looks more professional than constant panning).
  5. Two people side by side for most of the clip -> a stacked two-person
     layout is possible for 9:16.

Honest limits: this follows the most prominent face, it does not know who is
speaking (that is Phase 7). Side profiles, very small or occluded faces may
be missed; then the crop falls back to the centre for that scene.
"""

import logging
import subprocess
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple

import numpy as np

from app.config import MODELS_DIR

logger = logging.getLogger(__name__)

YUNET_PATH = MODELS_DIR / "yunet" / "face_detection_yunet_2023mar.onnx"
SAMPLE_FPS = 4
ANALYSIS_WIDTH = 480
SCORE_THRESHOLD = 0.7
MIN_FACE_FRAC = 0.03          # ignore faces narrower than 3% of the frame width
SCENE_CUT_THRESHOLD = 0.55    # histogram correlation below this = new scene
SMOOTH_SECONDS = 1.0          # moving-average window for the crop path
MAX_PAN_PER_SECOND = 0.35     # max crop movement per second, as a fraction of frame width
STATIC_IF_RANGE_BELOW = 0.06  # scene path range (fraction of width) below which the crop is fixed
TWO_PERSON_MIN_SHARE = 0.6    # fraction of frames with two people needed for split layout

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def detector_available() -> bool:
    return YUNET_PATH.is_file()


@dataclass
class Face:
    x: float      # centre, as a fraction of frame width
    y: float      # centre, fraction of height
    w: float      # width, fraction of frame width
    score: float


@dataclass
class ReframeAnalysis:
    duration: float
    src_width: int
    src_height: int
    times: List[float] = field(default_factory=list)
    faces: List[List[Face]] = field(default_factory=list)
    scene_starts: List[float] = field(default_factory=list)

    @property
    def face_share(self) -> float:
        return sum(1 for f in self.faces if f) / max(1, len(self.faces))

    @property
    def two_person_share(self) -> float:
        return sum(1 for f in self.faces if _two_people(f)) / max(1, len(self.faces))


def _two_people(faces: List[Face]) -> Optional[Tuple[Face, Face]]:
    """Two similar-sized faces side by side (not one tiny background face)."""
    if len(faces) < 2:
        return None
    a, b = sorted(faces, key=lambda f: f.w, reverse=True)[:2]
    if b.w < 0.6 * a.w or abs(a.x - b.x) < max(a.w, b.w) * 1.2:
        return None
    return (a, b) if a.x < b.x else (b, a)


def _read_frames(video_path: str, start: float, end: float, ffmpeg: str):
    """Yield (t, frame_bgr, src_w, src_h) at SAMPLE_FPS, streamed from FFmpeg."""
    from app.services.video.service import probe_video

    info = probe_video(video_path)
    src_w, src_h = info.get("width") or 0, info.get("height") or 0
    if not src_w or not src_h:
        raise RuntimeError("Video has no picture to analyse")
    w = ANALYSIS_WIDTH
    h = int(round(src_h * w / src_w / 2)) * 2
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-v", "error",
           "-ss", f"{start:.3f}", "-i", video_path, "-t", f"{end - start:.3f}",
           "-vf", f"fps={SAMPLE_FPS},scale={w}:{h}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    size = w * h * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield i / SAMPLE_FPS, np.frombuffer(buf, np.uint8).reshape(h, w, 3), src_w, src_h
            i += 1
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


def analyse(video_path: str, start: float, end: float, ffmpeg: str) -> ReframeAnalysis:
    """Detect faces and scene cuts in [start, end]. Times are clip-relative."""
    import cv2

    if not detector_available():
        raise RuntimeError(f"Face detector model missing: {YUNET_PATH}")
    detector = None
    prev_hist = None
    result: Optional[ReframeAnalysis] = None
    for t, frame, src_w, src_h in _read_frames(video_path, start, end, ffmpeg):
        h, w = frame.shape[:2]
        if result is None:
            result = ReframeAnalysis(duration=end - start, src_width=src_w, src_height=src_h, scene_starts=[0.0])
            detector = cv2.FaceDetectorYN.create(str(YUNET_PATH), "", (w, h), SCORE_THRESHOLD)
        # scene cut?
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        if prev_hist is not None and cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL) < SCENE_CUT_THRESHOLD:
            result.scene_starts.append(t)
        prev_hist = hist
        # faces
        _n, dets = detector.detect(frame)
        faces = []
        for d in dets if dets is not None else []:
            fx, fy, fw, fh, score = float(d[0]), float(d[1]), float(d[2]), float(d[3]), float(d[-1])
            if fw / w >= MIN_FACE_FRAC:
                faces.append(Face(x=(fx + fw / 2) / w, y=(fy + fh / 2) / h, w=fw / w, score=score))
        result.times.append(t)
        result.faces.append(faces)
    if result is None:
        raise RuntimeError("Couldn't read frames from the video")
    return result


# ------------------------------------------------------------------ crop path

def _main_face(faces: List[Face], prev_x: Optional[float]) -> Optional[Face]:
    """Biggest face, but prefer staying on the previous subject when sizes are close."""
    if not faces:
        return None
    ranked = sorted(faces, key=lambda f: f.w, reverse=True)
    best = ranked[0]
    if prev_x is not None:
        for f in ranked[1:]:
            if f.w >= 0.8 * best.w and abs(f.x - prev_x) < abs(best.x - prev_x):
                best = f
    return best


def _smooth(values: List[float], window: int) -> List[float]:
    if window <= 1 or len(values) < 3:
        return list(values)
    arr = np.asarray(values, float)
    pad = window // 2
    padded = np.pad(arr, pad, mode="edge")
    kernel = np.ones(window) / window
    return list(np.convolve(padded, kernel, mode="valid")[: len(values)])


def crop_path(a: ReframeAnalysis, crop_frac: float) -> List[Tuple[float, float]]:
    """(t, centre_x as fraction of width) keyframes for a crop `crop_frac`
    of the source width. Smoothed, speed-limited, clamped, reset at cuts."""
    if crop_frac >= 0.999 or not a.times:
        return [(0.0, 0.5)]
    half = crop_frac / 2
    cuts = a.scene_starts + [a.duration + 1]
    out: List[Tuple[float, float]] = []
    for s_start, s_end in zip(cuts, cuts[1:]):
        idx = [i for i, t in enumerate(a.times) if s_start <= t < s_end]
        if not idx:
            continue
        raw: List[Optional[float]] = []
        prev = None
        for i in idx:
            f = _main_face(a.faces[i], prev)
            raw.append(f.x if f else None)
            prev = f.x if f else prev
        known = [x for x in raw if x is not None]
        if not known:
            xs = [0.5] * len(idx)                     # no face in this scene: centre
        else:
            # fill gaps with the nearest known value
            xs, last = [], known[0]
            for x in raw:
                last = x if x is not None else last
                xs.append(last)
            xs = _smooth(xs, int(SMOOTH_SECONDS * SAMPLE_FPS) | 1)
            if max(xs) - min(xs) < STATIC_IF_RANGE_BELOW:
                xs = [float(np.median(xs))] * len(xs)  # subject still: fixed crop
            else:
                step = MAX_PAN_PER_SECOND / SAMPLE_FPS
                limited = [xs[0]]
                for x in xs[1:]:
                    limited.append(limited[-1] + max(-step, min(step, x - limited[-1])))
                xs = limited
        for i, x in zip(idx, xs):
            out.append((a.times[i], min(1 - half, max(half, x))))
    return out or [(0.0, 0.5)]


def two_person_positions(a: ReframeAnalysis) -> Optional[Tuple[float, float]]:
    """Median centres (left, right) if the clip is mostly two people side by side."""
    pairs = [p for p in (_two_people(f) for f in a.faces) if p]
    if not a.faces or len(pairs) / len(a.faces) < TWO_PERSON_MIN_SHARE:
        return None
    return float(np.median([p[0].x for p in pairs])), float(np.median([p[1].x for p in pairs]))


def summary(a: ReframeAnalysis) -> Dict:
    return {
        "frames_analysed": len(a.times),
        "face_share": round(a.face_share, 2),
        "two_person_share": round(a.two_person_share, 2),
        "scene_cuts": [round(t, 2) for t in a.scene_starts[1:]],
        "source": {"width": a.src_width, "height": a.src_height},
    }


def to_cache(a: ReframeAnalysis) -> Dict:
    d = asdict(a)
    d["faces"] = [[asdict(f) for f in fs] for fs in a.faces]
    return d


def from_cache(d: Dict) -> ReframeAnalysis:
    a = ReframeAnalysis(duration=d["duration"], src_width=d["src_width"], src_height=d["src_height"],
                        times=d["times"], scene_starts=d["scene_starts"])
    a.faces = [[Face(**f) for f in fs] for fs in d["faces"]]
    return a
