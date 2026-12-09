"""Before/after benchmark of the processing modes, measured on this PC.

"Before" = the settings ClipPilot used until now (Whisper beam 2; render
1080p, medium quality, loudness pass).  That is exactly the Balanced mode.
"After"  = the new Fast mode (beam 1; 720p, low quality, no loudness pass,
centre crop) and High quality mode (beam 5) for comparison.

Nothing in the database changes.  Render outputs go to ClipPilotData/temp
and are deleted after they are measured.

Usage: venv\\Scripts\\python.exe tests\\bench_modes.py <clip_id> [runs]
"""

import difflib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import CLIPPILOT_STORAGE  # noqa: E402
from app.database import Clip, SessionLocal, Video  # noqa: E402
from app.services import perf  # noqa: E402
from app.services.ai.transcription.service import TranscriptionService, transcribe_video  # noqa: E402
from app.services.video.service import export_clip  # noqa: E402

TEMP = CLIPPILOT_STORAGE / "temp"


def words(res):
    return [w["word"].strip().lower().strip(".,!?") for w in res.get("word_timestamps") or []]


def timed(fn):
    with perf.ResourceSampler([TEMP], interval=0.25) as s:
        t = time.perf_counter()
        out = fn()
        dt = time.perf_counter() - t
    return out, round(dt, 2), s.summary()["peak_memory_mb"]


def main(clip_id: int, runs: int = 2):
    db = SessionLocal()
    clip = db.get(Clip, clip_id)
    video = db.get(Video, clip.video_id)
    db.close()
    path = video.storage_path
    result = {"video": os.path.basename(path), "video_seconds": video.duration, "clip_id": clip_id,
              "clip_seconds": round(clip.end_time - clip.start_time, 1), "cpu_count": os.cpu_count(), "runs": runs,
              "transcription": {}, "render": {}}
    print(f"Video {result['video']} ({video.duration:.0f}s), clip {clip_id} ({result['clip_seconds']}s), {runs} runs each")

    t = time.perf_counter()
    TranscriptionService()._get_model()
    result["model_load_seconds"] = round(time.perf_counter() - t, 2)

    texts = {}
    for name, beam in (("before (beam 2)", 2), ("fast (beam 1)", 1), ("high (beam 5)", 5)):
        times, mem = [], 0
        for _ in range(runs):
            res, dt, m = timed(lambda: transcribe_video(path, beam_size=beam))
            times.append(dt)
            mem = max(mem, m or 0)
        texts[beam] = words(res)
        result["transcription"][name] = {"seconds_each": times, "best_seconds": min(times),
                                         "realtime_factor": round(video.duration / min(times), 1),
                                         "words": len(texts[beam]), "peak_memory_mb": mem}
        print(f"  transcribe {name}: {times} s, {len(texts[beam])} words, peak {mem} MB")
    for beam, name in ((2, "before (beam 2)"), (1, "fast (beam 1)")):
        ratio = difflib.SequenceMatcher(a=texts[5], b=texts[beam], autojunk=False).ratio()
        result["transcription"][name]["word_agreement_with_beam5"] = round(ratio, 3)

    TEMP.mkdir(parents=True, exist_ok=True)
    configs = {
        "before (1080p medium, loudness)": dict(quality="medium", resolution="1080", normalize_audio=True, reframe_mode="center"),
        "fast (720p low, no loudness)": dict(quality="low", resolution="720", normalize_audio=False, reframe_mode="center"),
        "high (1080p high, loudness)": dict(quality="high", resolution="1080", normalize_audio=True, reframe_mode="center"),
    }
    for name, cfg in configs.items():
        times, sizes, mem = [], [], 0
        for i in range(runs):
            out = str(TEMP / f"bench_{clip_id}_{i}.mp4")
            _p, dt, m = timed(lambda: export_clip(clip_id, aspect="9:16", burn_subtitles=True, save_srt=False,
                                                  save_txt=False, brand_kit_id="", output_path=out, **cfg))
            times.append(dt)
            sizes.append(os.path.getsize(out))
            mem = max(mem, m or 0)
            os.remove(out)
        result["render"][name] = {"seconds_each": times, "best_seconds": min(times),
                                  "file_mb": round(sum(sizes) / len(sizes) / 2**20, 2), "peak_backend_memory_mb": mem}
        print(f"  render {name}: {times} s, {result['render'][name]['file_mb']} MB")

    out_dir = CLIPPILOT_STORAGE / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"bench_modes_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Saved {out}")


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 2)
