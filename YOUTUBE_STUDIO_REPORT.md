# YouTube Publishing Studio: report (2026-12-13)

Branch `claude/youtube-publishing-studio-f21563`. **Nothing is merged, pushed or deployed.** No real YouTube upload has been made (that needs the owner's Google credentials).

## Files

New:
- `backend/app/services/youtube/__init__.py`, `crypto.py` (token encryption), `quota.py` (Pacific-day quota counter), `google.py` (OAuth + YouTube Data API v3 calls), `publisher.py` (drafts, thumbnails, upload job, idempotency, recovery)
- `backend/app/api/youtube.py` (all `/api/youtube/*` routes)
- `backend/tests/test_youtube_publish.py` (45 tests, simulated Google)
- `frontend/src/pages/Publish.tsx` (`/publish`), `frontend/src/pages/PublishHistory.tsx` (`/youtube-history`)
- `YOUTUBE_STUDIO_PLAN.md`, `YOUTUBE_STUDIO.md` (setup guide), this report

Changed:
- `backend/app/database.py`: 4 new tables; 3 owner-scoped ones added to `_criteria` and `_OWNED`
- `backend/app/config.py`: `CLIPPILOT_GOOGLE_CLIENT_ID/SECRET`, `CLIPPILOT_PUBLIC_URL`, upload/quota limits, token key
- `backend/app/utils/job_manager.py`: new `publish_manager` lane
- `backend/app/main.py`: router, lane start/recover/stop, job registration
- `backend/app/api/auth.py`: OAuth callback path is reachable without a cookie (the handler itself requires the user who started the flow)
- `backend/app/api/studio.py`: "publishing" note now points to the Publish page
- `backend/tests/e2e_isolation.py`: YouTube data + routes; `CLIPPILOT_E2E_DATA` override for running from a worktree
- `frontend/src/api.ts`, `App.tsx`, `components/layout.tsx`: types, client, routes, nav

- `backend/requirements.txt`, `backend/requirements-lock.txt`: `cryptography==51.0.1`, `cffi==2.1.1`, `pycparser==3.12`

Not touched: `deploy/*`, the Linux install scripts, the WSL distro.

## Tests run

| What | Result | Real or simulated |
|---|---|---|
| Full backend suite (`unittest discover -p "test_*.py"`) | 293 tests OK (rerun 2026-12-15 with `cryptography` installed) | includes the 45 YouTube tests, which use a **simulated** Google |
| `tests/test_youtube_publish.py` with `cryptography` installed | 45 OK, AES-GCM test included | simulated |
| `tests/e2e_isolation.py` | ALL PASSED (rerun 2026-12-15; 68 checks; bob tried 93 route+method combinations with alice's ids, YouTube routes included) | real server in server mode; no Google calls |
| `tsc --noEmit` | clean | real |
| `npm run build` | built (only the existing chunk-size warning) | real |
| Desktop mode (port 8011, throw-away DB) | `/publish` and `/youtube-history` served, status/library/publications 200, connect → 409 setup message, publish without confirm → 400, callback with unknown state → 303 back to `/publish` with an error | real server, no Google client set up |
| Browser check of `/publish` and `/youtube-history`, desktop and phone width (2026-12-15) | selection, editor, transcript suggestions, thumbnail generation, saving, confirmation dialog and history display work; final Upload button not pressed | real app, throw-away DB with simulated clips, channel and history |

The browser check found and fixed four layout bugs: the publish bar was off-screen (the page's fade-in animation breaks `position: fixed`; the bar and the dialog now use a portal), "Edit details" opened the editor out of sight below the list, and clip rows on both pages were squashed at phone width.

Unexplained: `/youtube-history` returned one 500 on 2026-12-10, shortly before that session crashed. The server log is gone. 300 repeated requests on 2026-12-15 all returned 200.

## Google setup still required (see YOUTUBE_STUDIO.md)

1. Google Cloud project, enable YouTube Data API v3.
2. OAuth consent screen (External, Testing), add the channel's account as a test user, scopes `youtube.upload` + `youtube.readonly`.
3. Web OAuth client with redirect URIs `http://127.0.0.1:8000/api/youtube/oauth/callback` and `https://<ip-with-dashes>.sslip.io/api/youtube/oauth/callback`.
4. `CLIPPILOT_GOOGLE_CLIENT_ID`, `CLIPPILOT_GOOGLE_CLIENT_SECRET` (and `CLIPPILOT_PUBLIC_URL` on the server) in `.env` / the service environment, then restart.
5. First real test: one clip, **Private**.

## Remaining limitations / open points

- **Not verified against real Google**: sign-in, upload, thumbnail acceptance, quota numbers, the private-lock behaviour. Everything Google-facing is tested only against a simulation built from the documentation.
- **Token encryption**: AES-256-GCM (`v2:`) via `cryptography==51.0.1`, now pinned. The package vanished from `backend\venv` once between 2026-12-10 and 2026-12-13 (cause unknown) and was reinstalled. If it goes missing again, new tokens fall back to the standard-library `v1:` scheme, but tokens already stored as `v2:` can't be read until it's reinstalled (users would have to connect YouTube again).
- **Spec vs deployment**: the original spec (section 11) mentions Cloudflare Pages. Phase C/D concluded the VM serves the frontend itself at `https://<ip>.sslip.io`, because Pages + a separate API address breaks sign-in cookies. The OAuth callback is on the backend origin, built from `CLIPPILOT_PUBLIC_URL`. With Pages you'd need a shared parent domain (`VITE_API_BASE`) and the redirect URI must still be the backend's.
- **Testing-mode refresh tokens** expire after 7 days (per Google's OAuth docs); users then see "Connect again" until the app is published/verified.
- **Quota is per Google Cloud project**, shared by all server users; there's no per-user YouTube upload cap yet (only the global daily counters and concurrency limit).
- **Custom thumbnails** need a phone-verified channel; for Shorts YouTube may not show them in the Shorts feed.
- **Categories** are a fixed list of standard YouTube category ids (no `videoCategories.list` call); YouTube rejects one not available in the channel's region with a clear error.
- A clip can be published **once per channel** (by design, for duplicate prevention). Publishing the same clip again to the same channel isn't offered.
- A worktree-only `frontend/node_modules` junction points at the main checkout's `node_modules` (git-ignored) so tsc/build could run without installing anything.
