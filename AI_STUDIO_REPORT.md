# ClipPilot AI 2.0 — AI Editing Assistant: report

Branch `feature/creator-studio` (uncommitted; includes the earlier Creator Studio work).
Tested on 2026-12-08 on this PC (4 CPU threads, Whisper `tiny` int8, FFmpeg `h264_qsv`).

## 1. What was added

### Clip count (the five-clip limit is gone)
* The limit came from `settings.max_clips` (default 5, max 20). It can now be set **per analysis** from 1 to 50: a "How many clips" control (5/10/15/20/30/any), from chat ("find 15 clips"), and up to 50 in Settings.
* "Keep all current clips and find additional ones" (`keep_existing`; chat: "find 10 more clips").
* Clips are still ranked, non-overlapping and sentence-complete (detection v2). If fewer strong moments exist, ClipPilot returns fewer and **says why**, instead of padding the list. Example, live: *"3 of 10 requested. The remaining moments either overlapped chosen clips, started mid-thought, or scored under 40% of the best clip…"*

### AI Editing Assistant (`/assistant`)
* **Layout:**
  * Chat on the left: messages, an action status for every step, a "Working on it…" indicator, Undo, and a Music button.
  * Preview in the centre: the rendered clip, or the original section until it is rendered.
  * Clip timeline strip at the bottom: rank, thumbnail, duration, render state.
  * Properties / History / Speed tabs on the right, plus a live activity feed.
* **Structured action system** (`backend/app/services/assistant/`):
  * `parser.py`: local, rule-based interpretation of instructions. Several instructions per message are run in order.
  * `engine.py`: for each action, resolve which clips → validate → execute → **verify** → reply.
    * Edits save an undo snapshot first. Then they are read back from the database and only reported **"Done · verified"** if the saved state matches; otherwise they are rolled back.
    * Long work (renders, thumbnails, packages, clip search, YouTube retrieval) is reported **"Queued"** with real job IDs. The activity feed shows the real status and checks that finished files exist.
    * If a step fails, the later steps are not run, and the reply says so.
  * Actions:
    * find clips; best-N first then the rest; render
    * aspect ratio; speaker framing (auto / centre / split); move crop left/right
    * captions: style, position, size, uppercase, keyword highlight, box, outline, off
    * remove pauses and filler words; normalise audio; fades; background music (your own file)
    * trim and shorten (sentence-aware, never mid-word)
    * thumbnails: create and revise (text, another frame, bigger/smaller text, darker/brighter, more attractive, more professional, style)
    * titles, set title, descriptions, hashtags/tags; YouTube package
    * speed mode; undo, restore version N, history; status, help, "what is this video about", select clip
    * paste a YouTube link: details are checked, then it is retrieved only after you reply "yes"
* **Style presets:** professional podcast, YouTube Short, energetic, clean educational. Each one sets aspect, framing, caption style, pause/filler removal, loudness and fades together. Music is added only if you uploaded a track.
* **Undo / history:**
  * Every assistant edit stores a snapshot (`clip_revisions`).
  * Undo restores the last edit; "restore version N" undoes everything after N, and version 0 is the original.
  * Source videos are never modified.
  * Only clips that already had a rendered file are re-rendered after an edit; other clips are not touched.
* **Smart re-rendering:**
  * A render waiting in the queue reads the clip's *latest* edit plan when it starts, so several quick edits produce one render, not several.
  * A render already running finishes, and a fresh one is queued after it.

### Speed engine
* **Processing modes** (chat or the Fast / Balanced / High control):

  | Mode | Whisper beam | Render | Loudness pass | Default framing |
  |---|---|---|---|---|
  | Fast | 1 | 720p, low | no | centre crop |
  | Balanced (the previous defaults) | 2 | 1080p, medium | yes | as set |
  | High | 5 | 1080p, high | yes | as set |

* **Progressive generation:** after analysis, the best 5 clips are rendered first, then thumbnails, then the rest. Clips appear in the timeline as each file is verified.
* **Performance monitoring:** each analysis stores timings in `processing_jobs.timings`, shown in the Speed tab:
  * probe, transcription, detection and section-retrieval time
  * peak backend RAM and peak temp storage
  * Whisper model and beam, transcript reuse
  * clips requested vs. found, and why
* Each render stores its `render_seconds`.
* Kept from before: model reuse, int8 inference, CPU threads, transcript reuse, a single FIFO worker for 8 GB RAM, cancel and duplicate prevention.
* New: **Retry** for failed or cancelled exports (`POST /api/exports/{id}/retry`, button in batch export).

### Other
* **Navigation:** Dashboard, My Videos, AI Editing Assistant, Clips, Thumbnails, Creator Studio, Exports (then Activity, Settings).
* **New Thumbnails page:** every clip's thumbnail, with "Create for all clips" (a real queued task), revise with the assistant, design by hand, and download.
* **Background music:** you upload a track you own or have a licence for. It is validated with FFprobe and stored in `ClipPilotData\music` (D:). It is looped under the clip at the chosen volume and faded out. No music is bundled or downloaded.
* **Fixed along the way:**
  * The "Ready to analyse" screen never sent the speaker-detection choice to the backend.
  * RAM measurement returned nothing on 64-bit Windows (ctypes handle types).
  * Deleting a clip now also deletes its undo snapshots.
  * The chat page crashed in current Chromium (`scrollIntoView` now returns a Promise, which React treated as a cleanup function).

## 2. Files

**New**
* `backend/app/services/perf.py`: processing modes, RAM/temp sampler, stage timers
* `backend/app/services/assistant/`: `parser.py`, `engine.py`, `editing.py` (edit plans, snapshots, trimming), `delivery.py` (render queueing, progressive order), `tasks.py` (thumbnail batch work)
* `backend/app/api/assistant.py`: `/api/assistant/*`
* `backend/tests/test_assistant.py` (25 tests), `tests/e2e_assistant.py`, `tests/bench_modes.py`
* `frontend/src/pages/Assistant.tsx`, `frontend/src/pages/Thumbnails.tsx`

**Changed**
* Backend: `database.py` (new tables `assistant_sessions`, `assistant_messages`, `clip_revisions`, `assistant_tasks`; columns `clips.edit_settings`, `exports.options/render_seconds`, `processing_jobs.options/timings`, `url_imports.analysis_options`), `pipeline.py`, `api/process.py`, `api/exports.py`, `api/clips.py`, `video/service.py` (music, fades), `transcription/service.py` (beam size), `settings_store.py`, `config.py` (`MUSIC_DIR`), `sources/url_jobs.py`, `main.py`
* Frontend: `api.ts`, `App.tsx`, `layout.tsx`, `AnalysisConfirm.tsx`, `BatchExport.tsx`

The database migrations are additive. Backups were made automatically: `backend/app/database.db.bak-20261208-212709` and `…-213814`.

**Dependencies:** none added (no new Python or npm packages).

## 3. Test results (all run on this PC)

**Unit tests:** `python -m unittest discover -s tests -p "test_*.py"` → **164 tests, all passing**. This includes 25 new assistant tests:
* parser
* verified edits, undo, restore version
* active-clip targeting, bad clip numbers, failure stopping later steps
* presets, music refusal
* re-render only clips that already have a file
* clip-search job options, mode used for renders
* render dedupe, progressive order (top 3 → thumbnails → rest)
* a waiting render using an edit made after it was queued
* modes, RAM sampler

**Live end-to-end** (`tests/e2e_assistant.py`, real server, project "talk_test", 118 s video, everything through the chat API): **48 / 48 checks passed.**

| Checklist item | Result |
|---|---|
| Chat answers; unknown instructions reported honestly | pass |
| "Find 10 interesting clips" (fast mode) | 3 found, with the honest shortfall note |
| Progressive: best clips first | ready in rank order 1, 2, 3; first clip watchable **15.2 s** after the request (transcript reused), all 3 in 39.7 s |
| Fast mode output | 720×1280 file verified with FFprobe |
| "Make all clips vertical and add karaoke captions at the top" | both verified in the DB; all 3 rendered clips re-queued |
| "Shorten clip 1 to 20 seconds" | 17.2 s, ends on a sentence end |
| Podcast preset; fillers + audio; undo | pass; undo reverted the audio change |
| History; "make clip 99 square" | listed; rejected with a clear message |
| Music without an upload | refused (needs your own track) |
| Music after uploading a generated test tone, plus fades | applied, re-rendered: **1080×1920, 17.2 s, audio present** |
| "Create thumbnails for every clip" | 3/3 real 1280×720 JPEGs |
| Revisions: text "SECRET TO SPEED", another frame, bigger text, darker, more professional | each completed; the clip's thumbnail file changed |
| Titles (from transcript), set title, descriptions + hashtags, "what is this video about" | pass |
| "Prepare clip 1 for YouTube" | package completed |
| Status | pass |

The full log is in `ClipPilotData\e2e_assistant_log.txt`. The new page was also opened in the browser and renders the chat, preview, timeline and properties correctly.

## 4. Before/after benchmarks (measured, `tests/bench_modes.py`)

Setup:
* Same 118.8 s video, same 17.2 s clip, 2 runs each; the best run is shown and both runs are in the JSON.
* "Before" is exactly what ClipPilot did until now (= Balanced).
* Results file: `ClipPilotData\benchmarks\bench_modes_*.json`.

| Transcription (Whisper tiny, int8, 4 threads) | Time (best) | Speed vs. real time | Words | Word agreement with beam 5 | Peak RAM |
|---|---|---|---|---|---|
| Before (beam 2) | 24.5 s | 4.8× | 303 | 100% | 319 MB |
| **Fast (beam 1)** | **13.7 s** | **8.7×** | 303 | 99% | 298 MB |
| High (beam 5) | 22.7 s* | 5.2× | 303 | — | 315 MB |

| Render (9:16, captions) | Time (best) | File |
|---|---|---|
| Before (1080p medium, loudness pass) | 8.2 s | 5.1 MB |
| **Fast (720p low, no loudness pass)** | **4.0 s** | 1.8 MB |
| High (1080p high, loudness pass) | 7.9 s | 7.6 MB |

Notes:
* Fast mode cut transcription by about 44% and rendering by about 52% on this test, with 99% the same words.
* \*Run-to-run variation on this laptop is large: the High runs took 31.6 s and 22.7 s. Read High vs. Before as "about the same here", not as "High is faster".
* Loading the Whisper model once takes 7.2 s. It stays loaded between jobs.
* Reusing a saved transcript is the biggest win: analysis took **3.1 s** instead of about 36 s when re-run on the same video.

## 5. Limitations (honest)

* **Language understanding is local rules, not a language model.** It understands the instruction types listed in Help, in many phrasings, but not free conversation. Anything it doesn't recognise is answered with "I didn't recognise…".
  * A local LLM (Qwen2.5-1.5B via llama-server) exists in the project for metadata, but it is **not** used in chat. It would need about 1.5 GB of RAM while loaded, and replies would slow to seconds on this laptop.
  * No paid or cloud AI is used. If you want an external model later, it would need an API key and is billed per use; nothing was added.
* Only the Whisper `tiny` model is installed. The modes change beam size, not the model. Larger models would need an approved download (about 75–460 MB) and more RAM.
* Speaker framing uses face detection on sampled frames, with a centre crop when no face is found. It is not full subject tracking.
* Transitions are fade in/out only. There is no bundled music library: you add your own licensed track.
* **No direct YouTube publishing:** there is no authorised YouTube API connection. Packages are prepared for you to upload.
* Titles, descriptions and tags are built from the clip's transcript with transparent rules, and are editable. "New titles" re-runs the same rules, so it may suggest the same ideas.
* Re-rendering a clip in the same format replaces that clip's previous render file (the existing export naming). Original videos are never touched.
* One job runs at a time (to stay within 8 GB of RAM). "Progressive" means queue order, not parallel rendering.
* Test cleanup: the 3 clips created by the first (interrupted) e2e run on the test project "talk_test" were deleted through the app's delete-clip endpoint before re-running. No other projects were changed.

## 6. Start

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; .\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open http://127.0.0.1:8000 and choose **AI Editing Assistant** (the frontend is already built into `frontend/dist`).
After changing frontend code, run `npm run build` in `frontend`.

To re-run the tests:
* Unit: `.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"`
* Live (backend running): `.\venv\Scripts\python.exe tests\e2e_assistant.py <project_id>`
* Benchmark: `.\venv\Scripts\python.exe tests\bench_modes.py <clip_id> 2`
