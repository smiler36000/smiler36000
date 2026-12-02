"""Speaker detection ("who spoke when"), experimental.

Runtime: sherpa-onnx (Apache-2.0), CPU only.
Models (in ClipPilotData/models/speakers on D:):
  segmentation/model.onnx                     pyannote segmentation-3.0 (MIT), ~6 MB
  3dspeaker_campplus_en_voxceleb_16k.onnx     3D-Speaker CAM++ embeddings (Apache-2.0), ~30 MB

If the package or a model is missing, available() is False and everything
else in the app works exactly as before.

Accuracy notes (honest limits): speakers are anonymous ("Speaker 1", "Speaker 2"),
overlapping speech is given to one person, very short interjections (< ~0.3 s)
can be missed, and similar voices can be merged. Giving the number of speakers
when you know it helps a lot.
"""

import bisect
import logging
import time
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from app.config import MODELS_DIR

logger = logging.getLogger(__name__)

SPEAKER_DIR = MODELS_DIR / "speakers"
SEGMENTATION_MODEL = SPEAKER_DIR / "segmentation" / "model.onnx"
EMBEDDING_MODEL = SPEAKER_DIR / "3dspeaker_campplus_en_voxceleb_16k.onnx"
THREADS = 2
DEFAULT_THRESHOLD = 0.5       # clustering distance; lower = more speakers
MAX_SPEAKERS = 8


def available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        return False
    return SEGMENTATION_MODEL.is_file() and EMBEDDING_MODEL.is_file()


class SpeakerCancelled(Exception):
    pass


def diarize(samples: np.ndarray, num_speakers: Optional[int] = None, threshold: float = DEFAULT_THRESHOLD,
            progress: Optional[Callable[[float], None]] = None,
            cancelled: Optional[Callable[[], bool]] = None) -> List[Dict[str, Any]]:
    """samples: mono float32 at 16 kHz. Returns [{"start", "end", "speaker"}] sorted by time,
    speakers numbered 0, 1, ... in order of first appearance."""
    import sherpa_onnx

    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(SEGMENTATION_MODEL)),
            num_threads=THREADS,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(EMBEDDING_MODEL), num_threads=THREADS),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=int(num_speakers) if num_speakers else -1, threshold=float(threshold)),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise RuntimeError("Speaker detection models are missing or invalid")
    sd = sherpa_onnx.OfflineSpeakerDiarization(config)
    if sd.sample_rate != 16000:
        raise RuntimeError(f"Unexpected model sample rate {sd.sample_rate}")

    def cb(done: int, total: int) -> int:
        # Never let a Python exception cross into the native library:
        # any error (e.g. "cancelled" from the progress writer) stops processing.
        try:
            if progress and total:
                progress(done / total)
        except Exception:
            return 1
        return 1 if cancelled and cancelled() else 0      # non-zero stops processing

    result = sd.process(np.ascontiguousarray(samples, dtype=np.float32), callback=cb).sort_by_start_time()
    if cancelled and cancelled():
        raise SpeakerCancelled()
    raw = [(float(r.start), float(r.end), int(r.speaker)) for r in result]
    return relabel(raw)


def relabel(raw: List[tuple]) -> List[Dict[str, Any]]:
    """Renumber speakers by first appearance and merge touching turns of the same speaker."""
    order: Dict[int, int] = {}
    out: List[Dict[str, Any]] = []
    for start, end, spk in sorted(raw):
        if end <= start:
            continue
        s = order.setdefault(spk, len(order))
        if out and out[-1]["speaker"] == s and start - out[-1]["end"] < 0.3:
            out[-1]["end"] = round(max(out[-1]["end"], end), 3)
        else:
            out.append({"start": round(start, 3), "end": round(end, 3), "speaker": s})
    return out


def speaker_at(segments: List[Dict[str, Any]], start: float, end: float,
               _starts: Optional[List[float]] = None) -> Optional[int]:
    """Speaker with the most overlap with [start, end]; nearest turn (within 1 s) if none overlaps.
    segments must be sorted by start (as diarize() returns them)."""
    starts = _starts if _starts is not None else [s["start"] for s in segments]
    k = bisect.bisect_right(starts, end + 1.0)
    best, best_ov = None, 0.0
    nearest, nearest_d = None, 1.0
    # turns are short and rarely overlap: a few before the word are enough
    for seg in segments[max(0, k - 6):k]:
        ov = min(end, seg["end"]) - max(start, seg["start"])
        if ov > best_ov:
            best, best_ov = seg["speaker"], ov
        d = max(seg["start"] - end, start - seg["end"], 0.0)
        if d < nearest_d:
            nearest, nearest_d = seg["speaker"], d
    return best if best is not None else nearest


def label_words(words: List[Dict[str, Any]], segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Copy of words with a "speaker" key (None where nobody is near)."""
    if not segments:
        return [dict(w) for w in words]
    starts = [s["start"] for s in segments]
    return [{**w, "speaker": speaker_at(segments, float(w["start"]), float(w["end"]), starts)} for w in words]


def turns_in(segments: List[Dict[str, Any]], start: float, end: float) -> List[Dict[str, Any]]:
    """Turns clipped to [start, end] (absolute times)."""
    out = []
    for s in segments:
        a, b = max(start, s["start"]), min(end, s["end"])
        if b - a > 0.05:
            out.append({"start": round(a, 3), "end": round(b, 3), "speaker": s["speaker"]})
    return out


def talk_shares(segments: List[Dict[str, Any]], start: float, end: float) -> Dict[int, float]:
    """Share of speaking time per speaker inside [start, end]."""
    tot: Dict[int, float] = {}
    for t in turns_in(segments, start, end):
        tot[t["speaker"]] = tot.get(t["speaker"], 0.0) + t["end"] - t["start"]
    total = sum(tot.values())
    return {k: round(v / total, 3) for k, v in sorted(tot.items())} if total else {}


def run_on_wav(wav_path: str, num_speakers: Optional[int] = None, threshold: float = DEFAULT_THRESHOLD,
               progress=None, cancelled=None) -> Dict[str, Any]:
    """Diarise a 16 kHz mono WAV. Returns {"segments", "info"}."""
    from app.services.ai.transcription.service import _load_wav_16k

    samples = _load_wav_16k(wav_path)
    t0 = time.time()
    segments = diarize(samples, num_speakers, threshold, progress, cancelled)
    secs = time.time() - t0
    dur = len(samples) / 16000
    speakers = sorted({s["speaker"] for s in segments})
    info = {
        "num_speakers": len(speakers),
        "requested_speakers": num_speakers,
        "threshold": threshold,
        "seconds": round(secs, 1),
        "audio_seconds": round(dur, 1),
        "talk_shares": {str(k): v for k, v in talk_shares(segments, 0, dur).items()},
        "model": "pyannote-seg-3.0 + 3dspeaker-campplus-en",
    }
    logger.info(f"Speaker detection: {len(speakers)} speaker(s), {len(segments)} turns, "
                f"{secs:.1f}s for {dur:.0f}s of audio")
    return {"segments": segments, "info": info}
