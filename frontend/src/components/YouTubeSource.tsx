import { useEffect, useState } from "react"
import { Link2, CheckCircle2, AlertCircle, ExternalLink, Info, Loader2 } from "lucide-react"
import { Button } from "./ui"
import { api, errorMessage, type YouTubeValidation } from "../api"

/** The YouTube link the user confirmed, saved on the project as a reference. */
export interface ConfirmedSource {
  url: string
  videoId: string
  title: string | null
}

const ExtLink = ({ href, children }: { href: string; children: React.ReactNode }) => (
  <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-purple-300 hover:text-purple-200 underline underline-offset-2">
    {children}
    <ExternalLink className="w-3 h-3" />
  </a>
)

/**
 * Step 1-2 of "From YouTube": paste a link, check it, show how to get the
 * file through YouTube's official download options. ClipPilot never
 * downloads from YouTube; the user selects the downloaded file afterwards.
 */
export const YouTubeSource = ({
  value,
  onChange,
  disabled,
  initialUrl,
}: {
  value: ConfirmedSource | null
  onChange: (s: ConfirmedSource | null) => void
  disabled?: boolean
  initialUrl?: string
}) => {
  const [url, setUrl] = useState(value?.url ?? initialUrl ?? "")
  // a link pasted on the dashboard is checked right away (no download)
  useEffect(() => {
    if (initialUrl && !value) check()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const [checking, setChecking] = useState(false)
  const [result, setResult] = useState<YouTubeValidation | null>(null)
  const [error, setError] = useState<string | null>(null)

  const check = async () => {
    setChecking(true)
    setError(null)
    setResult(null)
    onChange(null)
    try {
      const r = await api.validateYoutube(url)
      setResult(r)
      if (r.valid && r.video_id && r.canonical_url) {
        onChange({ url: r.canonical_url, videoId: r.video_id, title: r.metadata?.status === "ok" ? r.metadata.title : null })
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setChecking(false)
    }
  }

  const meta = result?.metadata
  const links = result?.links

  return (
    <div className="space-y-4">
      <div className="p-3.5 rounded-xl border border-sky-400/20 bg-sky-500/[0.07] text-xs text-sky-100/90 flex gap-2.5 leading-relaxed">
        <Info className="w-4 h-4 shrink-0 mt-0.5" />
        <span>
          ClipPilot does <b>not</b> download videos from YouTube. Paste the link to keep it as the project's source, download your
          own video with YouTube's official tools below, then select that file.
        </span>
      </div>

      <div>
        <label className="label">YouTube video link</label>
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Link2 className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              value={url}
              disabled={disabled || checking}
              onChange={(e) => {
                setUrl(e.target.value)
                if (value) onChange(null)
                setResult(null)
              }}
              onKeyDown={(e) => e.key === "Enter" && url.trim() && check()}
              placeholder="https://www.youtube.com/watch?v=… or https://youtu.be/…"
              className="field pl-9"
            />
          </div>
          <Button onClick={check} disabled={!url.trim() || disabled || checking} variant="secondary">
            {checking ? <Loader2 className="w-4 h-4 animate-spin" /> : "Check link"}
          </Button>
        </div>
      </div>

      {error && <p className="text-sm text-red-400">{error}</p>}
      {result && !result.valid && (
        <p className="text-sm text-red-400 flex items-center gap-2">
          <AlertCircle className="w-4 h-4" /> {result.error}
        </p>
      )}

      {result?.valid && links && (
        <>
          <div className="p-3 rounded-xl bg-white/[0.03] border border-white/[0.07]">
            <div className="flex items-start gap-4">
              {result.video_id && (
                <div className="relative w-40 shrink-0 aspect-video rounded-lg overflow-hidden bg-slate-800">
                  {/* thumbnail image from YouTube's image server (no video is downloaded) */}
                  <img src={`https://i.ytimg.com/vi/${result.video_id}/hqdefault.jpg`} alt="" className="absolute inset-0 w-full h-full object-cover" onError={(e) => (e.currentTarget.style.display = "none")} />
                </div>
              )}
              <div className="min-w-0 text-sm flex-1">
                <p className="text-[11px] text-emerald-300 flex items-center gap-1 mb-1">
                  <CheckCircle2 className="w-3.5 h-3.5" /> Valid YouTube {result.is_short ? "Short" : "video"} link
                </p>
                <p className="text-slate-100 font-medium break-words">
                  {meta?.status === "ok" && meta.title ? meta.title : "Valid YouTube video link"}
                </p>
                {meta?.status === "ok" && meta.author_name && <p className="text-xs text-slate-400">by {meta.author_name}</p>}
                <p className="text-xs text-slate-500 mt-1">Duration is read from the file once you select it (YouTube doesn't share it without an API key).</p>
                <p className="text-xs text-slate-500 mt-1 break-all">
                  Video ID {result.video_id} · {result.canonical_url}
                </p>
                {meta && meta.status !== "ok" && meta.message && <p className="text-xs text-amber-300 mt-2">{meta.message}</p>}
                {result.playlist_ignored && <p className="text-xs text-slate-400 mt-1">The playlist part of the link was ignored.</p>}
              </div>
            </div>
          </div>

          <div className="p-4 rounded-xl bg-white/[0.03] border border-white/[0.07] text-sm text-slate-300 space-y-4">
            <p className="font-medium text-slate-100">Get the video file with YouTube's official options</p>
            <div>
              <p className="font-medium text-slate-200">Option 1: YouTube Studio (your own video)</p>
              <ol className="list-decimal pl-5 mt-1 space-y-1 text-xs text-slate-400">
                <li>
                  Open <ExtLink href={links.studio_video}>this video in YouTube Studio</ExtLink> (or{" "}
                  <ExtLink href={links.studio_content}>Studio → Content</ExtLink>) and sign in with the channel that owns it.
                </li>
                <li>Open the ⋮ (Options) menu for the video and choose <b>Download</b>.</li>
                <li>
                  YouTube saves an MP4 (720p or 360p, depending on the video). Some videos can't be downloaded, e.g. with copyright
                  claims or after 5 downloads in 24 hours. <ExtLink href={links.help_studio_download}>YouTube Help</ExtLink>
                </li>
              </ol>
            </div>
            <div>
              <p className="font-medium text-slate-200">Option 2: Google Takeout (your uploads, original quality)</p>
              <ol className="list-decimal pl-5 mt-1 space-y-1 text-xs text-slate-400">
                <li>
                  Go to <ExtLink href={links.takeout}>Google Takeout</ExtLink>, deselect all, then select <b>YouTube and YouTube Music</b>{" "}
                  (videos).
                </li>
                <li>Create the export; Google emails a download link when it's ready (minutes to days).</li>
                <li>
                  Unzip it and find the video file. <ExtLink href={links.help_takeout}>Google Help</ExtLink>
                </li>
              </ol>
            </div>
            <p className="text-xs text-slate-500">
              Not your video? Ask the creator for the file. ClipPilot can only import files you have permission to use.
            </p>
          </div>
        </>
      )}
    </div>
  )
}
