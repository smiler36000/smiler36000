"""YouTube thumbnails (1280×720, JPG/PNG), rendered locally with Pillow.

A thumbnail is a JSON *spec*: a background (a real frame from the clip, or an
image the user uploaded), an optional overlay, and layers (text, rectangle,
ellipse, arrow, image).  The same renderer makes the editor preview and the
final file, so what you see is what you export.

Frames come from the clip itself (via media_source, so low-storage clips
work too).  "Auto" scores frames by sharpness, exposure and visible faces
(YuNet, already used for reframing) - it picks a real frame and real words
from the transcript; it never generates or invents imagery.

Storage (all on D:): candidate frames and uploads are cached under
ClipPilotData/thumbnails/studio; uploads are de-duplicated by content hash.
"""

from __future__ import annotations

import copy
import hashlib
import io
import logging
import math
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import FFMPEG_EXE, THUMBNAILS_DIR

logger = logging.getLogger(__name__)

W, H = 1280, 720
STUDIO_DIR = THUMBNAILS_DIR / "studio"
UPLOADS_DIR = STUDIO_DIR / "uploads"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MIN_READABLE_PX = 64          # text smaller than this at 1280 wide is hard to read on a phone
MAX_WORDS_ADVISED = 6
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
FONTS = {
    "Impact": "impact.ttf",
    "Arial Black": "ariblk.ttf",
    "Segoe UI Black": "seguibl.ttf",
    "Segoe UI Bold": "segoeuib.ttf",
    "Bahnschrift": "bahnschrift.ttf",
    "Arial Bold": "arialbd.ttf",
    "Verdana Bold": "verdanab.ttf",
    "Georgia Bold": "georgiab.ttf",
    "Trebuchet Bold": "trebucbd.ttf",
    "Comic Sans Bold": "comicbd.ttf",
}

STYLES = {
    "bold": "Bold & dramatic",
    "clean": "Clean & professional",
    "educational": "Educational",
    "podcast": "Podcast / interview",
    "entertainment": "Entertainment",
    "reaction": "Reaction",
}


class ThumbnailError(ValueError):
    pass


def available_fonts() -> List[str]:
    return [name for name, f in FONTS.items() if (_FONT_DIR / f).is_file()]


def _font(name: str, size: int):
    from PIL import ImageFont
    f = FONTS.get(name) or FONTS["Arial Black"]
    path = _FONT_DIR / f
    if not path.is_file():
        path = _FONT_DIR / "arialbd.ttf"
    return ImageFont.truetype(str(path), max(8, int(size)))


def _rgb(hex_color: Optional[str], default=(255, 255, 255)):
    try:
        h = (hex_color or "").lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, TypeError):
        return default


# ---------------------------------------------------------------- frames

def clip_dir(clip_id: int) -> Path:
    return STUDIO_DIR / f"clip_{clip_id}"


def grab_frame(src_path: str, local_t: float, out: Path, width: int = W) -> Path:
    """One frame as JPEG (input seek: fast, streams from disk)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.jpg")
    proc = subprocess.run(
        [str(FFMPEG_EXE), "-v", "error", "-nostdin", "-y", "-ss", f"{max(0.0, local_t):.2f}", "-i", src_path,
         "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "3", str(tmp)],
        capture_output=True, creationflags=_NO_WINDOW)
    if proc.returncode != 0 or not tmp.is_file():
        raise ThumbnailError(f"Couldn't read a frame: {proc.stderr.decode('utf-8', 'replace')[-200:]}")
    os.replace(tmp, out)
    return out


def detect_faces(img) -> List[Dict[str, float]]:
    """Faces in a PIL image as fractions {x, y, w, h} (centre, size). [] if no detector."""
    from app.services.vision import reframe as rf
    if not rf.detector_available():
        return []
    import cv2
    import numpy as np
    small = img.convert("RGB")
    scale = 640 / small.width
    small = small.resize((640, max(1, int(small.height * scale))))
    arr = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2BGR)
    det = cv2.FaceDetectorYN.create(str(rf.YUNET_PATH), "", (arr.shape[1], arr.shape[0]), rf.SCORE_THRESHOLD)
    _n, dets = det.detect(arr)
    faces = []
    for d in dets if dets is not None else []:
        x, y, w, h = (float(v) for v in d[:4])
        if w / arr.shape[1] >= 0.04:
            faces.append({"x": (x + w / 2) / arr.shape[1], "y": (y + h / 2) / arr.shape[0],
                          "w": w / arr.shape[1], "h": h / arr.shape[0], "score": float(d[-1])})
    return sorted(faces, key=lambda f: -f["w"])


def score_frame(path: Path) -> Dict[str, Any]:
    """Sharpness + exposure + faces -> a 0..100 'thumbnail-worthiness' score."""
    import cv2
    import numpy as np
    from PIL import Image
    img = Image.open(path)
    gray = cv2.cvtColor(np.asarray(img.convert("RGB").resize((320, 180))), cv2.COLOR_RGB2GRAY)
    sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    bright = float(gray.mean())
    faces = detect_faces(img)
    s = min(40.0, sharp / 15.0)                                   # blur kills thumbnails
    s += 20.0 - min(20.0, abs(bright - 120) / 4.0)                # well exposed
    if faces:
        s += 25.0 + min(15.0, faces[0]["w"] * 60)                 # a big, clear face
    return {"score": round(s, 1), "sharpness": round(sharp, 1), "brightness": round(bright, 1), "faces": faces}


def candidate_frames(db, clip, video, count: int = 8) -> List[Dict[str, Any]]:
    """Real frames spread across the clip, scored.  Cached per clip on D:."""
    from app.services.media_source import resolve
    src = resolve(db, video, clip.start_time, clip.end_time)
    d = clip_dir(clip.id)
    length = max(0.5, clip.end_time - clip.start_time)
    out = []
    for i in range(count):
        t = round(clip.start_time + length * (i + 0.5) / count, 2)
        p = d / f"frame_{int(t * 100)}.jpg"
        if not p.is_file():
            grab_frame(src.path, src.local(t), p)
        info = score_frame(p)
        out.append({"time": t, "file": p.name, **info})
    return out


def frame_path(clip_id: int, name: str) -> Path:
    p = (clip_dir(clip_id) / name).resolve()
    if p.parent != clip_dir(clip_id).resolve() or not p.name.startswith("frame_"):
        raise ThumbnailError("Unknown frame")
    return p


def ensure_frame(db, clip, video, t: float) -> Path:
    """Frame at any time inside the clip (manual frame selection)."""
    from app.services.media_source import resolve
    t = min(max(t, clip.start_time), clip.end_time)
    p = clip_dir(clip.id) / f"frame_{int(round(t, 2) * 100)}.jpg"
    if not p.is_file():
        src = resolve(db, video, clip.start_time, clip.end_time)
        grab_frame(src.path, src.local(t), p)
    return p


# ---------------------------------------------------------------- uploads

def save_upload(data: bytes) -> str:
    """Store a user image once (content hash).  Returns its id."""
    from PIL import Image, UnidentifiedImageError
    if len(data) > MAX_UPLOAD_BYTES:
        raise ThumbnailError("Images up to 10 MB are supported.")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise ThumbnailError("That file isn't a supported image (JPG, PNG or WebP).")
    digest = hashlib.sha1(data).hexdigest()[:20]
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dst = UPLOADS_DIR / f"{digest}.png"
    if not dst.is_file():
        img = img.convert("RGBA")
        img.thumbnail((1920, 1920))
        tmp = dst.with_suffix(".part.png")
        img.save(tmp, "PNG", optimize=True)
        os.replace(tmp, dst)
    return digest


def upload_path(upload_id: str) -> Path:
    if not upload_id or not all(c in "0123456789abcdef" for c in upload_id):
        raise ThumbnailError("Unknown image")
    p = UPLOADS_DIR / f"{upload_id}.png"
    if not p.is_file():
        raise ThumbnailError("That uploaded image is no longer available.")
    return p


# ---------------------------------------------------------------- styles

def map_point(frame_size, zoom, focus_x, focus_y, px, py) -> Tuple[float, float]:
    """Where source point (px, py) lands on the 1280×720 canvas (fractions)."""
    sw, sh = frame_size
    zoom = max(1.0, min(3.0, float(zoom or 1.0)))
    scale = max(W / sw, H / sh) * zoom
    rw, rh = max(W, int(sw * scale)), max(H, int(sh * scale))
    x0 = min(max(focus_x * rw - W / 2, 0), rw - W)
    y0 = min(max(focus_y * rh - H / 2, 0), rh - H)
    return (px * rw - x0) / W, (py * rh - y0) / H


def style_spec(style: str, frame_file: Optional[str], frame_time: Optional[float], text: str,
               faces: Optional[List[Dict[str, float]]] = None, topic: str = "",
               frame_size: Tuple[int, int] = (W, H)) -> Dict[str, Any]:
    """A complete, editable spec for one of the six styles."""
    faces = faces or []
    face = faces[0] if faces else None
    text = (text or "").strip()
    base = {
        "version": 1, "style": style, "format": "jpg",
        "background": {"type": "frame", "frame": frame_file, "time": frame_time, "upload": None,
                       "zoom": 1.0, "focus_x": face["x"] if face else 0.5, "focus_y": face["y"] if face else 0.5,
                       "brightness": 1.0, "contrast": 1.05, "saturation": 1.1},
        "overlay": {"type": "none", "strength": 0.5, "color": "#000000"},
        "border": {"width": 0, "color": "#FFFFFF"},
        "layers": [],
    }
    # Put text on the side away from the main face
    text_left = not face or face["x"] >= 0.5
    tx = 0.05 if text_left else 0.52

    def txt(**kw):
        d = {"type": "text", "text": text, "x": tx, "y": 0.58, "max_width": 0.43, "size": 120,
             "font": "Impact", "color": "#FFFFFF", "outline": 8, "outline_color": "#000000",
             "shadow": True, "background": None, "padding": 16, "align": "left", "uppercase": True,
             "rotation": 0}
        d.update(kw)
        return d

    if style == "bold":
        base["background"].update(contrast=1.2, saturation=1.3)
        base["overlay"] = {"type": "vignette", "strength": 0.6, "color": "#000000"}
        base["layers"] = [txt(color="#FFE600", size=130)]
    elif style == "clean":
        base["overlay"] = {"type": "gradient_bottom", "strength": 0.75, "color": "#0B1020"}
        base["layers"] = [
            {"type": "rect", "x": 0.05, "y": 0.69, "w": 0.08, "h": 0.012, "color": "#7C5CFF", "fill": True, "width": 0},
            txt(font="Segoe UI Bold", outline=0, shadow=False, color="#FFFFFF", size=92, x=0.05, y=0.72,
                max_width=0.85, uppercase=False),
        ]
    elif style == "educational":
        side = 0.0 if text_left else 0.55
        base["layers"] = [
            {"type": "rect", "x": side, "y": 0.0, "w": 0.45, "h": 1.0, "color": "#10233F", "fill": True, "width": 0},
            {"type": "rect", "x": side + 0.04, "y": 0.2, "w": 0.1, "h": 0.018, "color": "#FFC400", "fill": True, "width": 0},
            txt(font="Bahnschrift", outline=0, shadow=False, size=100, x=side + 0.04, y=0.25, max_width=0.38),
        ]
        if topic and topic.lower() not in text.lower():
            base["layers"].append(txt(text=topic.upper(), font="Segoe UI Bold", outline=0, shadow=False,
                                      color="#FFC400", size=40, x=side + 0.04, y=0.12, max_width=0.38))
    elif style == "podcast":
        base["overlay"] = {"type": "gradient_bottom", "strength": 0.85, "color": "#000000"}
        base["background"].update(saturation=0.95, contrast=1.1)
        base["layers"] = [txt(font="Arial Black", outline=0, shadow=True, background="#000000CC", size=78,
                              x=0.05, y=0.66, max_width=0.9, padding=20)]
    elif style == "entertainment":
        base["background"].update(saturation=1.45, contrast=1.15, brightness=1.05)
        base["border"] = {"width": 14, "color": "#FFFFFF"}
        base["layers"] = [txt(font="Arial Black", color="#FFFFFF", outline=10, outline_color="#E0007A",
                              size=118, rotation=-4)]
    elif style == "reaction":
        base["background"].update(zoom=1.25 if face else 1.0, contrast=1.15, saturation=1.25)
        base["layers"] = [txt(font="Impact", color="#FFFFFF", outline=0, shadow=False, background="#E01E1E",
                              size=104, y=0.08, padding=18)]
        if face:
            # Ring + arrow on the real face, mapped through the same crop/zoom
            zoom = base["background"]["zoom"]
            fx, fy = map_point(frame_size, zoom, face["x"], face["y"], face["x"], face["y"])
            fw = face["w"] * zoom * max(W / frame_size[0], H / frame_size[1]) * frame_size[0] / W
            rw, rh = min(0.45, fw * 1.6), min(0.9, fw * 1.6 * 16 / 9 * 1.15)
            base["layers"].append({"type": "ellipse", "x": fx - rw / 2, "y": fy - rh / 2, "w": rw, "h": rh,
                                   "color": "#FFE600", "fill": False, "width": 10})
            side = -1 if fx > 0.5 else 1
            base["layers"].append({"type": "arrow", "x1": fx + side * (rw / 2 + 0.2), "y1": min(0.92, fy + rh / 2 + 0.05),
                                   "x2": fx + side * (rw / 2 + 0.02), "y2": fy + rh * 0.15,
                                   "color": "#FFE600", "width": 22})
    else:
        raise ThumbnailError("Unknown style")
    return base


# ---------------------------------------------------------------- render

def _cover(img, zoom: float, fx: float, fy: float):
    """Scale/crop to 1280×720 keeping (fx, fy) as near the centre as possible."""
    from PIL import Image
    zoom = max(1.0, min(3.0, float(zoom or 1.0)))
    scale = max(W / img.width, H / img.height) * zoom
    rw, rh = max(W, int(img.width * scale)), max(H, int(img.height * scale))
    img = img.resize((rw, rh), Image.LANCZOS)
    x = int(min(max(fx * rw - W / 2, 0), rw - W))
    y = int(min(max(fy * rh - H / 2, 0), rh - H))
    return img.crop((x, y, x + W, y + H))


def _overlay(img, ov: Dict[str, Any]):
    from PIL import Image
    kind = (ov or {}).get("type", "none")
    if kind == "none":
        return img
    strength = max(0.0, min(1.0, float(ov.get("strength", 0.5))))
    color = _rgb(ov.get("color"), (0, 0, 0))
    mask = Image.new("L", (W, H), 0)
    px = mask.load()
    if kind == "darken":
        mask = Image.new("L", (W, H), int(255 * strength))
    elif kind in ("gradient_bottom", "gradient_left"):
        for i in range(H if kind == "gradient_bottom" else W):
            frac = i / (H if kind == "gradient_bottom" else W)
            a = int(255 * strength * (max(0.0, (frac - 0.35) / 0.65) if kind == "gradient_bottom" else max(0.0, (0.6 - frac) / 0.6)))
            if kind == "gradient_bottom":
                mask.paste(a, (0, i, W, i + 1))
            else:
                mask.paste(a, (i, 0, i + 1, H))
    elif kind == "vignette":
        small = Image.new("L", (128, 72), 0)
        sp = small.load()
        for y in range(72):
            for x in range(128):
                d = math.hypot((x - 64) / 64, (y - 36) / 36) / 1.414
                sp[x, y] = int(255 * strength * min(1.0, max(0.0, (d - 0.35) / 0.65)) ** 1.3)
        mask = small.resize((W, H), Image.BILINEAR)
    del px
    return Image.composite(Image.new("RGB", (W, H), color), img, mask)


def _wrap(draw, text: str, font, max_w: int) -> List[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _draw_text(base, layer: Dict[str, Any], warnings: List[str]):
    from PIL import Image, ImageDraw, ImageFilter
    text = str(layer.get("text") or "").strip()
    if not text:
        return base
    if layer.get("uppercase"):
        text = text.upper()
    size = int(layer.get("size", 100))
    max_w = int(W * max(0.1, min(1.0, float(layer.get("max_width", 0.5)))))
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    # shrink until it fits in 3 lines
    while True:
        font = _font(layer.get("font"), size)
        lines = _wrap(probe, text, font, max_w)
        if len(lines) <= 3 or size <= 40:
            break
        size = int(size * 0.9)
    if size < MIN_READABLE_PX:
        warnings.append(f"Text \"{text[:30]}\" is small ({size}px); it may be hard to read on phones.")
    if len(text.split()) > MAX_WORDS_ADVISED:
        warnings.append(f"\"{text[:30]}…\" has {len(text.split())} words; 2-5 words read best.")
    asc, desc = font.getmetrics()
    line_h = int((asc + desc) * 0.98)
    outline = max(0, int(layer.get("outline", 0)))
    pad = int(layer.get("padding", 16)) if layer.get("background") else 0
    widths = [probe.textlength(l, font=font) for l in lines]
    bw = int(max(widths) + 2 * (pad + outline)) + 4
    bh = int(line_h * len(lines) + 2 * (pad + outline)) + 4
    tile = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    bg = layer.get("background")
    if bg:
        hexs = bg.lstrip("#")
        alpha = int(hexs[6:8], 16) if len(hexs) == 8 else 255
        d.rounded_rectangle((0, 0, bw - 1, bh - 1), radius=max(4, pad // 2), fill=(*_rgb("#" + hexs[:6]), alpha))
    align = layer.get("align", "left")
    color = (*_rgb(layer.get("color")), 255)
    oc = (*_rgb(layer.get("outline_color"), (0, 0, 0)), 255)
    for i, line in enumerate(lines):
        lw = widths[i]
        lx = pad + outline + (0 if align == "left" else (max(widths) - lw) / (2 if align == "center" else 1))
        ly = pad + outline + i * line_h
        d.text((lx, ly), line, font=font, fill=color, stroke_width=outline, stroke_fill=oc)
    if layer.get("rotation"):
        tile = tile.rotate(float(layer["rotation"]), resample=Image.BICUBIC, expand=True)
    x, y = int(W * float(layer.get("x", 0.05))), int(H * float(layer.get("y", 0.6)))
    # Keep the whole block on the canvas (3% safe margin)
    m = int(W * 0.03)
    x = max(m - pad, min(x, W - m - tile.width + pad)) if tile.width < W - 2 * m else m
    y = max(m - pad, min(y, H - m - tile.height + pad)) if tile.height < H - 2 * m else m
    if layer.get("shadow"):
        sh = Image.new("RGBA", tile.size, (0, 0, 0, 0))
        sh.putalpha(tile.getchannel("A").point(lambda a: int(a * 0.7)))
        sh = sh.filter(ImageFilter.GaussianBlur(8))
        base.alpha_composite(sh, (x + 6, y + 8)) if 0 <= x + 6 < W and 0 <= y + 8 < H else None
    _paste(base, tile, x, y)
    return base


def _paste(base, tile, x, y):
    """alpha_composite that tolerates tiles hanging off the canvas."""
    sx, sy = max(0, -x), max(0, -y)
    dx, dy = max(0, x), max(0, y)
    w = min(tile.width - sx, W - dx)
    h = min(tile.height - sy, H - dy)
    if w > 0 and h > 0:
        base.alpha_composite(tile.crop((sx, sy, sx + w, sy + h)), (dx, dy))


def _draw_shape(base, layer: Dict[str, Any]):
    from PIL import Image, ImageDraw
    over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    hexs = str(layer.get("color") or "").lstrip("#")
    alpha = int(hexs[6:8], 16) if len(hexs) == 8 else 255      # "#RRGGBBAA" = see-through highlight
    color = (*_rgb("#" + hexs[:6], (255, 230, 0)), alpha)
    width = max(1, int(layer.get("width", 8)))
    kind = layer["type"]
    if kind in ("rect", "ellipse"):
        box = [int(W * float(layer.get("x", 0))), int(H * float(layer.get("y", 0))),
               int(W * (float(layer.get("x", 0)) + float(layer.get("w", 0.2)))),
               int(H * (float(layer.get("y", 0)) + float(layer.get("h", 0.2))))]
        fn = d.rectangle if kind == "rect" else d.ellipse
        if layer.get("fill"):
            fn(box, fill=color)
        else:
            fn(box, outline=color, width=width)
    elif kind == "arrow":
        x1, y1 = W * float(layer.get("x1", 0.3)), H * float(layer.get("y1", 0.7))
        x2, y2 = W * float(layer.get("x2", 0.5)), H * float(layer.get("y2", 0.5))
        ang = math.atan2(y2 - y1, x2 - x1)
        head = width * 3.2
        bx, by = x2 - head * 0.8 * math.cos(ang), y2 - head * 0.8 * math.sin(ang)
        d.line((x1, y1, bx, by), fill=color, width=width)
        left = (x2 - head * math.cos(ang - 0.5), y2 - head * math.sin(ang - 0.5))
        right = (x2 - head * math.cos(ang + 0.5), y2 - head * math.sin(ang + 0.5))
        d.polygon([(x2, y2), left, right], fill=color)
    base.alpha_composite(over)
    return base


def _draw_image(base, layer: Dict[str, Any]):
    from PIL import Image
    img = Image.open(upload_path(layer.get("upload"))).convert("RGBA")
    w = int(W * max(0.02, min(1.0, float(layer.get("w", 0.3)))))
    img = img.resize((w, max(1, int(img.height * w / img.width))), Image.LANCZOS)
    _paste(base, img, int(W * float(layer.get("x", 0.6))), int(H * float(layer.get("y", 0.1))))
    return base


def render(spec: Dict[str, Any], clip_id: int, preview: bool = False):
    """(PIL RGB image 1280×720, warnings)."""
    from PIL import Image, ImageDraw, ImageEnhance
    spec = copy.deepcopy(spec or {})
    warnings: List[str] = []
    bg = spec.get("background") or {}
    if bg.get("type") == "upload" and bg.get("upload"):
        src = Image.open(upload_path(bg["upload"])).convert("RGB")
    elif bg.get("frame"):
        src = Image.open(frame_path(clip_id, bg["frame"])).convert("RGB")
    else:
        src = Image.new("RGB", (W, H), _rgb(bg.get("color"), (16, 16, 24)))
    img = _cover(src, bg.get("zoom", 1.0), bg.get("focus_x", 0.5), bg.get("focus_y", 0.5))
    for key, enh in (("brightness", ImageEnhance.Brightness), ("contrast", ImageEnhance.Contrast),
                     ("saturation", ImageEnhance.Color)):
        v = float(bg.get(key, 1.0) or 1.0)
        if abs(v - 1.0) > 0.01:
            img = enh(img).enhance(max(0.2, min(2.5, v)))
    img = _overlay(img, spec.get("overlay") or {})
    canvas = img.convert("RGBA")
    for layer in spec.get("layers") or []:
        kind = layer.get("type")
        try:
            if kind == "text":
                canvas = _draw_text(canvas, layer, warnings)
            elif kind in ("rect", "ellipse", "arrow"):
                canvas = _draw_shape(canvas, layer)
            elif kind == "image":
                canvas = _draw_image(canvas, layer)
        except ThumbnailError as e:
            warnings.append(str(e))
    border = spec.get("border") or {}
    if int(border.get("width", 0)) > 0:
        ImageDraw.Draw(canvas).rectangle((0, 0, W - 1, H - 1), outline=(*_rgb(border.get("color")), 255),
                                         width=int(border["width"]))
    texts = [l for l in spec.get("layers") or [] if l.get("type") == "text" and (l.get("text") or "").strip()]
    if sum(len(l["text"].split()) for l in texts) > 10:
        warnings.append("Lots of text: thumbnails with fewer words are easier to read at small sizes.")
    return canvas.convert("RGB"), warnings


def encode(img, fmt: str = "jpg", quality: int = 90) -> Tuple[bytes, str]:
    buf = io.BytesIO()
    if fmt == "png":
        img.save(buf, "PNG", optimize=True)
        return buf.getvalue(), "image/png"
    img.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue(), "image/jpeg"
