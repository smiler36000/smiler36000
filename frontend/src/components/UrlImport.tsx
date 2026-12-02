import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Link2, Download, ShieldCheck, AlertCircle, XCircle, CheckCircle2 } from "lucide-react"
import { Button, Card, CardHeader, CardTitle, CardDescription, CardContent, ProgressBar } from "./ui"
import { api, errorMessage, formatBytes, type UrlCheck, type UrlImportStatus } from "../api"

/**
 * Import a video from a direct link (Phase 8).
 * Free-licence sites are accepted directly; any other direct link only after
 * the user confirms they own it or have permission. Platforms are refused.
 * When the download finishes, the user goes to "Ready to analyse": analysis
 * never starts by itself.
 */
export const UrlImport = () => {
  const navigate = useNavigate()
  const [url, setUrl] = useState("")
  const [check, setCheck] = useState<UrlCheck | null>(null)
  const [permission, setPermission] = useState(false)
  const [job, setJob] = useState<UrlImportStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Check the link as it's typed (no network access, nothing downloaded)
  useEffect(() => {
    setPermission(false)
    if (!url.trim()) {
      setCheck(null)
      return
    }
    const t = window.setTimeout(() => {
      api.checkUrl(url.trim()).then(setCheck).catch((e) => setError(errorMessage(e)))
    }, 300)
    return () => window.clearTimeout(t)
  }, [url])

  const active = job && ["pending", "downloading", "checking"].includes(job.status)

  useEffect(() => {
    if (!job || !active) return
    const t = window.setInterval(async () => {
      try {
        const s = await api.urlImportStatus(job.import_id)
        setJob(s)
        if (s.status === "completed" && s.project_id) navigate(`/analyse?project=${s.project_id}`)
      } catch {
        /* keep polling */
      }
    }, 1000)
    return () => window.clearInterval(t)
  }, [job?.import_id, active])

  const start = async () => {
    setBusy(true)
    setError(null)
    try {
      setJob(await api.importUrl(url.trim(), permission))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const canStart = !!check?.ok && (!check.needs_permission || permission) && !active && !busy

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <div className="lg:col-span-2">
        <Card>
          <CardHeader>
            <CardTitle>Import from a link</CardTitle>
            <CardDescription>A direct link to a video file (MP4, MOV, MKV or WebM, up to 2 GB). It downloads to D:.</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex items-center gap-2">
              <Link2 className="w-4 h-4 text-slate-400 shrink-0" />
              <input
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                disabled={!!active}
                placeholder="https://archive.org/download/…/video.mp4"
                className="flex-1 bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 text-sm outline-none focus:ring-2 focus:ring-purple-500"
              />
            </div>

            {check && !check.ok && (
              <p className="mt-3 text-sm text-amber-300 flex gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                {check.error}
              </p>
            )}
            {check?.ok && check.kind === "licensed" && (
              <p className="mt-3 text-sm text-emerald-300 flex gap-2">
                <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5" />
                {check.site}: this site's terms allow downloading its files. Check the licence of the specific video before you publish clips.
              </p>
            )}
            {check?.ok && check.kind === "own" && (
              <label className="mt-3 flex gap-2 items-start text-sm text-slate-200 cursor-pointer">
                <input type="checkbox" className="mt-1 accent-purple-500" checked={permission} onChange={(e) => setPermission(e.target.checked)} disabled={!!active} />
                <span>
                  I own this video or have permission to download it from <b>{check.host}</b>.
                  <span className="block text-xs text-slate-500">This site isn't on ClipPilot's list of free-licence sites, so it's your call.</span>
                </span>
              </label>
            )}

            <div className="flex gap-3 mt-5">
              <Button leftIcon={<Download className="w-4 h-4" />} onClick={start} disabled={!canStart} isLoading={busy}>
                Import video
              </Button>
              {active && (
                <Button variant="outline" leftIcon={<XCircle className="w-4 h-4" />} onClick={async () => setJob(await api.cancelUrlImport(job!.import_id))}>
                  Cancel
                </Button>
              )}
            </div>

            {job && (
              <div className="mt-5">
                {active && (
                  <>
                    <ProgressBar value={job.bytes_total ? job.progress : job.status === "checking" ? 100 : 5} />
                    <p className="text-xs text-slate-400 mt-2">
                      {job.message}
                      {job.bytes_done > 0 && ` · ${formatBytes(job.bytes_done)}${job.bytes_total ? ` of ${formatBytes(job.bytes_total)}` : ""}`}
                    </p>
                  </>
                )}
                {job.status === "completed" && (
                  <p className="text-sm text-emerald-300 flex gap-2">
                    <CheckCircle2 className="w-4 h-4" /> {job.message}. Opening the analysis screen…
                  </p>
                )}
                {job.status === "failed" && <p className="text-sm text-red-400">{job.message}</p>}
                {job.status === "cancelled" && <p className="text-sm text-slate-400">Import cancelled; nothing was kept.</p>}
              </div>
            )}
            {error && <p className="text-sm text-red-400 mt-3">{error}</p>}
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Which links work</CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="text-xs text-slate-400 space-y-2 list-disc pl-4">
            <li>
              Free-licence sites: {(check?.licensed_sites ?? ["Internet Archive", "NASA Image and Video Library", "Pexels", "Pixabay", "Wikimedia Commons"]).join(", ")}.
            </li>
            <li>Direct links to your own files (e.g. a Dropbox or your own website), after you confirm permission.</li>
            <li>Not YouTube, TikTok, Instagram, Facebook, X, Twitch or Vimeo: their terms don't allow it. For YouTube, use the "From YouTube" tab.</li>
            <li>Only secure https links. Links to your own network or computer are blocked for safety.</li>
            <li>ClipPilot never logs in to sites. Links that need a login won't work.</li>
          </ul>
        </CardContent>
      </Card>
    </div>
  )
}
