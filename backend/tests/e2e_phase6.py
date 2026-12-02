"""Phase 6 end-to-end test against a RUNNING backend: brand kits, batch export,
720p and frame-rate rules, batch cancel.

    cd backend
    .\\venv\\Scripts\\python.exe tests\\e2e_phase6.py "D:\\path\\to\\talking_video" [--keep]

Generates its own logo / intro / outro (no downloads), and deletes the
project and brand kit it created. Exit code 1 if any check fails.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

from app.config import FFMPEG_EXE, FFPROBE_EXE, TEMP_DIR  # noqa: E402
from app.services.brand import FILES_DIR  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("video")
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--keep", action="store_true")
args = ap.parse_args()
B = args.base.rstrip("/")
VIDEO = Path(args.video)
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
failures = []
created = []


def check(ok, label, detail=""):
    print(f"[{'OK ' if ok else 'BAD'}] {label}{(' -> ' + str(detail)) if detail != '' else ''}")
    if not ok:
        failures.append(label)


def call(method, path, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            content = r.read()
            return r.status, (content if raw else json.loads(content or b"null"))
    except urllib.error.HTTPError as e:
        content = e.read()
        try:
            return e.code, json.loads(content or b"null")
        except ValueError:
            return e.code, content


def post_file(path, file_path, ctype):
    bnd = uuid.uuid4().hex
    body = (f'--{bnd}\r\nContent-Disposition: form-data; name="file"; filename="{Path(file_path).name}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n").encode() + Path(file_path).read_bytes() + f"\r\n--{bnd}--\r\n".encode()
    req = urllib.request.Request(B + path, data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def wait(path_fn, done_fn, timeout=3600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, st = call("GET", path_fn())
        if done_fn(st):
            return st, time.time() - t0
        time.sleep(2)
    return None, time.time() - t0


def ff(*a):
    subprocess.run([str(FFMPEG_EXE), "-v", "error", "-y", *a], check=True, creationflags=NW)


def probe(p):
    out = subprocess.run([str(FFPROBE_EXE), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", p],
                         capture_output=True, creationflags=NW).stdout
    return json.loads(out)


def is_red(px):
    b, g, r = (int(x) for x in px)
    return r > 170 and g < 100 and b < 100


work = TEMP_DIR / f"phase6e2e_{uuid.uuid4().hex[:6]}"
work.mkdir(parents=True)
kit_id = None
try:
    code, h = call("GET", "/api/health")
    check(code == 200, "health")

    # ---------------------------------------------------- generated assets (no downloads)
    logo = work / "logo.png"
    img = np.zeros((200, 400, 4), np.uint8)
    cv2.ellipse(img, (200, 100), (190, 90), 0, 0, 360, (0, 0, 255, 255), -1)
    cv2.imwrite(str(logo), img)
    intro, outro, long_v = work / "intro.mp4", work / "outro.mp4", work / "long.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=25:d=3", "-f", "lavfi", "-i", "sine=f=440:d=3",
       "-c:v", "mpeg4", "-c:a", "aac", "-shortest", str(intro))
    ff("-f", "lavfi", "-i", "color=c=blue:s=640x480:r=24:d=2", "-c:v", "mpeg4", str(outro))
    ff("-f", "lavfi", "-i", "color=c=black:s=320x240:r=10:d=20", "-c:v", "mpeg4", str(long_v))

    # ---------------------------------------------------- brand kit API
    code, kit = call("POST", "/api/brand", {"name": "E2E brand"})
    check(code == 200 and kit.get("id"), "create brand kit", kit.get("id"))
    kit_id = kit["id"]
    code, r = post_file(f"/api/brand/{kit_id}/logo", __file__, "image/png")
    check(code == 400, "non-image logo rejected", r.get("detail"))
    code, r = post_file(f"/api/brand/{kit_id}/logo", logo, "image/png")
    check(code == 200 and r["logo"] and r["logo"]["width"] == 400, "logo uploaded", r.get("logo"))
    code, r = post_file(f"/api/brand/{kit_id}/intro", long_v, "video/mp4")
    check(code == 400, "20 s intro rejected", r.get("detail"))
    code, r = post_file(f"/api/brand/{kit_id}/intro", intro, "video/mp4")
    check(code == 200 and r["intro"]["has_audio"], "intro uploaded", r.get("intro"))
    code, r = post_file(f"/api/brand/{kit_id}/outro", outro, "video/mp4")
    check(code == 200 and not r["outro"]["has_audio"], "outro uploaded (no sound)", r.get("outro"))
    code, r = call("PUT", f"/api/brand/{kit_id}", {"logo_position": "top-left", "logo_size": 20, "logo_opacity": 1,
                                                  "use_caption_colors": True, "text_color": "#00ff00"})
    check(code == 200 and r["text_color"] == "#00FF00", "kit settings saved")
    code, r = call("PUT", f"/api/brand/{kit_id}", {"logo_opacity": 5})
    check(code == 400, "bad opacity rejected", r.get("detail"))
    code, png = call("GET", f"/api/brand/{kit_id}/logo.png", raw=True)
    check(code == 200 and png[:4] == b"\x89PNG", "logo served for preview")
    files = os.listdir(FILES_DIR)
    check(not any(".part" in f for f in files), "no partial files left in brand folder", files)

    # ---------------------------------------------------- project, analysis, approve two clips
    code, up = post_file("/api/upload", VIDEO, "video/mp4")
    check(code == 200, "upload", up.get("project_id"))
    pid = up["project_id"]
    created.append(pid)
    _, job = call("POST", f"/api/process/{pid}", {"length_preset": "short"})
    st, secs = wait(lambda: f"/api/process/{job['job_id']}/status",
                    lambda s: s["status"] in ("completed", "failed", "cancelled"))
    check(st and st["status"] == "completed", f"analysis finished in {secs:.0f}s")
    _, clips = call("GET", f"/api/clips?project_id={pid}")
    picked = clips[:2]
    for c in picked:
        call("PUT", f"/api/clips/{c['id']}", {"status": "approved"})
    code, r = call("POST", "/api/exports/batch", {"project_id": pid, "brand_kit_id": "nope"})
    check(code == 400, "unknown brand kit refused", r.get("detail"))

    # ---------------------------------------------------- batch: 720p, ask 60 fps, brand kit
    t0 = time.time()
    code, b = call("POST", "/api/exports/batch", {"project_id": pid, "aspect_ratio": "9:16", "resolution": "720",
                                                 "fps": 60, "brand_kit_id": kit_id, "burn_subtitles": True,
                                                 "tighten": {"remove_pauses": False, "remove_fillers": False}})
    ids = ",".join(str(q["export_id"]) for q in b.get("queued", []))
    check(code == 200 and len(b["queued"]) == len(picked), "batch queued", {"queued": len(b.get("queued", [])), "skipped": b.get("skipped")})
    items, _ = wait(lambda: f"/api/exports/batch-status?ids={ids}",
                    lambda its: all(i["status"] not in ("pending", "processing") for i in its))
    check(all(i["status"] == "completed" for i in items), f"batch of {len(items)} finished in {time.time() - t0:.0f}s",
          [i["message"][:120] for i in items if i["status"] != "completed"])
    src_fps = probe(str(VIDEO))
    sv = next(s for s in src_fps["streams"] if s["codec_type"] == "video")
    n, d = sv["avg_frame_rate"].split("/")
    src_fps = float(n) / float(d)
    by_id = {c["id"]: c for c in picked}
    for i in items:
        c = by_id[i["clip_id"]]
        p = i["export_path"]
        info = probe(p)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        n, d = v["avg_frame_rate"].split("/")
        fps = float(n) / float(d)
        dur = float(info["format"]["duration"])
        clip_len = c["end_time"] - c["start_time"]
        check(v["width"] == 720 and v["height"] == 1280, f"clip {c['id']}: 720x1280", os.path.basename(p))
        want = 60 if src_fps >= 49.5 else 30
        check(abs(fps - want) < 0.5, f"clip {c['id']}: {want} fps for a {src_fps:.2f} fps source", round(fps, 2))
        check(abs(dur - (3 + clip_len + 2)) < 0.15, f"clip {c['id']}: intro + clip + outro",
              f"{dur:.2f}s vs expected {3 + clip_len + 2:.2f}s")
        check(any(s["codec_type"] == "audio" for s in info["streams"]), f"clip {c['id']}: has audio")
        cap = cv2.VideoCapture(p)
        cap.set(cv2.CAP_PROP_POS_MSEC, (3 + clip_len / 2) * 1000)
        _ok, f = cap.read()
        # logo: 20 % of 720 = 144 px wide, margin 4 % = 28 px -> centre about (100, 64)
        check(is_red(f[64, 100]), f"clip {c['id']}: logo top-left during the clip", f[64, 100].tolist())
        cap.set(cv2.CAP_PROP_POS_MSEC, 1000)
        _ok, f = cap.read()
        check(not is_red(f[64, 100]), f"clip {c['id']}: no logo on the intro")
        cap.set(cv2.CAP_PROP_POS_MSEC, (3 + clip_len + 1) * 1000)
        _ok, f = cap.read()
        b_, g_, r_ = (int(x) for x in f[640, 360])
        check(b_ > 150 and r_ < 80, f"clip {c['id']}: outro (blue) at the end", [b_, g_, r_])
        check(os.path.isfile(os.path.splitext(p)[0] + ".srt"), f"clip {c['id']}: .srt saved")

    _, lst = call("GET", f"/api/exports?clip_id={picked[0]['id']}")
    check(any(x["aspect_ratio"] == "9:16" and "_720p" in x["file_name"] for x in lst), "export list reads 720p files")

    # ---------------------------------------------------- cancel what is still waiting
    code, b2 = call("POST", "/api/exports/batch", {"project_id": pid, "brand_kit_id": "", "resolution": "720"})
    ids2 = ",".join(str(q["export_id"]) for q in b2["queued"])
    _, cr = call("POST", "/api/exports/batch-cancel", {"ids": [q["export_id"] for q in b2["queued"]]})
    items2, _ = wait(lambda: f"/api/exports/batch-status?ids={ids2}",
                     lambda its: all(i["status"] not in ("pending", "processing") for i in its))
    check(len(cr["cancelled"]) >= 1 and any(i["status"] == "cancelled" for i in items2),
          "waiting exports cancelled", [i["status"] for i in items2])
finally:
    if kit_id:
        code, _ = call("DELETE", f"/api/brand/{kit_id}")
        left = [f for f in os.listdir(FILES_DIR) if f.startswith(kit_id)] if FILES_DIR.is_dir() else []
        check(code == 200 and not left, "brand kit and its files deleted", left)
    if not args.keep:
        for pid in created:
            call("DELETE", f"/api/projects/{pid}")
    shutil.rmtree(work, ignore_errors=True)

print("\nFAILED: " + ", ".join(failures) if failures else "\nALL CHECKS PASSED")
sys.exit(1 if failures else 0)
