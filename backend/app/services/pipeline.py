"""Background job runners: video analysis and clip export.

Each runner opens its own database session (never the request's) and
records status/progress in the database so the API can report it.

Analysis job (ProcessingJob):
    pending -> transcribing -> analysing -> completed | failed | cancelled
Export job (Export):
    pending -> processing -> completed | failed | cancelled
"""

import logging
import os
import threading
import time

from app.database import SessionLocal, Project, Video, ProcessingJob, Transcript, Clip, Export
from app.services.ai.clip_detection import detect_clips
from app.services.ai.clip_detection.v2 import detect_v2
from app.services.ai.coherence import get_coherence_scorer
from app.services.ai.metadata import generate_offline
from app.services.ai import speakers as speaker_service
from app.services.ai.transcription.service import audio_envelope_for_video
from app.services.ai.transcription.service import transcribe_video, TranscriptionCancelled
from app.services.video.service import probe_video, export_clip
from app.settings_store import load_settings
from app.utils.job_manager import job_manager, utcnow

# Options chosen in the request, keyed by export / job id (jobs don't
# survive a restart anyway, see recover_interrupted_jobs).
export_options: dict = {}
process_options: dict = {}

# Transcripts made before the model was recorded were all made with "tiny"
LEGACY_TRANSCRIPT_MODEL = "tiny"


def reusable_transcript(db, video_id: int, model: str):
    """The saved transcript for a video if it was made with `model`, else None."""
    t = db.query(Transcript).filter(Transcript.video_id == video_id).first()
    if t is None or not t.segments:
        return None
    return t if (t.whisper_model or LEGACY_TRANSCRIPT_MODEL) == model else None

logger = logging.getLogger(__name__)


class ProcessingError(Exception):
    """An expected problem with the input (e.g. no audio). Shown to the user;
    logged as a one-line warning instead of a full error trace."""


class _Progress:
    """Throttled progress writer: commits at most every `interval` seconds."""

    def __init__(self, db, job: ProcessingJob, cancel: threading.Event, interval: float = 2.0):
        self.db, self.job, self.cancel, self.interval = db, job, cancel, interval
        self._last = 0.0

    def __call__(self, percent: float, message: str, status: str | None = None, force: bool = False):
        if self.cancel.is_set():
            raise TranscriptionCancelled()
        now = time.monotonic()
        # Always record a new step (message/status change); throttle pure
        # percentage updates so long jobs don't commit every segment.
        changed = message != self.job.message or (status and status != self.job.status)
        if not force and not changed and now - self._last < self.interval:
            return
        self._last = now
        self.job.progress = int(max(0, min(100, percent)))
        self.job.message = message
        if status:
            self.job.status = status
        self.db.commit()


def run_processing_job(job_id: int, cancel: threading.Event) -> None:
    db = SessionLocal()
    try:
        job = db.get(ProcessingJob, job_id)
        if job is None:
            return
        project = db.get(Project, job.project_id)
        videos = db.query(Video).filter(Video.project_id == job.project_id).order_by(Video.id).all()
        if project is None or not videos:
            raise ProcessingError("Project or its video no longer exists")

        job.started_at = utcnow()
        project.status = "transcribing"
        progress = _Progress(db, job, cancel)
        progress(0, "Starting", status="transcribing", force=True)

        settings = load_settings()
        from app.services import quotas
        settings.whisper_model = quotas.allowed_whisper_model(settings.whisper_model)   # server: tiny/base only
        opts = process_options.pop(job_id, None) or dict(job.options or {})
        from app.config import TEMP_AUDIO_DIR, TEMP_DIR, TEMP_SEGMENTS_DIR
        from app.services import perf
        run_mode = opts.get("processing_mode") or settings.processing_mode
        mode_cfg = perf.mode(run_mode)
        wanted_clips = int(opts.get("clip_count") or settings.max_clips)
        sampler = perf.ResourceSampler([TEMP_DIR, TEMP_AUDIO_DIR, TEMP_SEGMENTS_DIR]).__enter__()
        selection_notes: list = []
        job.whisper_model = settings.whisper_model
        reused_all = True
        share = 100.0 / len(videos)
        all_clips = []
        new_rows: list = []
        kept_total = 0
        section_note: list = []
        for n, video in enumerate(videos):
            base = n * share

            # 1. Probe (also fills in duration if the upload didn't)
            with sampler.stage("probe"):
                info = probe_video(video.storage_path)
            if not info.get("has_audio"):
                raise ProcessingError(f"'{video.filename}' has no audio track to transcribe")
            if info.get("duration"):
                video.duration = info["duration"]

            # 2. Transcribe (2%..85% of this video's share)
            def on_transcribe(frac: float, msg: str, _b=base):
                progress(_b + share * (0.02 + 0.83 * frac), f"{msg} ({video.filename})")

            saved = None if opts.get("retranscribe") else reusable_transcript(db, video.id, settings.whisper_model)
            if saved is not None:
                # Same video, same model: Whisper would produce the same result
                progress(base + share * 0.85, f"Reusing saved transcript ({video.filename})", force=True)
                if not saved.audio_features:
                    # Transcripts from before Phase 3: measure loudness once (no Whisper)
                    saved.audio_features = audio_envelope_for_video(video.storage_path)
                result = {"segments": saved.segments, "word_timestamps": saved.word_timestamps or [],
                          "audio_features": saved.audio_features}
            else:
                reused_all = False
                with sampler.stage("transcription"):
                    result = transcribe_video(video.storage_path, on_transcribe, model_size=settings.whisper_model,
                                              beam_size=mode_cfg["beam_size"])
                # Replace any previous transcript for this video
                db.query(Transcript).filter(Transcript.video_id == video.id).delete()
                db.add(Transcript(
                    project_id=project.id,
                    video_id=video.id,
                    text=result["text"],
                    language=result["language"],
                    duration=result["duration"],
                    segments=result["segments"],
                    word_timestamps=result["word_timestamps"],
                    whisper_model=settings.whisper_model,
                    audio_features=result.get("audio_features"),
                ))

            # 2b. Speaker detection (optional, experimental). Reuses earlier
            # results for the same transcript and speaker count.
            db.flush()
            t_row = db.query(Transcript).filter(Transcript.video_id == video.id).first()
            want = opts.get("detect_speakers", settings.detect_speakers)
            num = opts.get("num_speakers")
            if want and t_row is not None and speaker_service.available():
                prev = t_row.speaker_info or {}
                if t_row.speaker_segments is None or prev.get("requested_speakers") != num:
                    t0 = time.time()
                    t_row.speaker_segments, t_row.speaker_info = _detect_speakers(
                        video, num, cancel,
                        lambda f, _b=base: progress(_b + share * (0.85 + 0.05 * f),
                                                    f"Detecting speakers ({video.filename})"))
                    job.speaker_seconds = (job.speaker_seconds or 0) + (time.time() - t0)
            elif want and not speaker_service.available():
                logger.info("Speaker detection requested but its models aren't installed; skipped")
            speaker_turns = (t_row.speaker_segments or None) if t_row is not None else None

            # 3. Detect clips
            progress(base + share * 0.9, f"Finding clips ({video.filename})", status="analysing", force=True)

            # Re-analysis keeps the user's work: only untouched suggestions
            # (pending, never edited, never exported) are replaced. Approved,
            # rejected, exported and edited clips stay, and new suggestions
            # avoid their time ranges (so rejected moments aren't re-suggested).
            replaceable, kept = [], []
            for c in db.query(Clip).filter(Clip.video_id == video.id).all():
                has_export = db.query(Export.id).filter(Export.clip_id == c.id).first() is not None
                if c.status == "pending" and not c.user_edited and not has_export and not opts.get("keep_existing"):
                    replaceable.append(c)
                else:
                    kept.append(c)
            for c in replaceable:
                db.delete(c)
            kept_visible = sum(1 for c in kept if c.status != "rejected")
            config = settings.detection_config()
            config.update(opts.get("durations") or {})       # per-run length preset
            exclude = [(c.start_time, c.end_time) for c in kept]
            # "Find N more" keeps everything and looks for N new clips;
            # otherwise N is the total of visible clips for this video.
            limit = wanted_clips if opts.get("keep_existing") else max(0, wanted_clips - kept_visible)
            config["max_clips_per_video"] = max(limit, 1)
            t_det = time.perf_counter()
            if result.get("word_timestamps"):
                # v2: whole sentences + audio/delivery signals, with reasons
                found = detect_v2(result["word_timestamps"], config, envelope=result.get("audio_features"),
                                  exclude=exclude, limit=limit, coherence=get_coherence_scorer(),
                                  speakers=speaker_turns)
            else:
                found = detect_clips(result["segments"], config, exclude=exclude, limit=limit)
            sampler.stages["detection"] = round(sampler.stages.get("detection", 0.0) + time.perf_counter() - t_det, 2)
            if len(found) < limit:
                selection_notes.append(
                    f"{video.filename}: {len(found)} of {limit} requested. The remaining moments either "
                    f"overlapped chosen clips, started mid-thought, or scored under 40% of the best clip, "
                    f"so they were left out instead of padding the list with weak or repeated clips.")
            kept_total += len(kept)

            video_text = " ".join(s.get("text", "") for s in result.get("segments") or [])
            for c in found:
                # Offline titles/description/hashtags (milliseconds); the best
                # hook title replaces the plain first-sentence title.
                meta = generate_offline(c["text"], video_text)
                meta["generated_at"] = utcnow().isoformat()
                new_rows.append(Clip(
                    project_id=project.id,
                    video_id=video.id,
                    start_time=c["start_time"],
                    end_time=c["end_time"],
                    duration=c["duration"],
                    title=(meta["titles"][0] if meta["titles"] else c["title"]),
                    score=c["score"],
                    status="pending",
                    score_details=c.get("details"),
                    social_metadata=meta,
                ))
                db.add(new_rows[-1])
            all_clips.extend(found)

            # 4. Audio-first videos: fetch only the picture for the clips
            from app.services import media_source
            if media_source.is_audio_first(video):
                db.flush()
                wanted = [(c.start_time, c.end_time) for c in db.query(Clip).filter(
                    Clip.video_id == video.id, Clip.status != "rejected")]
                ranges = media_source.merge_ranges(wanted, video.duration)
                db.commit()      # clips are safe even if a section fetch fails
                from app.services.sources import youtube_download as yd

                def on_sections(done, total, _b=base):
                    progress(_b + share * (0.92 + 0.07 * (done / max(1, total))),
                             f"Fetching clip sections {done}/{total} ({video.filename})", force=True)
                try:
                    with sampler.stage("sections"):
                        media_source.fetch_ranges(db, video, ranges, on_sections, cancel.is_set)
                except yd.RetrievalCancelled:
                    raise TranscriptionCancelled()
                except (yd.YouTubeRetrievalError, media_source.MediaUnavailable) as e:
                    # Clips stay; sections are fetched again when previewed/exported
                    logger.warning(f"Section fetch for video {video.id} failed: {e}")
                    section_note.append(str(e))

        db.flush()
        project.clip_count = db.query(Clip).filter(Clip.project_id == project.id).count()
        project.total_duration = sum(v.duration or 0 for v in videos)
        project.status = "ready"
        job.transcript_reused = reused_all
        job.status = "completed"
        job.progress = 100
        kept_note = f"; kept {kept_total} existing clip(s)" if kept_total else ""
        if all_clips:
            job.message = f"Found {len(all_clips)} new clip(s){kept_note}"
        elif kept_total:
            job.message = f"No additional clips found{kept_note}"
        else:
            job.message = f"No clip of {settings.min_clip_duration}-{settings.max_clip_duration} s of speech was found"
        if section_note:
            job.message += f" (clip sections not fetched yet: {section_note[0][:160]})"
        sampler.__exit__(None, None, None)
        job.timings = {**sampler.summary(), "processing_mode": run_mode, "beam_size": mode_cfg["beam_size"],
                       "whisper_model": settings.whisper_model, "requested_clips": wanted_clips,
                       "found_clips": len(all_clips), "transcript_reused": reused_all,
                       "selection_notes": selection_notes,
                       **({"speaker_seconds": round(job.speaker_seconds, 1)} if job.speaker_seconds else {})}
        job.completed_at = utcnow()
        db.commit()
        logger.info(f"Processing job {job_id} completed: {len(all_clips)} clips")
        if opts.get("auto_render") or opts.get("auto_thumbnails"):
            # Progressive delivery: the best clips are rendered first, each one
            # available as soon as it is done; the rest follow in the background.
            try:
                from app.services.assistant.delivery import queue_progressive
                queue_progressive(db, project.id, {**opts, "new_clip_ids": [r.id for r in new_rows]})
            except Exception:
                logger.exception("Could not queue progressive renders")

    except TranscriptionCancelled:
        db.rollback()
        _finish_job(db, job_id, "cancelled", "Cancelled by user")
    except ProcessingError as e:
        logger.warning(f"Processing job {job_id} stopped: {e}")
        db.rollback()
        _finish_job(db, job_id, "failed", str(e))
    except Exception as e:
        logger.exception(f"Processing job {job_id} failed")
        db.rollback()
        _finish_job(db, job_id, "failed", str(e)[:1000])
    finally:
        s = locals().get("sampler")
        if s is not None:
            s._stop.set()
        db.close()


def _detect_speakers(video, num_speakers, cancel: threading.Event, on_progress):
    """Extract the audio once more (a few seconds) and run speaker detection."""
    import os
    import uuid
    from app.config import TEMP_AUDIO_DIR
    from app.services.video.service import extract_audio_wav

    TEMP_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    wav = str(TEMP_AUDIO_DIR / f"audio_{uuid.uuid4().hex}.wav")
    try:
        extract_audio_wav(video.storage_path, wav)
        r = speaker_service.run_on_wav(wav, num_speakers, progress=on_progress, cancelled=cancel.is_set)
    except speaker_service.SpeakerCancelled:
        raise TranscriptionCancelled()
    finally:
        if os.path.exists(wav):
            os.remove(wav)
    return r["segments"], r["info"]


def _finish_job(db, job_id: int, status: str, message: str) -> None:
    job = db.get(ProcessingJob, job_id)
    if job is None:
        return
    job.status = status
    job.message = message
    job.completed_at = utcnow()
    project = db.get(Project, job.project_id)
    if project is not None:
        project.status = status
    db.commit()


def run_export_job(export_id: int, cancel: threading.Event) -> None:
    db = SessionLocal()
    try:
        export = db.get(Export, export_id)
        if export is None:
            return
        if cancel.is_set():
            export.status, export.message = "cancelled", "Cancelled by user"
            db.commit()
            return
        opts = export_options.pop(export_id, None) or dict(export.options or {})
        if opts.get("from_plan"):
            # Queued by the assistant: use the clip's edit plan as it is *now*,
            # so edits made while this render waited are included.
            from app.services.assistant.editing import export_options as plan_options
            clip_now = db.get(Clip, export.clip_id)
            if clip_now is not None:
                opts = {**plan_options(clip_now, opts.get("mode")), "from_plan": True, "mode": opts.get("mode")}
                export.options = opts
        defaults = load_settings()
        t_render = time.perf_counter()
        export.status, export.progress, export.message = "processing", 10, "Rendering"
        db.commit()

        output = export_clip(
            export.clip_id,
            aspect=opts.get("aspect_ratio") or defaults.aspect_ratio,
            burn_subtitles=opts.get("burn_subtitles", defaults.burn_subtitles),
            quality=opts.get("video_quality") or defaults.video_quality,
            caption_options=opts.get("captions"),
            reframe_mode=opts.get("reframe") or defaults.reframe_mode,
            tighten=opts.get("tighten") if opts.get("tighten") is not None else {
                "remove_pauses": defaults.remove_pauses, "max_pause": defaults.max_pause,
                "remove_fillers": defaults.remove_fillers},
            normalize_audio=opts.get("normalize_audio", defaults.normalize_audio),
            resolution=opts.get("resolution") or defaults.export_resolution,
            fps=opts.get("fps") or defaults.export_fps,
            # "" in the request means "no branding" for this export
            brand_kit_id=opts["brand_kit_id"] if "brand_kit_id" in opts else defaults.brand_kit_id,
            music=opts.get("music"),
            fades=bool(opts.get("fades")),
        )
        if not os.path.isfile(output) or os.path.getsize(output) < 1024:
            raise RuntimeError("The render finished but the output file is missing or empty")

        clip = db.get(Clip, export.clip_id)
        export.render_seconds = round(time.perf_counter() - t_render, 2)
        export.export_path = output
        export.status = "completed"
        export.progress = 100
        export.message = f"Saved to {output}"
        export.completed_at = utcnow()
        if clip is not None:
            clip.export_path = output
            clip.status = "exported"
            if opts.get("captions"):
                clip.caption_settings = {**(clip.caption_settings or {}), **opts["captions"]}
        db.commit()
    except Exception as e:
        logger.exception(f"Export job {export_id} failed")
        db.rollback()
        export = db.get(Export, export_id)
        if export is not None:
            export.status, export.message = "failed", str(e)[:1000]
            export.completed_at = utcnow()
            db.commit()
    finally:
        db.close()


def recover_interrupted_jobs(resumed=()) -> None:
    """Mark work left queued or running by the last run as failed, so the UI
    doesn't wait forever. Jobs the queue is resuming (server mode, see
    JobManager.recover) are passed in `resumed` and left alone."""
    keep = set(resumed)
    db = SessionLocal()
    try:
        msg = "Interrupted: the server restarted before this job finished. Start it again."
        for job in db.query(ProcessingJob).filter(
            ProcessingJob.status.in_(["pending", "transcribing", "analysing"])
        ):
            if ("process", job.id) in keep:
                continue
            job.status, job.message, job.completed_at = "failed", msg, utcnow()
            project = db.get(Project, job.project_id)
            if project is not None and project.status in ("transcribing", "analysing", "queued"):
                project.status = "failed"
        for export in db.query(Export).filter(Export.status.in_(["pending", "processing"])):
            if ("export", export.id) in keep:
                continue
            export.status, export.message, export.completed_at = "failed", msg, utcnow()
        from app.database import UrlImport
        for imp in db.query(UrlImport).filter(UrlImport.status.in_(["pending", "downloading", "checking"])):
            if ("url_import", imp.id) in keep:
                continue
            imp.status, imp.message, imp.completed_at = "failed", msg, utcnow()
        from app.database import AssistantTask, YouTubePackage
        for pkg in db.query(YouTubePackage).filter(YouTubePackage.status.in_(["pending", "processing"])):
            if ("youtube_package", pkg.id) in keep:
                continue
            pkg.status, pkg.message, pkg.completed_at = "failed", msg, utcnow()
        for task in db.query(AssistantTask).filter(AssistantTask.status.in_(["pending", "processing"])):
            if ("assistant_task", task.id) in keep:
                continue
            task.status, task.message, task.completed_at = "failed", msg, utcnow()
        from app.database import ZipJob
        for z in db.query(ZipJob).filter(ZipJob.status.in_(["pending", "processing"])):
            if ("zip", z.id) not in keep:
                z.status, z.message, z.completed_at = "failed", msg, utcnow()
        db.commit()
    finally:
        db.close()


def clean_leftover_files() -> list:
    """Remove files left by jobs that were interrupted (crash, restart or a
    disconnected drive). Only ClipPilot's own temp patterns are touched, and
    this runs at startup before any job can start."""
    import glob
    import os
    from app.config import CLIPPILOT_STORAGE, TEMP_DIR, UPLOADS_DIR

    patterns = [
        str(TEMP_DIR / "audio_*.wav"),
        str(TEMP_DIR / "audio" / "audio_*.wav"),
        str(TEMP_DIR / "segments" / "sect_*"),
        str(TEMP_DIR / "subs_*.ass"),
        str(TEMP_DIR / "render_*"),
        str(TEMP_DIR / "thumb_*.jpg"),
        str(TEMP_DIR / "previews" / "*"),
        str(UPLOADS_DIR / "*.part.*"),
        str(CLIPPILOT_STORAGE / "brand" / "files" / "*.part*"),
    ]
    removed = []
    # Interrupted YouTube downloads leave a private yt-dlp work folder
    import shutil
    for path in glob.glob(str(TEMP_DIR / "ytdl_*")):
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
            if not os.path.exists(path):
                removed.append(path)
    for pattern in patterns:
        for path in glob.glob(pattern):
            try:
                os.remove(path)
                removed.append(path)
            except OSError as e:
                logger.warning(f"Could not remove leftover {path}: {e}")
    if removed:
        logger.info(f"Removed {len(removed)} leftover temp file(s)")
    return removed


def _project_owner(db, project_id):
    p = db.get(Project, project_id) if project_id else None
    return p.owner_id if p is not None else None


def _clip_owner(db, clip_id):
    c = db.get(Clip, clip_id) if clip_id else None
    return _project_owner(db, c.project_id) if c is not None else None


def _sync_project(db, job, status):
    """A processing job's project shows the same state while it waits or fails."""
    project = db.get(Project, job.project_id)
    if project is not None:
        if status == "pending":
            project.status = "queued"
        elif status == "failed":
            project.status = "failed"


def register_jobs() -> None:
    """Background work and what each kind needs from the queue: the row it
    reports on (for retries and waiting messages) and who it belongs to."""
    from app.database import AssistantTask, UrlImport, YouTubePackage, ZipJob
    from app.services.ai.llm import run_metadata_job
    from app.services.assistant.tasks import run_assistant_task
    from app.services.sources.url_jobs import run_url_import
    from app.services.studio.package import run_package_job
    from app.services.zips import run_zip_job
    from app.utils.job_manager import import_manager, light_manager

    job_manager.register("process", run_processing_job, model=ProcessingJob, sync=_sync_project,
                         owner=lambda db, i: _project_owner(db, getattr(db.get(ProcessingJob, i), "project_id", None)))
    job_manager.register("export", run_export_job, model=Export,
                         owner=lambda db, i: _clip_owner(db, getattr(db.get(Export, i), "clip_id", None)))
    # Optional local AI titles: the clip itself is the item (no status row), so no retries
    job_manager.register("metadata_ai", run_metadata_job, retries=0, owner=_clip_owner)
    job_manager.register("youtube_package", run_package_job, model=YouTubePackage,
                         owner=lambda db, i: _clip_owner(db, getattr(db.get(YouTubePackage, i), "clip_id", None)))
    job_manager.register("assistant_task", run_assistant_task, model=AssistantTask,
                         owner=lambda db, i: getattr(db.get(AssistantTask, i), "owner_id", None))
    import_manager.register("url_import", run_url_import, model=UrlImport,
                            owner=lambda db, i: getattr(db.get(UrlImport, i), "owner_id", None))
    light_manager.register("zip", run_zip_job, model=ZipJob, retries=1,
                           owner=lambda db, i: getattr(db.get(ZipJob, i), "owner_id", None))
