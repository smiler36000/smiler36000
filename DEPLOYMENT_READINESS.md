# ClipPilot AI: public deployment readiness report

Date: 2026-12-09. Status: **assessment only. Nothing has been deployed,
no accounts were created, and no data was changed.** Each phase in section 8
needs your approval first.

## 1. Summary

| Question | Answer |
|---|---|
| Can it run publicly with GH₵0/month hosting? | **Yes, with limits.** Cloudflare Pages + one Oracle Always Free ARM VM can run every current feature. |
| Is it ready to put online today? | **No.** ClipPilot is a single-user desktop app. It has **no login and no per-user data**: anyone who reached it could see, download and delete every project. That is the main blocker. |
| Does it depend on Claude? | **No.** See `INDEPENDENT_OPERATION.md`. Every AI feature runs on local open-source models, and the test passed with internet blocked. |
| Paid services required? | **None.** Oracle and Cloudflare both ask for identity checks at sign-up (Oracle requires a card); see section 6. |
| Feature most at risk | **YouTube link import.** YouTube often blocks downloads from cloud-server IP addresses. Uploading a file keeps working. |
| Capacity | Small. One heavy job at a time on 2 CPU cores: enough for you plus a few invited users, **not** an open site for the general public. |

## 2. Free-tier facts this is based on (checked 2026-12-09)

**Oracle Cloud Always Free** (from Oracle's own docs page):
- **Ampere A1 ARM:** "1,500 OCPU hours and 9,000 GB hours per month", which equals **2 OCPUs + 12 GB RAM**. Many guides still say 4 OCPUs / 24 GB; that is out of date.
- **Disk:** 200 GB of block plus boot volume in total, and 5 volume backups.
- **Other storage and traffic:** 20 GB Object Storage and 10 TB/month outbound data.
- **Region:** only in your **home region**, which you choose at sign-up and can't change.
- **Idle reclaim:** an instance can be reclaimed if, over 7 days, CPU (95th percentile), network *and* memory use are all under 20%.
- **AMD micro VMs** (1 GB RAM) are too small for Whisper or FFmpeg work.

**Cloudflare (Free plan):**
- **Pages** hosts static sites at no cost, which fits the React/Vite build.
- **Proxied requests** are limited to a **100 MB upload body**.
- **Large video files** through the free CDN proxy are restricted by Cloudflare's terms. Use R2 or a direct connection for those.
- **R2:** 10 GB-month Standard storage, 1 M Class A and 10 M Class B operations per month, free egress.

Sources: [Oracle Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm), [Cloudflare limits (100 MB body)](https://developers.cloudflare.com/workers/platform/limits/), [Cloudflare 413 error](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/4xx-client-error/error-413), [R2 pricing](https://developers.cloudflare.com/r2/pricing/), [yt-dlp datacenter-IP reports](https://github.com/yt-dlp/yt-dlp/issues/15793).

## 3. Recommended architecture (GH₵0/month)

> **Updated in Phase C/D:** the VM now serves the web pages itself at `https://<IP-with-dashes>.sslip.io` (one address, so sign-in cookies work in every browser). Pages + a separate API address is cross-site and breaks sign-in where third-party cookies are blocked; it remains an option with your own domain (`app.` + `api.`). See `LINUX_AND_FRONTEND.md` §3 and `DEPLOY_GUIDE.md`. The diagram below is the original plan.

```
Browser ── https://clippilot.pages.dev ──> Cloudflare Pages (React build, free)
   │
   └── https://api.<VM-IP>.sslip.io ──> Oracle A1 VM (Ubuntu 24.04 ARM, 2 OCPU / 12 GB)
                                         Caddy (HTTPS, Let's Encrypt, rate limits)
                                         └─ FastAPI (uvicorn) + job worker
                                            └─ /srv/clippilot on the 200 GB volume:
                                               database, uploads, exports, thumbnails, models
   Nightly: SQLite backup ──> Cloudflare R2 (or Oracle Object Storage), a few MB
```

Why the API does **not** go through Cloudflare's proxy:
- the 100 MB upload limit would block most videos;
- Cloudflare's terms restrict serving video through the free CDN.

Caddy on the VM gives free automatic HTTPS instead. `sslip.io` provides a free hostname that points at the VM's IP, so no domain purchase is needed. A domain is optional, costs about $10 a year (not monthly), and makes cookies simpler.

R2 is only for backups, not for user videos: 10 GB fills quickly with video, and the VM's disk is ~150 GB after the boot volume.

## 4. What already works on Linux / ARM

| Part | Linux ARM64 status |
|---|---|
| FastAPI, uvicorn, SQLAlchemy, SQLite | Pure Python, fine |
| faster-whisper / CTranslate2 | ARM64 wheels exist |
| onnxruntime, sherpa-onnx (speakers), MiniLM, YuNet | ARM64 wheels exist |
| OpenCV, numpy, Pillow, PySceneDetect | ARM64 wheels exist |
| FFmpeg / FFprobe | `apt install ffmpeg` (paths already configurable by environment variable) |
| yt-dlp + Deno | Both have Linux ARM64 builds |
| Local LLM (Qwen2.5-1.5B GGUF) | Same model file; llama.cpp must be the Linux build. Uses ~1.5 GB RAM while running |
| Models stored persistently | Already: `CLIPPILOT_STORAGE/models`. Whisper now loads from disk first (no repeat downloads) |
| Long work outside HTTP requests | Already, for transcription, detection, rendering, thumbnails, packages and the LLM, through the job worker. **Exception:** ZIP downloads are built inside the request (needs fixing) |
| Real progress, cancel, errors | Already, for jobs and exports |
| Temp-file cleanup | Already: on start, after each job, and on project delete |

## 5. Gaps that must be fixed before going public

| # | Gap | Why it matters | Work needed |
|---|---|---|---|
| 1 | **No authentication, no per-user data** (13 tables, 103 API routes, all shared) | Anyone could read or delete everyone's videos | Add users (passwords hashed with a standard algorithm) and an `owner` on projects; check ownership on **every** route. Media and download links get short-lived signed URLs (a `<video>` tag can't send a login header). Add tests proving user A can't reach user B's data |
| 2 | **Open sign-up would be abused** (free CPU for anyone) | 2 cores are used up by a few users | **Invite-only** registration (you create invite codes). Optional free Cloudflare Turnstile on sign-in |
| 3 | **No rate limits or quotas** | A single user could fill the disk or the queue | Per-user rate limits; upload limit (suggest **500 MB / 30 min** per video, down from 2 GB); storage quota (suggest **5 GB per user**); daily processing-minutes quota; a clear "quota reached" message |
| 4 | **In-memory job queue** (one thread; lost on restart; no retries; no fairness) | A restart loses queued work; one user can block others | Store the queue in the database. Retry failed steps up to 2× with back-off. One heavy job at a time (2 cores), light jobs alongside, chosen from CPU and RAM. Fair order between users. Resume after restart |
| 5 | ZIP downloads built inside the request | Slow for big projects; can time out | Build the ZIP as a job, then download it |
| 6 | **Windows-only bits** | Will fail on Linux | Thumbnail fonts come from `C:\Windows\Fonts`; Impact, Arial Black and others are Microsoft fonts that can't be copied to a server, so switch to free fonts (e.g. Anton, Bebas Neue, Oswald, Inter, all OFL). `llama-server.exe` / `deno.exe` names. `os.startfile` (the "open folder" button) is desktop-only. The memory meter needs a Linux version |
| 7 | **Frontend assumes the same server** (`/api/...`) | Pages and the API are on different sites | `VITE_API_BASE` setting, login screen, token handling, SPA routing file for Pages. CORS limited to the Pages address only |
| 8 | **Settings page exposes server paths** and global settings | Users would change everyone's settings | Split into per-user preferences and admin-only server settings |
| 9 | **Production setup** | Not present | systemd service, Caddy config, secrets in a root-only env file (never in Git), firewall (only 80/443 plus SSH by key), log rotation, automatic security updates, nightly backup with a restore test, health page, friendly "server unavailable" screen in the frontend |

Gap 1 is the largest change and the riskiest. It touches almost every API file, though not the AI or video code. I would do it carefully, with isolation tests, and keep the desktop mode working exactly as today: one admin user, no login on `127.0.0.1`.

## 6. What can't work fully within the free limits

| Feature | Status on the free server |
|---|---|
| **YouTube link import** | **Likely unreliable.** YouTube commonly blocks downloads from cloud-provider IPs ("Sign in to confirm you're not a bot"). The usual workarounds (cookies from a signed-in account, residential proxies) break your own rules and YouTube's terms, so I won't add them. It would also mean a public service downloading other people's videos, which is a copyright and YouTube-terms risk for you. **Recommendation:** in the public version, YouTube import is admin-only (you) and shows a clear message when YouTube refuses; users upload files instead. Everything else works on uploaded files. |
| **Uploads over ~500 MB** | Possible (no Cloudflare proxy in the way) but slow on the VM. A per-user limit is recommended. |
| **Many simultaneous users** | 2 OCPUs → one heavy job at a time. Others wait in the queue with a position and time estimate. |
| **Whisper `small`** | Works but slow on 2 cores; offer `tiny`/`base` publicly. |
| **Local LLM titles** | Works (12 GB RAM is enough). Runs as a queued job, ~45 s+ each. |
| **Storing everyone's videos long-term** | ~150 GB usable. Quotas plus auto-deleting *working/temp* files (never final exports without the user's action, as now). |

## 7. Risks and costs to know before approving

- **Card at sign-up:**
  - Oracle requires a credit or debit card for identity verification, even for Always Free. Some cards are declined, and I can't check which ones in advance.
  - Cloudflare Pages needs no card. Whether R2 needs one isn't settled: Cloudflare's R2 product page says "no credit card required", but other sources said R2 needed a card even on the free tier, and I haven't confirmed which applies now.
- **"Out of host capacity":** free ARM VMs are often unavailable in popular regions. You may have to retry over several days.
- **Region:** the home region is permanent, and there is no Oracle region in West Africa. Johannesburg, London or Frankfurt are the likely choices; pick by availability and latency from Ghana.
- **Idle reclaim:** a VM that stays quiet for a week can be reclaimed. Normal use avoids it. Keep backups off the VM regardless.
- **Free limits can change:** Oracle already cut the ARM allowance from 4 OCPU / 24 GB to 2 / 12. Keep the nightly off-server backup so you can move.
- **Avoid accidental charges:** stay on the Always Free account (don't upgrade to Pay-As-You-Go unless you choose to). If you ever upgrade, set a budget alert at $1.
- **Ongoing cost:** **GH₵0/month** if you stay within the limits above. An optional domain is ~$10/year.

## 8. Proposed plan (each phase needs your approval)

| Phase | What | Where | Changes hosting? |
|---|---|---|---|
| **A** ✅ | **Done 2026-12-09** (branch `feature/accounts`, see `ACCOUNTS.md`): accounts, sessions, invite-only sign-up, admin CLI and page, per-user data on all 13 tables, per-user brand kits, admin-only server settings; 195 unit tests + live two-user test pass; desktop mode unchanged | This PC | No |
| **B** ✅ | **Done 2026-12-10** (branch `feature/phase-b-queue-quotas`, see `QUEUE_AND_LIMITS.md`): persistent fair job queue with retries, resume after restart, CPU/RAM-aware workers; .zip as a background job; upload, storage, daily-minutes, queue and request-rate limits; usage panel; "server unavailable" banner. 222 unit tests + live limits and isolation tests pass; desktop mode unchanged | This PC | No |
| **C** ✅ | **Done 2026-12-10** (branch `feature/phase-c-linux`, see `LINUX_AND_FRONTEND.md`): bundled free OFL fonts with stand-ins for Windows fonts (thumbnails + captions), FFmpeg/Deno/llama-server found on Linux, Linux memory meter, open-folder desktop-only, `VITE_API_BASE` + `_redirects` + CORS limited to allowed origins, per-user preferences with admin-only server settings. 239 unit tests + live isolation and limits tests pass; desktop mode unchanged | This PC | No |
| **D** ✅ | **Done 2026-12-10** (branch `feature/phase-d-production`, see `DEPLOY_GUIDE.md` and `deploy/`): install script, hardened systemd service, Caddy HTTPS config, root-only settings file template, nightly backup with restore test (+ optional rclone off-server copy), restore and self-rolling-back update scripts, account wrapper, log limits, firewall and automatic security updates; YouTube link import admin-only on servers (`CLIPPILOT_URL_IMPORT`). 248 unit tests + live isolation test pass; scripts syntax-checked but **not yet run on Linux** (Phase E) | Files in the repo | No |
| **E** | Production-like test on Linux: install Ubuntu in WSL2 **on D:** (a free ~1 GB download, needs your OK), run the full test suite plus multi-user, quota and abuse tests with production settings | This PC | No |
| **F** | You create the Oracle and Cloudflare accounts (I can't do sign-ups or card details). Then I guide or script the VM setup and you run the final test on the real ARM server | Oracle + Cloudflare | **Yes, only with your go-ahead** |

Rough size: A and B are the bulk of the work; C–E are smaller. Existing
projects stay; on upgrade they're assigned to your admin account.

## 9. Decisions I need from you

1. Approve starting **Phase A** (accounts and data isolation)?
2. Public sign-up: **invite-only** (recommended) or open?
3. Suggested limits OK? 500 MB / 30 min per video, 5 GB storage per user, Whisper tiny/base only.
4. YouTube link import in the public version: **admin-only** (recommended), off, or for everyone?
5. OK to install Ubuntu under WSL2 on D: later for the Linux test (Phase E)?
