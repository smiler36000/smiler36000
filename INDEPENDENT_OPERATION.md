# Running ClipPilot AI on your own (no Claude needed)

ClipPilot AI does **not** use Claude, the Claude API, Claude Desktop or any
other paid AI service. Claude was only the tool used to *write* the code.
Every AI feature runs on free, open-source models stored on your D: drive.
When your Claude Pro subscription ends, ClipPilot keeps working exactly as it
does today.

What you lose when Claude Pro ends is the ability to ask Claude to **change**
ClipPilot. Running and using it is not affected.

---

## 1. AI feature audit

The code was searched for any Claude, Anthropic, OpenAI or Gemini use, API
keys, and any other paid AI service. **None were found.** The only outside
web addresses the app contacts are YouTube's (for importing videos). Hugging
Face is contacted once, only if you pick a Whisper size you haven't
downloaded yet.

| Feature | What does the work | Licence | Runs on | Claude / paid API? | Needs internet? |
|---|---|---|---|---|---|
| Transcription | faster-whisper (CTranslate2) with the Whisper **tiny** model, int8 on CPU | MIT | Your PC | No / No | No. `base`/`small` download once (free) the first time you choose them |
| Clip detection | ClipPilot's own scoring (hooks, pacing, keywords, audio energy) + MiniLM ONNX model for topic coherence + PySceneDetect | Apache-2.0 / BSD | Your PC | No / No | No |
| Speaker detection | sherpa-onnx with pyannote segmentation-3.0 and 3D-Speaker CAM++ | Apache-2.0 / MIT | Your PC | No / No | No |
| Captions (burned-in and SRT/VTT) | Whisper word timings + FFmpeg | MIT / LGPL | Your PC | No / No | No |
| Vertical reframing / face tracking | OpenCV with the YuNet face model | Apache-2.0 / MIT | Your PC | No / No | No |
| Thumbnails | OpenCV frame picking + Pillow drawing, with Windows' own fonts | Apache-2.0 / HPND | Your PC | No / No | No |
| Titles, descriptions, hashtags | Built-in generator (words taken from the transcript) | ClipPilot code | Your PC | No / No | No |
| "AI" titles/hashtags (optional) | Qwen2.5-1.5B-Instruct (Q4 GGUF) via llama.cpp `llama-server` | Apache-2.0 / MIT | Your PC, started only for the job | No / No | No |
| AI Editing Assistant | ClipPilot's own rule-based instruction parser (no language model) | ClipPilot code | Your PC | No / No | No |
| Creator Studio analysis | ClipPilot's own extraction from the transcript | ClipPilot code | Your PC | No / No | No |
| Rendering, music, YouTube package | FFmpeg + Python | LGPL / PSF | Your PC | No / No | No |
| Exports gallery | FastAPI + SQLite + React | MIT / public domain | Your PC | No / No | No |
| Import from a YouTube link | yt-dlp + Deno (YouTube's player check) | Unlicense / MIT | Your PC | No / No | **Yes**, it downloads from YouTube. No account or cookies |

**Features that genuinely need a paid service: none.**

### Ongoing costs

| Item | Cost |
|---|---|
| Claude Pro / Claude API | **Not needed** to run ClipPilot. Only needed if you want Claude to change the code later. |
| Other AI APIs | None used. $0. |
| Models (Whisper, MiniLM, speaker models, YuNet, Qwen2.5) | Free, already on D: (about 1.2 GB). |
| Tools (Python, FFmpeg, Deno, yt-dlp, Node.js) | Free. |
| Internet | Only for YouTube imports and optional updates. |
| Electricity / your PC | The only real running cost. |

### Things to keep in mind (not costs)

- **YouTube changes.** YouTube changes its site often, and yt-dlp releases
  fixes for that. If YouTube links stop importing, update yt-dlp (section 4).
  Uploading a file you already have always works.
- **The optional local LLM** needs about 1.5 GB of free RAM while it runs. If
  it's missing or fails, titles and hashtags come from the built-in
  generator instead.
- **Python** comes from the Microsoft Store (3.13). Don't uninstall it; the
  app's `venv` is built on it. Normal 3.13.x updates are fine.

---

## 2. Starting and stopping ClipPilot

Close nothing else; you don't need Claude open.

**Start** (opens a PowerShell window running the app, then your browser):

```powershell
& "D:\CLIP PLOTAI\ClipPilot AI\start.ps1"
```

Then use it at **http://127.0.0.1:8000**.

**Stop:** close the PowerShell window titled with `uvicorn` (or press
`Ctrl+C` in it). A job that was still running is marked "Interrupted" on
the next start; just start it again.

**Desktop shortcut (optional):** right-click the desktop → New → Shortcut, and
use this as the location:

```
powershell.exe -ExecutionPolicy Bypass -File "D:\CLIP PLOTAI\ClipPilot AI\start.ps1"
```

### Check that everything is in place

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; .\venv\Scripts\python.exe -m app.selfcheck --models
```

It lists every tool and model with OK / FAIL / WARN, loads Whisper offline
and starts the local LLM once. It needs no internet.

### Prove it runs without Claude and without internet

1. Quit Claude Desktop completely (right-click its icon in the system tray →
   Quit) and close any ClipPilot window.
2. Run:

```powershell
& "D:\CLIP PLOTAI\ClipPilot AI\independence-test.ps1"
```

It starts ClipPilot with its internet access blocked, then runs every AI
feature on a **new** test project made from the public-domain NASA interview
already on D:. That covers transcription, clip detection, rendering,
captions, reframing, Assistant edits, music, thumbnails, titles, hashtags,
the local LLM, the YouTube package and the Exports gallery. It takes 10–20
minutes and opens a report from `D:\CLIP PLOTAI\ClipPilotData\reports`.
The report records which Claude processes (if any) were running.
Existing projects are not touched; delete the "Independence test" project
afterwards if you like.

---

## 3. Where everything lives (all on D:)

| What | Where |
|---|---|
| App code | `D:\CLIP PLOTAI\ClipPilot AI` (Git, pushed to GitHub) |
| Database | `D:\CLIP PLOTAI\ClipPilot AI\backend\app\database.db` |
| Videos, exports, thumbnails, temp files | `D:\CLIP PLOTAI\ClipPilotData` |
| AI models | `D:\CLIP PLOTAI\ClipPilotData\models` |
| FFmpeg, Deno | `D:\CLIP PLOTAI\ClipPilotAI\tools` |
| Database backups | `D:\CLIP PLOTAI\ClipPilotData\backups` |

**Back up:** copy `database.db` (while ClipPilot is stopped) and the
`ClipPilotData\exports` folder to another drive now and then.

---

## 4. Maintenance without Claude

**Update yt-dlp** (if YouTube imports start failing):

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; .\venv\Scripts\python.exe -m pip install -U yt-dlp yt-dlp-ejs
```

**Use a more accurate Whisper model:** Settings → Transcription model →
`base` or `small`. The first transcription downloads it once (free, from
Hugging Face) into `ClipPilotData\models\whisper`.

**Rebuild the Python environment** (new PC, or the venv broke). Install
Python 3.13 from the Microsoft Store, then:

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; py -3.13 -m venv venv; .\venv\Scripts\python.exe -m pip install -r requirements-lock.txt
```

`requirements-lock.txt` pins the exact versions tested here.

**Rebuild the web interface** (only after changing files in `frontend\src`;
`start.ps1` does this automatically). Needs Node.js (free, nodejs.org):

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\frontend"; npm ci; npm run build
```

**Moving to another PC:** copy the whole `D:\CLIP PLOTAI` folder (code,
`ClipPilotData`, `ClipPilotAI\tools`), rebuild the venv as above, then run
the self-check. Paths can be changed with environment variables or a
`.env` file in the `ClipPilot AI` folder: `CLIPPILOT_STORAGE`,
`CLIPPILOT_FFMPEG_DIR`, `CLIPPILOT_DENO`, `CLIPPILOT_DB`.

**Getting code changes in future** without Claude: the project is a normal
Python (FastAPI) + React (Vite) app in Git, so any developer, or any free AI
coding tool, can work on it. Run the unit tests after a change:

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; .\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

---

## 5. Test results (2026-12-08)

**Self-check, with internet blocked:** all items OK.
- Every package and tool is present: FFmpeg, FFprobe and Deno.
- All the models are present: Whisper tiny, MiniLM, the speaker models, YuNet, and Qwen2.5 with llama.cpp.
- Whisper loaded offline in 4.1 s. The local LLM started in 22.6 s.

**Full independence test, with internet blocked for the app:** ALL PASSED.
The test made a new project (19) from the NASA interview and checked:
- **Transcription and clip detection:** finished in 33 s and found 4 clips.
- **Rendering:** the first clip was watchable after 46 s, and all 4 were rendered after 76 s, in rank order.
- **Edits:** aspect, captions, shortening, presets, filler and audio edits, undo, and music with fades, all applied and verified.
- **Thumbnails:** 4/4 real 1280x720 images, and the revisions changed the files.
- **Text:** titles, description and hashtags. The local LLM wrote titles and hashtags in 47 s.
- **YouTube package and Exports gallery:** both completed.

**What still needs your check:** this run was started from inside Claude, so `claude.exe` was running at the time. ClipPilot never talks to Claude, but for the final proof quit Claude Desktop and run `independence-test.ps1` yourself (section 2). The report then says "Claude processes running during the test: none".
