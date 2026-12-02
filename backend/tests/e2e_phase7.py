"""Phase 7 end-to-end test against a RUNNING backend: speaker detection.

    cd backend
    .\\venv\\Scripts\\python.exe tests\\e2e_phase7.py [--keep]

Builds a two-voice test video locally (Windows voices David + Zira over a
plain background; nothing is downloaded), analyses it with speaker detection,
checks the speakers found, the per-clip API, the analysis-screen info, speaker
caption colours in a real export, and cancelling during speaker detection.
Deletes what it created unless --keep. Exit code 1 if any check fails.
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

from app.config import FFMPEG_EXE, TEMP_DIR  # noqa: E402
from tests import speaker_fixture as F  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--keep", action="store_true")
args = ap.parse_args()
B = args.base.rstrip("/")
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
failures, created = [], []


def check(ok, label, detail=""):
    print(f"[{'OK ' if ok else 'BAD'}] {label}{(' -> ' + str(detail)) if detail != '' else ''}")
    if not ok:
        failures.append(label)


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(B + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def upload(path):
    bnd = uuid.uuid4().hex
    body = (f'--{bnd}\r\nContent-Disposition: form-data; name="file"; filename="{Path(path).name}"\r\n'
            "Content-Type: video/mp4\r\n\r\n").encode() + Path(path).read_bytes() + f"\r\n--{bnd}--\r\n".encode()
    req = urllib.request.Request(B + "/api/upload", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def wait_job(job_id, timeout=1800, until=("completed", "failed", "cancelled")):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, st = call("GET", f"/api/process/{job_id}/status")
        if st["status"] in until:
            return st, time.time() - t0
        time.sleep(1)
    return {"status": "timeout"}, time.time() - t0


def cyan_pixels(frame):
    """Pixels close to the speaker-2 caption colour #5CE1E6 (BGR 230, 225, 92)."""
    f = frame.astype(int)
    return int(((f[..., 0] > 170) & (f[..., 1] > 170) & (f[..., 2] < 150)).sum())


work = TEMP_DIR / f"phase7e2e_{uuid.uuid4().hex[:6]}"
work.mkdir(parents=True)
try:
    if not F.voices_available():
        print("Windows voices David/Zira not available; can't build the test video")
        sys.exit(1)
    # ---------------------------------------------------- test video: 2 voices, ~85 s
    wav = str(work / "dialog.wav")
    truth = F.build(wav, str(work), lines=F.LINES + F.LINES[1:])
    video = str(work / "two_voices.mp4")
    subprocess.run([str(FFMPEG_EXE), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x303845:s=1280x720:r=30",
                    "-i", wav, "-shortest", "-c:v", "mpeg4", "-q:v", "4", "-c:a", "aac", video],
                   check=True, creationflags=NW)
    print(f"test video: {truth[-1][1]:.0f} s, {len(truth)} turns")

    up = upload(video)
    pid = up["project_id"]
    created.append(pid)
    _, prev = call("GET", f"/api/process/preview/{pid}")
    sp = prev.get("speakers", {})
    check(sp.get("available") and not sp.get("done"), "preview: speaker detection available, not done yet", sp)

    # ---------------------------------------------------- cancel during speaker detection
    _, job = call("POST", f"/api/process/{pid}", {"detect_speakers": True})
    t0 = time.time()
    while time.time() - t0 < 600:
        _, st = call("GET", f"/api/process/{job['job_id']}/status")
        if "Detecting speakers" in (st.get("message") or "") or st["status"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(0.3)
    saw_speaker_step = "Detecting speakers" in (st.get("message") or "")
    call("POST", f"/api/process/{job['job_id']}/cancel")
    st, _ = wait_job(job["job_id"])
    check(saw_speaker_step and st["status"] == "cancelled", "cancel during speaker detection", st.get("message"))
    leftovers = [p for p in os.listdir(TEMP_DIR) if p.startswith("audio_")]
    check(not leftovers, "no leftover audio files after cancel", leftovers)

    # ---------------------------------------------------- full analysis with speakers (automatic count)
    _, job = call("POST", f"/api/process/{pid}", {"detect_speakers": True, "length_preset": "short"})
    st, secs = wait_job(job["job_id"])
    check(st["status"] == "completed", f"analysis with speakers in {secs:.0f}s", st.get("message"))
    _, prev = call("GET", f"/api/process/preview/{pid}")
    check(prev["speakers"]["done"] and prev["speakers"]["found"] == [2], "2 speakers found automatically", prev["speakers"])
    _, clips = call("GET", f"/api/clips?project_id={pid}")
    check(len(clips) > 0 and all(c.get("speakers") for c in clips), "clips carry speaker counts",
          [(c["id"], c.get("speakers")) for c in clips])
    print("   reasons:", [c["reasons"][:3] for c in clips[:3]])

    clip = max(clips, key=lambda c: c.get("speakers") or 0)
    _, cs = call("GET", f"/api/clips/{clip['id']}/speakers")
    check(cs["detected"] and cs["count"] == 2 and cs["turns"], "clip speakers API", {k: cs[k] for k in ("count", "shares")})

    # attribution vs ground truth inside the clip
    ok = tot = 0
    for t in cs["turns"]:
        mid = clip["start_time"] + (t["start"] + t["end"]) / 2
        true = next((s for a, b, s in truth if a <= mid <= b), None)
        if true is not None:
            tot += 1
            ok += true == t["speaker"]           # David speaks first -> speaker 0
    check(tot > 0 and ok == tot, "every detected turn matches the true voice", f"{ok}/{tot}")

    # ---------------------------------------------------- re-analysis reuses speaker results
    _, job = call("POST", f"/api/process/{pid}", {"detect_speakers": True, "length_preset": "short"})
    st, secs2 = wait_job(job["job_id"])
    check(st["status"] == "completed" and secs2 < secs / 2, f"re-analysis reused speakers ({secs2:.0f}s)")

    # re-analysis replaces untouched suggestions: pick the clip again
    _, clips = call("GET", f"/api/clips?project_id={pid}")
    clip = max(clips, key=lambda c: c.get("speakers") or 0)
    _, cs = call("GET", f"/api/clips/{clip['id']}/speakers")

    # ---------------------------------------------------- export with speaker colours
    call("PUT", f"/api/clips/{clip['id']}", {"status": "approved"})
    code, e = call("POST", f"/api/exports/{clip['id']}/export", {
        "aspect_ratio": "16:9", "resolution": "720", "brand_kit_id": "", "reframe": "center",
        "captions": {"style": "clean", "speaker_colors": True, "highlight_keywords": False},
        "tighten": {"remove_pauses": False, "remove_fillers": False}})
    check(code == 200, "export queued", e if code != 200 else e["export_id"])
    if code != 200:
        raise SystemExit(1)
    t0 = time.time()
    while time.time() - t0 < 600:
        _, es = call("GET", f"/api/exports/{e['export_id']}/status")
        if es["status"] in ("completed", "failed"):
            break
        time.sleep(1)
    check(es["status"] == "completed", "export with speaker colours", es.get("message"))
    cap = cv2.VideoCapture(es["export_path"])
    cyan_in = {0: [], 1: []}
    for t in cs["turns"]:
        if t["end"] - t["start"] < 1.5:
            continue
        # several points inside the turn (a single point may fall in a pause
        # between sentences, when no caption is on screen)
        counts = []
        for f in (0.2, 0.35, 0.5, 0.65, 0.8):
            cap.set(cv2.CAP_PROP_POS_MSEC, (t["start"] + f * (t["end"] - t["start"])) * 1000)
            okf, frame = cap.read()
            if okf:
                counts.append(cyan_pixels(frame))
        if counts:
            cyan_in[t["speaker"]].append(max(counts))
    check(cyan_in[1] and min(cyan_in[1]) > 200, "speaker 2 captions are cyan", cyan_in[1])
    check(cyan_in[0] and max(cyan_in[0]) < 50, "speaker 1 captions are not cyan", cyan_in[0])
finally:
    if not args.keep:
        for p in created:
            call("DELETE", f"/api/projects/{p}")
    shutil.rmtree(work, ignore_errors=True)

print("\nFAILED: " + ", ".join(failures) if failures else "\nALL CHECKS PASSED")
sys.exit(1 if failures else 0)
