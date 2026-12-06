import { useEffect, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import {
  Link2,
  Wand2,
  AlertCircle,
  Loader2,
  MonitorPlay,
  ExternalLink,
  ShieldCheck,
  FileVideo,
  CheckCircle2,
  Info,
} from "lucide-react"
import { ProgressBar, cx } from "./ui"
import { api, errorMessage, formatBytes, type LengthPreset, type YouTubeValidation } from "../api"

const PRESETS: { id: LengthPreset | null; label: string }[] = [
  { id: null, label: "Auto length" },
  { id: "short", label: "15–30 s" },
  { id: "medium", label: "30–60 s" },
  { id: "long", label: "60–90 s" },
]

const VIDEO_EXT = /\.(mp4|mov|mkv|webm|m4v)$/i

/**
 * YouTube → Get Clips.
 *
 * ClipPilot validates the YouTube link and reads public metadata through
 * YouTube's official oEmbed endpoint.  It does not retrieve the video file:
 * no official YouTube API exposes media streams, and ClipPilot will not
 * bypass that.  The owner-authorized path is a file the user downloaded
 * themselves in YouTube Studio or Google Takeout; choosing it runs the real
 * local pipeline (FFprobe → Whisper → clip detection).  When that file is
 * chosen, "Get clips" uploads it, starts AI analysis and opens the Clip
 * Finder.  Nothing is ever presented as retrieved when it was not.
 */
export const UrlImport = ({ initialUrl = "", compact = false }: { initialUrl?: string; compact?: boolean }) => {
  const navigate = useNavigate()
  const fileRef = useRef<HTMLInputElement>(null)
  const [url, setUrl] = useState(initialUrl)
  const [check, setCheck] = useState<YouTubeValidation | null>(null)
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [ownerConfirmed, setOwnerConfirmed] = useState(false)
  const [preset, setPreset] = useState<LengthPreset | null>(null)
  const [busy, setBusy] = useState(false)
  const [uploadPct, setUploadPct] = useState<number | null>(null)
  const [phase, setPhase] = useState<string | null>(null)

  // Validate after a short pause. YouTube only sees a metadata request.
  useEffect(() => {
    setCheck(null)
    setError(null)
    setFile(null)
    setOwnerConfirmed(false)
    const value = url.trim()
    if (!value) return
    let cancelled = false
    const timer = window.setTimeout(async () => {
      setChecking(true)
      try {
        const result = await api.validateYoutube(value, true)
        if (cancelled) return
        setCheck(result)
        if (!result.valid) setError(result.error || "That isn't a YouTube video link.")
      } catch (e) {
        if (!cancelled) setError(errorMessage(e))
      } finally {
        if (!cancelled) setChecking(false)
      }
    }, 500)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [url])

  const valid = !!check?.valid
  const meta = check?.metadata
  const links = check?.links
  const working = busy || uploadPct !== null

  const chooseFile = (picked: File | undefined) => {
    if (!picked) return
    if (!VIDEO_EXT.test(picked.name)) {
      setError("Choose an MP4, MOV, MKV or WebM file.")
      return
    }
    setFile(picked)
    setOwnerConfirmed(false)
    setError(null)
  }

  const start = async () => {
    if (working) return
    if (!valid) {
      setError(
        url.trim()
          ? check?.error || "Paste a single YouTube video link."
          : "Paste a YouTube video link first.",
      )
      return
    }
    if (!file) {
      setError(
        "YouTube does not give ClipPilot the video file automatically. Download your own video in " +
          "YouTube Studio or Google Takeout, then choose that file here.",
      )
      fileRef.current?.click()
      return
    }
    if (!ownerConfirmed) {
      setError("Confirm that you downloaded this file yourself and have the right to use it.")
      return
    }

    setBusy(true)
    setError(null)
    setUploadPct(0)
    setPhase("Uploading your video")
    try {
      const source = check?.canonical_url
        ? { url: check.canonical_url, title: meta?.status === "ok" ? meta.title : null }
        : undefined
      // The file is the user's own Studio/Takeout download; the YouTube link
      // is stored on the project as a reference. Nothing is fetched remotely.
      const uploaded = await api.upload(file, null, setUploadPct, source, true)
      setPhase("Starting AI analysis")
      await api.startProcessing(uploaded.project_id, { length_preset: preset })
      navigate(`/clip-finder?project=${uploaded.project_id}`)
    } catch (e) {
      setError(errorMessage(e))
      setBusy(false)
      setUploadPct(null)
      setPhase(null)
    }
  }

  return (
    <div className={cx("w-full", compact ? "max-w-2xl mx-auto" : "")}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          start()
        }}
        className="flex items-center gap-2 p-1.5 pl-4 rounded-full bg-slate-950/80 border border-white/[0.12] focus-within:border-purple-400/60 shadow-[0_20px_60px_-20px_rgba(108,80,255,0.6)]"
      >
        <Link2 className="w-4 h-4 text-slate-500 shrink-0" />
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          disabled={working}
          placeholder="Paste a YouTube video link (watch, youtu.be, Shorts or embed)"
          aria-label="YouTube video link"
          className="flex-1 min-w-0 bg-transparent outline-none text-sm text-slate-100 placeholder:text-slate-500 py-2"
        />
        <button
          type="submit"
          disabled={working || checking || !url.trim()}
          className="inline-flex items-center gap-1.5 h-10 px-5 rounded-full text-sm font-semibold bg-white text-slate-950 hover:bg-slate-200 disabled:opacity-40 transition-colors shrink-0"
        >
          {working ? <Loader2 className="w-4 h-4 animate-spin" /> : <Wand2 className="w-4 h-4" />} Get clips
        </button>
      </form>

      <div className="flex flex-wrap items-center justify-center gap-1.5 mt-3">
        {PRESETS.map((p) => (
          <button
            key={p.label}
            type="button"
            disabled={working}
            onClick={() => setPreset(p.id)}
            className={cx(
              "h-7 px-3 rounded-full text-xs border transition-colors",
              preset === p.id ? "bg-white/[0.12] border-white/25 text-white" : "border-white/[0.08] text-slate-400 hover:text-white",
            )}
          >
            {p.label}
          </button>
        ))}
      </div>

      <div className="mt-4 text-left space-y-3">
        {checking && !check && (
          <p className="text-xs text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="w-3.5 h-3.5 animate-spin" /> Checking the YouTube link…
          </p>
        )}

        {valid && (
          <div className="p-4 rounded-2xl border border-amber-400/25 bg-amber-500/[0.07] flex gap-3">
            <MonitorPlay className="w-5 h-5 text-amber-300 shrink-0 mt-0.5" />
            <div className="text-[13px] text-amber-50/90 leading-relaxed min-w-0 flex-1">
              <p className="font-semibold text-amber-200 flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4" /> YouTube link valid · video file not retrieved
              </p>
              {meta?.status === "ok" && meta.title ? (
                <p className="mt-1 text-amber-50">
                  <b>{meta.title}</b>
                  {meta.author_name ? ` · ${meta.author_name}` : ""}
                </p>
              ) : (
                <p className="mt-1">Public metadata is unavailable, but the link itself is valid.</p>
              )}
              <p className="mt-1">
                YouTube's official APIs return titles and channels, never the video. ClipPilot does not
                bypass that restriction, so it cannot fetch this video automatically.
              </p>
              {meta && meta.status !== "ok" && meta.message && (
                <p className="mt-1 text-amber-100/80">{meta.message}</p>
              )}
              {check?.playlist_ignored && (
                <p className="mt-1 text-amber-100/70">The playlist part of the link was ignored.</p>
              )}
              {links?.studio_video && (
                <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                  <a
                    className="inline-flex items-center gap-1 underline underline-offset-2"
                    href={links.studio_video}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    YouTube Studio <ExternalLink className="w-3 h-3" />
                  </a>
                  {links.takeout && (
                    <a
                      className="inline-flex items-center gap-1 underline underline-offset-2"
                      href={links.takeout}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      Google Takeout <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                  <span className="text-amber-100/70">for your own uploads; otherwise ask the creator for the file.</span>
                </p>
              )}
            </div>
          </div>
        )}

        {valid && (
          <div className="p-4 rounded-2xl border border-white/[0.08] bg-white/[0.02] space-y-3">
            <div className="flex items-start gap-2.5">
              <FileVideo className="w-5 h-5 text-purple-300 shrink-0 mt-0.5" />
              <div className="min-w-0">
                <p className="text-sm font-semibold text-slate-100">Use your own downloaded copy</p>
                <p className="text-xs text-slate-400 mt-0.5 leading-relaxed">
                  Download your own video with YouTube Studio (Options → Download) or Google Takeout, then
                  choose that file. ClipPilot transcribes and clips it locally on this PC.
                </p>
              </div>
            </div>

            <input
              ref={fileRef}
              type="file"
              accept="video/mp4,video/quicktime,video/webm,video/x-matroska,.mp4,.mov,.mkv,.webm,.m4v"
              className="hidden"
              onChange={(e) => chooseFile(e.target.files?.[0])}
            />

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={working}
                onClick={() => fileRef.current?.click()}
                className="inline-flex items-center gap-2 h-9 px-3 rounded-lg text-xs font-medium border border-white/15 text-slate-200 hover:bg-white/[0.06] disabled:opacity-40"
              >
                <FileVideo className="w-3.5 h-3.5" /> {file ? "Choose a different file" : "Choose downloaded file"}
              </button>
              {file && (
                <span className="text-xs text-slate-300 truncate">
                  {file.name} · {formatBytes(file.size)}
                </span>
              )}
            </div>

            {file && (
              <label className="flex gap-2.5 items-start text-[12.5px] text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  className="mt-0.5 accent-purple-500"
                  checked={ownerConfirmed}
                  onChange={(e) => setOwnerConfirmed(e.target.checked)}
                  disabled={working}
                />
                <span>
                  I downloaded this file myself from YouTube Studio or Google Takeout, and I have the
                  right to use it.
                </span>
              </label>
            )}

            <p className="text-[11px] text-slate-500 flex gap-1.5">
              <Info className="w-3.5 h-3.5 shrink-0 mt-0.5" />
              Not your video? Ask the creator for the original file with permission.
            </p>
          </div>
        )}

        {working && (
          <div className="surface p-4">
            <ProgressBar value={uploadPct ?? 0} label={phase || "Working"} />
            <p className="text-xs text-slate-500 mt-3">
              {uploadPct !== null && uploadPct < 100
                ? "Uploading your local file. It is validated with FFprobe before analysis starts."
                : "Starting Whisper transcription and clip detection. The Clip Finder shows progress."}
            </p>
          </div>
        )}

        {error && (
          <p className="text-sm text-amber-300 flex gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" /> {error}
          </p>
        )}

        <p className="text-[11px] text-slate-500 flex items-center gap-1.5 justify-center">
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
          YouTube only. No downloader, cookies, login or DRM bypass is used.
        </p>
      </div>
    </div>
  )
}
