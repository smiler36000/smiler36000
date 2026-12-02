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
    TEMP_DIR,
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
                TranscriptionService._model = WhisperModel(
                    self.model_size,
                    device=WHISPER_DEVICE,
                    compute_type=WHISPER_COMPUTE_TYPE,
                    cpu_threads=WHISPER_CPU_THREADS,
                    download_root=str(WHISPER_MODELS_DIR),
                )
                TranscriptionService._model_key = key
            return TranscriptionService._model

    def transcribe(
        self,
        video_path: str,
        progress: Optional[ProgressCallback] = None,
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
        audio_path = str(TEMP_DIR / f"audio_{uuid.uuid4().hex}.wav")
        try:
            report(0.0, "Extracting audio")
            extract_audio_wav(video_path, audio_path)

            report(0.02, "Loading speech model (the first run downloads it, ~75 MB)")
            model = self._get_model()

            segments_iter, info = model.transcribe(
                audio_path,
                language=self.language,
                beam_size=WHISPER_BEAM_SIZE,
                vad_filter=True,
                word_timestamps=True,
            )
            total = float(info.duration or 0.0)

            segment_list = []
            word_timestamps = []
            # Segments are produced lazily: iterate to actually transcribe
            for seg in segments_iter:
                text = seg.text.strip()
                if text:
                    segment_list.append(
                        {"start": round(seg.start, 2), "end": round(seg.end, 2), "text": text}
                    )
                for w in seg.words or []:
                    word_timestamps.append(
                        {"word": w.word, "start": round(w.start, 2), "end": round(w.end, 2)}
                    )
                if total > 0:
                    report(min(seg.end / total, 1.0), "Transcribing")

            result = {
                "text": " ".join(s["text"] for s in segment_list),
                "language": info.language or "unknown",
                "duration": round(total, 2),
                "segments": segment_list,
                "word_timestamps": word_timestamps,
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


def transcribe_video(video_path: str, progress: Optional[ProgressCallback] = None) -> Dict[str, Any]:
    """Module-level helper used by the processing pipeline."""
    return TranscriptionService().transcribe(video_path, progress)
