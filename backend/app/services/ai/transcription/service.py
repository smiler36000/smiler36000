"""Transcription service for ClipPilot AI using Faster-Whisper (local, free).

- Runs on CPU with int8 weights (the `tiny` model needs well under 1 GB RAM).
- The model is loaded once and reused for every job.
- Model weights are cached under ClipPilotData/models (on D:), not C:.
- Audio is extracted with the project's FFmpeg to ClipPilotData/temp and
  deleted afterwards.

This module is synchronous on purpose: it runs in the background worker
thread, never on the API event loop.
"""

import logging
import os
import threading
import uuid
from typing import Optional, Dict, Any, Callable

from app.config import (
    TEMP_AUDIO_DIR,
    WHISPER_MODEL_SIZE,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_MODELS_DIR,
)
from app.services.video.service import extract_audio_wav

logger = logging.getLogger(__name__)

# Greedy-ish decoding keeps CPU time and memory low on an 8 GB laptop.
WHISPER_BEAM_SIZE = 2
# Leave a core free so the UI and OS stay responsive.
WHISPER_CPU_THREADS = max(1, (os.cpu_count() or 2) - 1)

ProgressCallback = Callable[[float, str], None]


def _load_wav_16k(path: str):
    """Read a 16 kHz mono 16-bit WAV into float32 samples in [-1, 1].
    (1 hour of audio is ~230 MB as float32.)"""
    import wave
    import numpy as np

    with wave.open(path, "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise RuntimeError("Unexpected audio format from FFmpeg (need 16 kHz mono 16-bit)")
        raw = w.readframes(w.getnframes())
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    del raw
    audio /= 32768.0
    return audio


ENVELOPE_HOP_SECONDS = 0.25
# Long audio is transcribed in windows so RAM stays flat (~60 MB of samples
# per 15-minute window instead of ~230 MB per hour for the whole file).
CHUNK_SECONDS = 15 * 60
CHUNK_THRESHOLD_SECONDS = 20 * 60
CHUNK_TAIL_GUARD = 3.0   # a segment ending this close to a window edge is redone in the next window


def wav_seconds(path: str) -> float:
    import wave
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def _load_wav_slice(path: str, start: float, seconds: float):
    """float32 samples for [start, start+seconds) of a 16 kHz mono WAV."""
    import wave
    import numpy as np

    with wave.open(path, "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise RuntimeError("Unexpected audio format from FFmpeg (need 16 kHz mono 16-bit)")
        first = int(start * 16000)
        w.setpos(min(first, w.getnframes()))
        raw = w.readframes(int(seconds * 16000))
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    del raw
    audio /= 32768.0
    return audio


def envelope_streaming(path: str) -> dict:
    """Same result as audio_envelope(whole file), reading 60 s at a time."""
    import wave
    import numpy as np

    hop = int(16000 * ENVELOPE_HOP_SECONDS)
    out = []
    with wave.open(path, "rb") as w:
        block = hop * 240                      # 60 s, a whole number of hops
        while True:
            raw = w.readframes(block)
            if not raw:
                break
            a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            n = len(a) // hop
            if n:
                frames = a[: n * hop].reshape(n, hop)
                rms = np.sqrt(np.mean(frames * frames, axis=1)) + 1e-9
                out += [round(float(x), 1) for x in np.clip(20 * np.log10(rms), -90, 0)]
            if len(a) < block:
                break
    return {"hop": ENVELOPE_HOP_SECONDS, "db": out}


def audio_envelope(audio, sample_rate: int = 16000) -> dict:
    """Loudness (RMS in dBFS) every 0.25 s, from samples already in memory.
    Used by clip detection to find lively passages and dead air."""
    import numpy as np

    hop = int(sample_rate * ENVELOPE_HOP_SECONDS)
    n = len(audio) // hop
    if n == 0:
        return {"hop": ENVELOPE_HOP_SECONDS, "db": []}
    frames = np.asarray(audio[: n * hop], dtype=np.float32).reshape(n, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1)) + 1e-9
    db = np.clip(20 * np.log10(rms), -90, 0)
    return {"hop": ENVELOPE_HOP_SECONDS, "db": [round(float(x), 1) for x in db]}


def audio_envelope_for_video(video_path: str) -> dict:
    """Extract the audio (FFmpeg, to TEMP_DIR on D:) and measure loudness,
    without running Whisper. For transcripts saved before Phase 3."""
    TEMP_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    path = str(TEMP_AUDIO_DIR / f"audio_{uuid.uuid4().hex}.wav")
    try:
        extract_audio_wav(video_path, path)
        return envelope_streaming(path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


class TranscriptionCancelled(Exception):
    """Raised when the progress callback asks to stop."""


class TranscriptionService:
    """Faster-Whisper wrapper with a process-wide cached model."""

    _model = None
    _model_key: Optional[tuple] = None
    _lock = threading.Lock()

    def __init__(self, model_size: str = WHISPER_MODEL_SIZE, language: Optional[str] = None):
        self.model_size = model_size
        self.language = language  # None = auto-detect

    def _get_model(self):
        key = (self.model_size, WHISPER_DEVICE, WHISPER_COMPUTE_TYPE)
        with TranscriptionService._lock:
            if TranscriptionService._model is None or TranscriptionService._model_key != key:
                from faster_whisper import WhisperModel  # heavy import, load lazily

                WHISPER_MODELS_DIR.mkdir(parents=True, exist_ok=True)
                logger.info(
                    f"Loading Faster-Whisper '{self.model_size}' "
                    f"({WHISPER_COMPUTE_TYPE}, {WHISPER_DEVICE}); first use downloads "
                    f"the model to {WHISPER_MODELS_DIR}"
                )
                TranscriptionService._model = None  # free the old one first
                opts = dict(device=WHISPER_DEVICE, compute_type=WHISPER_COMPUTE_TYPE,
                            cpu_threads=WHISPER_CPU_THREADS, download_root=str(WHISPER_MODELS_DIR))
                try:  # use the copy on D: without contacting the internet
                    TranscriptionService._model = WhisperModel(self.model_size, local_files_only=True, **opts)
                except Exception:  # not downloaded yet: one-off free download from Hugging Face
                    logger.info(f"Whisper '{self.model_size}' is not on disk yet; downloading it once")
                    TranscriptionService._model = WhisperModel(self.model_size, **opts)
                TranscriptionService._model_key = key
            return TranscriptionService._model

    def transcribe(
        self,
        video_path: str,
        progress: Optional[ProgressCallback] = None,
        beam_size: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Transcribe a video file.

        Args:
            video_path: path to the video
            progress: optional callback(fraction 0..1, message). It may raise
                TranscriptionCancelled to stop.

        Returns:
            {"text", "language", "duration", "segments", "word_timestamps"}

        Raises:
            FFmpegError / RuntimeError on failure.
        """
        report = progress or (lambda _f, _m: None)
        TEMP_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        audio_path = str(TEMP_AUDIO_DIR / f"audio_{uuid.uuid4().hex}.wav")
        try:
            report(0.0, "Extracting audio")
            extract_audio_wav(video_path, audio_path)

            report(0.02, "Loading speech model (the first run downloads it, ~75 MB)")
            model = self._get_model()

            # Pass samples, not the path: faster-whisper's own decoder uses
            # PyAV, whose current release rejects an argument faster-whisper
            # 1.2.1 passes. FFmpeg already produced 16 kHz mono PCM.
            total = wav_seconds(audio_path)
            envelope = envelope_streaming(audio_path)
            chunked = total > CHUNK_THRESHOLD_SECONDS
            segment_list = []
            word_timestamps = []
            language = None
            pos = 0.0
            while pos < total - 0.5:
                window = CHUNK_SECONDS if chunked else total + 1
                last = pos + window >= total
                audio = _load_wav_slice(audio_path, pos, window)
                segments_iter, info = model.transcribe(
                    audio,
                    language=self.language or language,
                    beam_size=beam_size or WHISPER_BEAM_SIZE,
                    vad_filter=True,
                    word_timestamps=True,
                )
                language = language or info.language
                edge = pos + len(audio) / 16000.0
                kept_end = None
                # Segments are produced lazily: iterate to actually transcribe
                for seg in segments_iter:
                    s0, s1 = pos + float(seg.start), pos + float(seg.end)
                    if not last and s1 > edge - CHUNK_TAIL_GUARD:
                        break   # may be cut by the window edge: redo it in the next window
                    text = seg.text.strip()
                    if text:
                        segment_list.append({"start": round(s0, 2), "end": round(s1, 2), "text": text})
                    for w in seg.words or []:
                        word_timestamps.append({"word": w.word, "start": round(pos + float(w.start), 2),
                                                "end": round(pos + float(w.end), 2)})
                    kept_end = s1
                    if total > 0:
                        report(min(s1 / total, 1.0), "Transcribing")
                del audio
                if last:
                    break
                # Next window starts where the last complete segment ended
                pos = kept_end if kept_end and kept_end > pos + 30 else edge - CHUNK_TAIL_GUARD

            result = {
                "text": " ".join(s["text"] for s in segment_list),
                "language": language or "unknown",
                "duration": round(total, 2),
                "segments": segment_list,
                "word_timestamps": word_timestamps,
                "audio_features": envelope,
            }
            logger.info(
                f"Transcription complete: {len(segment_list)} segments, "
                f"{len(word_timestamps)} words, language={result['language']}"
            )
            return result
        finally:
            try:
                os.remove(audio_path)
            except OSError:
                pass


def transcribe_video(
    video_path: str,
    progress: Optional[ProgressCallback] = None,
    model_size: str = WHISPER_MODEL_SIZE,
    beam_size: Optional[int] = None,
) -> Dict[str, Any]:
    """Module-level helper used by the processing pipeline."""
    return TranscriptionService(model_size=model_size).transcribe(video_path, progress, beam_size=beam_size)
