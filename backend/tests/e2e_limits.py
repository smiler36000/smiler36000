"""Live Phase B test: queue, limits, restart recovery, background .zip.

Starts its own ClipPilot on 127.0.0.1:8011 in server mode with very small
limits, a throw-away database and storage folder on D: (your real data is
not used; only the AI models folder is shared, read-only), and checks:

- uploads over the size limit (413) or the length limit (413) are refused;
- a user's storage quota (507) and daily analysis minutes (429);
- a user can't have more than N jobs waiting (429), and waiting jobs show
  their place in the queue;
- the server is killed while work is queued and running: after a restart the
  work resumes and finishes;
- .zip downloads are prepared in the background, only by their owner;
- request rate limit (429 with Retry-After);
- Whisper models above "base" can't be chosen on the server.

    venv\\Scripts\\python.exe tests\\e2e_limits.py
"""

import http.cookiejar
import io
import json
import uuid
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

BACKEND = HERE.parent
DATA = BACKEND.parents[1] / "ClipPilotData"
ROOT = DATA / "temp" / "limits_test"
DB = ROOT / "test.db"
STORAGE = ROOT / "storage"
PORT = 8011
BASE = f"http://127.0.0.1:{PORT}"
PY = sys.executable
FAIL = []
ENV = {**os.environ, "CLIPPILOT_AUTH": "on", "CLIPPILOT_DB": str(DB), "CLIPPILOT_STORAGE": str(STORAGE),
       "CLIPPILOT_MODELS_DIR": str(DATA / "models"), "PYTHONIOENCODING": "utf-8",
       "CLIPPILOT_MAX_UPLOAD_MB": "1", "CLIPPILOT_MAX_VIDEO_MINUTES": "0.25", "CLIPPILOT_STORAGE_QUOTA_GB": "0.0015",
       "CLIPPILOT_DAILY_MINUTES": "0.15", "CLIPPILOT_MAX_QUEUED_JOBS": "3",
       "CLIPPILOT_RATE_LIMIT": "400", "CLIPPILOT_RATE_LIMIT_WRITES": "40", "CLIPPILOT_HEAVY_JOBS": "1"}


def check(cond, what):
    print(("  PASS " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        FAIL.append(what)


class Client:
    def __init__(self, name):
        self.name = name
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self, method, path, body=None, raw=None, headers=None):
        h = dict(headers or {})
        data = None
        if body is not None:
            data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
        elif raw is not None:
            data = raw
        r = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
        try:
            with self.op.open(r, timeout=120) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def json(self, method, path, body=None, **kw):
        st, b = self.req(method, path, body, **kw)
        try:
            return st, json.loads(b)
        except Exception:
            return st, b

    def login(self, user, pw):
        st, r = self.json("POST", "/api/auth/login", {"username": user, "password": pw})
        assert st == 200, (st, r)

    def headers_of(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with self.op.open(r, timeout=60) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()


def multipart(fields, file_field, filename, data):
    b = uuid.uuid4().hex
    nl = "\r\n"
    out = b""
    for k, v in fields.items():
        out += (f'--{b}{nl}Content-Disposition: form-data; name="{k}"{nl}{nl}{v}{nl}').encode()
    out += (f'--{b}{nl}Content-Disposition: form-data; name="{file_field}"; filename="{filename}"{nl}'
            f'Content-Type: application/octet-stream{nl}{nl}').encode() + data + f'{nl}--{b}--{nl}'.encode()
    return out, {"Content-Type": f"multipart/form-data; boundary={b}"}


def manage(*args, stdin=None):
    r = subprocess.run([PY, "-m", "app.manage", *args], cwd=BACKEND, input=stdin, capture_output=True, text=True,
                       env=ENV, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stderr or r.stdout)


def start_server(tag):
    srv = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
                           cwd=BACKEND, env=ENV, stdout=open(ROOT / f"server_{tag}.log", "w"), stderr=subprocess.STDOUT)
    for _ in range(90):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=2)
            return srv
        except Exception:
            time.sleep(1)
    raise RuntimeError("test server didn't start")


def video(path, seconds, size="320x180", bitrate=None):
    from app import config
    from app.services.video.service import detect_encoder
    cmd = [str(config.FFMPEG_EXE), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25:duration={seconds}",
           "-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds}", "-shortest", "-c:v", detect_encoder(),
           "-pix_fmt", "yuv420p", "-c:a", "aac"]
    if bitrate:
        cmd += ["-b:v", bitrate]
    subprocess.run(cmd + [str(path)], check=True)
    return path


def upload(client, path, name=None):
    body, h = multipart({}, "file", name or path.name, path.read_bytes())
    return client.json("POST", "/api/upload", raw=body, headers=h)


def wait_for(fn, timeout=300, every=1.5):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    return None


def main():
    if ROOT.exists():
        shutil.rmtree(ROOT)
    STORAGE.mkdir(parents=True)
    os.environ.update(ENV)
    sys.path.insert(0, str(BACKEND))
    manage("set-password", "owner", "--password-stdin", stdin="owner-password-1\n")
    for u, pw in (("alice", "alice-password-1"), ("bob", "bob-password-12"), ("dave", "dave-password-1")):
        manage("create-user", u, "--password-stdin", stdin=pw + "\n")
    srv = start_server("1")
    try:
        srv = run(srv)
    finally:
        srv.terminate()
        srv.wait(timeout=30)
    print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED")
    return 1 if FAIL else 0


def run(srv):
    alice, bob, dave, owner = Client("alice"), Client("bob"), Client("dave"), Client("owner")
    alice.login("alice", "alice-password-1")
    bob.login("bob", "bob-password-12")
    dave.login("dave", "dave-password-1")
    owner.login("owner", "owner-password-1")

    small = video(ROOT / "small.mp4", 6)
    long_v = video(ROOT / "long.mp4", 20)
    big = video(ROOT / "big.mp4", 6, size="640x360", bitrate="2000k")
    print(f"  (sample sizes: small {small.stat().st_size // 1024} KB, long {long_v.stat().st_size // 1024} KB, "
          f"big {big.stat().st_size // 1024} KB)")

    # ---- upload limits
    st, r = upload(alice, big)
    check(st == 413 and "Maximum size: 1 MB" in str(r), f"upload over 1 MB refused (413) {r}")
    st, r = upload(alice, long_v)
    check(st == 413 and "up to 15 seconds" in str(r), f"video longer than the limit refused (413) {r}")
    st, a1 = upload(alice, small, "a1.mp4")
    check(st == 200, f"alice uploads a video within limits ({st})")
    st, a2 = upload(alice, small, "a2.mp4")
    check(st == 200, f"alice uploads a second video ({st})")

    # ---- whisper models (admin setting)
    st, r = owner.json("PUT", "/api/settings", {"whisper_model": "small"})
    check(st == 400 and "tiny or base" in str(r), f"server refuses Whisper small ({st})")
    st, _ = owner.json("PUT", "/api/settings", {"whisper_model": "tiny"})
    check(st == 200, "server accepts Whisper tiny")

    # ---- seed clips for exports (ORM, straight into the test database)
    from app import database as D
    db = D.SessionLocal()
    vid_id = db.query(D.Video.id).filter(D.Video.project_id == a1["project_id"]).scalar()
    clips = []
    for n in range(3):
        c = D.Clip(project_id=a1["project_id"], video_id=vid_id, start_time=0, end_time=4, duration=4, score=80,
                   title=f"clip {n}", status="approved")
        db.add(c); db.commit()
        clips.append(c.id)
    db.close()

    # ---- daily analysis minutes (limit 9 s; each video is 6 s)
    st, j1 = alice.json("POST", f"/api/process/{a1['project_id']}", {})
    check(st == 200, f"alice starts analysis within her daily minutes ({st})")
    st, r = alice.json("POST", f"/api/process/{a2['project_id']}", {})
    check(st == 429 and "Daily analysis limit reached" in str(r), f"second analysis over the daily limit refused (429) {r}")

    # ---- queue cap (3 per user) and waiting messages; analysis is job 1
    e_ids = []
    for c in clips[:2]:
        st, e = alice.json("POST", f"/api/exports/{c}/export", {})
        check(st == 200, f"alice queues export of clip {c} ({st})")
        e_ids.append(e.get("export_id") or e.get("id"))
    st, r = alice.json("POST", f"/api/exports/{clips[2]}/export", {})
    check(st == 429 and "limit is 3" in str(r), f"4th job refused: queue limit (429) {r}")
    st, u = alice.json("GET", "/api/auth/usage")
    check(st == 200 and u["jobs_active"] == 3 and any(j["state"] == "waiting" for j in u["jobs"]),
          f"usage shows alice's 3 jobs with places in line {[(j['kind'], j['state'], j['position']) for j in u.get('jobs', [])]}")
    st, s = alice.json("GET", f"/api/exports/{e_ids[1]}/status")
    msg = (s or {}).get("message") or ""
    check("queue" in msg.lower(), f"waiting export says where it is in the queue: '{msg}'")
    st, u = bob.json("GET", "/api/auth/usage")
    check(st == 200 and u["jobs"] == [], "bob's usage doesn't list alice's jobs")

    # ---- crash the server while work is queued/running, then restart
    srv.kill()
    srv.wait(timeout=30)
    c = sqlite3.connect(DB)
    before = c.execute("select kind, status from job_queue order by id").fetchall()
    c.close()
    check(any(s in ("queued", "running") for _k, s in before), f"work was still queued when the server died {before}")
    srv = start_server("2")
    st, s = alice.json("GET", f"/api/exports/{e_ids[0]}/status")
    check(st == 200, "alice is still signed in after the restart")
    done = wait_for(lambda: all((alice.json("GET", f"/api/exports/{e}/status")[1] or {}).get("status") == "completed"
                                for e in e_ids), timeout=600)
    check(bool(done), "both exports resumed after the restart and finished")
    c = sqlite3.connect(DB)
    rows = c.execute("select kind, status, attempts, last_error from job_queue order by id").fetchall()
    c.close()
    print(f"  (queue rows after restart: {rows})")
    check(any(k == "process" and a == 2 and st == "done" for k, st, a, _e in rows),
          "the analysis that was running when the server died ran again (attempt 2) and finished")

    # ---- background .zip
    st, z = alice.json("POST", "/api/gallery/zip-jobs", {"clip_ids": clips[:2]})
    check(st == 200 and z["status"] in ("pending", "processing", "completed"), f"alice queues a .zip ({st})")
    z = wait_for(lambda: (lambda r: r if r["status"] in ("completed", "failed") else None)(
        alice.json("GET", f"/api/gallery/zip-jobs/{z['id']}")[1]), timeout=120)
    check(z is not None and z["status"] == "completed", f".zip ready: {z and z.get('message')}")
    st, blob = alice.req("GET", z["download_url"])
    names = zipfile.ZipFile(io.BytesIO(blob)).namelist() if st == 200 else []
    check(st == 200 and sum(n.endswith(".mp4") for n in names) == 2, f".zip downloads with both clips {names}")
    st, _ = bob.json("GET", f"/api/gallery/zip-jobs/{z['id']}")
    check(st == 404, f"bob can't see alice's .zip ({st})")
    st, _ = bob.req("GET", f"/api/gallery/zip-jobs/{z['id']}/download")
    check(st == 404, f"bob can't download alice's .zip ({st})")
    st, _ = alice.req("GET", f"/api/gallery/zip?clip_ids={clips[0]}")
    check(st == 409, f"the old build-while-you-wait .zip route is off in server mode ({st})")

    # ---- storage quota (1.5 MB): bob fills his
    got = []
    for n in range(8):
        st, r = upload(bob, small, f"b{n}.mp4")
        got.append(st)
        if st != 200:
            break
    check(got[-1] == 507 and got.count(200) >= 1, f"bob's uploads stop at his storage quota (507) {got} {r}")
    st, u = bob.json("GET", "/api/auth/usage")
    check(u["storage_quota"] and u["storage_used"] > 0, f"bob's usage shows storage {u['storage_used']} of {u['storage_quota']}")

    # ---- request rate limit (40 changes a minute)
    codes, retry = [], None
    for _ in range(45):
        st, h, _b = dave.headers_of("POST", "/api/gallery/zip-jobs", {})
        codes.append(st)
        if st == 429:
            retry = {k.lower(): v for k, v in h.items()}.get("retry-after")
            break
    check(codes[-1] == 429 and len(codes) == 41 and retry, f"41st change in a minute gets 429, Retry-After {retry}s ({len(codes)} requests)")
    st, _ = alice.json("GET", "/api/auth/usage")
    check(st == 200, "other users aren't affected by dave's limit")
    return srv


if __name__ == "__main__":
    sys.exit(main())
