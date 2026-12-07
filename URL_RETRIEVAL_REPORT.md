# URL Video Retrieval — Implementation & Test Report

Date: 2026-12-06  
Project: `D:\CLIP PLOTAI\ClipPilot AI`  
Backup point: Git tag `backup/pre-retrieval-overhaul-2026-12-05`  
Working branch: `feature/creator-sources`

## 1. What was implemented

The existing URL-first flow was extended into a modular retrieval layer:

```
frontend UrlImport
  → POST /api/sources/url/check          identify provider, no download
  → POST /api/sources/url/import         resolve link, queue retrieval
  → import worker (one download at a time)
      → SSRF-safe HTTPS downloader
      → Content-Type / signature / size checks
      → FFprobe validation
      → project + video row
      → optional automatic analysis job
  → Whisper transcription
  → clip detection
  → Clip Finder / editor / export
```

### New backend architecture

`backend/app/services/retrieval/`

- `base.py` — `Inspection`, `ProviderInfo`, user-facing errors.
- `service.py` — provider selection, `inspect_source()`, `prepare_import()`, provider catalogue.
- `providers/`:
  - `youtube.py` — validates a YouTube video, fetches public oEmbed metadata, returns `retrievable: false`; never fetches media.
  - `google_drive.py` — converts public Drive file links to the official `drive.usercontent.google.com/download` endpoint, preserving `resourcekey`.
  - `dropbox.py` — converts public Dropbox links to the documented `dl=1` form, preserving `rlkey`/`st`.
  - `archive_org.py` — resolves `archive.org/details/<id>` through the official metadata API and chooses a real video file (with a 2 GB limit).
  - `wikimedia.py` — resolves `commons.wikimedia.org/wiki/File:…` through Commons' official `Special:Redirect/file` endpoint.
  - `direct.py` — direct HTTPS video files and known free-licence collections; blocked platforms get a clear explanation.

All providers eventually use the existing shared downloader in
`backend/app/services/sources/url_import.py`, so every path keeps:

- HTTPS-only, standard port, no credentials, no local/IP/private hosts;
- DNS answers re-checked and pinned, every redirect re-checked (max 5);
- no cookies, no login, no proxy bypass, no DRM/restriction bypass;
- 2 GB limit before and during download, free-space check on D:;
- video content type / file signature checks;
- FFprobe validation before the file becomes a project video.

### API

- `GET /api/sources/providers` — machine-readable provider capabilities.
- `POST /api/sources/url/check` — returns provider, method, `retrievable`, normalized URL, permission requirement.
- `POST /api/sources/url/import` — resolves and queues the real retrieval.
- Existing status/cancel endpoints retained.
- Import records now store `provider` and `retrieval_method` (additive SQLite migration with automatic backup).

### Reliability / 8 GB behaviour

- Downloads remain on the separate single import worker; analyses/exports use the existing single worker. No two heavy jobs compete for RAM.
- Duplicate active imports are blocked under a lock.
- Cancellation during download or checking removes the `.part` file.
- A cancel pressed while the connection is still opening is now reported as **cancelled** (not “failed” if the socket later times out); the worker refuses to start downloading or create a project after a cancel.
- A cancel/crash after FFprobe but before the project commit removes the final upload file.
- Startup cleanup already removes `*.part.*`; this was verified.
- Nothing is written to C:; uploads/temp/exports/models remain under `D:\CLIP PLOTAI\ClipPilotData`.

### Clip detection

The pipeline uses the existing local detector (`backend/app/services/ai/clip_detection/v2.py`) after Whisper:

- Sentences are rebuilt from word timestamps, so clips start at the beginning of a sentence and end at the end of one (punctuation, long pauses and a length cap).
- Each candidate window is scored locally: transcript signals (questions, hooks, surprise, storytelling, emotion, reactions), opening hook, clean ending/takeaway, duration, loudness energy relative to the video, speaking pace, optional topic coherence (local MiniLM) and optional speaker turns (question-and-answer bonus; penalty when a clip opens on an answer whose question is cut off).
- Mid-thought starters (“And…”, “So…”) are only used when nothing better fits; weak filler below 40% of the best score is dropped.
- Every clip keeps its actual transcript text and a title derived from its first spoken sentence. No statement or event is invented.
- Per-run presets still override the window: Auto, 15–30 s, 30–60 s, 60–90 s.


### Frontend

`frontend/src/components/UrlImport.tsx`:

- One URL input, Get Clips button and preserved length presets (Auto, 15–30, 30–60, 60–90 s).
- Provider-aware status (Drive/Dropbox/Commons/Archive/direct/licensed).
- Real import progress, cancellation and clear failure messages.
- YouTube card distinguishes **metadata retrieved** from **video content not retrieved**, shows the public title/channel when oEmbed succeeds, and links only to YouTube's official owner routes.
- No dead backend buttons were added.

## 2. Which providers actually work

| Provider | Status | Verification |
|---|---|---|
| Direct HTTPS MP4/MOV/MKV/WebM | Works | Full live end-to-end test with a 16 MB public-domain Wikimedia file. |
| Wikimedia Commons direct file | Works | Full live retrieval → FFprobe → Whisper → 5 clips → export/download. |
| Wikimedia Commons `File:` page | Works | Live conversion and HEAD: Commons redirect → `upload.wikimedia.org` 200 `video/webm`. |
| Internet Archive item page | Works | Live metadata resolution for `BigBuckBunny_124` → 61,878,609-byte MP4; HEAD returned 200 `video/mp4`. Full archive download was not run in this pass. |
| Internet Archive direct file | Works (same shared downloader) | Covered by direct-file rules and provider tests. |
| Google Drive public share link | Implemented; link conversion tested | No live public Drive test file was available. Actual retrieval depends on the file being shared with “Anyone with the link”. Private/sign-in links are refused. |
| Dropbox public share link | Implemented; link conversion tested | No live public Dropbox test file was available. Actual retrieval depends on the link still being active. Private/expired links are refused. |
| Pexels / Pixabay / NASA direct files | Licensed list | Same shared downloader; check each video's licence. |
| YouTube | **Metadata only** | Live oEmbed returned title/channel for `vsAAOuF2670`; `content_retrieved` is explicitly false. Import is refused. |
| TikTok / Instagram / Facebook / X / Twitch / Vimeo / Dailymotion | Refused | Clear explanation; no bypass implemented. |

## 3. Can public YouTube URLs be processed through an authorised method?

**No.** The investigation confirmed:

- YouTube Data API v3 provides metadata (title, description, channel, duration, thumbnails, etc.), **not media streams**.
- oEmbed provides title/author/thumbnail metadata only.
- YouTube's terms do not permit third-party downloading except through YouTube's own features, e.g. an owner downloading their own upload in YouTube Studio or Google Takeout.
- There is no official public API that returns the video file for an arbitrary public YouTube URL.
- A “licensed provider” route would require a commercial/contractual arrangement with a provider that has the necessary rights; none is bundled here.

ClipPilot therefore:

1. validates the YouTube link;
2. retrieves public metadata through the official oEmbed endpoint;
3. reports `retrievable: false`, `metadata_retrieved: true` (when available), `content_retrieved: false`;
4. never substitutes a thumbnail, page HTML or metadata for the video;
5. points the owner to YouTube Studio / Google Takeout, and other users to asking the creator for the original file.

## 4. API keys, permissions, approvals and costs

- Implemented providers: **no API keys, no paid APIs, no cloud service, no cost**.
- YouTube metadata: official oEmbed, **no key**. An optional YouTube Data API v3 key would only add richer metadata; it would not provide video files.
- YouTube content for arbitrary public videos: requires an authorised/licensed arrangement; not available in this build.
- Google Drive / Dropbox: no OAuth or API key is used. Only **public share links** are supported. Private links would require account authorization; that was deliberately not added.
- Internet Archive / Wikimedia Commons: public APIs/redirects only, no key.

## 5. Unsupported / limitations

- Arbitrary public YouTube download/processing.
- Private Google Drive/Dropbox files that require sign-in.
- DRM-protected, paywalled, login-only or access-controlled media.
- Platform links whose terms prohibit third-party downloading.
- Live Google Drive/Dropbox end-to-end retrieval was not run because no authorised public test links were supplied. Their URL conversion and permission rules are unit-tested; a bad/restricted link produces the backend's clear error.

## 6. Tests run

### Build / typecheck

- `npm run build` — **passed** (Vite 8.3.8).
- `npm run typecheck` — **passed** (`tsc --noEmit`).

### Backend unit tests

```powershell
cd backend
.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

**Result: 122 tests passed, 0 failed.**  
This includes 16 new retrieval tests covering provider selection, Drive/Dropbox normalisation, YouTube metadata-only behaviour, Internet Archive metadata, Commons redirects, permissions and lookalike-host safety.

### Live end-to-end URL test

```powershell
cd backend
.\venv\Scripts\python.exe tests\e2e_url_retrieval.py
```

Default source: public-domain NASA interview on Wikimedia Commons (16.0 MB, 140.881 s, VP9/Opus).

**Result: ALL PASSED**

- provider identified: `direct` / Wikimedia Commons licensed;
- actual video retrieved (not metadata/page): 16.0 MB;
- FFprobe: 1280×720, VP9 video, Opus audio, duration 140.881 s;
- media stream returned HTTP 206 with real MP4/WebM signature bytes;
- automatic Whisper + clip detection completed in ~48 s;
- 5 real clips generated, each with transcript text;
- clip thumbnail rendered as JPEG;
- clip edited/approved;
- 9:16 MP4 export completed in ~41 s, 5,291,318 bytes, downloaded successfully;
- second import cancelled; status `cancelled` and no `.part.download` file left;
- created project deleted afterwards.

### YouTube live check

`POST /api/sources/url/check` with `https://youtu.be/vsAAOuF2670` and metadata lookup:

- official oEmbed metadata retrieved: title and channel (NASA Johnson);
- `metadata_retrieved: true`;
- `content_retrieved: false`;
- `retrievable: false`;
- import refused with explanation.

## 7. Files changed / added

Added:

- `backend/app/services/retrieval/__init__.py`
- `backend/app/services/retrieval/base.py`
- `backend/app/services/retrieval/service.py`
- `backend/app/services/retrieval/providers/__init__.py`
- `backend/app/services/retrieval/providers/youtube.py`
- `backend/app/services/retrieval/providers/google_drive.py`
- `backend/app/services/retrieval/providers/dropbox.py`
- `backend/app/services/retrieval/providers/archive_org.py`
- `backend/app/services/retrieval/providers/wikimedia.py`
- `backend/app/services/retrieval/providers/direct.py`
- `backend/tests/test_retrieval.py`
- `backend/tests/e2e_url_retrieval.py`
- `URL_RETRIEVAL_REPORT.md`

Modified:

- `backend/app/api/sources.py` — provider-aware check/import, provider catalogue, duplicate lock.
- `backend/app/services/sources/url_import.py` — Drive `open?id`/`uc?id` and `resourcekey`, Dropbox handling, lookalike-host safety, Commons licensed host.
- `backend/app/services/sources/url_jobs.py` — provider labels, cancellation cleanup, orphan prevention.
- `backend/app/database.py` — additive `provider` / `retrieval_method` columns.
- `frontend/src/api.ts` — new check/status fields.
- `frontend/src/components/UrlImport.tsx` — provider-aware UI, YouTube metadata/limitation card.
- `README.md`, `.gitignore`.

## 8. Final result

The URL-first workflow is real and verified:

**paste supported URL → retrieve actual video → FFprobe → Whisper → AI clip detection → preview/edit → export/download**

YouTube is handled honestly and safely: public metadata works, but **public YouTube video content cannot be processed through an authorised method**, so ClipPilot says so instead of pretending or bypassing restrictions.
