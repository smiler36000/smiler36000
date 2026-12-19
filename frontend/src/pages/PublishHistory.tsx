import { useCallback, useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { AlertCircle, ExternalLink, Search, SquarePlay as Youtube } from "lucide-react"
import { youtubeApi, errorMessage, type YtPublication } from "../api"
import { Badge, Button, Card, EmptyState, PageHeader, ProgressBar, Select, SkeletonText, StatusBadge, cx } from "../components/ui"

const when = (iso: string | null) => (iso ? new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z").toLocaleString() : "")
const ACTIVE = ["pending", "uploading"]

const THUMB: Record<string, { label: string; variant: "success" | "warning" | "info" | "secondary" }> = {
  uploaded: { label: "Thumbnail set", variant: "success" },
  failed: { label: "Thumbnail failed", variant: "warning" },
  pending: { label: "Thumbnail pending", variant: "info" },
  none: { label: "No custom thumbnail", variant: "secondary" },
}

export const PublishHistory = () => {
  const [items, setItems] = useState<YtPublication[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [q, setQ] = useState("")
  const [filter, setFilter] = useState<"all" | "completed" | "failed" | "active">("all")

  const load = useCallback(() => youtubeApi.publications().then(setItems).catch((e) => setError(errorMessage(e))), [])
  useEffect(() => { load() }, [load])
  // keep refreshing while something is running
  useEffect(() => {
    if (!items?.some((p) => ACTIVE.includes(p.status) || p.thumbnail_status === "pending")) return
    const t = setTimeout(load, 2500)
    return () => clearTimeout(t)
  }, [items, load])

  const shown = useMemo(() => (items || []).filter((p) =>
    (filter === "all" || (filter === "active" ? ACTIVE.includes(p.status) : p.status === filter)) &&
    (!q.trim() || [p.title, p.project_name, p.channel_title].some((x) => (x || "").toLowerCase().includes(q.trim().toLowerCase())))), [items, q, filter])

  const act = async (fn: () => Promise<unknown>) => {
    setError(null)
    try { await fn(); await load() } catch (e) { setError(errorMessage(e)) }
  }

  return (
    <div className="pb-8">
      <PageHeader eyebrow="YouTube" title="Publishing history" subtitle="Every clip sent to YouTube, with what YouTube reported back."
        actions={<Link to="/publish"><Button variant="outline">Back to Publish</Button></Link>} />
      {error && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300 flex gap-3">
          <AlertCircle className="w-5 h-5 shrink-0" />{error}
        </div>
      )}
      <Card>
        <div className="flex flex-col md:flex-row gap-3 mb-4">
          <div className="relative flex-1">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
            <input className="field !pl-9" placeholder="Search titles and projects" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <Select className="md:w-48" value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
            <option value="all">All</option>
            <option value="completed">Published</option>
            <option value="failed">Failed</option>
            <option value="active">In progress</option>
          </Select>
        </div>
        {items === null ? <SkeletonText lines={6} /> : items.length === 0 ? (
          <EmptyState icon={<Youtube className="w-8 h-8" />} title="Nothing published yet" description="Clips you publish to YouTube will appear here." />
        ) : (
          <div className="divide-y divide-white/[0.05]">
            {shown.map((p) => {
              const th = THUMB[p.thumbnail_status] || THUMB.none
              const downgraded = p.privacy_result && p.privacy_result !== p.privacy
              return (
                <div key={p.id} className="py-4 flex flex-wrap sm:flex-nowrap items-start gap-3 sm:gap-4">
                  <img src={p.thumbnail_url || p.frame_url || ""} alt="" loading="lazy" className="w-24 sm:w-36 aspect-video object-cover rounded-lg bg-black/40 ring-1 ring-white/[0.06] shrink-0" />
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm text-slate-100 truncate max-w-full">{p.title}</p>
                      <StatusBadge status={p.status === "pending" ? "queued" : p.status} />
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {p.project_name || "(deleted project)"} · {p.channel_title || p.channel_id} · {when(p.completed_at || p.created_at)}
                    </p>
                    <div className="flex flex-wrap gap-1.5 mt-2">
                      <Badge variant={downgraded ? "warning" : "secondary"}>
                        {downgraded ? `Sent ${p.privacy}, YouTube set ${p.privacy_result}` : p.privacy_result || p.privacy}
                      </Badge>
                      <Badge variant={th.variant}>{th.label}</Badge>
                      {p.upload_status && <Badge variant="secondary">YouTube: {p.upload_status}</Badge>}
                      {p.resumable && p.status !== "completed" && <Badge variant="info">Resumable</Badge>}
                    </div>
                    {ACTIVE.includes(p.status) && <ProgressBar value={p.progress} className="mt-2" />}
                    {p.message && <p className={cx("text-xs mt-2", p.status === "failed" ? "text-red-300" : "text-slate-400")}>{p.message}</p>}
                    {p.thumbnail_status === "failed" && p.thumbnail_message && <p className="text-xs text-amber-300 mt-1">Thumbnail: {p.thumbnail_message}</p>}
                    {p.video_url && <p className="text-xs mt-1"><a className="text-purple-300 hover:text-purple-200 break-all" href={p.video_url} target="_blank" rel="noreferrer">{p.video_url}</a></p>}
                  </div>
                  <div className="flex flex-row flex-wrap sm:flex-col sm:flex-nowrap gap-2 shrink-0 w-full sm:w-auto justify-end">
                    {p.video_url && <a href={p.video_url} target="_blank" rel="noreferrer"><Button size="sm" variant="outline" rightIcon={<ExternalLink className="w-3.5 h-3.5" />}>Open on YouTube</Button></a>}
                    {p.studio_url && <a href={p.studio_url} target="_blank" rel="noreferrer"><Button size="sm" variant="ghost">YouTube Studio</Button></a>}
                    {p.can_retry && <Button size="sm" variant="secondary" onClick={() => act(() => youtubeApi.retry(p.id))}>Retry</Button>}
                    {p.can_retry_thumbnail && <Button size="sm" variant="secondary" onClick={() => act(() => youtubeApi.retryThumbnail(p.id))}>Retry thumbnail</Button>}
                    {p.can_cancel && <Button size="sm" variant="ghost" onClick={() => act(() => youtubeApi.cancel(p.id))}>Cancel</Button>}
                  </div>
                </div>
              )
            })}
            {shown.length === 0 && <p className="text-sm text-slate-400 py-8 text-center">Nothing matches.</p>}
          </div>
        )}
      </Card>
    </div>
  )
}
