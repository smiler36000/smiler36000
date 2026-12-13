import { useEffect, useRef, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Link2, Wand2, AlertCircle, Loader2, ShieldCheck, CheckCircle2, X, Clock, BadgeCheck } from "lucide-react"
import { ProgressBar, cx, formatTime } from "./ui"
import {
  api,
  errorMessage,
  formatBytes,
  poll,
  type LengthPreset,
  type UrlImportJob,
  type YouTubeValidation,
} from "../api"

const PRESETS: { id: LengthPreset | null; label: string }[] = [
  { id: null, label: "Auto length" },
  { id: "short", label: "15–30 s" },
  { id: "medium", label: "30–60 s" },
  { id: "long", label: "60–90 s" },
]

/**
 * YouTube link → Get clips.
 *
 * 1. The link is validated and yt-dlp reads its public details (no media).
 * 2. The user confirms they own the video, have permission, or that it has a
 *    reuse licence.
 * 3. "Get clips" queues the retrieval; the backend downloads the video to D:,
 *    checks it with FFprobe and starts Whisper + clip detection.
 * 4. When the video is in, the Clip Finder opens and shows analysis progress.
 */
export const UrlImport = ({ initialUrl = "", compact = false }: { initialUrl?: string; compact?: boolean }) => {
  const navigate = useNavigate()
  const [url, setUrl] = useState(initialUrl)
  const [check, setCheck] = useState<YouTubeValidation | null>(null)
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [permission, setPermission] = useState(false)
  const [preset, setPreset] = useState<LengthPreset | null>(null)
  const [job, setJob] = useState<UrlImportJob | null>(null)
  const [starting, setStarting] = useState(false)
  const stopPoll = useRef<(() => void) | null>(null)
  const [freeBytes, setFreeBytes] = useState<number | null>(null)

  const [blocked, setBlocked] = useState<string | null>(null)   // server mode: links may be admin-only

  useEffect(() => () => stopPoll.current?.(), [])
  useEffect(() => {
    api.urlImportPolicy().then((p) => setBlocked(p.allowed ? null : p.message || "Importing from links isn't available.")).catch(() => undefined)
  }, [])
  useEffect(() => {
    api.storage().then((s) => setFreeBytes(s.drive.free_bytes)).catch(() => undefined)
  }, [])

  // The check reads the video's public details with yt-dlp (no media). It
  // takes 15–30 s, so a newer link must never be overwritten by an older answer.
  const checkSeq = useRef(0)
  const checkTimer = useRef<number | null>(null)
  const pasted = useRef(false)
  const [slow, setSlow] = useState(false)
  // "Get clips" pressed before the check finished: wait for it instead of failing
  const [waitingForCheck, setWaitingForCheck] = useState(false)

  const runCheck = async (value: string) => {
    if (checkTimer.current != null) window.clearTimeout(checkTimer.current)
    checkTimer.current = null
    const seq = ++checkSeq.current
    setChecking(true)
    setSlow(false)
    const slowTimer = window.setTimeout(() => seq === checkSeq.current && setSlow(true), 6000)
    try {
      const result = await api.validateYoutube(value, true)
      if (seq !== checkSeq.current) return
      setCheck(result)
      if (!result.valid || !result.retrievable) {
        setError(result.error || "That isn't a YouTube video link.")
        setWaitingForCheck(false)
      } else {
        setError(null)
      }
    } catch (e) {
      if (seq !== checkSeq.current) return
      setError(errorMessage(e))
      setWaitingForCheck(false)
    } finally {
      window.clearTimeout(slowTimer)
      if (seq === checkSeq.current) {
        setChecking(false)
        setSlow(false)
      }
    }
  }

  // Validate after a short pause while typing; straight away after a paste.
  useEffect(() => {
    checkSeq.current++            // drop any answer for the previous link
    setCheck(null)
    setError(null)
    setPermission(false)
    setChecking(false)
    setWaitingForCheck(false)
    const value = url.trim()
    if (checkTimer.current != null) window.clearTimeout(checkTimer.current)
    checkTimer.current = null
    if (!value) return
    const delay = pasted.current ? 0 : 500
    pasted.current = false
    checkTimer.current = window.setTimeout(() => runCheck(value), delay)
    return () => {
      if (checkTimer.current != null) window.clearTimeout(checkTimer.current)
      checkTimer.current = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url])

  const video = check?.video
  const ready = !!check?.valid && !!check?.retrievable
  const active = !!job && ["pending", "downloading", "checking"].includes(job.status)
  const working = starting || active

  const follow = (started: UrlImportJob) => {
    setJob(started)
    stopPoll.current?.()
    stopPoll.current = poll(
      () => api.getUrlImport(started.import_id),
      (j) => {
        setJob(j)
        if (j.status === "completed" && j.project_id) navigate(`/clip-finder?project=${j.project_id}`)
        if (j.status === "failed") setError(j.message || "Retrieval failed.")
      },
      (j) => !["pending", "downloading", "checking"].includes(j.status),
      (e) => setError(errorMessage(e)),
      1500,
      5,   // a download runs for minutes: ride out a brief network or restart blip
    )
  }

  const start = async () => {
    if (working) return
    const value = url.trim()
    if (!value) return setError("Paste a YouTube video link first.")
    if (!check) {
      // Pressed straight after pasting: the check hasn't answered yet. Start it
      // now if it's still waiting on the typing pause, and continue afterwards.
      setError(null)
      setWaitingForCheck(true)
      if (!checking) runCheck(value)
      return
    }
    if (!check.valid) return setError(check.error || "Paste a single YouTube video link.")
    if (!check.retrievable) return setError(check.error || "This video can't be retrieved.")
    if (!permission) {
      setWaitingForCheck(true)
      return setError(null)
    }
    setWaitingForCheck(false)
    setError(null)
    setStarting(true)
    try {
      const started = await api.startYoutubeImport(check.canonical_url || url.trim(), {
        autoAnalyze: true,
        lengthPreset: preset,
      })
      follow(started)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setStarting(false)
    }
  }

  // "Get clips" was pressed early: go ahead once the video checks out and the
  // permission box is ticked (the hint below says so).
  useEffect(() => {
    if (waitingForCheck && ready && permission && !working) start()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waitingForCheck, ready, permission])

  const cancel = async () => {
    if (!job) return
    try {
      setJob(await api.cancelUrlImport(job.import_id))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  if (blocked) {
    return (
      <div className={cx("w-full", compact ? "max-w-2xl mx-auto" : "")}>
        <div className="flex items-start gap-3 p-4 rounded-xl border border-sky-400/25 bg-sky-500/10 text-sm text-sky-200">
          <Link2 className="w-4 h-4 mt-0.5 shrink-0" />
          <p>{blocked}</p>
        </div>
      </div>
    )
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
          onPaste={() => {
            pasted.current = true
          }}
          onChange={(e) => {
            stopPoll.current?.()
            setJob(null)
            setUrl(e.target.value)
          }}
          disabled={working}
          placeholder="Paste a YouTube video link (watch, youtu.be, Shorts or embed)"
          aria-label="YouTube video link"
          className="flex-1 min-w-0 bg-transparent outline-none text-sm text-slate-100 placeholder:text-slate-500 py-2"
        />
        <button
          type="submit"
          disabled={working || !url.trim()}
          className="inline-flex items-center gap-1.5 h-10 px-5 rounded-full text-sm font-semibold bg-white text-slate-950 hover:bg-slate-200 disabled:opacity-40 transition-colors shrink-0"
        >
          {working || checking ? <Loader2 className="w-4 h-4 animate-spin" /> : <Wand2 className="w-4 h-4" />} Get clips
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
        {checking && (
          <p className="text-xs text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
            {slow
              ? "Still checking: YouTube can take up to 30 seconds to answer…"
              : "Checking the YouTube video…"}
            {waitingForCheck && " Retrieval continues once it's checked."}
          </p>
        )}

        {video && (
          <div className="p-3 rounded-2xl border border-white/[0.08] bg-white/[0.02] flex gap-3">
            {video.thumbnail && (
              <img src={video.thumbnail} alt="" className="w-32 h-[72px] object-cover rounded-lg shrink-0 bg-slate-900" />
            )}
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-slate-100 line-clamp-2">{video.title}</p>
              <p className="text-xs text-slate-400 mt-0.5 truncate">{video.channel}</p>
              <p className="text-[11px] text-slate-500 mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5">
                <span className="inline-flex items-center gap-1">
                  <Clock className="w-3 h-3" /> {formatTime(video.duration)}
                </span>
                {video.estimated_bytes ? <span>≈ {formatBytes(video.estimated_bytes)} at {video.max_height}p</span> : null}
                <span className={cx("inline-flex items-center gap-1", video.reuse_licence && "text-emerald-300")}>
                  {video.reuse_licence && <BadgeCheck className="w-3 h-3" />} {video.licence}
                </span>
              </p>
            </div>
          </div>
        )}

        {ready && !job && (
          <label className="flex gap-2.5 items-start text-[12.5px] text-slate-300 cursor-pointer px-1">
            <input
              type="checkbox"
              className="mt-0.5 accent-purple-500"
              checked={permission}
              onChange={(e) => setPermission(e.target.checked)}
              disabled={working}
            />
            <span>
              I own this video, have the creator's permission to clip it, or it has a reuse licence
              {video?.reuse_licence ? " (this one is Creative Commons Attribution: credit the creator)" : ""}.
            </span>
          </label>
        )}
        {ready && !job && waitingForCheck && !permission && (
          <p className="text-[12.5px] text-sky-300 px-1">
            The video checks out. Tick the box above to confirm you may use it; retrieval starts as soon as you do.
          </p>
        )}

        {job && (
          <div className="surface p-4 space-y-3">
            {job.status === "completed" ? (
              <p className="text-sm text-emerald-300 flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4" /> {job.message} Opening the Clip Finder…
              </p>
            ) : job.status === "failed" || job.status === "cancelled" ? (
              <p className="text-sm text-slate-300">{job.status === "cancelled"
                  ? "Retrieval cancelled. Press Get clips to start again."
                  : "Retrieval failed. Nothing was kept; press Get clips to try again."}</p>
            ) : (
              <>
                <ProgressBar
                  value={job.status === "checking" ? 100 : job.progress}
                  label={job.message || "Waiting"}
                />
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>
                    {job.bytes_done
                      ? `${formatBytes(job.bytes_done)}${job.bytes_total ? ` of ${formatBytes(job.bytes_total)}` : ""}`
                      : "Waiting for YouTube…"}
                  </span>
                  <button
                    type="button"
                    onClick={cancel}
                    className="inline-flex items-center gap-1 text-slate-400 hover:text-white"
                  >
                    <X className="w-3.5 h-3.5" /> Cancel
                  </button>
                </div>
                <p className="text-xs text-slate-500">
                  Next: FFprobe check → Whisper transcription → clip detection. The Clip Finder opens automatically.
                </p>
              </>
            )}
          </div>
        )}

        {freeBytes != null && freeBytes < 3 * 1024 ** 3 && (
          <p className="text-sm text-amber-300 flex gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            Only {formatBytes(freeBytes)} free on the storage drive. ClipPilot keeps 1 GB free and will stop a
            download or export rather than fill the drive.
          </p>
        )}
        {video && video.duration >= 600 && (
          <p className="text-[11px] text-slate-500 px-1">
            Long video: ClipPilot downloads only the audio first, then just the parts of the video your clips need.
          </p>
        )}

        {error && (
          <p className="text-sm text-amber-300 flex gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" /> {error}
          </p>
        )}

        <p className="text-[11px] text-slate-500 flex items-center gap-1.5 justify-center">
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
          YouTube only · max 720p · saved on D: · no sign-in, cookies or DRM bypass
        </p>
      </div>
    </div>
  )
}
