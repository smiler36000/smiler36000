import { useState } from "react"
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
  <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-purple-400 hover:text-purple-300 underline">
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
}: {
  value: ConfirmedSource | null
  onChange: (s: ConfirmedSource | null) => void
  disabled?: boolean
}) => {
  const [url, setUrl] = useState(value?.url ?? "")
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
      <div className="p-3 rounded-lg border border-blue-500/30 bg-blue-900/20 text-xs text-blue-200 flex gap-2">
        <Info className="w-4 h-4 shrink-0 mt-0.5" />
        <span>
          ClipPilot does <b>not</b> download videos from YouTube. Paste the link to keep it as the project's source, download your
          own video with YouTube's official tools below, then select that file.
        </span>
      </div>

      <div>
        <label className="block text-sm font-medium text-slate-300 mb-1">YouTube video link</label>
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
              className="w-full bg-slate-900 border border-slate-600 rounded-lg pl-9 pr-3 py-2 text-slate-100 text-sm outline-none focus:ring-2 focus:ring-purple-500"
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
          <div className="p-4 rounded-xl bg-slate-800/60 border border-slate-700">
            <div className="flex items-start gap-3">
              <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0 mt-0.5" />
              <div className="min-w-0 text-sm">
                <p className="text-slate-100 font-medium break-words">
                  {meta?.status === "ok" && meta.title ? meta.title : "Valid YouTube video link"}
                </p>
                {meta?.status === "ok" && meta.author_name && <p className="text-xs text-slate-400">by {meta.author_name}</p>}
                <p className="text-xs text-slate-500 mt-1 break-all">
                  Video ID {result.video_id} · {result.canonical_url}
                </p>
                {meta && meta.status !== "ok" && meta.message && <p className="text-xs text-amber-300 mt-2">{meta.message}</p>}
                {result.playlist_ignored && <p className="text-xs text-slate-400 mt-1">The playlist part of the link was ignored.</p>}
              </div>
            </div>
          </div>

          <div className="p-4 rounded-xl bg-slate-800/60 border border-slate-700 text-sm text-slate-300 space-y-4">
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
