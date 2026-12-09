# Creator Studio: report

Branch `feature/creator-studio`, built on top of the existing app. Nothing was rebuilt and no project data was deleted. Everything runs on this PC and writes only to `D:\CLIP PLOTAI\ClipPilotData`. No paid APIs or accounts are used.

## Where to find it

There is a new **Creator Studio** entry in the sidebar (`/studio`). It has six tabs: **Clips**, **Thumbnails**, **Titles & SEO**, **Captions**, **Video editing** and **Export**.

## What works (tested)

| Feature | How it works | Tested on |
|---|---|---|
| **Thumbnails, 1280×720, JPG or PNG** | Rendered with Pillow from a JSON design. The preview and the export use the same renderer, so the preview is exact. | Clips 22, 38, 43: all 6 styles, via the API and the UI |
| Auto thumbnail | Scores 8 real frames by sharpness, exposure and faces (YuNet), then uses real spoken words for the text. | Faces found in 4 of 8 frames on clip 38 |
| Manual frame | Strip of frames to pick from, a frame at any time, or an uploaded background. | API + UI |
| Text editing | Font (Windows fonts), size, colour, outline, shadow, background box, alignment, rotation, upper case; drag to position. | UI (drag verified with pointer events) |
| Shapes | See-through highlight boxes, circles and arrows. In the Reaction style the ring is placed on a detected face, and only when a face was found. | Unit tests + clip 38 |
| Image upload | PNG, JPG or WebP up to 10 MB, de-duplicated, stored in `thumbnails/studio/uploads`. | API; bad files are rejected |
| Readability warnings | Warns about small text, too many words, and PNGs over YouTube's 2 MB limit. JPGs are always kept under 2 MB. | Unit + live |
| Six styles | Bold, Clean, Educational, Podcast, Entertainment, Reaction. | All rendered in 1.2–1.6 s (API, including the HTTP round trip) |
| **Titles** | Shorts (≤60 characters) and regular (≤100), taken from the clip's own sentences. Editable; click to select; "Save and rename clip". Channel boilerplate ("thanks for watching", "hey guys welcome back") is never offered. | Clips 22, 38, 43 |
| **Description** | Hook, "In this clip", topics, a credit line (only when the project has a stored source URL), `[Add your links here]`, a call to action and hashtags. No invented links or facts. | Unit test checks the only URL is the stored source |
| **Tags, hashtags, search phrases** | Editable chips with copy buttons; 500-character tag limit. Search phrases are only phrases actually spoken. | UI: adding a tag and saving persisted |
| **Content analysis** | Main topic, key message, strongest hook, keywords, categories and likely audience, from transparent offline rules over the transcript. | Analysis takes about 0.2 s |
| **Captions** | Existing word-timed captions plus new **Karaoke fill** (`\kf` per word, timed to Whisper) and **Podcast** (dark bar). New **outline** (none, thin, thick) and **background box** options for any style. Text editing, position, font, colour and SRT/VTT download were already there. | libass renders checked visually; UI preview rendered in 4 s |
| **Export presets** | Shorts 9:16 1080×1920, Standard 16:9 1920×1080, Square 1:1 1080×1080. MP4 with H.264 (Intel QSV) + AAC. | ffprobe: `h264`/`aac` at the right sizes |
| **Smart framing** | Existing auto, face-follow and two-person modes, plus a new **"My crop position"** (manual). The crop window is drawn over a real frame, and "Render real preview" runs FFmpeg. | Clip 43 at x=0.3 rendered and checked |
| **Prepare for YouTube** | One job writes a folder in `ClipPilotData\exports\youtube\<clip>_<time>\`. It is queued on the same single worker, so it never runs alongside transcription (8 GB RAM). Cancel, open folder, and download as .zip are available. The temporary zip is deleted after sending. | Clips 22 (Shorts, 8 s), 38 (Standard, low-storage clip, 20 s), 43 (Shorts from the UI) |

The package folder contains:
- `video.mp4`
- `thumbnail.jpg`
- `title.txt`, `description.txt`, `tags.txt`, `hashtags.txt`
- `captions.srt` and `captions.vtt`, timed to the exported video even after pause removal
- `metadata.json` with `"published": false`
- `UPLOAD_CHECKLIST.txt`

The package also adds warnings:
- a Shorts clip over 3 minutes
- the description still containing the `[Add your links here]` placeholder
- unexpected codecs

## Tests

- `tests/test_studio.py`: 21 new unit tests covering analysis (no invented text or links, limits, boilerplate), thumbnails (all styles, faces, uploads, path traversal, 2 MB), the new caption styles and package helpers.
- `tests/e2e_studio.py <clip_id> [shorts|standard|square]`: a live check against the running backend. It uses existing clips only, with no downloads. It passed with 0 failures on clips 22 and 38.
- The full suite has 139 tests and all pass.

## Incomplete or limited (honest notes)

- **No direct publishing.** No YouTube API connection is configured, so ClipPilot only prepares a folder for manual upload in YouTube Studio. The UI and the checklist both say this.
- **Shorts thumbnails:** YouTube picks Shorts thumbnails in its mobile app. The thumbnail file is still useful for regular uploads and for reference.
- **Title and description quality depends on the transcript.** The rules extract what was said and don't rewrite it creatively. For casual chatter (for example clip 43) the topic and keywords can be weak ("edit", "sorry"); every field is editable. The optional local Qwen model in the existing Metadata panel can suggest alternatives, but the Studio does not use it.
- **Manual crop is horizontal only.** The window keeps the full height and slides left and right. It has no effect when the source already matches the preset (for example 16:9 to 16:9).
- **Framing preview** renders the first seconds of speech, so it may show a different moment from the still frame used to place the window.
- **Source credit and licence:** the credit line uses the stored source URL and title. Channel and licence are not stored by the importer, so they are not printed. Add them yourself if the licence requires attribution.
- **Drag in the thumbnail editor** uses pointer events. It was verified with dispatched pointer events and a re-render; the browser-automation drag tool doesn't send pointer events, so a hands-on drag check by you is still worthwhile.

## Database and storage changes

These are additive, and the database was backed up automatically before the migration:
- `clips.reframe_x`, `clips.studio`, `clips.thumbnail_spec` (new columns)
- a new `youtube_packages` table

Packages made during testing are kept, since exports are never auto-deleted. Delete these folders if you don't want them:
- `exports\youtube\clip_22_*`
- `exports\youtube\clip_38_*`
- `exports\youtube\clip_43_*`

Test edits to the studio fields of clips 22, 38 and 43 were reset afterwards.

## Files

- **New backend:** `app/api/studio.py`, `app/services/studio/{analysis,thumbnails,package}.py`
- **Changed backend:** `database.py`, `main.py`, `pipeline.py`, `reframing.py` (manual mode), `video/service.py` (`output_path`, VTT), `video/subtitles.py` (karaoke, podcast, outline, box), `api/clips.py` and `api/exports.py` (manual mode)
- **New frontend:** `pages/CreatorStudio.tsx`, `components/studio/ThumbnailEditor.tsx`
- **Changed frontend:** `api.ts`, `App.tsx`, `layout.tsx`, `CaptionsPanel.tsx`, `CaptionLivePreview.tsx`, `ClipEditor.tsx` (manual framing option)
