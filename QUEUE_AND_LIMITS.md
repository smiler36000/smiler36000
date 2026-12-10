# Job queue and limits (Phase B)

## In desktop mode (the default), nothing changes

The app runs one heavy job at a time, as before, and nothing is limited.
.zip downloads are still built while you wait. Work that a restart
interrupts is still marked failed. The one difference: queued jobs show
their place in the queue and a time estimate ("Waiting in queue: 2 jobs
ahead, about 4 min").

## The job queue (both modes)

Every background job is a row in the database (`job_queue` table). The
work runs in three lanes, so a slow download never holds up an export:

| Lane | Jobs | At once |
|---|---|---|
| heavy | analysis, rendering, YouTube packages, local-AI titles, thumbnails | Desktop: 1. Server: chosen from CPU and RAM (one per 2 cores and per 4 GB beyond the first 2 GB; Oracle's free 2-core / 12 GB VM gets 1). A second heavy job never starts when free RAM is under 1.5 GB. |
| import | URL / YouTube downloads | 1 |
| light | .zip downloads (server mode) | 1 |

- **Fair order:** the next job goes to the user with the fewest jobs
  running, then to whoever was served longest ago. If one person queues 30
  exports, someone else's single export goes next rather than last.
- **Retries:** a job that fails for a temporary reason is tried again after
  30 s, then 2 min (3 attempts in all). Temporary means things like out of
  memory, a network error or a crash. A problem with the input (no audio, a
  private video) isn't retried.
- **Restarts (server mode):** queued work, and work that was running, starts
  again automatically. A job that was interrupted counts as one attempt.
- **Estimates** come from how long recent jobs of the same kind took.

## Limits (server mode only)

| Limit | Default | Setting | When it's reached |
|---|---|---|---|
| Size of each video | 500 MB | `CLIPPILOT_MAX_UPLOAD_MB` | 413, "File too large. Maximum size: 500 MB" |
| Length of each video (uploads and URL imports) | 30 min | `CLIPPILOT_MAX_VIDEO_MINUTES` | 413, with the video's length and the limit |
| Storage per user (videos, exports, packages, thumbnails) | 5 GB | `CLIPPILOT_STORAGE_QUOTA_GB` | 507, "Your storage is full: … Delete projects…" |
| Video analysed per user per day (UTC) | 120 min | `CLIPPILOT_DAILY_MINUTES` | 429, with minutes used, left and when it resets |
| Jobs waiting or running per user | 30 | `CLIPPILOT_MAX_QUEUED_JOBS` | 429, "You already have 30 jobs waiting…" |
| Whisper models | tiny, base | `CLIPPILOT_WHISPER_MODELS` | 400 when an admin picks a bigger one; jobs use the largest allowed |
| API requests per user | 600 a minute, of which 120 can be changes | `CLIPPILOT_RATE_LIMIT`, `CLIPPILOT_RATE_LIMIT_WRITES` | 429 with `Retry-After` |

- Failed and cancelled analyses don't count towards the daily minutes.
- Administrators are exempt from the storage, daily and queue limits, but
  not from the request rate limit.
- `CLIPPILOT_LIMITS=off` switches every limit off in server mode.
- Other settings:
  - `CLIPPILOT_HEAVY_JOBS`: heavy jobs at once (0 = automatic).
  - `CLIPPILOT_MIN_FREE_RAM_MB`: free RAM needed before a second heavy job starts (1500).
  - `CLIPPILOT_RESUME_JOBS`: whether queued work resumes after a restart.
  - `CLIPPILOT_ZIP_KEEP_HOURS`: how long a prepared .zip is kept (24).

The **Account** page shows each user their storage, today's minutes, their
jobs with place in line and estimate, and the limits.

## .zip downloads (server mode)

Clicking a .zip button queues a background job and shows its progress.
The download starts by itself when the .zip is ready. The file is kept for
24 hours, then deleted (the job shows "Expired"). The old routes that
build a .zip during the request (`/api/gallery/zip`,
`/api/studio/packages/{id}/zip`) answer 409 in server mode. Only the owner
can see or download their .zip.

## When the server can't be reached

If a request can't reach the server, every page shows a banner ("Can't
reach the ClipPilot server right now…"). The app checks again every 5
seconds and the banner clears by itself when the server is back.

## Behind a proxy (Phase D)

The rate limit and sign-in throttle count by user, and by address when
signed out. Behind Caddy, start uvicorn with
`--proxy-headers --forwarded-allow-ips 127.0.0.1` so each visitor's real
address is used.

## Tests

- `tests/test_queue.py` (27 unit tests) covers:
  - storage, ordering between users, retries and back-off;
  - no retry for bad input, giving up after a crash;
  - cancelling, resuming after a restart, and no resume in desktop mode;
  - queue messages and estimates, the CPU/RAM sizing and the RAM guard;
  - each limit, admins being exempt, desktop mode without limits, and the rate limiter.
- `tests/e2e_limits.py` runs a live server in server mode with tiny limits
  (28 checks):
  - the upload size and length limits, the Whisper setting and the daily minutes;
  - the queue cap and places in line;
  - **the server is killed with work queued and running, restarted, and the work finishes**;
  - the background .zip and its owner-only access, the storage quota and the rate limit.
- `tests/e2e_isolation.py` also covers the new .zip routes (79 cross-user calls).
