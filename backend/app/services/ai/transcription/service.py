"""Transcription service for ClipPilot AI using Faster-Whisper."""

import asyncio
import logging
import os
import tempfile
from typing import Optional, List, Dict, Any

from faster_whisper import WhisperModel

from app.database import get_db, Video, Transcript

logger = logging.getLogger(__name__)


# Module-level function for API compatibility
async def transcribe_video(video_path: str, video_id: int, db_session_factory) -> Optional[Dict[str, Any]]:
    """
    Transcribe a video file using Faster-Whisper.

    Args:
        video_path: Path to the video file
        video_id: Database video ID
        db_session_factory: Function to create a database session

    Returns:
        Transcription result dict or None on failure
    """
    service = TranscriptionService()
    db = db_session_factory()
    try:
        return await service.transcribe(video_path, db)
    finally:
        db.close()


class TranscriptionService:
    """Service for transcribing video audio using Faster-Whisper."""

    def __init__(self, model_size: str = "tiny", language: str = "en"):
        self.model_size = model_size
        self.language = language
        self.model = None
        self._load_model()

    def _load_model(self):
        """Load the Faster-Whisper model."""
        try:
            # Use CPU int8 inference for efficiency on 8 GB RAM systems
            self.model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8",
            )
            logger.info(f"Loaded Faster-Whisper model: {self.model_size} (int8, CPU)")
        except Exception as e:
            logger.error(f"Failed to load Whisper model: {e}")
            self.model = None

    async def transcribe(
        self,
        video_path: str,
        db,
    ) -> Optional[Dict[str, Any]]:
        """
        Transcribe a video file.

        Args:
            video_path: Path to the video file
            db: Database session

        Returns:
            Transcription result dict or None on failure
        """
        if not self.model:
            logger.error("Whisper model not loaded")
            return None

        # Extract audio using FFmpeg and save to temp file
        audio_path = None
        try:
            # Use FFmpeg to extract audio track
            audio_path = await self._extract_audio(video_path)

            # Transcribe using Faster-Whisper
            segments, info = self.model.transcribe(
                audio_path,
                language=self.language if self.language != "en" else None,
                beam_size=5,
                vad_filter=True,
                without_timestamps=False,
            )

            # Collect segments with timestamps
            segment_list = []
            word_timestamps = []

            for segment in segments:
                segment_dict = {
                    "start": round(segment.start, 2),
                    "end": round(segment.end, 2),
                    "text": segment.text.strip(),
                }
                segment_list.append(segment_dict)

                # Collect word-level timestamps if available
                if hasattr(segment, "words") and segment.words:
                    for word in segment.words:
                        word_timestamps.append(
                            {
                                "word": word.word,
                                "start": round(word.start, 2),
                                "end": round(word.end, 2),
                            }
                        )

            # Clean up temporary audio file
            if audio_path and os.path.exists(audio_path):
                try:
                    os.remove(audio_path)
                except:
                    pass

            # Get video duration for reference
            from moviepy.editor import VideoFileClip
            duration = 0.0
            try:
                with VideoFileClip(video_path) as clip:
                    duration = round(clip.duration, 2)
            except:
                pass

            # Build result
            result = {
                "text": " ".join(s["text"] for s in segment_list),
                "language": info.language if info else self.language,
                "duration": round(info.duration, 2) if info else duration,
                "segments": segment_list,
                "word_timestamps": word_timestamps,
            }

            # Store transcript in database
            transcript = Transcript(
                project_id=clip.project_id if hasattr(clip, 'project_id') else 1,
                video_id=clip.id if hasattr(clip, 'id') else 1,
                text=result["text"],
                language=result["language"],
                duration=result["duration"],
                segments=result["segments"],
                word_timestamps=result["word_timestamps"],
            )
            db.add(transcript)
            db.commit()

            logger.info(
                f"Transcription complete: {len(segment_list)} segments, "
                f"language: {result['language']}"
            )

            return result

        except Exception as e:
            logger.error(f"Transcription error: {e}")
            # Clean up audio file on error
            if audio_path and os.path.exists(audio_path):
                try:
                    os.remove(audio_path)
                except:
                    pass
            return None

    async def _extract_audio(self, video_path: str) -> Optional[str]:
        """
        Extract audio from video using FFmpeg.

        Args:
            video_path: Path to video file

        Returns:
            Path to extracted audio file
        """
        import subprocess

        # Create temp audio file
        audio_fd, audio_path = tempfile.mkstemp(suffix=".wav")
        os.close(audio_fd)

        try:
            # Use FFmpeg to extract audio
            subprocess.run(
                [
                    "ffmpeg",
                    "-i",
                    video_path,
                    "-vn",  # No video
                    "-acodec",
                    "pcm_s16le",  # WAV format
                    "-ar",
                    "16000",  # 16kHz sample rate
                    "-ac",
                    "1",  # Mono
                    "-y",  # Overwrite output
                    audio_path,
                ],
                check=True,
                capture_output=True,
            )
            return audio_path
        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg audio extraction failed: {e}")
            # Clean up
            if os.path.exists(audio_path):
                os.remove(audio_path)
            return None