import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { ZipLink } from "../components/ZipLink"
import { Link } from "react-router-dom"
import {
  AlertCircle, Check, CheckSquare, Copy, Download, Film, FolderOpen, Hash, ImageIcon, Loader2, Package, Pencil,
  Play, Search, Sparkles, Square, Video, X, XCircle, Clock, CheckCircle2, ChevronDown, ChevronRight,
} from "lucide-react"
import {
  api, errorMessage, formatBytes, formatTime,
  type Clip, type GalleryClip, type GalleryProject, type GalleryResponse, type GalleryStatus,
} from "../api"
import { Badge, Button, cx, EmptyState, PageHeader, SkeletonText } from "../components/ui"
import { BatchExport } from "../components/BatchExport"

const FILTERS: { id: GalleryStatus; label: string }[] = [
  { id: "all", label: "All projects" },
  { id: "completed", label: "Completed" },
  { id: "processing", label: "Processing" },
  { id: "failed", label: "Failed" },
  { id: "ready", label: "Ready to export" },
]

const STATUS_BADGE: Record<GalleryClip["status"], { variant: "success" | "warning" | "error" | "default"; label: string }> = {
  completed: { variant: "success", label: "Exported" },
  processing: { variant: "warning", label: "Processing" },
  failed: { variant: "error", label: "Export failed" },
  ready: { variant: "default", label: "Ready to export" },
}

const fmtDate = (iso: string | null) => (iso ? new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z").toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "")

const copy = async (text: string) => {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}

// ---------------------------------------------------------------- preview modal

const PreviewModal = ({ clip, onClose }: { clip: GalleryClip; onClose: () => void }) => {
  const [src, setSrc] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const file = clip.files.find((f) => f.file_exists)
  useEffect(() => {
    if (file?.url) return setSrc(file.url)
    api.clipSource(clip.id)
      .then((s) => setSrc(`${s.url}#t=${Math.max(0, clip.start - s.offset).toFixed(2)},${Math.max(0, clip.end - s.offset).toFixed(2)}`))
      .catch((e) => setError(errorMessage(e)))
  }, [clip.id])
  return (
    <div className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-[#0f1117] rounded-2xl border border-white/10 p-4 w-full max-w-3xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="min-w-0">
            <p className="text-sm font-medium text-slate-100 truncate">{clip.title || `Clip ${clip.id}`}</p>
            <p className="text-xs text-slate-500">{file ? `Exported file · ${file.file_name}` : "Original video section (not exported yet)"}</p>
          </div>
          <button onClick={onClose} className="p-1 text-slate-400 hover:text-white"><X className="w-5 h-5" /></button>
        </div>
        <div className="bg-black rounded-xl overflow-hidden flex items-center justify-center max-h-[70vh]">
          {error ? <p className="text-sm text-red-300 p-6">{error}</p> : src ? (
            <video src={src} controls autoPlay className="max-h-[70vh] w-full object-contain"
              onTimeUpdate={(e) => { if (!file && e.currentTarget.currentTime >= clip.end) e.currentTarget.pause() }} />
          ) : <Loader2 className="w-6 h-6 animate-spin text-purple-300 m-10" />}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- hashtags

const HashtagRow = ({ clip, onSaved, flash }: { clip: GalleryClip; onSaved: (tags: string[]) => void; flash: (m: string) => void }) => {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState("")
  const [saving, setSaving] = useState(false)
  const start = () => { setText(clip.hashtags.join(" ")); setEditing(true) }
  const save = async () => {
    setSaving(true)
    try {
      const tags = text.split(/[\s,]+/).filter(Boolean)
      const r = await api.gallerySaveHashtags(clip.id, tags)
      onSaved(r.hashtags)
      setEditing(false)
      flash("Hashtags saved")
    } catch (e) {
      flash(errorMessage(e))
    } finally {
      setSaving(false)
    }
  }
  if (editing) {
    return (
      <div className="flex gap-1.5">
        <input autoFocus value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setEditing(false) }}
          className="field !py-1 !text-xs flex-1" placeholder="#Topic #AnotherTopic" />
        <button onClick={save} disabled={saving} className="p-1 text-emerald-300 hover:text-emerald-200" title="Save"><Check className="w-4 h-4" /></button>
        <button onClick={() => setEditing(false)} className="p-1 text-slate-400 hover:text-white" title="Cancel"><X className="w-4 h-4" /></button>
      </div>
    )
  }
  return (
    <div className="flex items-start gap-1.5">
      <div className="flex flex-wrap gap-1 flex-1 min-h-[22px]">
        {clip.hashtags.length ? clip.hashtags.map((h) => (
          <span key={h} className="px-1.5 py-0.5 rounded-md bg-purple-500/10 border border-purple-400/20 text-[11px] text-purple-200">{h}</span>
        )) : <span className="text-[11px] text-slate-500 italic">No hashtags saved for this clip</span>}
      </div>
      {clip.hashtags.length > 0 && (
        <button onClick={async () => flash((await copy(clip.hashtags.join(" "))) ? "Hashtags copied" : "Couldn't copy")} className="p-1 text-slate-400 hover:text-white" title="Copy hashtags"><Copy className="w-3.5 h-3.5" /></button>
      )}
      <button onClick={start} className="p-1 text-slate-400 hover:text-white" title="Edit hashtags"><Pencil className="w-3.5 h-3.5" /></button>
    </div>
  )
}

// ---------------------------------------------------------------- clip card

const ClipCard = ({
  clip, selected, onToggle, onPreview, onChanged, flash, thumbBusy, onThumb,
}: {
  clip: GalleryClip; selected: boolean; onToggle: () => void; onPreview: () => void
  onChanged: (patch: Partial<GalleryClip>) => void; flash: (m: string) => void; thumbBusy: boolean; onThumb: () => void
}) => {
  const [busy, setBusy] = useState<string | null>(null)
  const file = clip.files.find((f) => f.file_exists)
  const b = STATUS_BADGE[clip.status]
  const exportNow = async () => {
    setBusy("export")
    try {
      const r = await api.galleryExport([clip.id])
      if (r.queued.length) {
        onChanged({ status: "processing", latest_export: { export_id: r.queued[0].export_id, status: "pending", progress: 0, message: "Waiting in queue" } })
        flash("Export queued")
      } else flash(r.skipped[0]?.reason || "Not queued")
    } catch (e) {
      flash(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  const packageNow = async () => {
    setBusy("package")
    try {
      await api.studioPackage(clip.id, { preset: "shorts" })
      onChanged({ package_active: true, status: "processing" })
      flash("YouTube package is being prepared")
    } catch (e) {
      flash(errorMessage(e))
    } finally {
      setBusy(null)
    }
  }
  return (
    <div className={cx("rounded-xl border bg-white/[0.02] overflow-hidden flex flex-col transition-colors",
      selected ? "border-purple-400/60 ring-1 ring-purple-400/40" : "border-white/[0.07] hover:border-white/[0.14]")}>
      <div className="relative aspect-video bg-black/60 group">
        {clip.thumbnail_url ? (
          <img src={clip.thumbnail_url} alt={`Thumbnail: ${clip.title}`} className="w-full h-full object-cover" loading="lazy" />
        ) : (
          <div className="w-full h-full flex flex-col items-center justify-center gap-2 text-slate-500 bg-[repeating-linear-gradient(45deg,rgba(255,255,255,0.02)_0_10px,transparent_10px_20px)]">
            <ImageIcon className="w-7 h-7" />
            <span className="text-xs">No thumbnail yet</span>
            <Button size="sm" variant="secondary" disabled={thumbBusy} leftIcon={thumbBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />} onClick={onThumb}>
              {thumbBusy ? "Generating…" : "Generate thumbnail"}
            </Button>
          </div>
        )}
        <button onClick={onToggle} className="absolute top-2 left-2 p-1 rounded-md bg-black/60 text-white" title={selected ? "Deselect" : "Select"}>
          {selected ? <CheckSquare className="w-4 h-4 text-purple-300" /> : <Square className="w-4 h-4" />}
        </button>
        <span className="absolute bottom-2 right-2 text-[11px] px-1.5 rounded bg-black/70 text-white tabular-nums">{formatTime(clip.duration)}</span>
        <button onClick={onPreview} className="absolute inset-0 m-auto w-11 h-11 rounded-full bg-black/60 text-white flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity" title="Preview">
          <Play className="w-5 h-5 ml-0.5" />
        </button>
      </div>
      <div className="p-3 flex flex-col gap-2 flex-1">
        <div className="flex items-start justify-between gap-2">
          <p className="text-sm font-medium text-slate-100 line-clamp-2" title={clip.title}>{clip.title || `Clip ${clip.id}`}</p>
          <Badge variant={b.variant} className="shrink-0">{clip.status === "processing" && clip.latest_export?.status === "processing" ? `Rendering ${clip.latest_export.progress}%` : b.label}</Badge>
        </div>
        <p className="text-[11px] text-slate-500">Created {fmtDate(clip.created_at)} · score {Math.round(clip.score)}{file ? ` · ${formatBytes(file.size ?? 0)}` : ""}</p>
        {clip.status === "failed" && clip.latest_export?.message && <p className="text-[11px] text-red-300/90 line-clamp-2" title={clip.latest_export.message}>{clip.latest_export.message}</p>}
        <HashtagRow clip={clip} flash={flash} onSaved={(tags) => onChanged({ hashtags: tags, hashtag_source: clip.hashtag_source || "creator_studio" })} />
        <div className="mt-auto pt-2 border-t border-white/[0.05] flex flex-wrap gap-1">
          <Button size="sm" variant="ghost" leftIcon={<Play className="w-3.5 h-3.5" />} onClick={onPreview}>Preview</Button>
          {file?.url ? (
            <a href={file.url} download><Button size="sm" variant="ghost" leftIcon={<Download className="w-3.5 h-3.5" />}>MP4</Button></a>
          ) : null}
          <Button size="sm" variant="ghost" leftIcon={busy === "export" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Film className="w-3.5 h-3.5" />}
            disabled={!!busy || clip.status === "processing"} onClick={exportNow}>{file ? "Re-export" : "Export video"}</Button>
          {clip.thumbnail_url && (
            <a href={`${clip.thumbnail_url.split("?")[0]}?download=true`} download><Button size="sm" variant="ghost" leftIcon={<ImageIcon className="w-3.5 h-3.5" />}>Thumbnail</Button></a>
          )}
          <Button size="sm" variant="ghost" leftIcon={<Copy className="w-3.5 h-3.5" />} disabled={!clip.title}
            onClick={async () => flash((await copy(clip.youtube_title || clip.title)) ? "Title copied" : "Couldn't copy")}>Title</Button>
          <Button size="sm" variant="ghost" leftIcon={<Copy className="w-3.5 h-3.5" />} disabled={!clip.description}
            title={clip.description ? undefined : "No description saved for this clip"}
            onClick={async () => flash((await copy(clip.description)) ? "Description copied" : "Couldn't copy")}>Description</Button>
          {clip.package ? (
            <ZipLink spec={{ package_id: clip.package.id }} href={clip.package.zip_url}><Button size="sm" variant="ghost" leftIcon={<Package className="w-3.5 h-3.5" />}>YouTube package</Button></ZipLink>
          ) : (
            <Button size="sm" variant="ghost" leftIcon={busy === "package" || clip.package_active ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Package className="w-3.5 h-3.5" />}
              disabled={!!busy || clip.package_active} onClick={packageNow}>{clip.package_active ? "Packaging…" : "YouTube package"}</Button>
          )}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- page

export const Export = () => {
  const [data, setData] = useState<GalleryResponse | null>(null)
  const [q, setQ] = useState("")
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState<GalleryStatus>("all")
  const [sort, setSort] = useState<"newest" | "oldest">("newest")
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [preview, setPreview] = useState<GalleryClip | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [thumbTask, setThumbTask] = useState<{ id: number; clips: number[] } | null>(null)
  const [bulkBusy, setBulkBusy] = useState(false)
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set())
  const [showBatch, setShowBatch] = useState(false)
  const [batchClips, setBatchClips] = useState<Clip[]>([])
  const [exportsDir, setExportsDir] = useState("")
  const toastTimer = useRef<ReturnType<typeof setTimeout>>(undefined)

  const flash = (m: string) => {
    setToast(m)
    clearTimeout(toastTimer.current)
    toastTimer.current = setTimeout(() => setToast(null), 2500)
  }

  useEffect(() => {
    const t = setTimeout(() => setQuery(q.trim()), 250)
    return () => clearTimeout(t)
  }, [q])

  const load = useCallback(async () => {
    try {
      setData(await api.gallery({ q: query || undefined, status, sort }))
      setError(null)
    } catch (e) {
      setError(errorMessage(e))
    }
  }, [query, status, sort])

  useEffect(() => { load() }, [load])
  useEffect(() => { api.getSettings().then((s) => setExportsDir(s.info?.exports_dir || "")).catch(() => undefined) }, [])

  const busy = !!data?.projects.some((p) => p.analysis && ["pending", "transcribing", "analysing"].includes(p.analysis.status) || p.clips.some((c) => c.status === "processing")) || !!thumbTask
  useEffect(() => {
    if (!busy) return
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [busy, load])

  // Thumbnail task progress
  useEffect(() => {
    if (!thumbTask) return
    const t = setInterval(async () => {
      try {
        const s = await api.galleryTask(thumbTask.id)
        if (s.status === "completed" || s.status === "failed" || s.status === "cancelled") {
          setThumbTask(null)
          const done = s.result?.done?.length ?? 0
          const failed = s.result?.failed?.length ?? 0
          flash(s.status === "completed" ? `${done} thumbnail(s) made${failed ? `, ${failed} failed` : ""}` : `Thumbnails failed: ${s.message}`)
          load()
        }
      } catch { /* keep polling */ }
    }, 2000)
    return () => clearInterval(t)
  }, [thumbTask, load])

  const allClips = useMemo(() => data?.projects.flatMap((p) => p.clips) ?? [], [data])
  const selClips = allClips.filter((c) => selected.has(c.id))

  const patchClip = (id: number, patch: Partial<GalleryClip>) =>
    setData((d) => d && { ...d, projects: d.projects.map((p) => ({ ...p, clips: p.clips.map((c) => (c.id === id ? { ...c, ...patch } : c)) })) })

  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n })
  const selectMany = (ids: number[], on: boolean) => setSelected((s) => { const n = new Set(s); ids.forEach((i) => (on ? n.add(i) : n.delete(i))); return n })

  const makeThumbs = async (ids: number[]) => {
    if (!ids.length) return flash("Those clips already have thumbnails")
    try {
      const r = await api.galleryThumbnails(ids)
      setThumbTask({ id: r.task_id, clips: ids })
      flash(`Making ${ids.length} thumbnail(s)…`)
    } catch (e) {
      flash(errorMessage(e))
    }
  }

  const exportMany = async (ids: number[]) => {
    if (!ids.length) return
    setBulkBusy(true)
    try {
      const r = await api.galleryExport(ids)
      flash(`${r.queued.length} export(s) queued${r.skipped.length ? `, ${r.skipped.length} already exporting` : ""}`)
      load()
    } catch (e) {
      flash(errorMessage(e))
    } finally {
      setBulkBusy(false)
    }
  }

  const openBatch = async () => {
    setShowBatch((s) => !s)
    if (!batchClips.length) api.listClips().then(setBatchClips).catch(() => undefined)
  }

  return (
    <div className="pb-10">
      <PageHeader
        title="Exports"
        subtitle={
          <>
            Every project and clip, with its thumbnail, hashtags and files.
            {exportsDir && <span className="flex items-center gap-1 mt-1 text-xs text-slate-500"><FolderOpen className="w-3 h-3" /> Saved in {exportsDir}</span>}
          </>
        }
        actions={
          <>
            <ZipLink spec={data?.counts.completed ? { completed: true } : null} href={api.galleryZipUrl({ completed: true })}><Button variant="secondary" leftIcon={<Download className="w-4 h-4" />} disabled={!data?.counts.completed}>Download all exported clips</Button></ZipLink>
            <Button variant="outline" onClick={openBatch}>Batch export with options</Button>
          </>
        }
      />

      {showBatch && <div className="mb-6"><BatchExport clips={batchClips} projectNames={Object.fromEntries((data?.projects ?? []).map((p) => [p.id, p.title]))} onFinished={load} /></div>}

      {/* toolbar */}
      <div className="sticky top-0 z-20 -mx-2 px-2 py-3 mb-4 bg-[#0b0d12]/90 backdrop-blur border-b border-white/[0.05] space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[220px] max-w-md">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search projects, clip titles, hashtags…" className="field !pl-9 w-full" />
          </div>
          <select value={sort} onChange={(e) => setSort(e.target.value as "newest" | "oldest")} className="field !w-auto">
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
          </select>
          <div className="flex flex-wrap gap-1 p-1 rounded-xl bg-white/[0.04] border border-white/[0.06]">
            {FILTERS.map((f) => (
              <button key={f.id} onClick={() => setStatus(f.id)}
                className={cx("px-2.5 py-1.5 rounded-lg text-xs font-medium", status === f.id ? "bg-white/[0.1] text-white" : "text-slate-400 hover:text-white")}>
                {f.label}{data ? <span className="ml-1 text-slate-500">{f.id === "all" ? data.all_projects : data.counts[f.id]}</span> : null}
              </button>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-400">{selected.size} selected</span>
          <Button size="sm" variant="ghost" onClick={() => selectMany(allClips.map((c) => c.id), true)} disabled={!allClips.length}>Select all shown</Button>
          {selected.size > 0 && <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Clear</Button>}
          <span className="w-px h-5 bg-white/10 mx-1" />
          <Button size="sm" variant="primary" leftIcon={bulkBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Film className="w-3.5 h-3.5" />} disabled={!selected.size || bulkBusy} onClick={() => exportMany(selClips.map((c) => c.id))}>Export selected</Button>
          <ZipLink spec={selected.size ? { clip_ids: selClips.map((c) => c.id) } : null} href={selected.size ? api.galleryZipUrl({ clipIds: selClips.map((c) => c.id) }) : undefined}>
            <Button size="sm" variant="secondary" leftIcon={<Download className="w-3.5 h-3.5" />} disabled={!selClips.some((c) => c.files.some((f) => f.file_exists) || c.thumbnail_url || c.hashtags.length)}>Download selected (zip)</Button>
          </ZipLink>
          <Button size="sm" variant="secondary" leftIcon={<Sparkles className="w-3.5 h-3.5" />} disabled={!selected.size || !!thumbTask}
            onClick={() => makeThumbs(selClips.filter((c) => !c.thumbnail_url).map((c) => c.id))}>Thumbnails for selected</Button>
          <Button size="sm" variant="secondary" leftIcon={<Film className="w-3.5 h-3.5" />} disabled={bulkBusy || !allClips.some((c) => c.status === "ready")}
            onClick={() => exportMany(allClips.filter((c) => c.status === "ready").map((c) => c.id))}>Export all ready clips</Button>
          {busy && <span className="flex items-center gap-1 text-slate-400"><Loader2 className="w-3.5 h-3.5 animate-spin" /> updating</span>}
        </div>
      </div>

      {error && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300 flex gap-3"><AlertCircle className="w-5 h-5 shrink-0" />{error}</div>
      )}

      {!data ? <SkeletonText lines={6} /> : data.projects.length === 0 ? (
        <EmptyState icon={<Video className="w-8 h-8" />} title={query || status !== "all" ? "Nothing matches" : "No projects yet"}
          description={query || status !== "all" ? "Try another search or filter." : "Paste a YouTube link on the Dashboard to get started."} />
      ) : (
        <div className="space-y-8">
          <p className="text-xs text-slate-500">Showing {data.total_projects} of {data.all_projects} projects</p>
          {data.projects.map((p) => <ProjectSection key={p.id} p={p} collapsed={collapsed.has(p.id)}
            onCollapse={() => setCollapsed((s) => { const n = new Set(s); n.has(p.id) ? n.delete(p.id) : n.add(p.id); return n })}
            selected={selected} toggle={toggle} selectMany={selectMany} onPreview={setPreview} patchClip={patchClip} flash={flash}
            thumbTask={thumbTask} makeThumbs={makeThumbs} exportMany={exportMany} />)}
        </div>
      )}

      {preview && <PreviewModal clip={preview} onClose={() => setPreview(null)} />}
      {toast && <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded-xl bg-slate-800 border border-white/10 text-sm text-slate-100 shadow-xl">{toast}</div>}
    </div>
  )
}

const ProjectSection = ({ p, collapsed, onCollapse, selected, toggle, selectMany, onPreview, patchClip, flash, thumbTask, makeThumbs, exportMany }: {
  p: GalleryProject; collapsed: boolean; onCollapse: () => void; selected: Set<number>; toggle: (id: number) => void
  selectMany: (ids: number[], on: boolean) => void; onPreview: (c: GalleryClip) => void; patchClip: (id: number, patch: Partial<GalleryClip>) => void
  flash: (m: string) => void; thumbTask: { id: number; clips: number[] } | null; makeThumbs: (ids: number[]) => void; exportMany: (ids: number[]) => void
}) => {
  const ids = p.clips.map((c) => c.id)
  const allSel = ids.length > 0 && ids.every((i) => selected.has(i))
  const analysing = p.analysis && ["pending", "transcribing", "analysing"].includes(p.analysis.status)
  const failed = p.analysis?.status === "failed" || p.status === "failed"
  const done = p.clips.filter((c) => c.status === "completed").length
  return (
    <section>
      <div className="flex flex-wrap items-center gap-3 mb-3">
        <button onClick={onCollapse} className="text-slate-400 hover:text-white">{collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}</button>
        {p.video_thumbnail_url && <img src={p.video_thumbnail_url} alt="" className="w-14 h-8 rounded object-cover ring-1 ring-white/10" loading="lazy" />}
        <div className="min-w-[14rem] flex-1">
          <h2 className="text-[15px] font-semibold text-slate-100 truncate" title={p.title}>{p.title}</h2>
          <p className="text-xs text-slate-500 flex flex-wrap items-center gap-x-2">
            <span>Created {fmtDate(p.created_at)}</span>
            <span>· {p.clip_total} clip{p.clip_total !== 1 ? "s" : ""}{p.clips.length !== p.clip_total ? ` (${p.clips.length} shown)` : ""}</span>
            <span>· {done} exported</span>
            {analysing && <span className="text-amber-300 flex items-center gap-1"><Clock className="w-3 h-3" /> analysing {p.analysis!.progress}%</span>}
            {failed && <span className="text-red-300 flex items-center gap-1"><XCircle className="w-3 h-3" /> analysis failed</span>}
            {!analysing && !failed && p.clip_total > 0 && done === p.clip_total && <span className="text-emerald-300 flex items-center gap-1"><CheckCircle2 className="w-3 h-3" /> all exported</span>}
          </p>
        </div>
        {p.clips.length > 0 && (
          <div className="flex flex-wrap gap-1 w-full xl:w-auto pl-7 xl:pl-0">
            <Button size="sm" variant="ghost" onClick={() => selectMany(ids, !allSel)}>{allSel ? "Deselect" : "Select all"}</Button>
            <Button size="sm" variant="ghost" leftIcon={<Film className="w-3.5 h-3.5" />} onClick={() => exportMany(p.clips.filter((c) => c.status !== "processing").map((c) => c.id))}>Export all clips</Button>
            <Button size="sm" variant="ghost" leftIcon={<Sparkles className="w-3.5 h-3.5" />} disabled={!!thumbTask || p.clips.every((c) => c.thumbnail_url)}
              onClick={() => makeThumbs(p.clips.filter((c) => !c.thumbnail_url).map((c) => c.id))}>Missing thumbnails</Button>
            <ZipLink spec={{ project_id: p.id }} href={api.galleryZipUrl({ projectId: p.id })}><Button size="sm" variant="ghost" leftIcon={<Hash className="w-3.5 h-3.5" />}>All project assets (zip)</Button></ZipLink>
          </div>
        )}
      </div>
      {!collapsed && (p.clips.length === 0 ? (
        <div className="rounded-xl border border-dashed border-white/10 p-5 text-sm text-slate-400 flex items-center justify-between gap-3">
          <span>{analysing ? "Clips are being found…" : failed ? `Analysis failed${p.analysis?.message ? `: ${p.analysis.message}` : ""}` : "No clips in this project yet."}</span>
          {!analysing && <Link to={`/analyse?project=${p.id}`}><Button size="sm" variant="secondary">Find clips</Button></Link>}
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-4">
          {p.clips.map((c) => (
            <ClipCard key={c.id} clip={c} selected={selected.has(c.id)} onToggle={() => toggle(c.id)} onPreview={() => onPreview(c)}
              onChanged={(patch) => patchClip(c.id, patch)} flash={flash}
              thumbBusy={!!thumbTask?.clips.includes(c.id)} onThumb={() => makeThumbs([c.id])} />
          ))}
        </div>
      ))}
    </section>
  )
}
