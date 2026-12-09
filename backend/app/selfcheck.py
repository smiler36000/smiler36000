"""ClipPilot AI self-check: is everything it needs on this PC?

    cd "D:\\CLIP PLOTAI\\ClipPilot AI\\backend"
    .\\venv\\Scripts\\python.exe -m app.selfcheck            # quick (files, packages, tools)
    .\\venv\\Scripts\\python.exe -m app.selfcheck --models   # also loads Whisper and the local LLM

Uses no internet, no accounts and no paid service. Exit code 0 when every
required item is present; optional items (YouTube import, local LLM) only warn.
"""

import importlib
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from app import config

REQUIRED, OPTIONAL = "required", "optional"
rows = []


def item(level, name, ok, detail=""):
    rows.append((level, name, bool(ok), detail))


def _run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0, (r.stdout or r.stderr).splitlines()[0][:80] if (r.stdout or r.stderr) else ""
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:80]


def main(load_models=False):
    item(REQUIRED, "Python", sys.version_info >= (3, 11), sys.version.split()[0] + " at " + sys.executable)
    for mod, what in [("fastapi", "web server"), ("uvicorn", "web server"), ("sqlalchemy", "database"),
                      ("faster_whisper", "transcription"), ("ctranslate2", "transcription"),
                      ("onnxruntime", "clip coherence model"), ("sherpa_onnx", "speaker detection"),
                      ("cv2", "face tracking / thumbnails"), ("numpy", "audio analysis"),
                      ("scenedetect", "scene cuts"), ("PIL", "thumbnails")]:
        try:
            m = importlib.import_module(mod)
            item(REQUIRED, f"package {mod}", True, f"{getattr(m, '__version__', '')} ({what})")
        except Exception as e:  # noqa: BLE001
            item(REQUIRED, f"package {mod}", False, f"{what}: {e}")
    try:
        import yt_dlp
        item(OPTIONAL, "package yt_dlp", True, f"{yt_dlp.version.__version__} (YouTube import only)")
    except Exception as e:  # noqa: BLE001
        item(OPTIONAL, "package yt_dlp", False, f"YouTube import only: {e}")

    for name, exe in (("FFmpeg", config.FFMPEG_EXE), ("FFprobe", config.FFPROBE_EXE)):
        ok, out = _run([str(exe), "-version"])
        item(REQUIRED, name, ok, out or str(exe))
    deno = Path(config.DENO_EXE)
    item(OPTIONAL, "Deno (YouTube signature solver)", deno.is_file(), str(deno))

    st = Path(config.CLIPPILOT_STORAGE)
    item(REQUIRED, "Data folder", st.is_dir(), str(st))
    free = shutil.disk_usage(st).free if st.is_dir() else 0
    item(REQUIRED, "Free space", free > 5 * 1024**3, f"{free / 1024**3:.1f} GB free on {st.drive}")
    db = Path(config.DATABASE_PATH)
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        res = c.execute("pragma quick_check").fetchone()[0]
        n = c.execute("select count(*) from projects").fetchone()[0]
        item(REQUIRED, "Database", res == "ok", f"{res}, {n} projects, {db}")
    except Exception as e:  # noqa: BLE001
        item(REQUIRED, "Database", not db.exists(), f"{e} (a new one is created on first start)" if not db.exists() else str(e))
    dist = config.PROJECT_ROOT / "frontend" / "dist" / "index.html"
    item(REQUIRED, "Built web interface", dist.is_file(), str(dist.parent))

    # local AI models
    snaps = sorted(Path(config.WHISPER_MODELS_DIR).glob("models--Systran--faster-whisper-*/snapshots/*/model.bin"))
    sizes = [p.parts[-4].rsplit("-", 1)[-1] for p in snaps]
    want = config.WHISPER_MODEL_SIZE
    try:
        from app.settings_store import load_settings
        want = load_settings().whisper_model
    except Exception:  # noqa: BLE001
        pass
    item(REQUIRED, f"Whisper model '{want}' (transcription)", want in sizes,
         f"on disk: {', '.join(sizes) or 'none'}" + ("" if want in sizes else " - the first transcription downloads it once (free, needs internet)"))
    from app.services.ai import coherence, llm, speakers
    from app.services.vision import reframe
    item(REQUIRED, "Speaker models (pyannote seg + CAM++)", speakers.available(), str(speakers.SPEAKER_DIR))
    item(REQUIRED, "MiniLM model (clip coherence)", coherence.available(), str(coherence.MINILM_DIR))
    item(REQUIRED, "YuNet face model (reframing)", Path(reframe.YUNET_PATH).is_file(), str(reframe.YUNET_PATH))
    item(OPTIONAL, "Local LLM (Qwen2.5-1.5B + llama.cpp)", llm.available(),
         f"{llm.MODEL_FILE.name}, {llm.server_exe()}" if llm.available() else "titles fall back to the built-in generator")

    if load_models:
        t = time.time()
        try:
            from faster_whisper import WhisperModel
            WhisperModel(want, device="cpu", compute_type="int8", download_root=str(config.WHISPER_MODELS_DIR),
                         local_files_only=True)
            item(REQUIRED, "Whisper loads offline", True, f"{time.time() - t:.1f}s")
        except Exception as e:  # noqa: BLE001
            item(REQUIRED, "Whisper loads offline", False, str(e)[:120])
        if llm.available():
            t = time.time()
            try:
                with llm.LocalLLM():
                    pass
                item(OPTIONAL, "Local LLM starts", True, f"{time.time() - t:.1f}s")
            except Exception as e:  # noqa: BLE001
                item(OPTIONAL, "Local LLM starts", False, str(e)[:120])

    s = socket.socket()
    try:
        s.settimeout(1)
        running = s.connect_ex(("127.0.0.1", 8000)) == 0
    finally:
        s.close()
    item(OPTIONAL, "Port 8000", True, "in use (ClipPilot may already be running)" if running else "free")

    width = max(len(r[1]) for r in rows)
    bad_req = bad_opt = 0
    for level, name, ok, detail in rows:
        mark = "OK  " if ok else ("FAIL" if level == REQUIRED else "WARN")
        bad_req += (not ok and level == REQUIRED)
        bad_opt += (not ok and level == OPTIONAL)
        print(f"  {mark}  {name.ljust(width)}  {detail}")
    print()
    print("Needs no Claude, no paid AI service and no account. "
          + ("All required items present." if not bad_req else f"{bad_req} required item(s) missing.")
          + (f" {bad_opt} optional item(s) missing." if bad_opt else ""))
    return 1 if bad_req else 0


if __name__ == "__main__":
    sys.exit(main(load_models="--models" in sys.argv))
