"""End-to-end URL retrieval test against a RUNNING backend.

    cd backend
    .\\venv\\Scripts\\python.exe tests\\e2e_url_retrieval.py [--url <public-video-url>] [--keep]

The default source is a public-domain NASA interview on Wikimedia Commons
(140 s, 16 MB).  The test verifies that the link is identified, the actual
video file is downloaded (not a page/thumbnail), FFprobe reads it, Whisper
transcribes it, clips are generated, a preview image works, an export
renders and downloads, and cancellation removes its temporary download.

It also checks that YouTube returns public metadata/diagnostic information
but is never reported as retrieved.  Projects created by the test are
deleted unless --keep is given.  Exit code 1 if any check fails.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import UPLOADS_DIR  # noqa: E402

DEFAULT_URL = (
    "https://upload.wikimedia.org/wikipedia/commons/4/4c/"
    "NASA_Astronaut_Mark_Vande_Hei_on_setting_the_record_for_longest_single_spaceflight_for_an_American.webm"
)

ap = argparse.ArgumentParser()
ap.add_argument("--url", default=DEFAULT_URL)
ap.add_argument("--base", default="http://127.0.0.1:8000")
ap.add_argument("--keep", action="store_true")
args = ap.parse_args()
B = args.base.rstrip("/")
failures, created = [], []


def check(ok, label, detail=""):
    print(f"[{'OK ' if ok else 'BAD'}] {label}{(' -> ' + str(detail)) if detail != '' else ''}")
    if not ok:
        failures.append(label)


def call(method, path, body=None, raw=False, headers=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            content = r.read()
            return r.status, (content if raw else json.loads(content or b"null")), r.headers
    except urllib.error.HTTPError as e:
        content = e.read()
        try:
            return e.code, json.loads(content or b"null"), e.headers
        except ValueError:
            return e.code, content, e.headers


def wait_import(import_id, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, st, _ = call("GET", f"/api/sources/url/imports/{import_id}")
        if st["status"] in ("completed", "failed", "cancelled"):
            return st, time.time() - t0
        time.sleep(1)
    return {"status": "timeout"}, time.time() - t0


def wait_job(job_id, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, st, _ = call("GET", f"/api/process/{job_id}/status")
        if st["status"] in ("completed", "failed", "cancelled"):
            return st, time.time() - t0
        time.sleep(1)
    return {"status": "timeout"}, time.time() - t0


def wait_export(export_id, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, st, _ = call("GET", f"/api/exports/{export_id}/status")
        if st["status"] in ("completed", "failed", "cancelled"):
            return st, time.time() - t0
        time.sleep(1)
    return {"status": "timeout"}, time.time() - t0


# ---------------------------------------------------------------- provider checks
code, h, _ = call("GET", "/api/health")
check(code == 200 and h.get("status") == "healthy", "backend health", h.get("storage"))

_, providers, _ = call("GET", "/api/sources/providers")
by_id = {p["id"]: p for p in providers.get("providers", [])}
check(by_id.get("youtube", {}).get("retrievable") is False, "YouTube catalog says metadata only")
check(by_id.get("google_drive", {}).get("retrievable") is True, "Google Drive provider available")
check(by_id.get("dropbox", {}).get("retrievable") is True, "Dropbox provider available")

_, chk, _ = call("POST", "/api/sources/url/check", {"url": args.url, "lookup": False})
check(chk.get("ok") is True and chk.get("retrievable") is True, "source link identified", chk.get("provider"))
check(chk.get("kind") == "licensed", "source is on the free-licence list", chk.get("site"))

_, yt, _ = call("POST", "/api/sources/url/check", {"url": "https://youtu.be/vsAAOuF2670", "lookup": False})
check(yt.get("provider") == "youtube" and yt.get("retrievable") is False, "YouTube is not falsely reported as retrievable")
check(yt.get("youtube", {}).get("content_retrieved") is False, "YouTube content_retrieved is false")
check(yt.get("youtube", {}).get("metadata_retrieved") is False, "YouTube lookup=false does not claim metadata")

_, drive, _ = call("POST", "/api/sources/url/check",
                   {"url": "https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view", "lookup": False})
check(drive.get("provider") == "google_drive" and drive.get("needs_permission") is True, "Google Drive link identified")

_, drop, _ = call("POST", "/api/sources/url/check",
                  {"url": "https://www.dropbox.com/scl/fi/x/talk.mp4?rlkey=k&dl=0", "lookup": False})
check(drop.get("provider") == "dropbox", "Dropbox link identified")

# ---------------------------------------------------------------- actual retrieval + automatic analysis
before_parts = set(UPLOADS_DIR.glob("*.part.download"))
code, imp, _ = call("POST", "/api/sources/url/import",
                    {"url": args.url, "permission_confirmed": False, "auto_analyze": True,
                     "length_preset": "short", "lookup": False})
check(code == 200 and imp.get("provider"), "URL import queued", {k: imp.get(k) for k in ("import_id", "provider", "retrieval_method")})
if code != 200:
    print("RESULT: FAILED")
    sys.exit(1)
imp_id = imp["import_id"]
st, secs = wait_import(imp_id)
check(st["status"] == "completed", f"actual video retrieved in {secs:.0f}s", st.get("message"))
pid = st.get("project_id")
if not pid:
    print("RESULT: FAILED (no project)")
    sys.exit(1)
created.append(pid)

_, proj, _ = call("GET", f"/api/projects/{pid}")
check(proj.get("video_count") == 1 and proj.get("source"), "project created with source metadata", proj.get("source"))
vid = (proj.get("video") or {}).get("id")

_, prev, _ = call("GET", f"/api/process/preview/{pid}")
v0 = (prev.get("videos") or [{}])[0]
check(v0.get("file_ok") and v0.get("has_audio"), "FFprobe reads the retrieved file", {
    k: v0.get(k) for k in ("duration", "width", "height", "video_codec", "audio_codec")
})
check(100 < (v0.get("duration") or 0) < 200, "retrieved duration detected", round(v0.get("duration") or 0, 1))

code, head, hdr = call("GET", f"/api/media/videos/{vid}", raw=True, headers={"Range": "bytes=0-2047"})
magic_ok = head[4:8] == b"ftyp" or head[:4] == b"\x1a\x45\xdf\xa3"
check(code == 206 and magic_ok and len(head) > 100, "stream is the real video file", f"{len(head)} bytes, range {code}")

_, proj, _ = call("GET", f"/api/projects/{pid}")
job_id = (proj.get("latest_job") or {}).get("job_id")
check(bool(job_id), "automatic analysis job queued")
if job_id:
    aj, asecs = wait_job(job_id)
    check(aj["status"] == "completed", f"Whisper + clip detection completed in {asecs:.0f}s", aj.get("message"))

_, clips, _ = call("GET", f"/api/clips?project_id={pid}")
check(len(clips) > 0, "real clips generated", len(clips))
if clips:
    cid = clips[0]["id"]
    check(clips[0]["duration"] > 0 and clips[0]["text"], "clip has duration and transcript text",
          {"duration": clips[0]["duration"], "title": clips[0].get("title")})
    code, img, hdr = call("GET", f"/api/media/clips/{cid}/thumbnail.jpg?t=1", raw=True)
    check(code == 200 and img[:2] == b"\xff\xd8", "clip preview image", f"{len(img)} bytes")

    _, edited, _ = call("PUT", f"/api/clips/{cid}", {"status": "approved", "title": "URL E2E"})
    check(edited.get("status") == "approved", "clip editable/approved")

    code, ex, _ = call("POST", f"/api/exports/{cid}/export", {"aspect_ratio": "9:16", "burn_subtitles": True})
    check(code == 200, "export queued", ex.get("export_id"))
    if code == 200:
        es, esecs = wait_export(ex["export_id"])
        check(es["status"] == "completed", f"export completed in {esecs:.0f}s", es.get("message"))
        code, mp4, hdr = call("GET", f"/api/exports/{ex['export_id']}/download", raw=True)
        check(code == 200 and len(mp4) > 100_000 and mp4[4:8] == b"ftyp", "exported MP4 downloads", f"{len(mp4)} bytes")

# ---------------------------------------------------------------- cancellation + cleanup
code, imp2, _ = call("POST", "/api/sources/url/import",
                     {"url": args.url, "permission_confirmed": False, "auto_analyze": False, "lookup": False})
if code == 200:
    id2 = imp2["import_id"]
    call("POST", f"/api/sources/url/imports/{id2}/cancel")
    st2, _ = wait_import(id2, timeout=120)
    check(st2["status"] in ("cancelled", "failed", "completed"), "cancelled import has a clear status", st2["status"])
    if st2.get("project_id") and st2["status"] == "completed":
        created.append(st2["project_id"])
    after_parts = set(UPLOADS_DIR.glob("*.part.download"))
    check(after_parts <= before_parts, "cancelled import left no .part download")
else:
    check(False, "second import could be cancelled (request rejected)", code)

# ---------------------------------------------------------------- cleanup
if not args.keep:
    for p in created:
        code, _, _ = call("DELETE", f"/api/projects/{p}")
        check(code == 200, f"cleanup project {p}")

print("\nRESULT:", "ALL PASSED" if not failures else f"{len(failures)} FAILED: {failures}")
sys.exit(1 if failures else 0)
