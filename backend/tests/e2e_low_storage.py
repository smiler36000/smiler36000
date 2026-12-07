"""Low-storage (audio-first) end-to-end test against a RUNNING backend.

    cd backend
    .\\venv\\Scripts\\python.exe tests\\e2e_low_storage.py --url <youtube link you may use> [--keep]

Use only a video you own, have permission to process, or that carries a
reuse licence.  Measures and prints: full-video estimate, audio size, clip
section sizes, peak temporary storage, peak memory (backend + FFmpeg + Deno
processes), time per stage, export sizes, and whether clean-up worked.
"""

import argparse
import csv
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import TEMP_DIR, WORKING_DIR  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--url", required=True)
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--mode", default="audio_first", choices=["auto", "audio_first", "full"])
ap.add_argument("--exports", type=int, default=2)
ap.add_argument("--keep", action="store_true")
args = ap.parse_args()
B = args.base.rstrip("/")
failures, created = [], []
MB = 1024 * 1024


def check(ok, label, detail=""):
    print(f"[{'OK ' if ok else 'BAD'}] {label}{(' -> ' + str(detail)) if detail != '' else ''}", flush=True)
    if not ok:
        failures.append(label)


def call(method, path, body=None, raw=False, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(B + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            c = r.read()
            return r.status, (c if raw else json.loads(c or b"null"))
    except urllib.error.HTTPError as e:
        c = e.read()
        try:
            return e.code, json.loads(c or b"null")
        except ValueError:
            return e.code, c


def dir_bytes(p: Path) -> int:
    total = 0
    for root, _d, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


# ------------------------------------------------------------ resource sampler
def backend_pid():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "(Get-NetTCPConnection -LocalPort 8000 -State Listen).OwningProcess"],
                         capture_output=True, text=True).stdout.strip().splitlines()
    return int(out[0]) if out else None


class Sampler(threading.Thread):
    """Every 0.5 s: memory of backend + its ffmpeg/ffprobe/deno helpers, and temp size."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.pid, self.stop = pid, threading.Event()
        self.peak_mem = self.peak_backend = self.peak_temp = 0

    def run(self):
        while not self.stop.is_set():
            try:
                rows = list(csv.reader(io.StringIO(subprocess.run(
                    ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout)))
                mem = 0
                for r in rows:
                    if len(r) < 5:
                        continue
                    kb = int(r[4].replace(",", "").replace(".", "").split()[0] or 0)
                    if r[1] == str(self.pid):
                        self.peak_backend = max(self.peak_backend, kb * 1024)
                        mem += kb * 1024
                    elif r[0].lower() in ("ffmpeg.exe", "ffprobe.exe", "deno.exe"):
                        mem += kb * 1024
                self.peak_mem = max(self.peak_mem, mem)
                self.peak_temp = max(self.peak_temp, dir_bytes(TEMP_DIR))
            except Exception:
                pass
            time.sleep(0.5)


pid = backend_pid()
check(pid is not None, "backend running", pid)
temp_before = dir_bytes(TEMP_DIR)
sampler = Sampler(pid)
sampler.start()
timings = {}

# ------------------------------------------------------------ inspect
code, v = call("POST", "/api/sources/youtube/validate", {"url": args.url, "lookup": True})
video_info = v.get("video") or {}
full_est = video_info.get("estimated_bytes") or 0
check(code == 200 and v.get("retrievable"), "video retrievable",
      {k: video_info.get(k) for k in ("title", "duration", "licence")})
print(f"      full {video_info.get('max_height')}p download would be about {full_est / MB:.0f} MB")

# ------------------------------------------------------------ Get Clips
t0 = time.time()
code, imp = call("POST", "/api/sources/url/import",
                 {"url": args.url, "permission_confirmed": True, "auto_analyze": True,
                  "length_preset": "medium", "retrieval_mode": args.mode})
check(code == 200, "retrieval queued", imp if code != 200 else imp.get("import_id"))
while code == 200:
    _, imp = call("GET", f"/api/sources/url/imports/{imp['import_id']}")
    if imp["status"] in ("completed", "failed", "cancelled"):
        break
    time.sleep(1)
timings["retrieve audio"] = time.time() - t0
check(imp.get("status") == "completed", f"audio retrieved in {timings['retrieve audio']:.0f}s", imp.get("message"))
pid_project = imp.get("project_id")
if not pid_project:
    sampler.stop.set()
    print("FAILED:", failures)
    sys.exit(1)
created.append(pid_project)

_, proj = call("GET", f"/api/projects/{pid_project}")
_, prev = call("GET", f"/api/process/preview/{pid_project}")
vid = (prev.get("videos") or [{}])[0]
audio_bytes = vid.get("file_size") or 0
check(vid.get("media_mode") == args.mode or args.mode == "auto", "media mode", vid.get("media_mode"))
check(vid.get("has_audio") and not vid.get("width") if vid.get("media_mode") == "audio_first" else True,
      "stored source is audio only (no picture downloaded)", f"{audio_bytes / MB:.1f} MB, codec {vid.get('audio_codec')}")

# ------------------------------------------------------------ analysis (+ section fetch)
t1 = time.time()
job = proj.get("latest_job") or {}
st = {}
while job.get("job_id"):
    _, st = call("GET", f"/api/process/{job['job_id']}/status")
    if st["status"] in ("completed", "failed", "cancelled"):
        break
    time.sleep(1)
timings["transcribe + detect + fetch sections"] = time.time() - t1
check(st.get("status") == "completed", f"analysis finished in {timings['transcribe + detect + fetch sections']:.0f}s",
      st.get("message"))

_, clips = call("GET", f"/api/clips?project_id={pid_project}")
check(len(clips) > 0, "clips found", len(clips))
check(all((c.get("text") or "").strip() for c in clips), "clips have transcript text")

wdir = WORKING_DIR / f"video_{vid.get('id')}"
sections = sorted(wdir.glob("section_*.mp4")) if wdir.is_dir() else []
section_bytes = sum(p.stat().st_size for p in sections)
check(len(sections) > 0 or vid.get("media_mode") != "audio_first", "only clip sections stored",
      f"{len(sections)} file(s), {section_bytes / MB:.1f} MB")

# ------------------------------------------------------------ every clip playable, offsets sane
for c in clips:
    code, src = call("GET", f"/api/clips/{c['id']}/source")
    ok = code == 200 and src["start"] <= c["start_time"] + 0.05 and src["end"] >= c["end_time"] - 0.05
    check(ok, f"clip {c['id']} source covers {c['start_time']:.0f}-{c['end_time']:.0f}s",
          (src.get("mode"), round(src.get("offset", 0), 2), round(src.get("start", 0), 1), round(src.get("end", 0), 1))
          if code == 200 else src)
    if ok:
        code, blob = call("GET", src["url"], raw=True)
        check(code in (200, 206) and len(blob) > 10000, "  section streams", f"{len(blob) / MB:.1f} MB")
    code, blob = call("GET", f"/api/media/clips/{c['id']}/thumbnail.jpg", raw=True)
    check(code == 200 and blob[:2] == b"\xff\xd8", "  thumbnail")

# ------------------------------------------------------------ trim past the section edge -> fetch more
c = clips[0]
_, src = call("GET", f"/api/clips/{c['id']}/source")
new_start = max(0.0, round(src["start"] - 20, 2))
if new_start < src["start"] - 1:
    t2 = time.time()
    code, ed = call("PUT", f"/api/clips/{c['id']}", {"start_time": new_start, "title": "Low-storage test clip"})
    code, src2 = call("GET", f"/api/clips/{c['id']}/source")
    check(code == 200 and src2["start"] <= new_start + 0.05,
          f"trim beyond the section fetched more in {time.time() - t2:.0f}s",
          (round(src["start"], 1), "->", round(src2.get("start", -1), 1)))

# ------------------------------------------------------------ exports
export_sizes = []
t3 = time.time()
for c in clips[: args.exports]:
    code, ex = call("POST", f"/api/exports/{c['id']}/export", {"aspect_ratio": "9:16", "burn_subtitles": True})
    while code == 200:
        _, es = call("GET", f"/api/exports/{ex['export_id']}/status")
        if es["status"] in ("completed", "failed"):
            break
        time.sleep(1)
    ok = code == 200 and es["status"] == "completed"
    size = os.path.getsize(es["export_path"]) if ok and es.get("export_path") and os.path.isfile(es["export_path"]) else 0
    export_sizes.append(size)
    check(ok and size > 1000, f"9:16 export of clip {c['id']}", f"{size / MB:.1f} MB" if ok else es)
timings["exports"] = time.time() - t3

# ------------------------------------------------------------ clean-up
sampler.stop.set()
time.sleep(0.6)
leftovers = list(TEMP_DIR.glob("ytdl_*")) + list((TEMP_DIR / "segments").glob("*")) + \
    list((TEMP_DIR / "audio").glob("*.wav"))
check(not leftovers, "temporary files cleaned up", [str(p) for p in leftovers][:3])

stored = audio_bytes + sum(p.stat().st_size for p in (sorted(wdir.glob('section_*.mp4')) if wdir.is_dir() else []))
print()
print("================ measurements ================")
print(f"full {video_info.get('max_height')}p video estimate : {full_est / MB:8.1f} MB")
print(f"audio downloaded          : {audio_bytes / MB:8.1f} MB")
print(f"clip sections stored      : {stored / MB - audio_bytes / MB:8.1f} MB in {len(list(wdir.glob('section_*.mp4'))) if wdir.is_dir() else 0} file(s)")
print(f"total kept on D:          : {stored / MB:8.1f} MB  ({(1 - stored / full_est) * 100 if full_est else 0:.0f}% less than the full video)")
print(f"peak temporary storage    : {max(0, sampler.peak_temp - temp_before) / MB:8.1f} MB")
print(f"peak memory (backend)     : {sampler.peak_backend / MB:8.0f} MB")
print(f"peak memory (+ffmpeg/deno): {sampler.peak_mem / MB:8.0f} MB")
for k, s in timings.items():
    print(f"time: {k:<32}{s:7.0f} s")
print(f"export sizes              : {', '.join(f'{b / MB:.1f} MB' for b in export_sizes)}")

if not args.keep:
    for p in created:
        call("DELETE", f"/api/projects/{p}")
    check(not wdir.exists() or not any(wdir.iterdir()), "project deletion removed audio + sections")
print()
print("ALL CHECKS PASSED" if not failures else "FAILED: " + ", ".join(failures))
sys.exit(1 if failures else 0)
