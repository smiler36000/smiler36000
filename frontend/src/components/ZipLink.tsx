import { useEffect, useRef, useState } from "react"
import { AlertCircle, Loader2 } from "lucide-react"
import { api, errorMessage, type ZipSpec } from "../api"
import { useAuth } from "./auth"
import { cx } from "./ui"

/**
 * A .zip download.
 * Desktop mode: a plain link (the zip is built while the browser downloads, as before).
 * Server mode: the zip is prepared in the background queue; this shows its
 * progress and starts the download when it's ready.
 */
export const ZipLink = ({ spec, href, children, className }: {
  spec: ZipSpec | null          // null = nothing to download (button disabled)
  href: string | undefined
  children: React.ReactNode
  className?: string
}) => {
  const { enabled } = useAuth()
  const [busy, setBusy] = useState(false)
  const [text, setText] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const alive = useRef(true)
  useEffect(() => () => { alive.current = false }, [])

  if (!enabled) return <a href={href} download className={className}>{children}</a>

  const start = async (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    if (busy || !spec) return
    setBusy(true)
    setError(null)
    setText("Preparing the .zip…")
    try {
      let job = await api.createZipJob(spec)
      while (alive.current && (job.status === "pending" || job.status === "processing")) {
        setText(job.status === "pending" ? (job.message || "Waiting in queue") : `Packing files… ${job.progress}%`)
        await new Promise((r) => setTimeout(r, 1500))
        job = await api.zipJob(job.id)
      }
      if (!alive.current) return
      if (job.status === "completed" && job.download_url) {
        setText(null)
        window.location.href = job.download_url
      } else {
        setText(null)
        setError(job.message || `The .zip ${job.status}.`)
      }
    } catch (err) {
      setText(null)
      setError(errorMessage(err))
    } finally {
      if (alive.current) setBusy(false)
    }
  }

  return (
    <span className={cx("inline-flex flex-wrap items-center gap-2", className)}>
      <span onClickCapture={start} className={busy ? "opacity-60 pointer-events-none" : undefined}>{children}</span>
      {text && <span className="inline-flex items-center gap-1 text-xs text-slate-400"><Loader2 className="w-3 h-3 animate-spin" />{text}</span>}
      {error && <span className="inline-flex items-center gap-1 text-xs text-red-300"><AlertCircle className="w-3 h-3" />{error}</span>}
    </span>
  )
}
