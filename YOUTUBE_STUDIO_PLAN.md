# YouTube Publishing Studio: implementation plan

Branch: `claude/youtube-publishing-studio-f21563`. Nothing is committed, merged, pushed or deployed without the user's approval.

## What exists already (reused, not rebuilt)

| Piece | Where | Used for |
|---|---|---|
| Accounts, desktop "owner", per-request `request.state.user` | `app/api/auth.py`, `app/services/accounts.py` | who is asking; CSRF origin check |
| Owner-isolation filter (`_criteria`, `_OWNED`, `_set_owner`) | `app/database.py` | new tables are added to it |
| Persistent fair job queue (`JobManager`, lanes, retries, restart recovery) | `app/utils/job_manager.py` | a new **publish** lane |
| Finished renders | `Export` rows (`status="completed"`, `export_path`) | the file that is uploaded |
| Transcript-based titles/description/tags/hashtags | `app/services/studio/package.py` (`run_analysis`, `clean_tags`, `clean_hashtags`) and `clip.studio["selected"]` | suggestions (heuristic, nothing invented) |
| Optional local LLM (llama.cpp + Qwen 1.5B, numbers checked against transcript) | `app/services/ai/llm.py` (`metadata_ai` job → `clip.social_metadata`) | "Use local AI" suggestions when installed |
| Thumbnail renderer, candidate frames, editor | `app/services/studio/thumbnails.py`, `/api/studio/...`, `/studio?tab=thumbnails` | generate / pick frame / open editor |
| Clip still frames | `/api/media/clips/{id}/thumbnail.jpg` | list thumbnails |
| HTTP client | `httpx2` (already installed, in `requirements-lock.txt`) | Google calls; `MockTransport` in tests |

One new pip package, approved by the owner: `cryptography` (AES-256-GCM for stored tokens; see "Token encryption"). No new npm packages.

## Google facts checked against the docs (Dec 2026)

- Scopes: `https://www.googleapis.com/auth/youtube.upload` (videos.insert and thumbnails.set both accept it) + `https://www.googleapis.com/auth/youtube.readonly` (channels.list `mine=true` for name/avatar, videos.list for processing/privacy). Nothing broader.
- Quota: videos.insert uses a separate upload bucket (1 unit per call, default 100 uploads/day per project); other calls share 10,000 units/day (thumbnails.set 50, channels.list 1, videos.list 1). Reset at midnight Pacific Time. Quota belongs to the Google Cloud project, so on a server it is shared by all users.
- Resumable upload: `POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status` → `Location` session URI; `PUT` bytes with `Content-Range`; chunks must be a multiple of 256 KiB; status check `PUT` with `Content-Range: bytes */TOTAL` → 308 + `Range`; 201 on success; 404 = expired session (start again); retry 500/502/503/504 with backoff.
- thumbnails.set: `POST https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId=...`, JPEG/PNG. The task's 2 MB limit is enforced (stricter than the current doc's 50 MiB for non-Movies videos; safe everywhere).
- Google's audit page now says unverified projects are *not* restricted to private. Older projects were. ClipPilot never assumes either: it compares the privacy YouTube actually returned with the one requested and, if YouTube downgraded it to private, records `privacy_locked` on the connection and explains it in the UI.

## Data model (new tables, additive only)

- `youtube_connections` (owner_id, channel_id, channel_title, channel_thumbnail, refresh_token_enc, access_token_enc, access_expires_at, scopes, status `active|needs_reconnect|disconnected`, privacy_locked, timestamps).
- `youtube_oauth_states` (owner_id, state_hash (SHA-256 only), return_to, expires_at 10 min, used_at).
- `youtube_publications` (owner_id, connection_id, channel_id, clip_id, export_id, batch_id, idempotency_key **unique** = SHA-256(owner, channel, clip), title, description, tags, category_id, privacy, made_for_kids, thumbnail_file, status `pending|uploading|completed|failed|cancelled`, progress, bytes_sent, bytes_total, upload_session_enc, video_id, privacy_result, thumbnail_status `none|pending|uploaded|failed`, thumbnail_message, error_code, message, timestamps).
- `youtube_quota` (PT day, units_used, uploads_used, exhausted flags) – server-wide, never user data.
- Per-clip publish draft (title, description, hashtags, tags, category, privacy, thumbnail choice) in `clip.studio["publish"]` (clip is already owner-filtered).

Isolation: the three owned tables go into `_criteria` (owner_id == uid) and `_OWNED`. Every route also checks the clip (project owner), the export (belongs to that clip) and the connection (owner). The job re-checks publication owner == connection owner == clip's project owner before any network call.

## Token encryption

Refresh tokens, access tokens and upload session URIs are stored encrypted. Without the `cryptography` package, ClipPilot uses a standard-library authenticated scheme: random 128-bit nonce, keystream from HMAC-SHA256 in counter mode (encryption key), encrypt-then-MAC HMAC-SHA256 tag (separate MAC key), both keys derived from one 256-bit master key. Master key: `CLIPPILOT_TOKEN_KEY` (base64) or generated once into `ClipPilotData/secrets/token.key` (owner-only permissions on Linux). Format is versioned (`v1:`) so AES-GCM from `cryptography` can be added later if the user approves that package. Tokens never appear in API responses, logs or the frontend.

## OAuth flow (backend only)

1. `POST /api/youtube/connect` → random state (hash stored, bound to user, 10 min, single use) → Google URL with `access_type=offline`, `prompt=consent`, `include_granted_scopes=true`, minimal scopes.
2. Google → `GET /api/youtube/oauth/callback?code&state`. Public path in the middleware so a missing cookie gets a friendly redirect, but the handler requires the signed-in user to equal the state's owner (blocks the "connect my channel to your account" CSRF). Exchanges the code, checks granted scopes, reads `channels.list mine=true`, stores encrypted tokens, redirects to `/publish?connected=1` (or `?youtube_error=...`).
3. `POST /api/youtube/disconnect` revokes at Google and wipes tokens.
- Config: `CLIPPILOT_GOOGLE_CLIENT_ID`, `CLIPPILOT_GOOGLE_CLIENT_SECRET`, `CLIPPILOT_PUBLIC_URL` (default `http://127.0.0.1:8000`); redirect URI `{PUBLIC_URL}/api/youtube/oauth/callback`.

## Publishing job (publish lane)

- New `publish_manager = JobManager("clippilot-publish", lane="publish", slots=CLIPPILOT_YOUTUBE_MAX_UPLOADS)` (default 1 desktop, 2 server); started/recovered/stopped with the others.
- Kinds: `youtube_publish` (model `YouTubePublication`), `youtube_thumbnail` (thumbnail retry only).
- Steps: ownership check → if `video_id` already stored skip to thumbnail → refresh access token → if a session URI is stored ask Google how far it got (resume / 201 done / 404 new session) → else reserve 1 upload in the quota, start session, **commit the session URI before sending bytes** → upload 8 MiB chunks with progress, cancel checks, 5xx backoff → store `video_id` + returned privacy → thumbnail (validate, reserve 50 units, `thumbnails.set`; uploaded only on a 200 with the image back; a failure is recorded on `thumbnail_status` and does not fail the video).
- Duplicates: the unique idempotency key means one publication per clip per channel; publishing again returns the existing row (already published / in progress) and a retry reuses the stored session URI or video id.
- Quota: checked before each call, recorded after; `quotaExceeded`/`uploadLimitExceeded` from Google marks the day exhausted and fails with a clear "resets at midnight Pacific" message (not retried automatically).
- Bulk: one publication per selected clip, shared `batch_id`; each is its own job so one failure doesn't stop the others. Server requires `confirm: true` and an explicit list of clip ids.

## API (`/api/youtube`)

`GET /status` (configured?, redirect URI, connection, quota), `POST /connect`, `GET /oauth/callback`, `POST /disconnect`, `GET /library` (all projects + clips + statuses), `GET|PUT /clips/{clip_id}/draft`, `POST /clips/{clip_id}/suggest` (heuristic, or `ai: true` queues local LLM), thumbnail: `POST /clips/{clip_id}/thumbnail/{generate|frame|current|upload}`, `GET /clips/{clip_id}/thumbnail.jpg`, `POST /publish`, `GET /publications` (`?batch_id=`), `GET /publications/{publication_id}`, `GET /publications/{publication_id}/thumbnail`, `POST /publications/{publication_id}/retry`, `POST /publications/{publication_id}/retry-thumbnail`, `POST /publications/{publication_id}/cancel`.

## Frontend

- `pages/Publish.tsx` (route `/publish`): connection card (setup help if no client id, channel avatar + name, privacy-lock warning, quota left), library grid with real thumbnails and statuses, search / project filter / sort / select one, all, none, only unpublished / selected count, per-video editor (title, description, hashtags, tags, category, privacy, made-for-kids, thumbnail options incl. "open editor" link to `/studio?...&tab=thumbnails`), confirmation dialog listing exactly what will be uploaded, live per-video + overall progress.
- `pages/PublishHistory.tsx` (route `/publish/history`): thumbnail, title, YouTube link, date, privacy (requested vs actual), upload + thumbnail status, project, retry, retry thumbnail, Open on YouTube, error text.
- Nav entries in `layout.tsx`; API types in `api.ts`; existing `ui.tsx` components only.

## Tests (simulated Google; clearly labelled)

`tests/test_youtube_publish.py` with an `httpx2.MockTransport` fake Google: token crypto (round trip, tamper, wrong key, nothing readable in the DB), OAuth state/CSRF (bad, expired, reused, other user's, missing scopes), resumable upload interrupted mid-file then resumed from the `Range` (one session, bytes not re-sent), expired session 404, duplicate prevention, quota exhausted locally and `quotaExceeded` from Google, thumbnail rejection (size/type) and thumbnail API failure reported separately, privacy downgrade detection, isolation of routes and job, retry. `tests/e2e_isolation.py` gains alice's connection + publication and the new id names; bob's sweep covers every new route. Then the full unittest suite, `e2e_isolation.py`, `tsc`, `npm run build`, and a desktop-mode start-up check. Real publishing is **not** tested (needs the user's Google credentials).

## Docs

`YOUTUBE_STUDIO.md`: Google Cloud Console setup (project, enable API, consent screen + test users, web client, both redirect URIs, env vars), verification/audit, quota numbers with sources, troubleshooting.
