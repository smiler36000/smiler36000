import { useEffect, useMemo, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Search, Trash2, Upload, FolderKanban, Sparkles, Play, LayoutGrid, List as ListIcon, Link2 } from "lucide-react"
import { Button, EmptyState, PageHeader, Skeleton, StatusBadge, Tabs, Select, cx } from "../components/ui"
import { api, errorMessage, formatTime, type Project } from "../api"
import { ProjectThumb } from "./Dashboard"

const ACTIVE = ["pending", "transcribing", "analysing", "queued"]

type Filter = "all" | "ready" | "processing" | "new" | "failed"

const projectState = (p: Project): Exclude<Filter, "all"> => {
  const s = p.latest_job?.status
  if (s && ACTIVE.includes(s)) return "processing"
  if (s === "failed" || s === "cancelled") return p.clip_count ? "ready" : "failed"
  if (s === "completed" || p.clip_count > 0) return "ready"
  return "new"
}

const fmtDate = (iso: string) => {
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z")
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })
}

export const Projects = () => {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<Project[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState("")
  const [filter, setFilter] = useState<Filter>("all")
  const [sort, setSort] = useState<"newest" | "oldest" | "name" | "clips">("newest")
  const [view, setView] = useState<"grid" | "list">("grid")

  const load = () =>
    api
      .listProjects()
      .then((p) => {
        setProjects(p)
        setError(null)
      })
      .catch((e) => setError(errorMessage(e)))
      .finally(() => setLoading(false))

  useEffect(() => {
    load()
  }, [])
  const busy = projects.some((p) => projectState(p) === "processing")
  useEffect(() => {
    if (!busy) return
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [busy])

  const counts = useMemo(() => {
    const c: Record<Filter, number> = { all: projects.length, ready: 0, processing: 0, new: 0, failed: 0 }
    projects.forEach((p) => c[projectState(p)]++)
    return c
  }, [projects])

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    const list = projects.filter(
      (p) => (filter === "all" || projectState(p) === filter) && (!q || p.name.toLowerCase().includes(q) || (p.source?.title || "").toLowerCase().includes(q)),
    )
    return list.sort((a, b) =>
      sort === "name" ? a.name.localeCompare(b.name) : sort === "clips" ? b.clip_count - a.clip_count : sort === "oldest" ? a.id - b.id : b.id - a.id,
    )
  }, [projects, query, filter, sort])

  const open = (p: Project) => navigate(projectState(p) === "new" ? `/analyse?project=${p.id}` : `/clip-finder?project=${p.id}`)

  const remove = async (p: Project) => {
    if (!confirm(`Delete "${p.name}"? This removes its uploaded video, clips and exported files from disk.`)) return
    try {
      await api.deleteProject(p.id)
      load()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const action = (p: Project) => {
    const s = projectState(p)
    return s === "new" ? "Analyse" : s === "processing" ? "View progress" : s === "failed" ? "Try again" : "Open clips"
  }

  return (
    <div>
      <PageHeader
        title="Projects"
        subtitle="Every video you've brought into ClipPilot. Files live in ClipPilotData on D:."
        actions={
          <Button variant="gradient" leftIcon={<Upload className="w-4 h-4" />} onClick={() => navigate("/upload")}>
            New project
          </Button>
        }
      />

      <div className="flex flex-col lg:flex-row lg:items-center gap-3 mb-6">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search projects" className="field pl-9" />
        </div>
        <div className="overflow-x-auto">
          <Tabs
            size="sm"
            active={filter}
            onChange={(id) => setFilter(id as Filter)}
            items={[
              { id: "all", label: `All ${counts.all}` },
              { id: "ready", label: `Ready ${counts.ready}` },
              { id: "processing", label: `Processing ${counts.processing}` },
              { id: "new", label: `Not analysed ${counts.new}` },
              { id: "failed", label: `Failed ${counts.failed}` },
            ]}
          />
        </div>
        <div className="flex items-center gap-2 lg:ml-auto">
          <Select value={sort} onChange={(e) => setSort(e.target.value as typeof sort)} className="!w-auto !py-1.5 text-xs">
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
            <option value="name">Name A–Z</option>
            <option value="clips">Most clips</option>
          </Select>
          <div className="flex rounded-lg border border-white/[0.08] overflow-hidden">
            {(["grid", "list"] as const).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setView(v)}
                aria-label={`${v} view`}
                className={cx("p-2", view === v ? "bg-white/[0.08] text-white" : "text-slate-500 hover:text-slate-200")}
              >
                {v === "grid" ? <LayoutGrid className="w-4 h-4" /> : <ListIcon className="w-4 h-4" />}
              </button>
            ))}
          </div>
        </div>
      </div>

      {error && <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-500/10 text-sm text-red-300">{error}</div>}

      {loading ? (
        <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-5">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-64 rounded-2xl" />
          ))}
        </div>
      ) : projects.length === 0 ? (
        <EmptyState
          icon={<FolderKanban className="w-6 h-6" />}
          title="No projects yet"
          description="Upload a video, or bring in your own YouTube video, to get started."
          action={
            <Button variant="gradient" leftIcon={<Upload className="w-4 h-4" />} onClick={() => navigate("/upload")}>
              New project
            </Button>
          }
        />
      ) : shown.length === 0 ? (
        <p className="text-sm text-slate-500 py-10 text-center">No projects match these filters.</p>
      ) : view === "grid" ? (
        <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-5">
          {shown.map((p) => (
            <div key={p.id} className="surface overflow-hidden group transition-all hover:border-purple-400/30">
              <button type="button" onClick={() => open(p)} className="block w-full relative">
                <ProjectThumb p={p} className="aspect-video" />
                <div className="absolute inset-0 bg-black/0 group-hover:bg-black/35 transition flex items-center justify-center">
                  <span className="opacity-0 group-hover:opacity-100 transition inline-flex items-center gap-2 text-sm font-medium text-white bg-white/15 backdrop-blur px-3 py-1.5 rounded-lg">
                    <Play className="w-4 h-4" /> {action(p)}
                  </span>
                </div>
                <span className="absolute bottom-2 right-2 text-[11px] font-medium text-white bg-black/60 rounded px-1.5 py-0.5 tabular-nums">
                  {formatTime(p.total_duration)}
                </span>
              </button>
              <div className="p-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-slate-100 truncate" title={p.name}>
                      {p.name}
                    </p>
                    <p className="text-xs text-slate-500 mt-1 flex items-center gap-1.5">
                      {fmtDate(p.created_at)}
                      {p.source && (
                        <span className="inline-flex items-center gap-1" title={p.source.url}>
                          · <Link2 className="w-3 h-3" /> {p.source.type === "url" ? "link" : "YouTube"}
                        </span>
                      )}
                    </p>
                  </div>
                  <StatusBadge status={projectState(p) === "ready" ? "ready" : projectState(p) === "new" ? "uploaded" : p.latest_job?.status ?? p.status} />
                </div>
                {projectState(p) === "processing" && p.latest_job && (
                  <div className="mt-3">
                    <div className="h-1.5 rounded-full bg-white/[0.06] overflow-hidden">
                      <div className="h-full bg-brand-gradient transition-all" style={{ width: `${p.latest_job.progress}%` }} />
                    </div>
                    <p className="text-[11px] text-slate-500 mt-1.5 truncate">{p.latest_job.message}</p>
                  </div>
                )}
                <div className="flex items-center justify-between mt-4 pt-3 border-t border-white/[0.06]">
                  <span className="text-xs text-slate-400 inline-flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-purple-300" /> {p.clip_count} clip{p.clip_count === 1 ? "" : "s"}
                  </span>
                  <div className="flex gap-1">
                    <Button size="sm" variant="ghost" onClick={() => open(p)}>
                      {action(p)}
                    </Button>
                    <button
                      type="button"
                      onClick={() => remove(p)}
                      className="p-2 rounded-lg text-slate-500 hover:text-red-300 hover:bg-red-500/10"
                      title="Delete project"
                      aria-label={`Delete ${p.name}`}
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="surface divide-y divide-white/[0.06]">
          {shown.map((p) => (
            <div key={p.id} className="flex items-center gap-4 p-3 hover:bg-white/[0.02]">
              <button type="button" onClick={() => open(p)} className="shrink-0">
                <ProjectThumb p={p} className="w-28 aspect-video rounded-lg" />
              </button>
              <div className="flex-1 min-w-0">
                <button type="button" onClick={() => open(p)} className="text-sm font-medium text-slate-100 hover:text-white truncate block max-w-full text-left">
                  {p.name}
                </button>
                <p className="text-xs text-slate-500 mt-1">
                  {fmtDate(p.created_at)} · {formatTime(p.total_duration)} · {p.clip_count} clips
                </p>
              </div>
              <StatusBadge status={projectState(p) === "ready" ? "ready" : projectState(p) === "new" ? "uploaded" : p.latest_job?.status ?? p.status} />
              <Button size="sm" variant="secondary" onClick={() => open(p)} className="hidden sm:inline-flex">
                {action(p)}
              </Button>
              <button type="button" onClick={() => remove(p)} className="p-2 rounded-lg text-slate-500 hover:text-red-300 hover:bg-red-500/10" aria-label={`Delete ${p.name}`}>
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
