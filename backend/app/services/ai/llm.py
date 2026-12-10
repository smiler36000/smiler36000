"""Optional local language model for titles, descriptions and hashtags.

Runtime: llama.cpp's llama-server (official ggml-org build, CPU only; llama-server.exe on Windows)
Model:   Qwen2.5-1.5B-Instruct, Q4_K_M GGUF (Apache-2.0), ~1.1 GB
Both live in ClipPilotData/models/llm on D:. If either is missing,
available() is False and the app uses the offline generator only.

How it runs (8 GB RAM friendly):
  * as a job on the single background worker, so it never runs at the same
    time as Whisper transcription or an export;
  * llama-server is started only for the job, bound to 127.0.0.1 on a free
    port, then stopped, which frees its ~1.3-1.6 GB of RAM;
  * the model must answer in JSON; results are validated, and any title or
    description containing a number that isn't in the transcript is dropped
    (a simple guard against made-up facts).
"""

import json
import logging
import re
import socket
import subprocess
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import MODELS_DIR

logger = logging.getLogger(__name__)

LLM_DIR = MODELS_DIR / "llm"
MODEL_FILE = LLM_DIR / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
THREADS = 3                    # leave a core for Windows and the UI
CONTEXT = 2048
START_TIMEOUT = 120            # seconds to load the model
GENERATE_TIMEOUT = 240
MAX_TRANSCRIPT_WORDS = 700
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SYSTEM_PROMPT = (
    "You write short social-media copy for video clips. Use ONLY facts, names and numbers that appear in "
    "the transcript. Never invent statistics, names, studies or claims, and don't add facts the speaker didn't say. Write in the same language as the transcript."
)
USER_TEMPLATE = (
    "Transcript of the clip:\n\"\"\"\n{text}\n\"\"\"\n\n"
    "Return JSON with exactly these keys:\n"
    '{{"titles": [3 different catchy titles, each under 60 characters], '
    '"description": "1-2 sentences, under 200 characters", '
    '"hashtags": [3 to 5 hashtags, CamelCase, starting with #]}}'
)


def server_exe() -> Optional[Path]:
    """llama.cpp's server: CLIPPILOT_LLAMA_SERVER, else the newest runtime-*
    folder next to the model (Windows: llama-server.exe), else one on PATH."""
    import os
    import shutil
    from app.config import EXE
    env = os.environ.get("CLIPPILOT_LLAMA_SERVER", "").strip().strip('"')
    if env:
        return Path(env) if Path(env).is_file() else None
    found = sorted(LLM_DIR.glob(f"runtime-*/llama-server{EXE}"))
    if found:
        return found[-1]
    on_path = shutil.which("llama-server")
    return Path(on_path) if on_path else None


def available() -> bool:
    return MODEL_FILE.is_file() and server_exe() is not None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


class LocalLLM:
    """Context manager: starts llama-server, stops it on exit."""

    def __init__(self):
        self.proc = None
        self.port = None

    def __enter__(self):
        exe = server_exe()
        if not exe or not MODEL_FILE.is_file():
            raise RuntimeError("Local AI model isn't installed")
        self.port = _free_port()
        self.proc = subprocess.Popen(
            [str(exe), "-m", str(MODEL_FILE), "--host", "127.0.0.1", "--port", str(self.port),
             "-c", str(CONTEXT), "-t", str(THREADS), "-ngl", "0", "--no-webui"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
            cwd=str(exe.parent),
        )
        deadline = time.time() + START_TIMEOUT
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("The local AI runtime stopped while loading the model")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as r:
                    if r.status == 200:
                        return self
            except Exception:
                time.sleep(0.5)
        raise RuntimeError("The local AI model took too long to load")

    def chat_json(self, system: str, user: str, max_tokens: int = 320) -> dict:
        out = _post(f"http://127.0.0.1:{self.port}/v1/chat/completions", {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.3,        # low: stay close to the transcript
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }, timeout=GENERATE_TIMEOUT)
        text = out["choices"][0]["message"]["content"]
        return json.loads(text[text.index("{"): text.rindex("}") + 1])

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        return False


def _numbers(text: str) -> set:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def clean_ai_output(raw: Dict[str, Any], transcript: str) -> Dict[str, Any]:
    """Validate the model's JSON; drop items with numbers not in the transcript."""
    from app.services.ai.metadata import hashtag

    allowed = _numbers(transcript)
    ok = lambda s: _numbers(s) <= allowed                      # noqa: E731
    titles: List[str] = []
    for t in raw.get("titles") or []:
        if isinstance(t, str):
            t = " ".join(t.split()).strip(' "\'')
            if 3 <= len(t) <= 90 and ok(t) and t.lower() not in (x.lower() for x in titles):
                titles.append(t)
    desc = raw.get("description") if isinstance(raw.get("description"), str) else ""
    desc = " ".join(w for w in desc.split() if not w.startswith("#"))[:300]   # hashtags go in their own list
    if desc and not ok(desc):
        desc = ""
    tags: List[str] = []
    for h in raw.get("hashtags") or []:
        if isinstance(h, str):
            tag = hashtag(h.lstrip("#")) if " " in h or not h.startswith("#") else "#" + re.sub(r"[^\w]", "", h[1:])
            if tag and len(tag) > 2 and tag.lower() not in (x.lower() for x in tags):
                tags.append(tag[:40])
    return {"titles": titles[:3], "description": desc, "hashtags": tags[:5]}


def generate(text: str) -> Dict[str, Any]:
    words = text.split()
    clip_text = " ".join(words[:MAX_TRANSCRIPT_WORDS])
    t0 = time.time()
    with LocalLLM() as llm:
        load_s = time.time() - t0
        raw = llm.chat_json(SYSTEM_PROMPT, USER_TEMPLATE.format(text=clip_text))
    result = clean_ai_output(raw, clip_text)
    result["timing"] = {"load_seconds": round(load_s, 1), "total_seconds": round(time.time() - t0, 1)}
    return result


# ------------------------------------------------------------------ job queue

def queue_metadata_job(db, clip_id: int) -> dict:
    from app.database import Clip
    from app.utils.job_manager import job_manager

    clip = db.get(Clip, clip_id)
    meta = dict(clip.social_metadata or {})
    meta["ai_status"] = "queued"
    meta.pop("ai_error", None)
    clip.social_metadata = meta
    db.commit()
    job_manager.submit("metadata_ai", clip_id)
    return {"status": "queued"}


def run_metadata_job(clip_id: int, cancel: threading.Event) -> None:
    """Worker job: write title ideas, description and hashtags with the local model."""
    from app.database import Clip, SessionLocal
    from app.services.captions import caption_words_for, words_in_clip

    db = SessionLocal()
    try:
        clip = db.get(Clip, clip_id)
        if clip is None or cancel.is_set():
            return
        meta = dict(clip.social_metadata or {})
        meta["ai_status"] = "running"
        clip.social_metadata = meta
        db.commit()
        words, _s, _e = caption_words_for(db, clip)
        text = " ".join(w["word"] for w in words_in_clip(words, clip.start_time, clip.end_time))
        try:
            ai = generate(text)
        except Exception as e:
            logger.warning(f"Local AI metadata failed for clip {clip_id}: {e}")
            meta = dict(clip.social_metadata or {})
            meta.update(ai_status="failed", ai_error=str(e)[:300])
            clip.social_metadata = meta
            db.commit()
            return
        # Fallbacks always come from a fresh OFFLINE extraction (faithful to the
        # transcript), never from an earlier AI result.
        from app.services.ai.metadata import generate_offline
        from app.services.captions import transcript_for

        t = transcript_for(db, clip)
        offline = generate_offline(text, (t.text or "") if t else "")
        meta = dict(clip.social_metadata or {})
        offline_titles = [x for x in offline["titles"] if x not in ai["titles"]]
        meta.update(
            titles=(ai["titles"] + offline_titles[:1]) or offline["titles"],
            description=ai["description"] or offline["description"],
            description_source="ai" if ai["description"] else "offline",
            hashtags=ai["hashtags"] or offline["hashtags"],
            method="ai",
            ai_status="done",
            ai_timing=ai["timing"],
            generated_at=datetime.now(timezone.utc).isoformat(),
        )
        meta.pop("edited", None)
        clip.social_metadata = meta
        db.commit()
        logger.info(f"Local AI metadata for clip {clip_id} in {ai['timing']['total_seconds']}s")
    finally:
        db.close()
