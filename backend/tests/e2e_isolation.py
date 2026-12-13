"""Live two-user isolation test (server mode, production-like settings).

Starts its own ClipPilot on 127.0.0.1:8010 with CLIPPILOT_AUTH=on and a
throw-away database + storage folder on D: (your real database and files are
not used; only the AI models folder is shared, read-only).

  alice  makes a project with a video, transcript, clips, an export file,
         a YouTube package, an undo snapshot, an assistant session, a task,
         a URL-import record and a brand kit (all marked "alice-secret").
  bob    then calls EVERY API route that takes an id, with alice's ids,
         using every HTTP method the route supports, plus every list route
         and every route that takes ids in its query or body.
Checks: bob never gets a success for alice's things, alice's marker never
appears in any of bob's responses, and afterwards all of alice's data and
files are unchanged. Also: sign-in required everywhere, admin-only pages,
cross-site request blocking, sign-out, invites.

    venv\\Scripts\\python.exe tests\\e2e_isolation.py
"""

import http.cookiejar
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
DATA = Path(os.environ.get("CLIPPILOT_E2E_DATA") or BACKEND.parents[1] / "ClipPilotData")   # set when running from a git worktree
ROOT = DATA / "temp" / "isolation_test"
DB = ROOT / "test.db"
STORAGE = ROOT / "storage"
PORT = 8010
BASE = f"http://127.0.0.1:{PORT}"
PY = sys.executable
FAIL, LOG = [], []
MARK = "alice-secret"


def log(m):
    print(m, flush=True)
    LOG.append(m)


def check(cond, what):
    log(("  PASS " if cond else "  FAIL ") + what)
    if not cond:
        FAIL.append(what)


class Client:
    def __init__(self, name):
        self.name = name
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.bearer = None

    def req(self, method, path, body=None, raw=None, headers=None):
        h = dict(headers or {})
        data = None
        if body is not None:
            data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
        elif raw is not None:
            data = raw
        if self.bearer:
            h["Authorization"] = f"Bearer {self.bearer}"
        r = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
        try:
            with self.op.open(r, timeout=120) as resp:
                b = resp.read()
                return resp.status, b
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
        return r


def manage(*args, stdin=None):
    r = subprocess.run([PY, "-m", "app.manage", *args], cwd=BACKEND, input=stdin, capture_output=True, text=True,
                       env=ENV, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stderr or r.stdout)
    return r.stdout


def multipart(fields, file_field, filename, data):
    b = uuid.uuid4().hex
    out = b""
    for k, v in fields.items():
        out += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    out += (f"--{b}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{b}--\r\n".encode()
    return out, {"Content-Type": f"multipart/form-data; boundary={b}"}


def routes():
    sys.path.insert(0, str(BACKEND))
    os.environ.update(ENV)
    import logging
    logging.disable(logging.INFO)
    from app.main import app
    from fastapi.routing import APIRoute

    def walk(rs, prefix=""):
        for r in rs:
            if isinstance(r, APIRoute):
                yield prefix + r.path, sorted(r.methods)
            elif hasattr(r, "original_router"):
                yield from walk(r.original_router.routes, prefix + r.include_context.prefix)
    return list(walk(app.routes))


# ---------------------------------------------------------------- setup

if ROOT.exists():
    shutil.rmtree(ROOT)
STORAGE.mkdir(parents=True)
ENV = {**os.environ, "CLIPPILOT_AUTH": "on", "CLIPPILOT_DB": str(DB), "CLIPPILOT_STORAGE": str(STORAGE),
       "CLIPPILOT_MODELS_DIR": str(DATA / "models"), "PYTHONIOENCODING": "utf-8"}


def main():
    manage("set-password", "owner", "--password-stdin", stdin="owner-password-1\n")
    manage("create-user", "alice", "--password-stdin", stdin="alice-password-1\n")
    manage("create-user", "bob", "--password-stdin", stdin="bob-password-12\n")
    srv = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
                           cwd=BACKEND, env=ENV, stdout=open(ROOT / "server.log", "w"), stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE + "/api/health", timeout=2)
                break
            except Exception:
                time.sleep(1)
        return run()
    finally:
        srv.terminate()
        srv.wait(timeout=30)


def run():
    sys.path.insert(0, str(BACKEND))
    os.environ.update(ENV)              # the test server's paths, not the real ones
    from app import config
    from app.services.video.service import detect_encoder
    ff = str(config.FFMPEG_EXE)
    alice, bob, anon = Client("alice"), Client("bob"), Client("anon")
    alice.login("alice", "alice-password-1")
    bob.login("bob", "bob-password-12")

    # ---- alice's data (a real upload, then the rest written straight into the test DB)
    vid = ROOT / "sample.mp4"
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=6",
                    "-f", "lavfi", "-i", "sine=frequency=330:duration=6", "-shortest", "-c:v", detect_encoder(),
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(vid)], check=True)
    body, h = multipart({}, "file", f"{MARK}-project.mp4", vid.read_bytes())
    st, up = alice.json("POST", "/api/upload", raw=body, headers=h)
    check(st == 200, f"alice uploads a video ({st})")
    pid = up["project_id"]
    st, up_b = bob.json("POST", "/api/upload", raw=body.replace(MARK.encode(), b"bob-own-video"), headers=h)
    check(st == 200, "bob uploads his own video")

    from app import database as D
    c = sqlite3.connect(DB)
    db = D.SessionLocal()                     # the test database (ENV), all owners
    alice_uid = db.query(D.User.id).filter(D.User.username == "alice").scalar()
    vid_id = db.query(D.Video.id).filter(D.Video.project_id == pid).scalar()
    tr = D.Transcript(project_id=pid, video_id=vid_id, text=f"{MARK} words", language="en", duration=6,
                      word_timestamps=[{"word": MARK, "start": 0.5, "end": 1.0}])
    job = D.ProcessingJob(project_id=pid, job_type="analysis", status="completed", progress=100)
    clip = D.Clip(project_id=pid, video_id=vid_id, start_time=0, end_time=5, duration=5, score=80,
                  title=f"{MARK} clip", status="approved", social_metadata={"hashtags": ["#AliceSecret"]})
    db.add_all([tr, job, clip]); db.commit()
    clip_id, job_id = clip.id, job.id
    exports_dir = STORAGE / "exports"
    exports_dir.mkdir(exist_ok=True)
    ex_file = exports_dir / f"clip_{clip_id}_{MARK}.mp4"
    shutil.copy(vid, ex_file)
    pkg_dir = exports_dir / "youtube" / f"{MARK}_pkg"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "metadata.txt").write_text(f"{MARK} package", encoding="utf-8")
    ex = D.Export(clip_id=clip_id, export_path=str(ex_file), status="completed", progress=100)
    pkg = D.YouTubePackage(clip_id=clip_id, status="completed", progress=100, preset="shorts", folder=str(pkg_dir))
    seg = D.VideoSegment(video_id=vid_id, offset=0, start=0, end=6, path=str(vid), file_size=vid.stat().st_size)
    imp = D.UrlImport(url=f"https://example.com/{MARK}.mp4", owner_id=alice_uid, host="example.com", kind="own",
                      status="failed")
    db.add_all([ex, pkg, seg, imp]); db.commit()
    export_id, pkg_id, seg_id, import_id = ex.id, pkg.id, seg.id, imp.id
    # YouTube publishing: a connected channel (fake encrypted tokens), a finished
    # publication with a thumbnail, and an OAuth state - all alice's
    yt_conn = D.YouTubeConnection(owner_id=alice_uid, channel_id="UC_alice_secret", channel_title=f"{MARK} channel",
                                  refresh_token_enc="v1:not-a-real-token", status="active")
    db.add(yt_conn); db.commit()
    thumb_dir = STORAGE / "youtube" / "pub_x"
    thumb_dir.mkdir(parents=True)
    yt_thumb = thumb_dir / "thumbnail.jpg"
    yt_thumb.write_bytes(bytes([0xFF, 0xD8, 0xFF]) + MARK.encode())
    yt_pub = D.YouTubePublication(owner_id=alice_uid, connection_id=yt_conn.id, channel_id="UC_alice_secret",
                                  clip_id=clip_id, project_id=pid, export_id=export_id, batch_id="alicebatch",
                                  idempotency_key="k" * 64, title=f"{MARK} upload", privacy="private",
                                  status="failed", message=f"{MARK} failed", thumbnail_file=str(yt_thumb),
                                  file_path=str(ex_file))
    yt_state = D.YouTubeOAuthState(owner_id=alice_uid, state_hash="s" * 64,
                                   expires_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc) + __import__("datetime").timedelta(minutes=10))
    db.add_all([yt_pub, yt_state]); db.commit()
    yt_pub_id = yt_pub.id

    st, s = alice.json("POST", "/api/assistant/sessions", {"project_id": pid})
    check(st == 200, f"alice opens an assistant session ({st})")
    sid = s["id"]
    alice.json("POST", f"/api/assistant/sessions/{sid}/messages", {"text": "help"})
    rev = D.ClipRevision(session_id=sid, group_id="g1", clip_id=clip_id, label=f"{MARK} edit", snapshot={"title": "x"})
    task = D.AssistantTask(session_id=sid, owner_id=alice_uid, kind="thumbnails", status="completed", progress=100,
                           message=f"{MARK} task")
    db.add_all([rev, task]); db.commit()
    task_id = task.id
    st, kit = alice.json("POST", "/api/brand", {"name": f"{MARK} kit"})
    check(st == 200, "alice creates a brand kit")
    kit_id = kit["id"]
    st, z = alice.json("POST", "/api/gallery/zip-jobs", {"clip_ids": [clip_id]})
    check(st == 200, f"alice prepares a .zip ({st})")
    zip_id = z["id"]
    for _ in range(60):
        if alice.json("GET", f"/api/gallery/zip-jobs/{zip_id}")[1].get("status") == "completed":
            break
        time.sleep(1)

    # positive controls: alice can reach her own things
    for path in (f"/api/projects/{pid}", f"/api/clips/{clip_id}", f"/api/media/videos/{vid_id}",
                 f"/api/exports/{export_id}/download", f"/api/studio/packages/{pkg_id}", f"/api/assistant/sessions/{sid}",
                 f"/api/gallery/tasks/{task_id}", f"/api/sources/url/imports/{import_id}", f"/api/brand/{kit_id}",
                 f"/api/media/sections/{seg_id}", f"/api/gallery/zip-jobs/{zip_id}/download",
                 f"/api/youtube/publications/{yt_pub_id}", f"/api/youtube/publications/{yt_pub_id}/thumbnail",
                 f"/api/youtube/clips/{clip_id}/draft"):
        st, _ = alice.req("GET" if not path.startswith("/api/brand/") else "PUT", path,
                          body={} if path.startswith("/api/brand/") else None)
        check(200 <= st < 300, f"alice can open her own {path} ({st})")
    st, b = alice.req("GET", "/api/projects")
    check(MARK.encode() in b, "alice's project list shows her project")

    snapshot = c.execute("select (select count(*) from projects), (select title from clips where id=?), "
                         "(select status from exports where id=?), (select count(*) from assistant_messages where session_id=?), "
                         "(select count(*) from clip_revisions)", (clip_id, export_id, sid)).fetchone()

    # ---- bob: every route with an id, every method, alice's ids
    ids = {"project_id": pid, "clip_id": clip_id, "export_id": export_id, "video_id": vid_id, "job_id": job_id,
           "segment_id": seg_id, "import_id": import_id, "kit_id": kit_id, "package_id": pkg_id, "sid": sid,
           "task_id": task_id, "user_id": alice_uid, "invite_id": 1, "fmt": "srt", "slot": "logo",
           "name": "metadata.txt", "upload_id": "abc", "n": 1, "zip_id": zip_id, "publication_id": yt_pub_id}
    swept, odd = 0, []
    for path, methods in routes():
        if "{" not in path or "full_path" in path:
            continue
        url = re.sub(r"{(\w+)(:\w+)?}", lambda m: str(ids[m.group(1)]), path)
        if "/frames/" in url:
            url = url.replace("/metadata.txt", "/frame_1.jpg")
        for method in methods:
            if method == "HEAD":
                continue
            st, b = bob.req(method, url, body={} if method in ("POST", "PUT", "PATCH") else None)
            swept += 1
            if 200 <= st < 300 or MARK.encode() in b:
                FAIL.append(f"bob {method} {url} -> {st} {b[:120]!r}")
                log(f"  FAIL bob {method} {url} -> {st} {b[:160]!r}")
            elif st not in (401, 403, 404, 405, 422):
                odd.append(f"{method} {url} -> {st} {b[:100]!r}")
    log(f"  bob tried {swept} route+method combinations with alice's ids")
    for o in odd:
        log(f"  note (not a success, not a leak): {o}")

    # ---- ids in query strings and bodies
    tests = [
        ("GET", f"/api/exports/batch-status?ids={export_id}", None),
        ("POST", "/api/exports/batch-cancel", {"ids": [export_id]}),
        ("POST", "/api/gallery/export", {"clip_ids": [clip_id]}),
        ("POST", "/api/gallery/thumbnails", {"clip_ids": [clip_id]}),
        ("GET", f"/api/gallery/zip?clip_ids={clip_id}", None),
        ("GET", f"/api/gallery/zip?project_id={pid}", None),
        ("GET", f"/api/gallery?project_id={pid}", None),
        ("GET", f"/api/clips?project_id={pid}", None),
        ("POST", "/api/assistant/sessions", {"project_id": pid}),
        ("GET", f"/api/assistant/sessions?project_id={pid}", None),
        ("POST", "/api/exports/batch", {"project_id": pid, "clip_ids": [clip_id]}),
        ("POST", "/api/youtube/publish", {"clip_ids": [clip_id], "confirm": True}),
        ("GET", "/api/youtube/publications?batch_id=alicebatch", None),
        ("GET", "/api/youtube/status", None),
        ("GET", "/api/youtube/library", None),
        ("POST", "/api/youtube/disconnect", None),
    ]
    for method, path, body in tests:
        st, b = bob.req(method, path, body=body)
        leak = MARK.encode() in b or (st == 200 and str(clip_id).encode() in b and "queued" in path)
        check(not leak, f"bob {method} {path} -> {st}, nothing of alice's")
    st, b = bob.req("POST", "/api/gallery/export", body={"clip_ids": [clip_id]})
    check(st != 200 or json.loads(b).get("queued") == [], "bob can't export alice's clip")
    bob_sid = bob.json("POST", "/api/assistant/sessions", {})[1]["id"]
    st, b = bob.req("POST", f"/api/assistant/sessions/{bob_sid}/messages",
                    body={"text": "make thumbnails for clip 1", "active_clip_id": clip_id})
    check(MARK.encode() not in b, "bob's assistant can't act on alice's clip")
    body2, h2 = multipart({"project_id": str(pid)}, "file", "x.mp4", vid.read_bytes())
    st, b = bob.req("POST", "/api/upload", raw=body2, headers=h2)
    check(st in (403, 404) and MARK.encode() not in b, f"bob can't upload into alice's project ({st})")

    # every list/overview route with no id
    leaks = []
    for path, methods in routes():
        if "{" in path or "GET" not in methods or not path.startswith("/api/"):
            continue
        st, b = bob.req("GET", path)
        if MARK.encode() in b:
            leaks.append(path)
    check(not leaks, f"no list page shows alice's data to bob {leaks}")

    # ---- alice's data unchanged
    after = c.execute("select (select count(*) from projects), (select title from clips where id=?), "
                      "(select status from exports where id=?), (select count(*) from assistant_messages where session_id=?), "
                      "(select count(*) from clip_revisions)", (clip_id, export_id, sid)).fetchone()
    check(after[1:] == snapshot[1:] and after[0] >= snapshot[0], f"alice's data unchanged {snapshot} -> {after}")
    check(ex_file.is_file() and (pkg_dir / "metadata.txt").is_file(), "alice's export and package files still there")
    st, b = bob.req("GET", f"/api/youtube/oauth/callback?state=anything&code=x")
    check(st in (302, 303, 307) or MARK.encode() not in b, "bob's OAuth callback with a made-up state connects nothing")
    yt_after = c.execute("select status, refresh_token_enc, (select status from youtube_publications where id=?) "
                         "from youtube_connections where id=?", (yt_pub_id, yt_conn.id)).fetchone()
    check(yt_after == ("active", "v1:not-a-real-token", "failed"), f"alice's YouTube connection and history unchanged {yt_after}")
    check(yt_thumb.is_file(), "alice's YouTube thumbnail still there")
    st, _ = alice.req("GET", f"/api/brand/{kit_id}/logo.png")
    st2, kits = alice.json("GET", "/api/brand")
    check(any(k["id"] == kit_id for k in kits["kits"]), "alice's brand kit still there")
    st, kits_b = bob.json("GET", "/api/brand")
    check(all(k["id"] != kit_id for k in kits_b["kits"]), "bob doesn't see alice's brand kit")

    # ---- sign-in required, admin pages, CSRF, bearer, sign-out, invites
    unauth_ok = []
    for path, methods in routes():
        if not path.startswith("/api/") or path in ("/api/health", "/api/auth/status", "/api/auth/login",
                                                     "/api/auth/register", "/api/auth/logout",
                                                     "/api/youtube/oauth/callback"):
            continue
        url = re.sub(r"{(\w+)(:\w+)?}", lambda m: str(ids.get(m.group(1), 1)), path)
        for method in methods:
            st, _ = anon.req(method, url, body={} if method in ("POST", "PUT", "PATCH") else None)
            if st != 401:
                unauth_ok.append(f"{method} {url} {st}")
    check(not unauth_ok, f"every non-public API route needs sign-in {unauth_ok[:5]}")
    st, _ = bob.req("GET", "/api/auth/users")
    check(st == 403, "bob can't list users")
    st, _ = bob.req("PUT", "/api/settings", body={"whisper_model": "tiny"})
    check(st == 403, "bob can't change server settings")
    st, mine = bob.json("PUT", "/api/settings", {"max_clips": 17, "aspect_ratio": "1:1"})
    check(st == 200 and mine.get("max_clips") == 17, f"bob saves his own preferences ({st})")
    st, s_a = alice.json("GET", "/api/settings")
    check(st == 200 and s_a.get("max_clips") != 17 and s_a.get("aspect_ratio") != "1:1",
          "bob's preferences don't change alice's settings")
    st, s_b = bob.json("GET", "/api/settings")
    check("exports_dir" not in json.dumps(s_b.get("info", {})), "bob doesn't see server folders in settings")
    st, stg = bob.json("GET", "/api/storage")
    check(stg.get("folders") == {}, "bob doesn't see server storage folders")
    st, _ = alice.req("DELETE", f"/api/projects/{pid}", headers={"Origin": "https://evil.example"})
    check(st == 403, f"cross-site delete with alice's cookie blocked ({st})")
    check(alice.req("GET", f"/api/projects/{pid}")[0] == 200, "alice's project survived the cross-site attempt")
    tok = Client("bearer")
    r = tok.json("POST", "/api/auth/login", {"username": "bob", "password": "bob-password-12"})[1]
    tok.jar.clear()
    tok.bearer = r["token"]
    check(tok.req("GET", "/api/projects")[0] == 200, "Authorization: Bearer works")
    tok.req("POST", "/api/auth/logout")
    check(tok.req("GET", "/api/projects")[0] == 401, "token stops working after sign-out")
    admin = Client("owner")
    admin.login("owner", "owner-password-1")
    # YouTube link import is admin-only by default on a server (no network used: refused before any lookup)
    st, pol = bob.json("GET", "/api/sources/providers")
    check(st == 200 and pol.get("url_import", {}).get("allowed") is False, "bob is told link import is admin-only")
    st, _ = bob.json("POST", "/api/sources/url/check", {"url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ"})
    check(st == 403, f"bob can't check YouTube links ({st})")
    st, _ = bob.json("POST", "/api/sources/url/import", {"url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
                                                          "permission_confirmed": True})
    check(st == 403, f"bob can't import YouTube links ({st})")
    st, pol = admin.json("GET", "/api/sources/providers")
    check(st == 200 and pol.get("url_import", {}).get("allowed") is True, "the admin may import links")
    st, inv = admin.json("POST", "/api/auth/invites", {"note": "carol", "days": 1})
    check(st == 200 and inv.get("code"), "admin creates an invite")
    carol = Client("carol")
    st, _ = carol.json("POST", "/api/auth/register", {"invite_code": inv["code"], "username": "carol",
                                                      "password": "carol-password-1"})
    check(st == 200, "carol signs up with the invite")
    st, projs = carol.json("GET", "/api/projects")
    check(st == 200 and projs == [], "carol starts with no projects")
    st, _ = Client("dave").json("POST", "/api/auth/register", {"invite_code": inv["code"], "username": "dave",
                                                                "password": "dave-password-12"})
    check(st == 403, "the same invite can't be used twice")
    st, _ = admin.json("PATCH", f"/api/auth/users/{alice_uid}", {"disabled": True})
    check(alice.req("GET", "/api/projects")[0] == 401, "disabling alice ends her sessions")
    st, b = Client("x").json("POST", "/api/auth/login", {"username": "alice", "password": "alice-password-1"})
    check(st == 401, "disabled account can't sign in")

    log("")
    log(f"RESULT: {'ALL PASSED' if not FAIL else f'{len(FAIL)} FAILED'}")
    (ROOT / "report.txt").write_text("\n".join(LOG + FAIL), encoding="utf-8")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
