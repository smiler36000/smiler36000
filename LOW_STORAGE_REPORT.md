# Low-Storage Processing: Implementation and Test Report

Date: 2026-12-06 · Branch: `feature/low-storage` (not merged)

## How it works

Long or large YouTube videos are processed **audio-first**. "Long or large" means 10 minutes or more, or a full download estimated at 150 MB or more; both thresholds can be set in `.env`.

1. yt-dlp downloads only a modest-bitrate audio stream (about 0.45 MB per minute) to D:.
2. Whisper transcribes it in **15-minute windows** with a streaming loudness pass. RAM therefore stays flat however long the video is. The old code held the whole audio in memory: about 230 MB per hour of video.
3. Clip detection runs on the transcript, as before.
4. For each clip, FFmpeg fetches **only that section** of the 720p video with HTTP range requests:
   - The fetch is a stream copy, so nothing is re-encoded.
   - Each clip gets 30 s of padding on both sides for trimming, and clips close together are fetched as one section.
   - The real start time of every section is **measured** with FFprobe, not assumed. The copy starts at the keyframe before the requested time, so the measurement matters.
5. Previews, thumbnails, reframing and export all use the clip's section. If you trim past the edge of a section, ClipPilot fetches the extra video automatically.

Short videos still download in full (at most 720p), as before.

**Never deleted automatically:** the audio file, clip sections and exports. They are removed only when you delete the project.

## Folders on D: (`ClipPilotData`)

| Folder | Contents | Clean-up |
|---|---|---|
| `temp\ytdl_*` | yt-dlp downloads in progress | removed after every download, cancel or error, and at startup |
| `temp\audio` | WAV files for Whisper and speaker detection | removed after each job, and at startup |
| `temp\segments` | clip sections while they download | removed after each fetch, and at startup |
| `working\video_<id>` | clip sections of audio-first videos | kept; removed when the project is deleted |
| `uploads` | full videos, or the audio file of audio-first videos | kept |
| `exports` | final clips | kept |

**Storage checks:**
- Downloads, section fetches and exports stop rather than leave less than 1 GB free.
- The link screen warns when less than 3 GB is free.

## Live test

**Video:** "Lecture 1 – How to Start a Startup", YC Root Access, 43 min 53 s, Creative Commons Attribution.

| Measurement | Result |
|---|---|
| Full 720p video (estimate) | 453.8 MB |
| Audio downloaded | 19.9 MB (Opus) in 17 s |
| Clip sections stored | 35.4 MB in 6 files (5 clips + 1 extra fetch after a trim) |
| **Total kept on D:** | **55.2 MB, 88% less than the full video** |
| Peak temporary storage | 80.3 MB |
| Peak memory (backend process) | 1,050 MB |
| Transcription + detection + section fetching | 827 s (Whisper tiny on CPU, about 3.2× real time) |
| Extra fetch after trimming 65 s past the edge | 59 s |
| 2 exports, 9:16 with captions | 97 s; 12.2 MB (the 104 s clip) and 2.2 MB |
| Clean-up | temp folders empty afterwards; deleting the project removed the audio and sections |

**Clip offset checks:** every clip's section covered the clip, with the offset measured. For example, clip 34 was requested from 2,494 s; its file starts at 2,461.73 s and usable picture and sound start at 2,464.3 s.

**Memory caveat:** memory was measured by sampling `tasklist` every 0.5 s. The FFmpeg and Deno helper processes never pushed the total above the backend's own peak.

**Automated tests:** 118 unit tests pass, including 11 new low-storage tests. The frontend typecheck and build pass.

## Limitations

- **Network needed after analysis:** audio-first videos need internet when clips are first previewed, edited or exported, because sections are fetched then. Clips that were already fetched work offline.
- **YouTube restrictions:** if YouTube blocks a section fetch (rate limit, sign-in check), the clips stay and the message says so. ClipPilot retries when the clip is opened, and never bypasses the block.
- **Slow first fetch:** the first section per batch can take 30–40 s while YouTube's stream starts; later sections take a few seconds.
- **No lower-resolution working copies:** none were needed. Analysis uses audio only, and reframing runs on the clip's 720p section, which it already scales down internally.
- **Uploaded files:** files uploaded through the older upload API are processed in full, as before.
