# YouTube retrieval fix: report (2026-12-13)

Branch `fix/youtube-retrieval` (worktree `.claude/worktrees/youtube-retrieval-fix`), based on main `8063e74`.
Nothing is committed or merged yet.

## Summary

"Paste a YouTube link, click **Get clips**, and retrieval breaks" had two real causes. Two smaller defects made it worse.

| # | Where | What broke | Severity |
|---|-------|------------|----------|
| 1 | `frontend/src/components/UrlImport.tsx` | Clicking **Get clips** (or pressing Enter) right after pasting is rejected with *"Paste a single YouTube video link."*. Nothing starts, and that wrong error stays on screen after the link checks out. | Root cause of the reported symptom |
| 2 | `backend/app/services/sources/youtube_download.py` `fetch_section` | For long videos (≥ 10 min, "audio-first"), fetching the clip sections after analysis fails or crawls. The user sees *"Found 5 new clip(s) (clip sections not fetched yet: YouTube retrieval failed: puc%2Cmime%2C…sig=…)"*. | Root cause for long videos |
| 3 | `backend/app/utils/job_manager.py` `refresh_messages` | Race: a running download's progress message is overwritten with *"Starting next"* and stays that way for the whole download. | Misleading progress |
| 4 | URL parsing | Links pasted without `https://` (`youtube.com/watch?v=…`, `youtu.be/…`) are rejected. `youtube-nocookie.com/embed/…` is claimed by the provider but then rejected by the parser. | Rejected valid links |

Also fixed: each import ran the 15–30 s yt-dlp extraction twice before any bytes moved, and FFmpeg errors included signed stream URLs instead of the actual cause.

## 1. Reproduction and root causes

### Environment checked first (all fine)
- yt-dlp 2026.12.06, yt-dlp-ejs 0.9.0, Deno 2.9.8 at `ClipPilotAI\tools\deno`, FFmpeg N-128915 (LGPL) at `ClipPilotAI\tools\ffmpeg`. All are detected by `retrieval_status()`; `/api/health` is healthy; the URL policy allows imports in desktop mode.
- The user's DB has 24 URL imports. All YouTube ones up to 12-09 completed, and none were recorded after that. So the recent failure happened **before** an import row was created, i.e. in the UI step. The backend log (`ClipPilotData\logs_backend_run.txt`, restarted 21:30 today) has no import attempts.
- Library-level download test (`yd.download`, isolated storage): a 20.6 MB 720p download worked, in 149 s.

### Root cause 1: early click rejected (frontend)
The link check runs after a 500 ms typing pause and then takes **15–30 s**, because yt-dlp makes about 5 YouTube requests plus the Deno challenge solver. Measured with `yt-dlp -v`: webpage 5.6 s, tv client config 2.4 s, player JS 2.6 s, two player API calls 3.6 s, Deno solve 4.4 s, m3u8 1.6 s.

`start()` handled "check not finished yet" as "invalid link":

```ts
if (checking) return                         // silently ignored while checking
if (!check?.valid) return setError(check?.error || "Paste a single YouTube video link.")
```

Before the debounce fires, `check` is `null` and `checking` is `false`. A paste followed by an immediate click therefore lands on the second line.

Reproduced in the real UI (built from main, isolated backend): typing `https://www.youtube.com/watch?v=WhWc3b3KhnY` and pressing Enter gives *"Checking the YouTube video… / Paste a single YouTube video link."*. When the check finished 25 s later, the video card appeared, but the wrong error stayed visible and nothing had been queued. A success never cleared the error. Clicks made while the check was running were silently ignored, because the button was disabled.

### Root cause 2: clip sections of long videos (backend)
Long videos download only the audio first. After analysis, `fetch_section` uses FFmpeg to read just the clip ranges from the YouTube stream URLs. A test on MIT 18.06 Lecture 1 (39:49) gave this result after analysis:

```
WARNING app.services.pipeline: Section fetch for video 5 failed: YouTube retrieval failed: puc%2Cmime%2Cns%2Crqh…&sig=AE0s2J…
```

Probing googlevideo directly (`probe_range.py`, same stream URL and headers) showed the cause:

| Request | Result |
|---|---|
| no Range / `bytes=0-` / `bytes=20000000-` (open-ended) | 206, first 256 KB in **4.9–6.4 s** (≈ playback speed) |
| `bytes=20000000-20999999` (bounded) | 206, 256 KB in **1.4 s** |
| `&range=20000000-20999999` | 200, 256 KB in **0.7 s** |

FFmpeg's HTTP client sends open-ended requests by default, and YouTube paces those to playback speed. So every section fetch crawled, and on long videos (deep seeks, several sections in a row) it ended in an FFmpeg error. The error text the user saw was the **last 400 characters of FFmpeg's stderr, which is the middle of the signed stream URL**, so the actual cause was hidden.

### Defect 3: "Starting next" overwrite (race)
`refresh_messages()` reads the waiting item (`status == pending`). The worker then claims it and sets "Downloading from YouTube", and `refresh_messages` commits "Starting next" over it. The import's own session believes the message is unchanged, so it never rewrites it. Seen live: import #4 at 12 % and 89 % still showed "Starting next". The new unit test reproduces it on the old code: `AssertionError: 'Starting next' != 'Downloading from YouTube'`.

## 2. Changes

### Frontend
- **`UrlImport.tsx`**
  - **Get clips** pressed before the check finishes no longer errors. It starts the check immediately (skipping the typing pause), shows *"Checking the YouTube video… Retrieval continues once it's checked."*, and continues when the check succeeds.
  - If the permission box isn't ticked yet, a neutral hint says so, and retrieval starts as soon as it is ticked. Permission is still required on every import.
  - A successful check clears any old error.
  - Each check has a sequence number, so an answer for an earlier link can never overwrite a newer one.
  - Pasting checks immediately; typing still waits 500 ms.
  - After 6 s the message changes to *"Still checking: YouTube can take up to 30 seconds to answer…"*.
  - The button stays clickable while checking, so the click is recorded.
  - After a failure or cancel, the message says nothing was kept and how to try again.
- **`api.ts` `poll()`**: optional `maxErrors`. Import progress polling now survives up to 5 consecutive network blips with backoff instead of stopping for good on the first one. A 404 still stops at once. Other callers are unchanged (default 1).

### Backend
- **`youtube_download.py`**
  - `fetch_section` passes `-request_size 4 MiB` to each FFmpeg HTTP input, which splits reads into bounded ranged requests. This is the same thing yt-dlp's own `http_chunk_size` and YouTube's player do; nothing is bypassed.
  - It also passes `-rw_timeout 30 s`, so a stalled connection becomes an error instead of a hang, and `-reconnect_on_network_error 1`.
  - FFmpeg's options are probed once (`ffmpeg -h protocol=http`). Builds without `request_size` (e.g. Ubuntu's ffmpeg 6.x package on the Oracle VM) fall back to plain requests: slower, but still correct.
  - `ffmpeg_error_text()` strips stream URLs from FFmpeg's stderr and keeps its last lines. `section_error()` maps 403 and network problems to clear messages. The full detail is logged.
  - `inspect()` keeps a successful summary for 10 min, so the import job's full/audio-first decision reuses the check's result instead of a second 15–30 s extraction. Only the summary is cached, never stream URLs or failures, and callers get a copy.
  - `section_streams()` caches stream links for 20 min (they're valid for hours), so a project's clips don't each pay a 19 s lookup. `forget_streams()` drops them.
  - The "This video is unavailable" wording is now mapped to the friendly message.
- **`media_source.py`**: a failed section fetch drops the cached stream links, so the next attempt (on-demand preview/export, or a retry) starts from fresh ones.
- **`job_manager.py`**: `refresh_messages()` writes the queue message with a conditional `UPDATE … WHERE status = pending`, so it can't overwrite a job that has started. This applies to every lane.
- **`providers/common.py` `host_of()`** and **`sources/youtube.py`**: accept links without a scheme, `youtube-nocookie.com/embed/…`, and a trailing-dot host. Look-alike hosts (`youtube.com.evil.example`, `youtube-nocookie.com.evil.example`) are still rejected.

### Retry safety, duplicates, partial files (verified, mostly already sound)
- A duplicate request while an import is active returns 409 *"This video is already being retrieved"*, even in a different link form (`m.youtube.com/…`), because links are canonicalised before the check (tested live).
- Cancel or failure removes the private `temp/ytdl_<uuid>` folder (tested live: a 32 MB partial removed on cancel). A crash leftover is removed at startup by `clean_leftover_files()`, and a file moved to uploads before the project commit is deleted.
- Transient failures (network, 5xx) are retried by the import lane after 30 s and 120 s. Permanent ones (private, unavailable) are not.
- A failed or cancelled import can simply be started again (tested live: cancel, then retry gave one project).

### Unchanged on purpose
- No cookies, sign-in, User-Agent changes, proxy/geo bypass or bot-check workarounds.
- No yt-dlp update (2026.12.06 works).
- No manual upload reintroduced.
- AI clipping, transcription and editing are untouched; all temp, cache and media stay under the configured storage folder on D:.

## 3. Windows vs Linux, memory, timeouts, disk, long videos
- **FFmpeg on Linux**: the `request_size` probe makes the fix safe on an older distro FFmpeg (it falls back). `rw_timeout` and `-reconnect*` exist in all supported builds. Subprocess calls already use `CREATE_NO_WINDOW` only where it exists.
- **Deno**: found via `CLIPPILOT_DENO`, or the bundled `tools\deno\deno.exe` on Windows, or `deno` on PATH on Linux (`config._tool`). Its cache is `ClipPilotData\cache\deno` (D:).
- **Memory**: downloads use `concurrent_fragment_downloads: 1`. Section fetches are stream copies (no re-encode). Caches are capped at 100 summaries and 50 link sets.
- **Timeouts**: yt-dlp `socket_timeout` is 30 s with 3 retries. FFmpeg now has a 30 s I/O stall timeout, so a fetch can no longer hang indefinitely (it previously hung for more than 280 s in one probe).
- **Disk**: 1 GB is kept free plus a 200 MB margin before a download, and checked live during it; there is a 2 GB cap; sections check free space too.
- **Long videos**: ≥ 10 min or ≥ 150 MB switches to audio-first; more than 3 h or more than 2 GB is refused up front with a clear message.

## 4. Test results (real YouTube, 2026-12-13, isolated instance)
Isolated backend from the worktree (ports 8010, then 8023; port 8010 was later taken by the Phase E WSL relay and left alone). Storage was `D:\CLIP PLOTAI\ytfix_test\data` with its own DB, and the models came from `ClipPilotData\models`. The user's app and DB at :8000 were not used for imports.

| Test | Video | Result |
|---|---|---|
| UI, before fix | Spring (7:44), Enter right after typing | **Reproduced**: "Paste a single YouTube video link." persisted; nothing queued |
| UI, after fix | `youtube.com/shorts/jNQXAC9IVRw?si=Ab12` (scheme-less Shorts link, "Me at the zoo", 0:19), Enter right after typing | Check message, then the "tick the box" hint, then auto-start. Retrieved 0.6 MB (320×240) in 31 s, Clip Finder opened, analysis ran |
| ~5 min | `watch?v=BgxklT94W0I&t=5s` (Kai Lentit, CC BY, 4:56) | Full mode, 20.6 MB 1280×720, **≈ 40 s** (the same import before the fix took 85 s, because of the second "Contacting YouTube" extraction) |
| Long | `youtu.be/ZK3O402wf1c?si=…` (MIT OCW 18.06 Lec 1, 39:49) | Audio-first, 19.2 MB audio in ≈ 35 s, 5 clips found. **Before the fix, section fetch failed** (see §1). After the fix, all 5 clip sections fetched through `/api/clips/{id}/source`, including one at 34 min, in 22–33 s each before the stream cache was added |
| Section fetch, direct | Lec 1, 40 s ranges at 10, 30 and 38 min | Fixed: 10.8 s / 3.9 s / 9.2 s, 1.9–2.4 MB each, seek correct. Old arguments on the 30 min range: 28.1 s |
| Long, end to end after all fixes | `QVKj3LADCnA` (MIT OCW 18.06 Lec 2, 47:41) | Full-mode start, **cancel at 13 %**: status cancelled, temp folder removed, no upload left. **Retry** (`youtu.be/…?si=retry`, auto): audio-first 20.5 MB in 33 s. Analysis gave 5 clips, and 3 sections (4.5, 17.4 and 45.4 min) fetched in ≈ 10 s each |
| Duplicate | `m.youtube.com/watch?v=ZK3O402wf1c` while #5 queued | HTTP 409 "This video is already being retrieved" |
| Errors | `youtu.be/aaaaaaaaaaa` | "This video is unavailable" from yt-dlp. Now mapped to the friendly message; the mapping is unit-tested but was not re-run live after the change |
| Earlier, before the fix | Big Buck Bunny (10:35, CC BY) | Audio-first 4.9 MB OK; no speech, so 0 clips (expected) |

Each link check still takes 15–30 s on this connection; that's YouTube plus the challenge solver, and it's now explained in the UI rather than hidden.

### Automated checks
- Backend: `venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"` gave **307 tests OK** (isolated storage and DB).
- New `tests/test_youtube_links.py` (14 tests): 24 link forms, rejected look-alikes, the inspect cache (reuse, copy safety, failures not cached, expiry), FFmpeg arguments with and without `request_size`, URL scrubbing and error wording, the stream cache and reset on a failed section, and the queue-message race (it fails on the old `job_manager.py` and passes now).
- Frontend: `tsc -b` is clean and `npm run build` succeeds.

### Not verified
- The Linux fallback path (FFmpeg without `request_size`) is covered by a unit test only, not run on the Oracle VM or WSL.
- The user's own failing link and the exact on-screen text were not available. The UI failure above matches the description "paste, click Get clips, it breaks", but a different link-specific problem can't be ruled out.
- The desktop app at :8000 still runs main. To get the fix the user needs a merge, then a restart via `start.ps1`, which rebuilds the frontend.

## 5. Files
- `backend/app/services/sources/youtube_download.py`: section fetch options and errors, inspect and stream caches, error wording
- `backend/app/services/media_source.py`: drop stream links after a failed section
- `backend/app/utils/job_manager.py`: conditional queue-message update
- `backend/app/services/retrieval/providers/common.py`, `backend/app/services/sources/youtube.py`: link forms
- `frontend/src/components/UrlImport.tsx`, `frontend/src/api.ts`: early click, stale error, paste, polling
- `backend/tests/test_youtube_links.py`: new tests
