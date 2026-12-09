"""Independence test: every AI feature, end to end, with no Claude and no internet.

Run by ..\\independence-test.ps1 (which starts the server with internet
access blocked). It records whether any Claude process is running, then on a
NEW project made from a local public-domain video:
  upload -> transcription (Whisper) -> clip detection -> rendering ->
  captions / reframing / edits via the AI Editing Assistant -> music ->
  thumbnails -> titles, descriptions, hashtags (built-in + local LLM) ->
  YouTube package -> Exports gallery.
Existing projects are not touched. The report is written to
ClipPilotData\\reports\\independence_<time>.txt.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2e_assistant as ea  # noqa: E402

DATA = Path(__file__).resolve().parents[3] / "ClipPilotData"
SAMPLE = DATA / "uploads" / "acd0db6bbfe8485ea63aeffcf7238232.webm"   # NASA Vande Hei interview, public domain
REPORT_DIR = DATA / "reports"


def claude_processes():
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    names = sorted({line.split('","')[0].strip('"') for line in out.splitlines() if line})
    return [n for n in names if "claude" in n.lower()]


def internet_blocked():
    try:
        urllib.request.urlopen("https://huggingface.co", timeout=8)
        return False
    except Exception:  # noqa: BLE001
        return True


def upload(path: Path, name: str) -> int:
    boundary = uuid.uuid4().hex
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}{path.suffix}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode()
    body = head + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    st, r = ea.req("POST", "/api/upload", raw=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    if st != 200:
        raise RuntimeError(f"upload failed: HTTP {st} {r}")
    return r["project_id"]


def main():
    procs = claude_processes()
    blocked = internet_blocked()
    ea.log(f"Claude processes running: {', '.join(procs) if procs else 'none'}")
    ea.log(f"Internet reachable from this test: {'no (blocked)' if blocked else 'YES'}")
    ea.log(f"Claude-related environment variables: {[k for k in os.environ if 'CLAUDE' in k.upper()] or 'none'}")
    st, h = ea.req("GET", "/api/health")
    ea.check(st == 200, "backend running")

    name = f"Independence test {datetime.now():%Y-%m-%d %H%M}"
    pid = upload(SAMPLE, name)
    ea.log(f"uploaded {SAMPLE.name} as project {pid} '{name}'")

    # transcription, detection, rendering, captions, reframing, edits, music, thumbnails, metadata, package
    rc = ea.main(pid)

    # titles / description / hashtags with the local LLM (Qwen2.5 via llama.cpp)
    st, a = ea.req("GET", f"/api/gallery?project_id={pid}")
    clips = a["projects"][0]["clips"] if st == 200 and a["projects"] else []
    ea.check(len(clips) >= 1, f"Exports gallery shows the new project ({len(clips)} clips)")
    if clips:
        cid = clips[-1]["id"]
        st, r = ea.req("POST", f"/api/clips/{cid}/metadata", {"method": "offline"})
        ea.check(st == 200 and (r.get("metadata") or {}).get("titles"), "built-in title/hashtag generator")
        st, r = ea.req("POST", f"/api/clips/{cid}/metadata", {"method": "ai"})
        if st == 409:
            ea.log("  local LLM not installed - skipped")
        else:
            ea.check(st == 200 and r.get("queued"), "local LLM job queued")
            t, meta = time.time(), {}
            while time.time() - t < 600:
                st, m = ea.req("GET", f"/api/clips/{cid}/metadata")
                meta = m.get("metadata") or {}
                if meta.get("ai_status") in ("done", "failed") and (meta.get("method") == "ai" or meta.get("ai_status") == "failed"):
                    break
                time.sleep(3)
            ea.log(f"  LLM status {meta.get('ai_status')} {meta.get('ai_error', '')} timing {meta.get('ai_timing')}")
            ea.log(f"  LLM result: titles={meta.get('titles')} hashtags={meta.get('hashtags')}")
            ea.check(meta.get("method") == "ai" and meta.get("ai_status") == "done" and bool(meta.get("titles")) and bool(meta.get("hashtags")), "local LLM wrote titles and hashtags")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"independence_{datetime.now():%Y%m%d-%H%M%S}.txt"
    summary = "ALL PASSED" if not ea.FAIL else f"{len(ea.FAIL)} FAILED: " + "; ".join(ea.FAIL)
    out.write_text("\n".join([
        "ClipPilot AI independence test",
        f"Date: {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"Claude processes running during the test: {', '.join(procs) if procs else 'none'}",
        f"Internet blocked for the app: {'yes' if blocked else 'NO'}",
        f"Test project: {pid} ({name})",
        f"RESULT: {summary}",
        "",
        *ea.LOG,
    ]), encoding="utf-8")
    print(f"\nReport written to {out}")
    return 1 if ea.FAIL or rc else 0


if __name__ == "__main__":
    sys.exit(main())
