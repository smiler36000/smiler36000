"""End-to-end API test against a RUNNING backend (standard library only).

    cd backend
    .\\venv\\Scripts\\python.exe tests\\e2e_api.py "D:\\path\\to\\talking_video.mp4" [--base http://127.0.0.1:8000] [--keep]

Uses a real video with speech. Covers upload, the "Ready to analyse"
preview (nothing may start on its own), analysis, transcript reuse,
clip editing, export, download, still image, history, storage, settings
and (if the frontend is built) single-process serving.
Deletes the projects it created unless --keep is given. Exit code 1 if any check fails.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("video")
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--keep", action="store_true")
args = ap.parse_args()
B = args.base.rstrip("/")
VIDEO = Path(args.video)
failures = []
created = []


def check(ok, label, detail=""):
    print(f"[{'OK ' if ok else 'BAD'}] {label}{(' -> ' + str(detail)) if detail != '' else ''}")
    if not ok:
        failures.append(label)


def call(method, path, body=None, raw=False, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            content = r.read()
            return r.status, (content if raw else json.loads(content or b"null")), r.headers
    except urllib.error.HTTPError as e:
        content = e.read()
        try:
            return e.code, json.loads(content or b"null"), e.headers
        except ValueError:
            return e.code, content, e.headers


def upload(path: Path, fields=None, filename=None):
    bnd = uuid.uuid4().hex
    body = b""
    for k, v in (fields or {}).items():
        body += f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    body += (f'--{bnd}\r\nContent-Disposition: form-data; name="file"; filename="{filename or path.name}"\r\n'
             f"Content-Type: video/mp4\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{bnd}--\r\n".encode()
    req = urllib.request.Request(B + "/api/upload", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def wait_job(job_id, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, st, _ = call("GET", f"/api/process/{job_id}/status")
        if st["status"] in ("completed", "failed", "cancelled"):
            return st, time.time() - t0
        time.sleep(1)
    return {"status": "timeout"}, time.time() - t0


# ---------------------------------------------------------------- basics
code, h, _ = call("GET", "/api/health")
check(code == 200 and h.get("status") == "healthy", "health", h.get("storage"))

# bad upload rejected, nothing left behind
code, r = upload(Path(__file__), filename="fake.mp4")
check(code == 400, "non-video upload rejected", r.get("detail", "")[:60])

# ---------------------------------------------------------------- upload never starts analysis
code, up = upload(VIDEO)
check(code == 200, "upload", {k: up.get(k) for k in ("project_id", "duration", "has_audio")})
pid = up["project_id"]
created.append(pid)
time.sleep(2)
_, proj, _ = call("GET", f"/api/projects/{pid}")
check(proj["latest_job"] is None, "no analysis started after upload", proj["latest_job"])

code, prev, _ = call("GET", f"/api/process/preview/{pid}")
est = prev.get("estimate", {})
check(code == 200 and prev["can_analyse"], "ready-to-analyse preview",
      {"title": prev.get("title"), "duration": round(prev.get("total_duration", 0), 1),
       "estimate_s": est.get("seconds"), "basis": est.get("basis"), "model": est.get("model")})
v0 = prev["videos"][0]
check(v0["has_audio"] and v0["file_ok"], "preview video info", {k: v0[k] for k in ("video_codec", "audio_codec", "browser_playable_likely")})
_, proj, _ = call("GET", f"/api/projects/{pid}")
check(proj["latest_job"] is None, "preview did not start analysis")

code, img, hdr = call("GET", v0["thumbnail_url"], raw=True)
check(code == 200 and hdr.get("content-type") == "image/jpeg" and img[:2] == b"\xff\xd8", "still image (JPEG)", f"{len(img)} bytes")

# ---------------------------------------------------------------- analysis (explicit start)
code, job, _ = call("POST", f"/api/process/{pid}")
check(code == 200, "start analysis", job.get("job_id"))
code, _, _ = call("POST", f"/api/process/{pid}")
check(code == 409, "second start while running refused")
st, secs = wait_job(job["job_id"])
check(st["status"] == "completed", f"analysis finished in {secs:.0f}s", st.get("message"))
_, clips, _ = call("GET", f"/api/clips?project_id={pid}")
check(len(clips) > 0, "clips found", len(clips))

# ---------------------------------------------------------------- transcript reuse
_, prev2, _ = call("GET", f"/api/process/preview/{pid}")
check(prev2["estimate"]["transcript_reusable"] and prev2["estimate"]["basis"] == "transcript_reused",
      "preview offers transcript reuse", prev2["estimate"]["seconds"])
_, job2, _ = call("POST", f"/api/process/{pid}")
st2, secs2 = wait_job(job2["job_id"])
check(st2["status"] == "completed" and secs2 < secs, f"re-analysis reused transcript ({secs2:.0f}s vs {secs:.0f}s)", st2.get("message"))
_, hist, _ = call("GET", "/api/history?limit=20")
mine = [i for i in hist if i["kind"] == "analysis" and i["id"] == job2["job_id"]]
check(bool(mine) and mine[0]["transcript_reused"], "history records reuse + model", mine[0]["whisper_model"] if mine else None)
_, prev3, _ = call("GET", f"/api/process/preview/{pid}?retranscribe=true")
check(not prev3["estimate"]["transcript_reusable"] and prev3["estimate"]["basis"] != "transcript_reused",
      "retranscribe option changes estimate", prev3["estimate"]["basis"])

# ---------------------------------------------------------------- edit + export
_, clips, _ = call("GET", f"/api/clips?project_id={pid}")
cid = clips[0]["id"]
code, edited, _ = call("PUT", f"/api/clips/{cid}", {"start_time": clips[0]["start_time"] + 1, "title": "E2E edited", "status": "approved"})
check(code == 200 and edited["user_edited"], "edit clip marks it edited")
code, _, _ = call("PUT", f"/api/clips/{cid}", {"start_time": 50, "end_time": 40})
check(code == 400, "invalid trim refused")
code, ex, _ = call("POST", f"/api/exports/{cid}/export", {"aspect_ratio": "9:16", "burn_subtitles": True})
check(code == 200, "export queued", ex.get("export_id"))
t0 = time.time()
while True:
    _, es, _ = call("GET", f"/api/exports/{ex['export_id']}/status")
    if es["status"] in ("completed", "failed"):
        break
    time.sleep(1)
check(es["status"] == "completed", f"export finished in {time.time() - t0:.0f}s", es.get("export_path"))
code, mp4, hdr = call("GET", f"/api/exports/{ex['export_id']}/download", raw=True)
check(code == 200 and len(mp4) > 100_000 and mp4[4:8] == b"ftyp", "download is an MP4", f"{len(mp4)} bytes")
_, files, _ = call("GET", f"/api/exports?clip_id={cid}")
check(len(files) == 1 and files[0]["aspect_ratio"] == "9:16", "export listed with format")

# ---------------------------------------------------------------- history, storage, settings, media
_, hist, _ = call("GET", "/api/history?limit=50")
check(any(i["kind"] == "export" and i["id"] == ex["export_id"] for i in hist), "history lists the export")
code, stor, _ = call("GET", "/api/storage")
check(code == 200 and all(f["path"].upper().startswith(stor["drive"]["path"][:2].upper()) for f in stor["folders"].values()),
      "storage folders all on the data drive", stor["drive"]["path"])
code, _, _ = call("GET", f"/api/media/videos/{up['id']}", raw=True, headers={"Range": "bytes=0-999"})
check(code == 206, "video streaming supports seeking (206)")
code, _, _ = call("PUT", "/api/settings", {"min_clip_duration": 50, "max_clip_duration": 20})
check(code == 422, "invalid settings refused")

# ---------------------------------------------------------------- single-process frontend (if built)
code, html, hdr = call("GET", "/", raw=True)
if code == 200 and b"<div id=\"root\">" in html:
    code2, html2, _ = call("GET", "/clip-finder?project=1", raw=True)
    check(code2 == 200 and b"<div id=\"root\">" in html2, "app routes served by backend (single process)")
    code3, body3, _ = call("GET", "/api/does-not-exist")
    check(code3 == 404 and isinstance(body3, dict), "unknown /api path is a JSON 404, not the app")
    code4, body4, _ = call("GET", "/assets/..%2F..%2F..%2Fbackend%2Fapp%2Fdatabase.db", raw=True)
    check(not (code4 == 200 and body4[:15] == b"SQLite format 3"), "path traversal blocked", code4)
else:
    print("[--] frontend not built; single-process checks skipped")

# ---------------------------------------------------------------- cleanup
if not args.keep:
    for p in created:
        code, _, _ = call("DELETE", f"/api/projects/{p}")
        check(code == 200, f"cleanup project {p}")

print("\nRESULT:", "ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
