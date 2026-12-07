"""YouTube end-to-end test against a RUNNING backend (real download).

    cd backend
    .\\venv\\Scripts\\python.exe tests\\e2e_youtube.py --url <youtube link you may use> [--keep]

Only use a video you own, have permission to process, or that carries a
reuse licence (YouTube's "Creative Commons Attribution").

Verifies: YouTube-only catalogue, link forms, non-YouTube rejection, the
permission gate, then the real flow: Get Clips -> yt-dlp retrieval to D: ->
FFprobe -> Whisper -> clip detection -> thumbnail -> edit/rename -> trim ->
9:16 export -> download, plus cancellation and temp-folder clean-up.
Projects created by the test are deleted unless --keep is given.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import TEMP_DIR, UPLOADS_DIR  # noqa: E402

VID = "dQw4w9WgXcQ"

ap = argparse.ArgumentParser()
ap.add_argument("--url", required=True)
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--keep", action="store_true")
args = ap.parse_args()
B = args.base.rstrip("/")
failures = []
created = []


def check(ok, label, detail=""):
    print(f"[{'OK ' if ok else 'BAD'}] {label}{(' -> ' + str(detail)) if detail != '' else ''}")
    if not ok:
        failures.append(label)


def call(method, path, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(B + path, data=data, method=method, headers=headers)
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
        with urllib.request.urlopen(req, timeout=600) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        content = e.read()
        try:
            return e.code, json.loads(content)
        except ValueError:
            return e.code, {"detail": content[:200].decode("utf-8", "replace")}


def wait_job(job_id, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, st, _ = call("GET", f"/api/process/{job_id}/status")
        if st["status"] in ("completed", "failed", "cancelled"):
            return st, time.time() - t0
        time.sleep(1)
    return {"status": "timeout"}, time.time() - t0


# ---------------------------------------------------------------- health
code, health, _ = call("GET", "/api/health")
check(code == 200 and health.get("status") == "healthy", "health", health.get("storage"))

# ---------------------------------------------------------------- providers
code, providers, _ = call("GET", "/api/sources/providers")
ids = [p["id"] for p in providers.get("providers", [])] if isinstance(providers, dict) else []
check(code == 200 and ids == ["youtube"], "only YouTube is offered", ids)
yt_catalog = (providers.get("providers") or [{}])[0] if ids else {}
check(yt_catalog.get("retrievable") is True, "yt-dlp + Deno installed", (yt_catalog.get("tool") or {}).get("version"))

for label, link in [
    ("watch", f"https://www.youtube.com/watch?v={VID}"),
    ("youtu.be", f"https://youtu.be/{VID}"),
    ("shorts", f"https://www.youtube.com/shorts/{VID}"),
    ("embed", f"https://www.youtube.com/embed/{VID}"),
]:
    code, r, _ = call("POST", "/api/sources/youtube/validate", {"url": link, "lookup": False})
    check(code == 200 and r.get("valid") and r.get("video_id") == VID, f"{label} link accepted")

for label, bad in [
    ("Vimeo", "https://vimeo.com/123456"),
    ("Dropbox", "https://www.dropbox.com/s/abc/video.mp4?dl=1"),
    ("Google Drive", "https://drive.google.com/file/d/abc/view"),
    ("direct file", "https://example.com/video.mp4"),
]:
    code, r, _ = call("POST", "/api/sources/url/check", {"url": bad, "lookup": False})
    check(code == 200 and r.get("valid") is False and "Only YouTube" in (r.get("error") or ""), f"{label} rejected")

code, r, _ = call("POST", "/api/sources/url/import", {"url": args.url, "permission_confirmed": False})
check(code == 400 and "permission" in (r.get("detail") or ""), "import without permission refused")

# ---------------------------------------------------------------- real video: inspect
code, v, _ = call("POST", "/api/sources/youtube/validate", {"url": args.url, "lookup": True})
video = v.get("video") or {}
check(code == 200 and v.get("valid") and v.get("retrievable"), "video is retrievable",
      {k: video.get(k) for k in ("title", "channel", "duration", "licence")})
check(v.get("content_retrieved") is False, "inspection alone does not claim the video was retrieved")

# ---------------------------------------------------------------- Get Clips: retrieve + analyse
uploads_before = set(UPLOADS_DIR.iterdir())
code, imp, _ = call("POST", "/api/sources/url/import",
                    {"url": args.url, "permission_confirmed": True, "auto_analyze": True, "length_preset": "medium"})
check(code == 200 and imp.get("import_id"), "retrieval queued", (code, imp))
t0 = time.time()
seen_progress = False
while code == 200:
    _, imp, _ = call("GET", f"/api/sources/url/imports/{imp['import_id']}")
    seen_progress |= imp.get("status") == "downloading" and imp.get("bytes_done", 0) > 0
    if imp["status"] in ("completed", "failed", "cancelled"):
        break
    if time.time() - t0 > 1800:
        break
    time.sleep(1)
check(imp.get("status") == "completed", f"video retrieved in {time.time() - t0:.0f}s", imp.get("message"))
check(seen_progress, "download progress was reported")
check(not list(TEMP_DIR.glob("ytdl_*")), "yt-dlp temp folder cleaned up")
pid = imp.get("project_id")
if pid:
    created.append(pid)
    new_files = [p for p in set(UPLOADS_DIR.iterdir()) - uploads_before if p.is_file()]
    check(len(new_files) == 1, "exactly one video file stored on D: (no duplicate)", [str(p) for p in new_files])
    _, proj, _ = call("GET", f"/api/projects/{pid}")
    src = proj.get("source") or {}
    check(src.get("type") == "youtube", "project records the YouTube source", src.get("title"))

    _, prev, _ = call("GET", f"/api/process/preview/{pid}")
    vid0 = (prev.get("videos") or [{}])[0]
    check(vid0.get("width") and vid0.get("audio_codec"), "FFprobe: real video + audio",
          {k: vid0.get(k) for k in ("width", "height", "video_codec", "audio_codec", "duration")})
    check((vid0.get("height") or 0) <= 720, "stored at 720p or less", vid0.get("height"))

    code, blob, hdr = call("GET", f"/api/media/videos/{vid0.get('id')}", raw=True) if vid0.get("id") else (0, b"", {})
    check(code in (200, 206) and len(blob) > 1000, "video streams for preview", f"{len(blob)} bytes")

    # analysis was queued automatically by Get Clips
    job = proj.get("latest_job") or {}
    check(job.get("job_id"), "analysis started automatically", job.get("status"))
    st, secs = wait_job(job.get("job_id") or 0)
    check(st["status"] == "completed", f"Whisper + clip detection finished in {secs:.0f}s", st.get("message"))

    _, clips, _ = call("GET", f"/api/clips?project_id={pid}")
    check(len(clips) > 0, "clips generated", len(clips))
    check(all((c.get("text") or "").strip() for c in clips), "every clip has real transcript text")
    check(all(25 <= (c["end_time"] - c["start_time"]) <= 70 for c in clips),
          "30-60 s preset respected (with sentence padding)",
          [round(c["end_time"] - c["start_time"], 1) for c in clips])
    for c in clips[:5]:
        print(f"      - {c['end_time'] - c['start_time']:5.1f}s  {c.get('title')!r}")

    if clips:
        c = clips[0]
        code, blob, _ = call("GET", f"/api/media/clips/{c['id']}/thumbnail.jpg", raw=True)
        check(code == 200 and blob[:2] == b"\xff\xd8", "clip thumbnail renders", f"{len(blob)} bytes")
        new_start = round(c["start_time"] + 1.0, 2)
        code, edited, _ = call("PUT", f"/api/clips/{c['id']}",
                               {"title": "E2E renamed clip", "start_time": new_start, "status": "approved"})
        check(code == 200 and edited.get("title") == "E2E renamed clip"
              and abs(edited.get("start_time", 0) - new_start) < 0.05, "rename + trim saved",
              (edited.get("title"), edited.get("start_time")))

        code, ex, _ = call("POST", f"/api/exports/{c['id']}/export", {"aspect_ratio": "9:16", "burn_subtitles": True})
        check(code == 200, "9:16 export queued", ex.get("export_id"))
        t0 = time.time()
        while code == 200:
            _, es, _ = call("GET", f"/api/exports/{ex['export_id']}/status")
            if es["status"] in ("completed", "failed"):
                break
            time.sleep(1)
        check(es["status"] == "completed", f"export finished in {time.time() - t0:.0f}s", es.get("export_path"))
        if es["status"] == "completed":
            code, blob, hdr = call("GET", f"/api/exports/{ex['export_id']}/download", raw=True)
            check(code == 200 and len(blob) > 1000, "export downloads", f"{len(blob)} bytes")

# ---------------------------------------------------------------- cancellation
code, imp2, _ = call("POST", "/api/sources/url/import", {"url": args.url, "permission_confirmed": True})
if code == 200:
    time.sleep(3)
    call("POST", f"/api/sources/url/imports/{imp2['import_id']}/cancel")
    t0 = time.time()
    while time.time() - t0 < 120:
        _, imp2, _ = call("GET", f"/api/sources/url/imports/{imp2['import_id']}")
        if imp2["status"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(1)
    if imp2.get("status") == "completed" and imp2.get("project_id"):
        created.append(imp2["project_id"])   # finished before the cancel landed
    check(imp2.get("status") in ("cancelled", "completed"), "cancel handled", imp2.get("status"))
    check(not list(TEMP_DIR.glob("ytdl_*")), "no temp folder left after cancel")

# ---------------------------------------------------------------- cleanup
if not args.keep:
    for p in created:
        call("DELETE", f"/api/projects/{p}")
    if created:
        print(f"[..] deleted {len(created)} test project(s)")

print()
print(f"{'ALL CHECKS PASSED' if not failures else 'FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
