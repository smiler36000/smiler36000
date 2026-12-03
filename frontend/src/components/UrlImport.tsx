import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Link2, Wand2, ShieldCheck, AlertCircle, XCircle, Loader2, MonitorPlay } from "lucide-react"
import { ProgressBar, cx } from "./ui"
import { RequestAccessButton } from "./RequestAccess"
import { api, errorMessage, formatBytes, type LengthPreset, type UrlCheck, type UrlImportStatus } from "../api"

const PRESETS: { id: LengthPreset | null; label: string }[] = [
  { id: null, label: "Auto length" },
  { id: "short", label: "15–30 s" },
  { id: "medium", label: "30–60 s" },
  { id: "long", label: "60–90 s" },
]

/**
 * URL → Get Clips. Downloads the video through the safe link importer, then
 * the analysis starts automatically (pressing Get Clips is the approval) and
 * the user lands on the Clip Finder, which shows live progress.
 */
export const UrlImport = ({ initialUrl = "", compact = false }: { initialUrl?: string; compact?: boolean }) => {
  const navigate = useNavigate()
  const [url, setUrl] = useState(initialUrl)
  const [check, setCheck] = useState<UrlCheck | null>(null)
  const [permission, setPermission] = useState(false)
  const [preset, setPreset] = useState<LengthPreset | null>(null)
  const [job, setJob] = useState<UrlImportStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    setPermission(false)
    setError(null)
    if (!url.trim()) {
      setCheck(null)
      return
    }
    const t = window.setTimeout(() => {
      api.checkUrl(url.trim()).then(setCheck).catch((e) => setError(errorMessage(e)))
    }, 250)
    return () => window.clearTimeout(t)
  }, [url])

  const active = !!job && ["pending", "downloading", "checking"].includes(job.status)

  useEffect(() => {
    if (!job || !active) return
    const t = window.setInterval(async () => {
      try {
        const s = await api.urlImportStatus(job.import_id)
        setJob(s)
        if (s.status === "completed" && s.project_id) navigate(`/clip-finder?project=${s.project_id}`)
      } catch {
        /* keep polling */
      }
    }, 1000)
    return () => window.clearInterval(t)
  }, [job?.import_id, active])

  const youtube = !!check && !check.ok && /youtube/i.test(check.error || "")
  const canStart = !!check?.ok && (!check.needs_permission || permission) && !active && !busy

  const start = async () => {
    if (!canStart) return
    setBusy(true)
    setError(null)
    try {
      setJob(await api.importUrl(url.trim(), permission, true, preset))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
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
          disabled={active}
          placeholder="Paste a video link (Dropbox, Google Drive, Internet Archive, your site…)"
          aria-label="Video link"
          className="flex-1 min-w-0 bg-transparent outline-none text-sm text-slate-100 placeholder:text-slate-500 py-2"
        />
        <button
          type="submit"
          disabled={!canStart}
          className="inline-flex items-center gap-1.5 h-10 px-5 rounded-full text-sm font-semibold bg-white text-slate-950 hover:bg-slate-200 disabled:opacity-40 transition-colors shrink-0"
        >
          {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Wand2 className="w-4 h-4" />} Get clips
        </button>
      </form>

      <div className="flex flex-wrap items-center justify-center gap-1.5 mt-3">
        {PRESETS.map((p) => (
          <button
            key={p.label}
            type="button"
            disabled={active}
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

      <div className="flex justify-center mt-3">
        <RequestAccessButton />
      </div>

      <div className="mt-4 text-left space-y-3">
        {youtube && (
          <div className="p-4 rounded-2xl border border-amber-400/25 bg-amber-500/[0.07] flex gap-3">
            <MonitorPlay className="w-5 h-5 text-amber-300 shrink-0 mt-0.5" />
            <div className="text-[13px] text-amber-50/90 leading-relaxed">
              <p className="font-semibold text-amber-200">YouTube links can't be turned into clips automatically</p>
              <p className="mt-1">
                YouTube only allows downloads inside its own apps, and its official API gives titles and thumbnails, never the video itself. ClipPilot
                won't work around that. For <b>your own</b> video: download it in{" "}
                <a className="underline" href="https://studio.youtube.com" target="_blank" rel="noopener noreferrer">
                  YouTube Studio
                </a>{" "}
                (⋮ → Download), put the file in your Dropbox or Google Drive, and paste that share link here. For someone else's video, use “Request video access” to ask the creator for their original file.
              </p>
            </div>
          </div>
        )}
        {check && !check.ok && !youtube && (
          <p className="text-sm text-amber-300 flex gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" /> {check.error}
          </p>
        )}
        {check?.ok && check.kind === "licensed" && (
          <p className="text-[13px] text-emerald-300 flex gap-2">
            <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5" /> {check.site}: downloads allowed by the site's terms. Check the video's own licence before publishing.
          </p>
        )}
        {check?.ok && check.kind === "own" && (
          <label className="flex gap-2.5 items-start text-[13px] text-slate-200 cursor-pointer">
            <input type="checkbox" className="mt-0.5 accent-purple-500" checked={permission} onChange={(e) => setPermission(e.target.checked)} disabled={active} />
            <span>
              I own this video or have permission to download it from <b>{check.host}</b>.
            </span>
          </label>
        )}

        {job && (
          <div className="surface p-4">
            {active && (
              <>
                <ProgressBar
                  value={job.bytes_total ? job.progress : job.status === "checking" ? 100 : 4}
                  label={
                    job.status === "checking"
                      ? "Checking the video…"
                      : `${job.message || "Downloading"}${job.bytes_done > 0 ? ` · ${formatBytes(job.bytes_done)}${job.bytes_total ? ` of ${formatBytes(job.bytes_total)}` : ""}` : ""}`
                  }
                />
                <div className="flex items-center justify-between mt-3">
                  <p className="text-xs text-slate-500">Step 1 of 2: getting the video. AI analysis starts automatically after.</p>
                  <button type="button" onClick={async () => setJob(await api.cancelUrlImport(job.import_id))} className="text-xs text-slate-400 hover:text-white inline-flex items-center gap-1">
                    <XCircle className="w-3.5 h-3.5" /> Cancel
                  </button>
                </div>
              </>
            )}
            {job.status === "completed" && <p className="text-sm text-emerald-300">Video ready. Opening the Clip Finder…</p>}
            {job.status === "failed" && <p className="text-sm text-red-300">{job.message}</p>}
            {job.status === "cancelled" && <p className="text-sm text-slate-400">Cancelled; nothing was kept.</p>}
          </div>
        )}
        {error && <p className="text-sm text-red-400">{error}</p>}
      </div>
    </div>
  )
}
