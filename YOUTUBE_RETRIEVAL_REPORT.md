# YouTube Retrieval: Implementation and Test Report

Date: 2026-12-06
Branch: `feature/youtube-retrieval` (not merged to `main`)
Backup tag before this work: `backup/pre-ytdlp-2026-12-06`

## Workflow

Paste a YouTube link → ClipPilot reads its public details → tick the permission box → **Get clips** →
yt-dlp downloads the video (max 720p) to D: → FFprobe checks it for video + audio → Whisper transcription →
clip detection (using the chosen length preset) → Clip Finder opens → preview / trim / rename → 9:16 export.

## Accepted / rejected links

- Accepted: `youtube.com/watch?v=`, `youtu.be/`, `youtube.com/shorts/`, `youtube.com/embed/` (also `m.` and `youtube-nocookie.com`).
- Rejected: everything else (Vimeo, Dropbox, Drive, direct files, look-alike hosts), playlists and channel pages.

## Refused on purpose (no bypass)

ClipPilot uses no cookies, sign-in, DRM circumvention, geo-bypass or bot-check bypass. These cases are refused
with a clear message:

- private videos
- members-only videos
- age-restricted videos
- live, upcoming and just-ended streams
- DRM-protected videos
- videos longer than 3 hours or larger than 2 GB
- "confirm you're not a bot" checks
- HTTP 429 rate limits
- network failures

The user must also confirm they own the video, have the creator's permission, or that it has a reuse licence.

## Storage / 8 GB RAM

- Downloads go into a private temporary folder, `ClipPilotData\temp\ytdl_*`. Once checked, the file is **moved** (not copied) into `ClipPilotData\uploads`, and the temporary folder is deleted. On cancel, error or app restart, the folder is also removed.
- yt-dlp's cache and Deno's cache are both kept in `ClipPilotData\cache`. Nothing is written to C:.
- Video is capped at 720p, with H.264 + AAC preferred (no re-encode). One download runs at a time, on its own worker.

## New dependencies (free, open source)

| Package | Version | Where |
|---|---|---|
| yt-dlp | 2026.12.06 | `backend\venv` |
| yt-dlp-ejs | 0.9.0 | `backend\venv` |
| Deno (JavaScript runtime yt-dlp needs for YouTube) | 2.9.8 | `D:\CLIP PLOTAI\ClipPilotAI\tools\deno\deno.exe` |

## Test results

- Backend unit tests: **107 passed**.
- Frontend: `npm run typecheck` and `npm run build` both **passed**.
- Live end-to-end test (`tests\e2e_youtube.py`): **all checks passed**.
  - **Video:** "Interview with a Senior Python Developer - Part1" by Kai Lentit, Creative Commons Attribution licence.
  - **Retrieval:** 20.6 MB at 1280×720 (H.264/AAC, 296.5 s), downloaded in 20 s. Exactly one file was stored and the temporary folder was cleaned up.
  - **Analysis:** Whisper + clip detection took 46 s and produced 5 clips (38–49 s each, 30–60 s preset). Every clip has real transcript text.
  - **Editing and export:** the thumbnail, rename and trim all worked. The 9:16 export took 23 s (11.7 MB) and downloaded correctly.
  - **Cancel:** cancelling a second retrieval left no temporary folder behind.

## Limitations

- YouTube's terms generally allow downloading only through YouTube's own features. Only use ClipPilot on videos you own, have permission for, or that carry a reuse licence. The permission tick records the user's confirmation; ClipPilot can't verify ownership itself.
- YouTube changes its site often. If retrieval starts failing, update yt-dlp:
  `backend\venv\Scripts\python.exe -m pip install -U yt-dlp yt-dlp-ejs`
- YouTube may sometimes ask for a sign-in ("not a bot") or rate-limit a connection. ClipPilot reports this and does not work around it.
- Videos that need a login (private, members-only, age-restricted) can't be retrieved.

## Start the app

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; .\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open http://127.0.0.1:8000.
