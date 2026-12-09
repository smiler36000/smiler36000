"""Live end-to-end test of the AI Editing Assistant through its HTTP API.

Needs the backend running on 127.0.0.1:8000.  Usage:
    venv\\Scripts\\python.exe tests\\e2e_assistant.py <project_id>

Every step checks real results: job statuses, rendered files (ffprobe),
thumbnail images (1280x720), saved clip state, undo.  Prints a timeline of
when the first and last clips became watchable (progressive generation).
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:8000"
T0 = time.time()
FAIL = []
LOG = []


def log(msg):
    line = f"[{time.time() - T0:7.1f}s] {msg}"
    print(line, flush=True)
    LOG.append(line)


def req(method, path, body=None, raw=None, headers=None):
    data = json.dumps(body).encode() if body is not None else raw
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=600) as resp:
            b = resp.read()
            ct = resp.headers.get("Content-Type", "")
            return resp.status, (json.loads(b) if "json" in ct else b)
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b)
        except Exception:
            return e.code, b


def check(cond, what):
    if cond:
        log(f"  PASS {what}")
    else:
        log(f"  FAIL {what}")
        FAIL.append(what)


def say(sid, text, active=None):
    st, r = req("POST", f"/api/assistant/sessions/{sid}/messages", {"text": text, "active_clip_id": active})
    if st != 200:
        log(f"> {text}\n  HTTP {st}: {r}")
        FAIL.append(f"HTTP {st} for {text!r}")
        return []
    acts = r["message"]["actions"]
    log(f"> {text}")
    for a in acts:
        log(f"  [{a['status']}] {a['action']}: {a['summary'][:220].replace(chr(10), ' | ')}")
    return acts


def activity(sid):
    return req("GET", f"/api/assistant/sessions/{sid}/activity")[1]


def wait(sid, done, what, timeout=1800, every=3):
    t = time.time()
    while time.time() - t < timeout:
        a = activity(sid)
        if done(a):
            return a
        time.sleep(every)
    FAIL.append(f"timeout waiting for {what}")
    log(f"  FAIL timeout waiting for {what}")
    return activity(sid)


def idle(a):
    busy = ("pending", "processing", "transcribing", "analysing")
    return not (any(j["status"] in busy for j in a["jobs"]) or any(t["status"] in busy for t in a["tasks"])
                or any(c["export"] and c["export"]["status"] in busy for c in a["clips"])
                or any(p["status"] in busy for p in a["packages"]))


def tools():
    h = req("GET", "/api/health")[1]
    ff = h["ffmpeg"]
    return ff, os.path.join(os.path.dirname(ff), "ffprobe.exe")


def probe(path):
    _ff, fp = tools()
    out = subprocess.run([fp, "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                          "-of", "json", path], capture_output=True, text=True)
    return json.loads(out.stdout or "{}")


def export_path(eid):
    st, rows = req("GET", "/api/exports")
    for r in rows:
        if r["export_id"] == eid:
            return r["export_path"]
    return None


def main(project_id):
    st, s = req("POST", "/api/assistant/sessions", {"project_id": project_id})
    sid = s["id"]
    log(f"session {sid} for project {project_id} ({s['project_title']})")

    # ---- capabilities / help / unknown
    acts = say(sid, "help")
    check(acts and acts[0]["action"] == "help", "help answered")
    acts = say(sid, "what's the weather like")
    check(acts and acts[0]["action"] == "unknown", "unknown instruction reported honestly")

    # ---- speed mode + find clips with progressive rendering
    acts = say(sid, "use fast mode")
    check(acts and acts[0]["status"] == "done", "fast mode set")
    t_find = time.time()
    acts = say(sid, "Find 10 interesting clips from this video")
    check(acts and acts[0]["status"] == "queued", "clip search queued")
    a = wait(sid, lambda a: a["jobs"] and a["jobs"][0]["status"] in ("completed", "failed"), "analysis")
    job = a["jobs"][0]
    log(f"  analysis {job['status']} after {time.time() - t_find:.1f}s: {job['message']}")
    check(job["status"] == "completed", "analysis completed")
    tm = job.get("timings") or {}
    log(f"  timings: {json.dumps(tm)[:600]}")
    check(bool(tm.get("stages")) and tm.get("peak_memory_mb"), "timings and peak RAM recorded")
    n = len(a["clips"])
    log(f"  clips found: {n} (requested 10); notes: {tm.get('notes')}")
    check(n >= 1, "clips found")
    first_ready = None
    ranks_ready_order = []
    t = time.time()
    while time.time() - t < 3600:
        a = activity(sid)
        ready = [c for c in a["clips"] if c["export"] and c["export"]["file_ok"]]
        for c in ready:
            if c["rank"] not in ranks_ready_order:
                ranks_ready_order.append(c["rank"])
        if ready and first_ready is None:
            first_ready = time.time() - t_find
            log(f"  first clip watchable {first_ready:.1f}s after the request (rank {ready[0]['rank']})")
        if all(c["export"] and c["export"]["status"] in ("completed", "failed", "missing") for c in a["clips"]) and idle(a):
            break
        time.sleep(3)
    all_ready = time.time() - t_find
    log(f"  all {n} clips rendered {all_ready:.1f}s after the request; ready order by rank: {ranks_ready_order}")
    check(ranks_ready_order[:min(5, n)] == sorted(ranks_ready_order[:min(5, n)]) and
          set(ranks_ready_order[:min(5, n)]) == set(range(1, min(5, n) + 1)), "best clips rendered first")
    check(all(c["export"] and c["export"]["file_ok"] for c in a["clips"]), "every clip has a verified file")
    rs = [c["export"]["render_seconds"] for c in a["clips"] if c["export"] and c["export"]["render_seconds"]]
    if rs:
        log(f"  render seconds per clip (fast mode): avg {sum(rs) / len(rs):.1f}, min {min(rs):.1f}, max {max(rs):.1f}")
    c1 = a["clips"][0]
    pr = probe(export_path(c1["export"]["export_id"]))
    v = next(s for s in pr["streams"] if s["codec_type"] == "video")
    log(f"  clip 1 file: {v['width']}x{v['height']}, {float(pr['format']['duration']):.1f}s")
    check(max(v["width"], v["height"]) <= 1280, "fast mode renders at 720p")

    # ---- edits (verified) + automatic re-render of rendered clips
    acts = say(sid, "use balanced mode")
    acts = say(sid, "make all clips vertical and add karaoke captions at the top")
    check(len(acts) == 2 and all(x["status"] == "done" for x in acts), "aspect + captions applied and verified")
    check(len(acts[0]["refs"].get("exports", [])) == n, "rendered clips re-render after the edit")
    a = activity(sid)
    check(all(c["plan"].get("aspect") == "9:16" and c["captions"].get("style") == "karaoke" and c["captions"].get("position") == "top"
              for c in a["clips"]), "state read back: vertical + karaoke top")
    acts = say(sid, "shorten clip 1 to 20 seconds")
    check(acts and acts[0]["status"] in ("done", "info"), "shorten")
    a = activity(sid)
    c1 = a["clips"][0] if a["clips"][0]["id"] == c1["id"] else next(c for c in a["clips"] if c["id"] == c1["id"])
    log(f"  clip {c1['id']} now {c1['duration']:.1f}s")
    check(c1["duration"] <= 20.5, "clip shortened to <= 20 s")
    acts = say(sid, "make clip 2 look like a professional podcast clip")
    check(acts and acts[0]["status"] == "done", "podcast preset")
    acts = say(sid, "remove filler words and normalize the audio on clip 3")
    check(len(acts) == 2 and all(x["status"] == "done" for x in acts), "fillers + audio")
    acts = say(sid, "undo")
    a = activity(sid)
    c3 = next(c for c in a["clips"] if c["rank"] == 3) if n >= 3 else None
    check(acts and acts[0]["status"] == "done" and (c3 is None or not c3["plan"].get("normalize_audio")), "undo reverted last edit")
    acts = say(sid, "show history")
    check(acts and "Edit history" in acts[0]["summary"], "history listed")
    acts = say(sid, "make clip 99 square")
    check(acts and acts[0]["status"] == "failed", "invalid clip number rejected")

    # ---- music: refused without a track, then a generated test tone
    acts = say(sid, "add background music to clip 1", c1["id"])
    check(acts and acts[0]["status"] == "needs_input", "music needs a user track")
    ff, _fp = tools()
    tone = os.path.join("D:/CLIP PLOTAI/ClipPilotData/temp", f"e2e_tone_{uuid.uuid4().hex[:6]}.wav")
    os.makedirs(os.path.dirname(tone), exist_ok=True)
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=8", tone], check=True)
    boundary = uuid.uuid4().hex
    with open(tone, "rb") as f:
        payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"test_tone.wav\"\r\n"
                   f"Content-Type: audio/wav\r\n\r\n").encode() + f.read() + f"\r\n--{boundary}--\r\n".encode()
    os.remove(tone)
    st, m = req("POST", f"/api/assistant/sessions/{sid}/music", raw=payload,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    check(st == 200 and m.get("upload"), "music track uploaded and validated")
    acts = say(sid, "add quiet background music and fades to clip 1", c1["id"])
    check(len(acts) == 2 and all(x["status"] == "done" for x in acts), "music + fades applied")

    # ---- wait for re-renders, verify clip 1 file
    a = wait(sid, idle, "re-renders", timeout=3600)
    c1 = next(c for c in a["clips"] if c["id"] == c1["id"])
    check(c1["export"] and c1["export"]["file_ok"], "clip 1 re-rendered")
    pr = probe(export_path(c1["export"]["export_id"]))
    v = next(s for s in pr["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in pr["streams"])
    dur = float(pr["format"]["duration"])
    log(f"  clip 1 after edits: {v['width']}x{v['height']}, {dur:.1f}s, audio={has_audio}")
    check(v["width"] == 1080 and v["height"] == 1920, "balanced vertical render 1080x1920")
    check(has_audio and dur <= 21, "rendered length matches the shortened clip")

    # ---- thumbnails
    acts = say(sid, "Create thumbnails for every clip")
    check(acts and acts[0]["status"] == "queued", "thumbnails queued")
    a = wait(sid, lambda a: a["tasks"] and a["tasks"][0]["status"] in ("completed", "failed"), "thumbnails")
    log(f"  task: {a['tasks'][0]['status']} {a['tasks'][0]['message']} {json.dumps(a['tasks'][0]['result'])[:200]}")
    check(a["tasks"][0]["status"] == "completed", "thumbnail task completed")
    ok = 0
    from PIL import Image
    import io
    for c in a["clips"]:
        if c["thumbnail_url"]:
            stc, img = req("GET", c["thumbnail_url"])
            if stc == 200 and Image.open(io.BytesIO(img)).size == (1280, 720):
                ok += 1
    check(ok == n, f"{ok}/{n} thumbnails are real 1280x720 images")
    first_url = next(c for c in a["clips"] if c["id"] == c1["id"])["thumbnail_url"]
    for text in ["Change the thumbnail text to SECRET TO SPEED", "Use another frame", "Make the text bigger",
                 "Use a darker background", "Make it more professional"]:
        acts = say(sid, text, c1["id"])
        check(acts and acts[0]["action"] == "thumbnail_revise" and acts[0]["status"] == "queued", f"thumbnail revision: {text}")
        a = wait(sid, lambda a: a["tasks"][0]["status"] in ("completed", "failed"), text)
        check(a["tasks"][0]["status"] == "completed", f"revision done: {text}")
    new_url = next(c for c in a["clips"] if c["id"] == c1["id"])["thumbnail_url"]
    check(new_url != first_url, "clip 1 thumbnail file changed")

    # ---- text
    acts = say(sid, "give me titles for clip 2")
    check(acts and acts[0]["status"] == "info" and "1." in acts[0]["summary"], "title ideas")
    acts = say(sid, "change the title of clip 1 to My Tested Title")
    check(acts and acts[0]["status"] == "done", "title set")
    acts = say(sid, "write descriptions and hashtags for clip 1")
    check(len(acts) == 2 and all(x["status"] == "done" for x in acts), "description + hashtags")
    acts = say(sid, "what is this video about")
    check(acts and acts[0]["status"] == "info", "about")

    # ---- package
    acts = say(sid, "prepare clip 1 for youtube")
    check(acts and acts[0]["status"] == "queued", "package queued")
    a = wait(sid, lambda a: a["packages"] and a["packages"][0]["status"] in ("completed", "failed"), "package", timeout=1800)
    check(a["packages"][0]["status"] == "completed", "YouTube package completed: " + str(a["packages"][0]["message"])[:120])
    acts = say(sid, "status")
    check(acts and acts[0]["action"] == "status", "status")

    log("")
    log(f"RESULT: {'ALL PASSED' if not FAIL else f'{len(FAIL)} FAILED: ' + '; '.join(FAIL)}")
    with open(os.path.join("D:/CLIP PLOTAI/ClipPilotData", "e2e_assistant_log.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 12))
