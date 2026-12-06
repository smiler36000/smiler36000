import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Link2, Wand2, ShieldCheck, AlertCircle, XCircle, Loader2, MonitorPlay, ExternalLink, Info, Film } from "lucide-react"
import { ProgressBar, cx } from "./ui"
import { RequestAccessButton } from "./RequestAccess"
import { api, errorMessage, formatBytes, type LengthPreset, type UrlCheck, type UrlImportStatus } from "../api"

const PRESETS: { id: LengthPreset | null; label: string }[] = [
  { id: null, label: "Auto length" },
  { id: "short", label: "15–30 s" },
  { id: "medium", label: "30–60 s" },
  { id: "long", label: "60–90 s" },
]

const PROVIDER_LABEL: Record<string, string> = {
  google_drive: "Google Drive",
  dropbox: "Dropbox",
  internet_archive: "Internet Archive",
  wikimedia_commons: "Wikimedia Commons",
  direct: "Direct video",
}

/**
 * URL → Get Clips. The backend identifies the provider, retrieves the actual
 * video through the safe downloader, then automatically starts AI analysis.
 * YouTube is handled honestly: public metadata can be shown, but no video is
 * downloaded because YouTube has no authorised download API for third parties.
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
  const [checking, setChecking] = useState(false)

  useEffect(() => {
    setPermission(false)
    setCheck(null)
    setError(null)
    if (!url.trim()) return
    let cancelled = false
    const t = window.setTimeout(async () => {
      setChecking(true)
      try {
        const result = await api.checkUrl(url.trim())
        if (!cancelled) setCheck(result)
      } catch (e) {
        if (!cancelled) setError(errorMessage(e))
      } finally {
        if (!cancelled) setChecking(false)
      }
    }, 300)
    return () => {
      cancelled = true
      window.clearTimeout(t)
    }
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
  }, [job?.import_id, active, navigate])

  const youtube = check?.provider === "youtube"
  const canStart = !!check?.ok && check.retrievable !== false && (!check.needs_permission || permission) && !active && !busy
  const yt = check?.youtube
  const meta = yt?.metadata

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
          placeholder="Paste a video link (Dropbox, Google Drive, Commons, Internet Archive, direct MP4…)"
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
            <div className="text-[13px] text-amber-50/90 leading-relaxed min-w-0">
              <p className="font-semibold text-amber-200">Metadata only — YouTube won't provide the video file</p>
              {meta?.status === "ok" && meta.title ? (
                <p className="mt-1 text-amber-50">
                  <b>{meta.title}</b>{meta.author_name ? ` · ${meta.author_name}` : ""}
                </p>
              ) : (
                <p className="mt-1">The link is valid, but the video content was not retrieved.</p>
              )}
              <p className="mt-1">
                YouTube's official APIs give titles, channels and thumbnails — never the video. ClipPilot won't bypass that.
                {meta?.status === "ok" ? " Metadata was retrieved successfully; video content was not." : ""}
              </p>
              <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                <a className="inline-flex items-center gap-1 underline underline-offset-2" href={yt?.official_links.studio_video} target="_blank" rel="noopener noreferrer">
                  YouTube Studio <ExternalLink className="w-3 h-3" />
                </a>
                <a className="inline-flex items-center gap-1 underline underline-offset-2" href={yt?.official_links.takeout} target="_blank" rel="noopener noreferrer">
                  Google Takeout <ExternalLink className="w-3 h-3" />
                </a>
                <span className="text-amber-100/70">for your own uploads; otherwise ask the creator for the file.</span>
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
            <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5" />
            {check.site || check.provider_name}: downloads allowed by the site's terms. Check the video's own licence before publishing.
          </p>
        )}

        {check?.ok && check.kind === "own" && check.needs_permission && (
          <label className="flex gap-2.5 items-start text-[13px] text-slate-200 cursor-pointer">
            <input type="checkbox" className="mt-0.5 accent-purple-500" checked={permission} onChange={(e) => setPermission(e.target.checked)} disabled={active} />
            <span>
              I own this video or have permission to download it from <b>{check.host}</b>.
              {check.provider && PROVIDER_LABEL[check.provider] ? ` (${PROVIDER_LABEL[check.provider]} link)` : ""}
            </span>
          </label>
        )}

        {check?.ok && check.provider && !["direct"].includes(check.provider) && (
          <p className="text-[13px] text-slate-400 flex gap-2">
            <Film className="w-4 h-4 shrink-0 mt-0.5 text-purple-300" />
            {check.provider_name} detected{check.method ? ` · ${check.method.replaceAll("_", " ")}` : ""}. ClipPilot will retrieve the real video file.
          </p>
        )}

        {check?.ok && check.provider === "google_drive" && (
          <p className="text-[12px] text-slate-500 flex gap-2">
            <Info className="w-3.5 h-3.5 shrink-0 mt-0.5" /> In Drive, share the video file itself with “Anyone with the link” (Viewer). Restricted files need a sign-in, and ClipPilot never signs in.
          </p>
        )}

        {checking && !check && <p className="text-xs text-slate-500 flex items-center gap-2"><Loader2 className="w-3.5 h-3.5 animate-spin" /> Checking the link…</p>}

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
                  <p className="text-xs text-slate-500">Step 1 of 2: getting the real video. AI analysis starts automatically after.</p>
                  <button type="button" onClick={async () => setJob(await api.cancelUrlImport(job.import_id))} className="text-xs text-slate-400 hover:text-white inline-flex items-center gap-1">
                    <XCircle className="w-3.5 h-3.5" /> Cancel
                  </button>
                </div>
              </>
            )}
            {job.status === "completed" && <p className="text-sm text-emerald-300">Video retrieved. Opening the Clip Finder…</p>}
            {job.status === "failed" && <p className="text-sm text-red-300">{job.message}</p>}
            {job.status === "cancelled" && <p className="text-sm text-slate-400">Cancelled; the temporary file was removed.</p>}
          </div>
        )}
        {error && <p className="text-sm text-red-400">{error}</p>}
      </div>
    </div>
  )
}
