# YouTube Publishing Studio

Publish finished ClipPilot clips to your own YouTube channel through the **official YouTube Data API v3** and **Google OAuth 2.0**. Nothing else is used: no browser automation, no unofficial upload endpoints, no paid AI.

- **Publish** page (`/publish`): connect a channel, see every project and clip with its real thumbnail and its render / thumbnail / YouTube status, edit each video's details, choose a thumbnail, select clips, confirm, and watch progress.
- **Publishing history** (`/youtube-history`): every upload with its link, privacy (what you asked for and what YouTube actually set), upload and thumbnail status, error messages, Retry, Retry thumbnail, Open on YouTube.

> **Status:** everything was tested against a *simulated* Google (see "Tests"). No real upload has been made, because that needs your Google Cloud OAuth client and channel. Do the setup below, then test with one **Private** video first.

---

## 1. Google Cloud Console setup (one time)

You need a Google account that owns (or manages) the YouTube channel.

### 1.1 Create a project
1. Open <https://console.cloud.google.com/>.
2. Project picker (top bar) → **New project** → name it e.g. `ClipPilot Publishing` → **Create**, then select it.

### 1.2 Enable the YouTube Data API v3
1. **APIs & Services → Library**.
2. Search **YouTube Data API v3** → **Enable**.

### 1.3 OAuth consent screen (Google Auth Platform)
1. **APIs & Services → OAuth consent screen** (newer consoles: **Google Auth Platform → Branding / Audience / Data access**).
2. App name `ClipPilot`, your support email, developer contact email.
3. **Audience / User type: External**. Leave **Publishing status: Testing** for now.
4. **Test users → Add users**: add the Google account(s) of every channel you will connect. In Testing, only these accounts can sign in.
5. **Data access / Scopes → Add or remove scopes** and add exactly these two:
   - `https://www.googleapis.com/auth/youtube.upload` (upload videos and set their thumbnails)
   - `https://www.googleapis.com/auth/youtube.readonly` (read your channel's name and avatar, and check an uploaded video's status and privacy)

   ClipPilot asks for nothing else (no delete, no comments, no account management).

### 1.4 Create the OAuth client
1. **APIs & Services → Credentials → Create credentials → OAuth client ID** (or **Google Auth Platform → Clients → Create client**).
2. Application type: **Web application**. Name: `ClipPilot`.
3. **Authorized redirect URIs**: add the address(es) you use. They must match exactly (scheme, host, port, path, no trailing slash):

   | Where ClipPilot runs | Redirect URI |
   |---|---|
   | This PC (desktop mode) | `http://127.0.0.1:8000/api/youtube/oauth/callback` |
   | Oracle server (server mode) | `https://<ip-with-dashes>.sslip.io/api/youtube/oauth/callback`, e.g. `https://129-80-1-2.sslip.io/api/youtube/oauth/callback` |

   Google allows `http://` only for loopback addresses; the server must use the HTTPS address Caddy serves.
   The Publish page shows the exact redirect URI ClipPilot will send, under "isn't set up yet".
4. **Create**, then copy the **Client ID** and **Client secret**.

### 1.5 Give ClipPilot the client id and secret (environment variables)

Never put them in frontend code, a screenshot or a git commit.

**Desktop (Windows)**: create or edit `D:\CLIP PLOTAI\ClipPilot AI\.env` (it is git-ignored):
```
CLIPPILOT_GOOGLE_CLIENT_ID=1234567890-abc.apps.googleusercontent.com
CLIPPILOT_GOOGLE_CLIENT_SECRET=GOCSPX-...
# optional, default shown
CLIPPILOT_PUBLIC_URL=http://127.0.0.1:8000
```
Open ClipPilot at `http://127.0.0.1:8000` (not `localhost`) so the browser address matches the redirect URI and your cookie. Restart ClipPilot after editing `.env`.

**Server**: add the same lines to the server's environment file used by the service (see `DEPLOY_GUIDE.md`), with
```
CLIPPILOT_PUBLIC_URL=https://<ip-with-dashes>.sslip.io
```
then restart the service. `CLIPPILOT_PUBLIC_URL` must be the address people open, because the redirect URI is built from it. The callback goes to the **backend's own origin** (the VM serves the frontend itself), which is what keeps the sign-in cookie working.

### 1.6 Connect
Publish page → **Connect YouTube** → Google's page → pick the channel's account → allow both permissions → you come back to `/publish` with the channel's name and avatar.

---

## 2. Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `CLIPPILOT_GOOGLE_CLIENT_ID` | none | OAuth client id (required) |
| `CLIPPILOT_GOOGLE_CLIENT_SECRET` | none | OAuth client secret (required) |
| `CLIPPILOT_PUBLIC_URL` | `http://127.0.0.1:8000` | address people open; redirect URI = this + `/api/youtube/oauth/callback` |
| `CLIPPILOT_YOUTUBE_MAX_UPLOADS` | 1 desktop, 2 server | uploads running at the same time (whole server) |
| `CLIPPILOT_YOUTUBE_DAILY_UPLOADS` | 100 | ClipPilot's own daily upload cap (Google's default) |
| `CLIPPILOT_YOUTUBE_DAILY_UNITS` | 10000 | ClipPilot's own daily API unit cap (Google's default) |
| `CLIPPILOT_TOKEN_KEY` | generated | base64 key (32+ bytes) that encrypts stored tokens; if unset, one is created in `ClipPilotData/secrets/token.key` |

**Back up `ClipPilotData/secrets/token.key`** with the database. Without it, stored tokens can't be read and every user has to click Connect again (nothing else is lost).

---

## 3. Verification, audits and limits

Facts below were checked against Google's documentation on 2026-12-10. Google changes these; the console is authoritative.

### Quota (per Google Cloud project, shared by all ClipPilot users on a server)
Source: <https://developers.google.com/youtube/v3/determine_quota_cost>, <https://developers.google.com/youtube/v3/docs/videos/insert>

| Call | Cost | Bucket |
|---|---|---|
| `videos.insert` (upload) | 1 | separate upload bucket: **100 uploads/day**, 100/minute by default |
| `thumbnails.set` | 50 units | 10,000 units/day |
| `channels.list` (connect) | 1 unit | 10,000 units/day |
| `videos.list` (status check before a thumbnail) | 1 unit | 10,000 units/day |

- Quotas reset at **midnight Pacific Time**. ClipPilot counts what it spends per Pacific day, refuses work it can't afford before calling Google, and when Google answers `quotaExceeded` / `uploadLimitExceeded` it marks the day as used up and says when it resets. Google's own count is final (other apps using the same project count too).
- Older documentation charged 1,600 units per upload from the 10,000-unit pool (about 6 uploads/day). If your project still shows that, lower `CLIPPILOT_YOUTUBE_DAILY_UPLOADS` to match what the console's **Quotas** page shows.
- More quota needs a **YouTube API Services audit**: <https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits> (form: <https://support.google.com/youtube/contact/yt_api_form>).

### Private-only uploads
- Historically, videos uploaded through `videos.insert` by **unverified API projects created after 28 July 2020** were locked to **private** until the project passed the audit. Google's audit page now says unverified projects are *not* restricted to private. Which rule your project gets is decided by Google, so **ClipPilot never assumes**: after each upload it compares the privacy YouTube returned with the one you chose. If YouTube made a Public/Unlisted upload Private, the history shows "Sent public, YouTube set private", and the Publish page shows a warning on the connection and in the confirmation step. ClipPilot never claims a video is public unless YouTube says so.
- If it happens: complete the audit form above, or change the video's visibility yourself in YouTube Studio (allowed for your own videos).

### OAuth app verification
- While the consent screen is **Testing**, only the listed test users can connect, and Google shows an "unverified app" warning. Google's documentation states that refresh tokens for apps in Testing with external users expire after **7 days**, so you would have to click Connect again weekly; ClipPilot then shows "Connect again".
- `youtube.upload` and `youtube.readonly` are sensitive scopes. To let other people connect without warnings and stop the 7-day expiry, **publish the app** (Audience → Publish app) and complete **Google's OAuth verification** (privacy policy URL, homepage, demo video of the consent flow, scope justification). For a personal tool you can stay in Testing.

### Custom thumbnails
- The channel must have **verified features** (phone verification at <https://www.youtube.com/verify>); otherwise YouTube answers 403 and ClipPilot reports "thumbnail failed" next to a successful upload. Retry the thumbnail after verifying.
- ClipPilot only accepts JPG/PNG up to **2 MB** with at least 640 px width and warns if not 16:9. (The current `thumbnails.set` page allows up to 50 MiB except in the Movies category; 2 MB is the limit YouTube's help pages give for custom thumbnails and is safe everywhere.)
- For Shorts, Google says to set the thumbnail after processing finishes; ClipPilot checks the video's processing state first (up to about 90 s) and otherwise tries anyway. YouTube may not show custom thumbnails on the Shorts feed.

---

## 4. How it works (for maintainers)

- **Code:** `backend/app/services/youtube/` (`google.py` OAuth + API calls, `publisher.py` drafts, thumbnails, the upload job, `quota.py`, `crypto.py`), `backend/app/api/youtube.py`, `frontend/src/pages/Publish.tsx`, `frontend/src/pages/PublishHistory.tsx`.
- **Tables:** `youtube_connections`, `youtube_oauth_states`, `youtube_publications` (all owner-isolated through `app/database.py` `_criteria` / `_OWNED`), `youtube_quota` (server-wide). Drafts live in `clips.studio["publish"]`.
- **OAuth:** state = 256-bit random, only its SHA-256 is stored, bound to the signed-in user, single use, 10 minutes. The callback path is reachable without a cookie only to show "sign in first"; it connects a channel only when the signed-in user is the one who started the flow (prevents linking someone's channel to an attacker's account). `access_type=offline`, `prompt=consent`. Missing scopes → tokens revoked, nothing stored.
- **Tokens:** encrypted at rest. If the Python `cryptography` package is installed, new values use **AES-256-GCM** (`v2:`). Without it, ClipPilot uses a standard-library scheme (`v1:`): an HMAC-SHA256 counter-mode stream plus an HMAC-SHA256 tag (encrypt-then-MAC) with a 128-bit random nonce. Both formats can always be read, so installing the package later needs no migration. `cryptography==51.0.1` is pinned in `requirements.txt` / `requirements-lock.txt`, so normal installs use AES-GCM. If the package goes missing, tokens already stored as `v2:` can't be read until it's reinstalled; users would have to connect YouTube again. Tokens, the client secret and upload session addresses are never returned by the API or logged.
- **Uploads:** a `publish` job lane (`app/utils/job_manager.py`, `publish_manager`) with `CLIPPILOT_YOUTUBE_MAX_UPLOADS` workers. Resumable protocol: the session URI is encrypted and committed **before** the first byte; 8 MiB chunks (multiple of 256 KiB); after a network error ClipPilot asks Google how many bytes it has (`Content-Range: bytes */N` → 308 + `Range`) and continues from there; a 404 means the session expired and a new one is started; the video id is committed the moment Google returns it. Temporary failures are retried by the queue (30 s, 2 min); a server restart in server mode resumes, in desktop mode marks it failed and **Retry** continues the same upload.
- **Duplicates:** unique idempotency key = SHA-256(user, channel id, clip id). Publishing a clip again returns "Already published" / "Already being published"; a retry reuses the stored session or video id, so a clip is never uploaded to the same channel twice.
- **Thumbnail:** copied per publication (`ClipPilotData/youtube/pub_<id>/`), set with `thumbnails.set` only after `videos.insert` succeeded, recorded separately; "uploaded" only when YouTube's response confirms it.
- **Safety:** `/publish` requires `confirm: true` and an explicit clip list; the UI shows exactly the selected clips in a confirmation dialog. Every route uses the user's filtered session; the job re-checks publication owner = connection owner = clip owner before any call to Google.
- **Suggestions:** Creator Studio's transcript analysis (offline), plus the optional local LLM (`app/services/ai/llm.py`) if installed; numbers not in the transcript are dropped. Nothing is applied until you save.

## 5. Tests

- `backend/tests/test_youtube_publish.py`: **simulated** Google (`httpx2.MockTransport`). Covers token encryption (round trip, tamper, wrong key, nothing readable in the DB or API), OAuth state/CSRF (forged, expired, reused, another user's, not signed in, missing scopes, cancelled), disconnect/revoke, revoked refresh token, chunked upload, resume after a dropped connection without re-sending stored bytes or creating a second video, expired session, duplicates, retry after the video exists, local and Google quota errors, privacy downgrade, bulk continuing after one failure, cancel + resume, thumbnail validation and failures reported separately, thumbnail retry, isolation of routes and of the job.
- `backend/tests/e2e_isolation.py`: a second user calls every `/api/youtube/...` route with the first user's ids (real server, server mode, no Google calls).
- **Not tested:** a real Google sign-in, a real upload, real quota numbers, real thumbnail acceptance. These need your OAuth client and channel.

## 6. Troubleshooting

| Message | Fix |
|---|---|
| `redirect_uri_mismatch` on Google's page | The redirect URI in Credentials must equal the one shown on the Publish page exactly. Check `CLIPPILOT_PUBLIC_URL`. |
| "Access blocked: app has not completed verification" | Add the account as a **Test user** (1.3) or publish/verify the app. |
| "Sign in to ClipPilot first" after Google | The ClipPilot cookie wasn't sent back. Open ClipPilot at the same address as `CLIPPILOT_PUBLIC_URL`; keep `CLIPPILOT_COOKIE_SAMESITE=lax` (`strict` blocks the return from Google). |
| "Connect YouTube again" | Refresh token revoked or expired (Testing apps: 7 days). Click Connect again. |
| "This Google account has no YouTube channel" | Create the channel on youtube.com first. |
| Thumbnail failed: verified features | Verify the channel by phone at youtube.com/verify, then **Retry thumbnail**. |
| Quota messages | Wait until midnight Pacific Time, or request more quota (audit). |
