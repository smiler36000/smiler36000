"""Live test of the Export gallery against the real database (backend running).

Read-only checks on every project, plus actions on the test project
"talk_test" / "pc_regression" only: one individual export, a bulk export
of two clips, a zip download, a thumbnail for a clip that had none, and a
hashtag edit that is put back afterwards.

    venv\\Scripts\\python.exe tests\\e2e_gallery.py
"""

import hashlib
import io
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import zipfile

BASE = "http://127.0.0.1:8000"
DB = "app/database.db"
FAIL = []


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with urllib.request.urlopen(r, timeout=600) as resp:
            b = resp.read()
            return resp.status, (json.loads(b) if "json" in resp.headers.get("Content-Type", "") else b), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def check(cond, what):
    print(("  PASS " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        FAIL.append(what)


def db():
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True)


def main():
    c = db()
    projects_db = {r[0]: r[1] for r in c.execute("select id, created_at from projects")}
    clips_db = {r[0]: (r[1], r[2], r[3], r[4]) for r in c.execute(
        "select id, project_id, social_metadata, studio, thumbnail_spec from clips where status != 'rejected'")}
    print(f"Database: {len(projects_db)} projects, {len(clips_db)} visible clips")

    st, g, _ = req("GET", "/api/gallery")
    check(st == 200, "gallery loads")
    ids = [p["id"] for p in g["projects"]]
    check(set(ids) == set(projects_db) and len(ids) == len(projects_db) and len(ids) > 4,
          f"every project shown ({len(ids)} of {len(projects_db)})")
    oldest = min(projects_db, key=lambda i: projects_db[i])
    check(oldest in ids, f"oldest project {oldest} is shown")
    shown_clips = {cl["id"]: cl for p in g["projects"] for cl in p["clips"]}
    check(set(shown_clips) == set(clips_db), f"every visible clip shown ({len(shown_clips)} of {len(clips_db)})")
    check(all(cl["project_id"] == clips_db[cl["id"]][0] for cl in shown_clips.values()), "each clip under its own project")
    check(ids == sorted(ids, key=lambda i: (projects_db[i], i), reverse=True), "newest first")
    st, g2, _ = req("GET", "/api/gallery?sort=oldest")
    check([p["id"] for p in g2["projects"]] == list(reversed(ids)), "oldest first")

    # hashtags match the saved data of the same clip
    bad = 0
    for cid, (_pid, meta, studio, _spec) in clips_db.items():
        sel = ((json.loads(studio or "null") or {}).get("selected") or {})
        want = sel.get("hashtags") or ((json.loads(meta) if meta else None) or {}).get("hashtags") or []
        if shown_clips[cid]["hashtags"] != want:
            bad += 1
    with_tags = sum(1 for cl in shown_clips.values() if cl["hashtags"])
    check(bad == 0, f"hashtags match each clip's saved data ({with_tags} clips have hashtags, the rest show none)")

    # thumbnails: each one is that clip's own image, all different
    thumbs = {cid: cl["thumbnail_url"] for cid, cl in shown_clips.items() if cl["thumbnail_url"]}
    hashes = {}
    for cid, url in thumbs.items():
        s, body, h = req("GET", url)
        if s == 200 and h.get("Content-Type", "").startswith("image/"):
            hashes[cid] = hashlib.sha1(body).hexdigest()
    check(len(hashes) == len(thumbs), f"{len(hashes)}/{len(thumbs)} thumbnails load as images")
    check(len(set(hashes.values())) == len(hashes), "no two clips share the same thumbnail image")
    check(all(json.loads(clips_db[cid][3] or "null") for cid in thumbs), "thumbnails only for clips that have a saved design")
    no_thumb = [cid for cid in shown_clips if cid not in thumbs]
    print(f"  clips without a thumbnail (placeholder + Generate): {len(no_thumb)}")

    # filters and counts
    for status in ("completed", "processing", "failed", "ready"):
        s, r, _ = req("GET", f"/api/gallery?status={status}")
        got = [cl["status"] for p in r["projects"] for cl in p["clips"]]
        check(s == 200 and all(x == status for x in got) and len(got) == g["counts"][status],
              f"filter {status}: {len(got)} clips")
    # search
    tag = next(cl["hashtags"][0] for cl in shown_clips.values() if cl["hashtags"])
    s, r, _ = req("GET", "/api/gallery?q=" + urllib.request.quote(tag))
    found = [cl["id"] for p in r["projects"] for cl in p["clips"]]
    check(found and all(tag.lower() in " ".join(shown_clips[i]["hashtags"] + [shown_clips[i]["title"],
                                                                             shown_clips[i]["description"]]).lower()
                        or tag.lower().lstrip("#") in (next(p for p in g["projects"] if p["id"] == shown_clips[i]["project_id"])["title"]).lower()
                        for i in found), f"search {tag!r} -> {len(found)} clip(s)")

    # ---- actions on the test project
    test_pid = next(i for i, p in ((p["id"], p) for p in g["projects"]) if p["name"] == "talk_test")
    test = next(p for p in g["projects"] if p["id"] == test_pid)
    a, b = test["clips"][0]["id"], test["clips"][1]["id"]

    s, r, _ = req("POST", "/api/gallery/export", {"clip_ids": [a]})
    check(s == 200 and len(r["queued"]) == 1, "individual export queued")
    s, r2, _ = req("POST", "/api/gallery/export", {"clip_ids": [a, b]})
    check(s == 200 and [x["clip_id"] for x in r2["queued"]] == [b] and r2["skipped"][0]["clip_id"] == a,
          "bulk export: queues the other clip, skips the one already exporting")
    eids = [r["queued"][0]["export_id"], r2["queued"][0]["export_id"]]
    t = time.time()
    while time.time() - t < 900:
        s, st_, _ = req("GET", "/api/exports/batch-status?ids=" + ",".join(map(str, eids)))
        if all(x["status"] in ("completed", "failed") for x in st_):
            break
        time.sleep(3)
    check(all(x["status"] == "completed" for x in st_), f"both exports completed ({[x['status'] for x in st_]})")
    s, g3, _ = req("GET", f"/api/gallery?status=completed&q=talk_test")
    done = {cl["id"] for p in g3["projects"] for cl in p["clips"]}
    check({a, b} <= done, "exported clips show as Completed")

    s, body, h = req("GET", f"/api/gallery/zip?clip_ids={a},{b}")
    names = zipfile.ZipFile(io.BytesIO(body)).namelist() if s == 200 else []
    check(sum(n.endswith(".mp4") for n in names) >= 2 and any(n.endswith("title_description_hashtags.txt") for n in names),
          f"selected-clips zip has videos + text ({len(names)} files)")
    s, body, _ = req("GET", f"/api/gallery/zip?project_id={test_pid}")
    names = zipfile.ZipFile(io.BytesIO(body)).namelist() if s == 200 else []
    check(any(n.endswith("thumbnail.jpg") for n in names) and any(n.endswith(".srt") for n in names),
          f"project assets zip has thumbnails + captions ({len(names)} files)")

    # hashtag edit (then put it back)
    orig = shown_clips[b]["hashtags"]
    s, r, _ = req("PUT", f"/api/gallery/clips/{b}/hashtags", {"hashtags": ["#GalleryTest", "Learning Faster"]})
    s2, gg, _ = req("GET", "/api/gallery?q=galleryTest")
    check(s == 200 and r["hashtags"] == ["#GalleryTest", "#LearningFaster"] and
          [cl["id"] for p in gg["projects"] for cl in p["clips"]] == [b], "hashtag edit saved and searchable")
    req("PUT", f"/api/gallery/clips/{b}/hashtags", {"hashtags": orig})
    s, gg, _ = req("GET", "/api/gallery?q=talk_test")
    check(next(cl for p in gg["projects"] for cl in p["clips"] if cl["id"] == b)["hashtags"] == orig, "original hashtags restored")

    # generate a thumbnail for a clip that has none (test project pc_regression)
    reg = next((p for p in g["projects"] if p["name"] == "pc_regression"), None)
    target = next((cl for cl in (reg or {}).get("clips", []) if not cl["thumbnail_url"]), None)
    if target:
        s, r, _ = req("POST", "/api/gallery/thumbnails", {"clip_ids": [target["id"]]})
        t = time.time()
        while time.time() - t < 300:
            s, ts, _ = req("GET", f"/api/gallery/tasks/{r['task_id']}")
            if ts["status"] in ("completed", "failed"):
                break
            time.sleep(2)
        s, gg, _ = req("GET", "/api/gallery?q=pc_regression")
        url = next(cl for p in gg["projects"] for cl in p["clips"] if cl["id"] == target["id"])["thumbnail_url"]
        s, body, h = req("GET", url) if url else (0, b"", {})
        check(ts["status"] == "completed" and s == 200 and h.get("Content-Type", "").startswith("image/"),
              f"thumbnail generated for clip {target['id']} and shown")
        s, body, h = req("GET", url.split("?")[0] + "?download=true")
        check("attachment" in (h.get("Content-Disposition") or ""), "thumbnail download is an attachment")

    print("\nRESULT:", "ALL PASSED" if not FAIL else f"{len(FAIL)} FAILED: {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
