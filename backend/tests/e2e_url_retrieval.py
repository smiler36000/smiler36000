"""YouTube-only end-to-end test against a RUNNING backend.

    cd backend
    .\\venv\\Scripts\\python.exe tests\\e2e_url_retrieval.py [--video <file>] [--keep]

What this verifies:

* the provider catalogue offers YouTube only;
* watch / youtu.be / shorts / embed links are accepted;
* non-YouTube links are rejected with a clear message;
* YouTube is reported as metadata-only: ``retrievable`` and
  ``content_retrieved`` are false, and no video is ever substituted;
* ``/api/sources/url/import`` refuses automatic retrieval;
* the owner-authorized path works: a local file (as downloaded from
  YouTube Studio or Google Takeout) is uploaded with a validated YouTube
  link, FFprobe reads it, Whisper transcribes it, clips are detected and an
  export renders.

If ``--video`` is omitted, the owner-file pipeline is skipped unless
``ClipPilotData/test_media/talk_h264.mp4`` exists.  The test never claims
that YouTube content was retrieved: no such authorised retrieval exists.

Projects created by the test are deleted unless ``--keep`` is given.
Exit code 1 if any check fails.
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
from app.config import CLIPPILOT_STORAGE  # noqa: E402

VID = "dQw4w9WgXcQ"
DEFAULT_VIDEO = CLIPPILOT_STORAGE / "test_media" / "talk_h264.mp4"

ap = argparse.ArgumentParser()
ap.add_argument("--video", default=str(DEFAULT_VIDEO))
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
check(yt_catalog.get("retrievable") is False, "catalogue says YouTube is not retrievable")
check(yt_catalog.get("metadata_only") is True and yt_catalog.get("owner_file_required") is True,
      "catalogue marks metadata-only + owner file")

# ---------------------------------------------------------------- valid link forms
for label, link in [
    ("watch", f"https://www.youtube.com/watch?v={VID}"),
    ("youtu.be", f"https://youtu.be/{VID}"),
    ("shorts", f"https://www.youtube.com/shorts/{VID}"),
    ("embed", f"https://www.youtube.com/embed/{VID}"),
]:
    code, r, _ = call("POST", "/api/sources/youtube/validate", {"url": link, "lookup": False})
    check(code == 200 and r.get("valid") and r.get("video_id") == VID,
          f"{label} link accepted", r.get("canonical_url"))
    check(r.get("retrievable") is False and r.get("content_retrieved") is False,
          f"{label}: content not retrieved")
    check(r.get("owner_file_required") is True, f"{label}: owner file required")

# ---------------------------------------------------------------- rejections
for label, bad in [
    ("Vimeo", "https://vimeo.com/123456"),
    ("Dropbox", "https://www.dropbox.com/s/abc/video.mp4?dl=1"),
    ("Google Drive", "https://drive.google.com/file/d/abc/view"),
    ("direct file", "https://example.com/video.mp4"),
]:
    code, r, _ = call("POST", "/api/sources/youtube/validate", {"url": bad, "lookup": False})
    check(code == 200 and r.get("valid") is False and "Only YouTube" in (r.get("error") or ""),
          f"{label} link rejected", (r.get("error") or "")[:60])
    code, r, _ = call("POST", "/api/sources/url/check", {"url": bad, "lookup": False})
    check(code == 200 and r.get("valid") is False and r.get("retrievable") is False,
          f"{label} check rejected", (r.get("error") or "")[:60])

code, r, _ = call("POST", "/api/sources/youtube/validate",
                  {"url": "https://www.youtube.com/playlist?list=PL123", "lookup": False})
check(code == 200 and r.get("valid") is False and "playlist" in (r.get("error") or "").lower(),
      "playlist link rejected", r.get("error"))

# ---------------------------------------------------------------- check: metadata only
code, r, _ = call("POST", "/api/sources/url/check", {"url": f"https://youtu.be/{VID}", "lookup": False})
check(code == 200 and r.get("valid") is True and r.get("retrievable") is False,
      "check: valid but not retrievable")
yt = r.get("youtube") or {}
check(yt.get("content_retrieved") is False, "check: content_retrieved is false")
check(yt.get("metadata_status") != "ok", "check: no metadata is claimed when lookup was off")

# ---------------------------------------------------------------- one real metadata lookup (honest)
code, r, _ = call("POST", "/api/sources/youtube/validate", {"url": f"https://youtu.be/{VID}", "lookup": True})
meta = r.get("metadata") or {}
if meta.get("status") == "ok":
    check(r.get("valid") is True and meta.get("title"), "live oEmbed metadata retrieved",
          meta.get("title"))
else:
    check(r.get("valid") is True, "live link still valid when YouTube metadata is unavailable",
          f"status={meta.get('status')}")
check(r.get("content_retrieved") is False, "live lookup never claims video content")

# ---------------------------------------------------------------- import is refused
code, r, _ = call("POST", "/api/sources/url/import", {"url": f"https://youtu.be/{VID}", "permission_confirmed": True})
check(code == 400 and ("YouTube" in (r.get("detail") or "") or "Studio" in (r.get("detail") or "")),
      "automatic import refused with explanation", (r.get("detail") or "")[:80])

# ---------------------------------------------------------------- owner-authorized path
if not VIDEO.is_file():
    print(f"[SKIP] owner-file pipeline: no video at {VIDEO}")
else:
    print(f"[..] owner-file pipeline using {VIDEO} ({VIDEO.stat().st_size} bytes)")

    # attaching a YouTube link without confirmation must be refused
    code, r = upload(VIDEO, fields={"source_url": f"https://youtu.be/{VID}", "owner_confirmed": "false"},
                     filename="owner_check.mp4")
    check(code == 400 and "Confirm" in (r.get("detail") or ""),
          "owner confirmation required with a YouTube link", (r.get("detail") or "")[:70])

    code, up = upload(VIDEO, fields={"source_url": f"https://youtu.be/{VID}",
                                     "source_title": "Owner test video",
                                     "owner_confirmed": "true"})
    check(code == 200, "owner file uploaded with YouTube reference",
          {k: up.get(k) for k in ("project_id", "duration", "has_audio")})
    if code == 200:
        pid = up["project_id"]
        created.append(pid)
        _, proj, _ = call("GET", f"/api/projects/{pid}")
        src = proj.get("source") or {}
        check(src.get("type") == "youtube" and src.get("url", "").endswith(VID),
              "YouTube link stored on the project", src.get("url"))

        _, prev, _ = call("GET", f"/api/process/preview/{pid}")
        check(prev.get("can_analyse") is True, "real video validated by FFprobe",
              {k: prev["videos"][0][k] for k in ("width", "height", "video_codec", "audio_codec")})

        code, job, _ = call("POST", f"/api/process/{pid}", {"length_preset": "short"})
        check(code == 200, "analysis started", job.get("job_id"))
        st, secs = wait_job(job.get("job_id", 0))
        check(st["status"] == "completed", f"Whisper + detection finished in {secs:.0f}s", st.get("message"))

        _, clips, _ = call("GET", f"/api/clips?project_id={pid}")
        check(len(clips) > 0, "clips generated", len(clips))
        check(all((c.get("text") or "").strip() for c in clips), "every clip has real transcript text")

        if clips:
            cid = clips[0]["id"]
            code, edited, _ = call("PUT", f"/api/clips/{cid}", {"title": "Owner file edited", "status": "approved"})
            check(code == 200 and edited.get("user_edited"), "clip editing works", edited.get("title"))

            code, ex, _ = call("POST", f"/api/exports/{cid}/export", {"aspect_ratio": "9:16", "burn_subtitles": True})
            check(code == 200, "export queued", ex.get("export_id"))
            t0 = time.time()
            while True:
                _, es, _ = call("GET", f"/api/exports/{ex['export_id']}/status")
                if es["status"] in ("completed", "failed"):
                    break
                time.sleep(1)
            check(es["status"] == "completed", f"export finished in {time.time() - t0:.0f}s", es.get("export_path"))
            if es["status"] == "completed":
                code, blob, hdr = call("GET", f"/api/exports/{ex['export_id']}/download", raw=True)
                check(code == 200 and len(blob) > 1000, "export downloads", f"{len(blob)} bytes")

# ---------------------------------------------------------------- cleanup
if not args.keep:
    for pid in created:
        call("DELETE", f"/api/projects/{pid}")
    if created:
        print(f"[..] deleted {len(created)} test project(s)")

print()
print(f"YouTube media retrieved automatically: NO (blocked by YouTube policy — no authorised API).")
print(f"Owner-supplied local file processed: {'YES' if VIDEO.is_file() and created else 'NO'}")
print(f"{'ALL CHECKS PASSED' if not failures else 'FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
