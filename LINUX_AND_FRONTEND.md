# Linux compatibility, separate frontend, personal settings (Phase C)

Done 2026-12-10 on branch `feature/phase-c-linux`. Desktop mode (Windows,
`CLIPPILOT_AUTH=off`) behaves exactly as before.

## 1. Programs found on Linux

| Program | Order it is looked for |
|---|---|
| FFmpeg / FFprobe | `CLIPPILOT_FFMPEG` / `CLIPPILOT_FFPROBE`, then the bundled build in `ClipPilotAI\tools` (Windows), then `ffmpeg` / `ffprobe` on the PATH (`sudo apt install ffmpeg`) |
| Deno (YouTube helper) | `CLIPPILOT_DENO`, then the bundled one, then `deno` on the PATH |
| llama-server (assistant) | `CLIPPILOT_LLAMA_SERVER`, then `ClipPilotData/models/llm/runtime-*/llama-server(.exe)`, then `llama-server` on the PATH |

The `.exe` ending is only added on Windows (`config.EXE`).

- **Memory meter**: on Linux it reads `/proc/self/status` (VmRSS); the system RAM figures come from `/proc/meminfo`.
- **"Open folder"** (Creator Studio): desktop only. In server mode the button is hidden and the route answers 409 "use Download .zip".

## 2. Fonts

On Windows the usual fonts (Impact, Arial Black, Segoe UI…) are still used. A
server doesn't have them, and they can't be copied there. So six free fonts
(SIL Open Font License, from github.com/google/fonts) are bundled in
`backend/assets/fonts`, with their licences as `OFL-*.txt`:

| Windows font | Free stand-in on a server |
|---|---|
| Impact | Anton |
| Arial Black | Archivo Black |
| Segoe UI / Segoe UI Black | Poppins Bold / Poppins Black |
| Bahnschrift | Bebas Neue |
| Comic Sans | Comic Neue |
| Arial, Verdana, Georgia, Consolas | Liberation / DejaVu if installed (`sudo apt install fonts-liberation fonts-dejavu-core`), else Poppins |

- The free fonts are offered as extra choices everywhere: in the thumbnail editor and in caption fonts.
- On a server, only the free fonts are listed.
- A design or caption style saved with a Windows font still renders on a server, using its stand-in.
- Captions: FFmpeg's `subtitles` filter gets `fontsdir=` pointing to the bundled folder. Checked by rendering Anton, Poppins and Impact; the FFmpeg log shows each font being found.
- Code: `backend/app/services/fonts.py`.

## 3. Frontend on a different address (Cloudflare Pages)

| What | How |
|---|---|
| API address | Build with `VITE_API_BASE=https://api.example.com npm run build`. Unset (the default) means the same server, as now. All `/api/...` calls, media and download links (including links the API sends back) then go to that address |
| Sign-in cookie | With `VITE_API_BASE` set, requests are sent with `credentials: "include"` |
| SPA routing | `frontend/public/_redirects` (`/*  /index.html  200`) so Pages serves the app for every path |
| CORS | Server mode allows **only** the addresses in `CLIPPILOT_ALLOWED_ORIGINS` (e.g. `https://clippilot.pages.dev`). The Vite dev-server addresses are allowed in desktop mode only |

**Important: which setup to choose.**
- If the frontend and the API are on *unrelated* sites (`x.pages.dev` and the VM's own address), the sign-in cookie is a third-party cookie. Browsers increasingly block those (Safari and Firefox already do). Blocking breaks sign-in and makes `<video>`/`<img>` loads fail.
- Use one of these instead:
  1. **Recommended:** let the VM serve the built frontend itself (it already does). This is the same origin and needs no `VITE_API_BASE`. Cloudflare can still sit in front as a free proxy/CDN.
  2. Use one domain you own for both, e.g. `app.example.com` (Pages) and `api.example.com` (VM). These are same-site, so the cookie works.
- Behind Caddy, run uvicorn with `--proxy-headers --forwarded-allow-ips 127.0.0.1` so it sees HTTPS and the real client address. This goes into Phase D's service file.

## 4. Personal settings vs server settings

| | Desktop mode | Server mode |
|---|---|---|
| Where saved | `ClipPilotData/settings.json`, as before | Each user's choices in the `user_preferences` table; `settings.json` holds the server-wide settings and everyone's starting defaults |
| Who changes what | You change everything | Everyone sets their own clip lengths, captions, export format, brand kit, tightening and processing speed. **Transcription model** and **speaker detection** (CPU/RAM for the whole server) are admin-only; others see them greyed out |
| Server folders on the page | Shown | Shown to admins only |

- Jobs use their owner's preferences: the queue sets this before each job runs.
- Requests use the signed-in user's preferences.
- Deleting a brand kit clears it as your default only, and as the server default if it was that.

## 5. Tests

- `backend/tests/test_linux_compat.py`: 17 tests. They act as Linux on this PC and cover fonts with no system fonts, program lookup order, the memory meter, open-folder, and personal-settings isolation. The full suite (239 tests) passes.
- `tests/e2e_isolation.py`: now also checks that Bob can save his own preferences and that this doesn't change Alice's. All pass.
- `tests/e2e_limits.py`: all pass.
- Desktop check on the real data: 13 projects, settings save to `settings.json`, Windows fonts first, Settings page unchanged.
- **Not tested yet:** running on real Linux. That is Phase E (WSL2 on D:).
