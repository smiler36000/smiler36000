import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  Sparkles,
  Upload as UploadIcon,
  AlertCircle,
  Check,
  X,
  Pencil,
  Play,
  XCircle,
  RefreshCw,
  Laugh,
  GraduationCap,
  Heart,
  BookOpen,
  Flame,
  LayoutGrid,
  Loader2,
  CheckCircle2,
  Circle,
  Users,
  Link2,
  Clock,
  ArrowLeft,
  Film,
} from "lucide-react"
import { Button, EmptyState, PageHeader, StatusBadge, ProgressBar, ScoreRing, Skeleton, Tabs, Select, cx } from "../components/ui"
import { api, poll, errorMessage, formatTime, type Clip, type ClipSource, type JobStatus, type Project } from "../api"
import { ProjectThumb } from "./Dashboard"

const ACTIVE = ["pending", "transcribing", "analysing"]
const WARN = /mid-thought|pauses|earlier context|cut off/

type Category = "all" | "best" | "funny" | "educational" | "emotional" | "storytelling"
const CATEGORIES: { id: Category; label: string; icon: React.ElementType }[] = [
  { id: "all", label: "All clips", icon: LayoutGrid },
  { id: "best", label: "Best moments", icon: Flame },
  { id: "funny", label: "Funny", icon: Laugh },
  { id: "educational", label: "Educational", icon: GraduationCap },
  { id: "emotional", label: "Emotional", icon: Heart },
  { id: "storytelling", label: "Storytelling", icon: BookOpen },
]
const CAT_STYLE: Record<string, string> = {
  funny: "text-amber-200 bg-amber-500/10 border-amber-400/20",
  educational: "text-sky-200 bg-sky-500/10 border-sky-400/20",
  emotional: "text-pink-200 bg-pink-500/10 border-pink-400/20",
  storytelling: "text-emerald-200 bg-emerald-500/10 border-emerald-400/20",
}

// ------------------------------------------------------------------ processing view
type StageState = "done" | "active" | "waiting"
/** Stages shown ONLY from what the backend reports (status, message, progress). */
const stagesFor = (job: JobStatus, sawSpeakers: boolean) => {
  const msg = job.message || ""
  const st = job.status
  const reused = /Reusing saved transcript/i.test(msg)
  const speakers = /Detecting speakers/i.test(msg)
  const done = st === "completed"
  const analysing = st === "analysing" || done
  const prepDone = analysing || job.progress >= 2 || /Transcrib|Reusing|Detecting|Loading|Extract/i.test(msg)
  const transDone = analysing || speakers || job.progress >= 85
  const list: { title: string; detail: string; state: StageState }[] = [
    { title: "Preparing video", detail: "Checking the file and extracting audio", state: prepDone ? "done" : st === "pending" ? "waiting" : "active" },
    {
      title: reused ? "Transcript reused" : "Transcribing speech",
      detail: reused ? "Same video and model: the saved transcript is used" : "Whisper runs on this PC, word by word",
      state: transDone ? "done" : prepDone ? "active" : "waiting",
    },
  ]
  if (sawSpeakers || speakers) {
    list.push({ title: "Detecting speakers", detail: "Who speaks when (optional, experimental)", state: analysing ? "done" : speakers ? "active" : "waiting" })
  }
  list.push({
    title: "Analysing content & finding moments",
    detail: "Scoring hooks, stories, energy and pacing, then cutting clips and writing titles",
    state: done ? "done" : analysing ? "active" : "waiting",
  })
  return list
}

const ProcessingPanel = ({ job, onCancel, title }: { job: JobStatus; onCancel: () => void; title: string }) => {
  const sawSpeakers = useRef(false)
  if (/Detecting speakers/i.test(job.message || "")) sawSpeakers.current = true
  const stages = stagesFor(job, sawSpeakers.current)
  return (
    <section className="surface p-6 mb-8 relative overflow-hidden">
      <div className="absolute -top-20 -right-20 w-72 h-72 rounded-full bg-purple-600/20 blur-[90px]" />
      <div className="relative">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-brand-gradient flex items-center justify-center">
              <Sparkles className="w-5 h-5 text-white animate-pulse" />
            </div>
            <div>
              <h2 className="text-base font-semibold">AI analysis in progress</h2>
              <p className="text-xs text-slate-400">{title}</p>
            </div>
          </div>
          <Button size="sm" variant="outline" leftIcon={<XCircle className="w-4 h-4" />} onClick={onCancel}>
            Cancel
          </Button>
        </div>
        <div className="grid lg:grid-cols-[1fr_1.2fr] gap-8 items-start">
          <ol className="space-y-1">
            {stages.map((s, i) => (
              <li key={s.title} className="flex gap-3">
                <div className="flex flex-col items-center">
                  {s.state === "done" ? (
                    <CheckCircle2 className="w-5 h-5 text-emerald-400" />
                  ) : s.state === "active" ? (
                    <Loader2 className="w-5 h-5 text-purple-300 animate-spin" />
                  ) : (
                    <Circle className="w-5 h-5 text-slate-600" />
                  )}
                  {i < stages.length - 1 && <span className={cx("w-px flex-1 min-h-6 my-1", s.state === "done" ? "bg-emerald-400/40" : "bg-white/10")} />}
                </div>
                <div className="pb-4">
                  <p className={cx("text-sm font-medium", s.state === "waiting" ? "text-slate-500" : "text-slate-100")}>{s.title}</p>
                  <p className="text-xs text-slate-500 mt-0.5">{s.detail}</p>
                </div>
              </li>
            ))}
          </ol>
          <div>
            <ProgressBar value={job.progress} label={job.message || "Waiting in queue"} />
            <p className="text-xs text-slate-500 mt-4 leading-relaxed">
              Progress and steps come straight from the analysis job. One job runs at a time to stay within 8 GB of RAM. You can leave this page;
              the analysis keeps running.
            </p>
          </div>
        </div>
      </div>
    </section>
  )
}

// ------------------------------------------------------------------ clip preview modal
const PreviewModal = ({ clip, onClose }: { clip: Clip; onClose: () => void }) => {
  const ref = useRef<HTMLVideoElement>(null)
  // Whole video, or the clip's fetched section (low-storage mode)
  const [source, setSource] = useState<ClipSource | null>(null)
  const [sourceError, setSourceError] = useState<string | null>(null)
  useEffect(() => {
    api.clipSource(clip.id).then(setSource).catch((e) => setSourceError(errorMessage(e)))
  }, [clip.id])
  const off = source?.offset ?? 0
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose()
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [onClose])
  // portal: keeps the dialog centred on screen whatever the page's own layout/animation
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/75 backdrop-blur-sm" onClick={onClose} />
      <div className="relative w-full max-w-4xl surface p-4 animate-fade-in">
        <div className="flex items-start justify-between gap-4 mb-3 px-1">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-slate-50 truncate">{clip.title || `Clip ${clip.id}`}</p>
            <p className="text-xs text-slate-500 tabular-nums">
              {formatTime(clip.start_time)} – {formatTime(clip.end_time)} · {Math.round(clip.duration)} s · original video, before reframing
            </p>
          </div>
          <button type="button" onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10" aria-label="Close preview">
            <X className="w-5 h-5" />
          </button>
        </div>
        <div className="bg-black rounded-xl overflow-hidden aspect-video">
          {source ? (
            <video
              ref={ref}
              src={`${source.url}#t=${Math.max(0, clip.start_time - off).toFixed(2)},${Math.max(0, clip.end_time - off).toFixed(2)}`}
              controls
              autoPlay
              className="w-full h-full object-contain"
              onTimeUpdate={(e) => {
                if (e.currentTarget.currentTime + off >= clip.end_time) e.currentTarget.pause()
              }}
            />
          ) : (
            <div className="w-full h-full flex items-center justify-center text-sm text-slate-400 px-6 text-center">
              {sourceError || "Loading the clip…"}
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body,
  )
}

// ------------------------------------------------------------------ clip card
const ClipCard = ({
  clip,
  onPreview,
  onStatus,
  onEdit,
}: {
  clip: Clip
  onPreview: () => void
  onStatus: (s: "approved" | "rejected" | "pending") => void
  onEdit: () => void
}) => {
  const [thumbFailed, setThumbFailed] = useState(false)
  const rejected = clip.status === "rejected"
  return (
    <article className={cx("surface overflow-hidden flex flex-col transition-all hover:border-purple-400/30", rejected && "opacity-55")}>
      <button type="button" onClick={onPreview} className="relative aspect-video bg-slate-800 group" aria-label="Preview clip">
        {!thumbFailed ? (
          <img src={api.clipThumbUrl(clip)} alt="" loading="lazy" onError={() => setThumbFailed(true)} className="absolute inset-0 w-full h-full object-cover" />
        ) : (
          <div className="absolute inset-0 flex items-center justify-center text-slate-600">
            <Film className="w-7 h-7" />
          </div>
        )}
        <div className="absolute inset-0 bg-gradient-to-t from-black/70 via-transparent to-black/20" />
        <span className="absolute inset-0 flex items-center justify-center opacity-0 group-hover:opacity-100 transition">
          <span className="w-12 h-12 rounded-full bg-white/20 backdrop-blur flex items-center justify-center">
            <Play className="w-5 h-5 text-white fill-white ml-0.5" />
          </span>
        </span>
        <div className="absolute top-2.5 left-2.5">
          <StatusBadge status={clip.status} />
        </div>
        <div className="absolute top-2 right-2 bg-black/50 rounded-full backdrop-blur">
          <ScoreRing score={clip.score} size={40} />
        </div>
        <span className="absolute bottom-2.5 right-2.5 text-[11px] font-medium text-white bg-black/60 rounded px-1.5 py-0.5 tabular-nums flex items-center gap-1">
          <Clock className="w-3 h-3" /> {formatTime(clip.duration)}
        </span>
        <span className="absolute bottom-2.5 left-2.5 text-[11px] text-white/80 tabular-nums">
          {formatTime(clip.start_time)} – {formatTime(clip.end_time)}
        </span>
      </button>
      <div className="p-4 flex-1 flex flex-col">
        <h3 className="text-sm font-semibold text-slate-50 line-clamp-2 leading-snug">{clip.title || `Clip ${formatTime(clip.start_time)}–${formatTime(clip.end_time)}`}</h3>
        {(clip.categories?.length || clip.speakers) ? (
          <div className="flex flex-wrap gap-1.5 mt-2.5">
            {clip.categories?.map((c) => (
              <span key={c} className={cx("text-[10.5px] font-medium px-1.5 py-0.5 rounded border capitalize", CAT_STYLE[c])}>
                {c}
              </span>
            ))}
            {!!clip.speakers && (
              <span className="text-[10.5px] font-medium px-1.5 py-0.5 rounded border text-slate-300 bg-white/[0.04] border-white/[0.08] inline-flex items-center gap-1">
                <Users className="w-3 h-3" /> {clip.speakers}
              </span>
            )}
          </div>
        ) : null}
        <p className="text-xs text-slate-400 line-clamp-3 mt-2.5 leading-relaxed">“{clip.text}”</p>
        {clip.reasons && clip.reasons.length > 0 && (
          <ul className="mt-3 space-y-1">
            {clip.reasons.slice(0, 3).map((r) => (
              <li key={r} className={cx("text-[11.5px] flex gap-1.5", WARN.test(r) ? "text-amber-300" : "text-slate-300")}>
                <span className={WARN.test(r) ? "text-amber-400" : "text-emerald-400"}>{WARN.test(r) ? "!" : "✓"}</span>
                {r}
              </li>
            ))}
          </ul>
        )}
        <div className="flex-1" />
        <div className="grid grid-cols-[1fr_auto_auto] gap-2 mt-4 pt-4 border-t border-white/[0.06]">
          <Button size="sm" variant="primary" leftIcon={<Pencil className="w-3.5 h-3.5" />} onClick={onEdit}>
            Edit & export
          </Button>
          <button
            type="button"
            onClick={() => onStatus(clip.status === "approved" || clip.status === "exported" ? "pending" : "approved")}
            title={clip.status === "approved" ? "Approved (click to undo)" : "Approve"}
            aria-label="Approve"
            disabled={clip.status === "exported"}
            className={cx(
              "h-8 w-9 rounded-lg border flex items-center justify-center transition-colors disabled:opacity-40",
              clip.status === "approved" || clip.status === "exported"
                ? "bg-emerald-500 text-white border-emerald-400"
                : "text-emerald-300 border-emerald-400/25 bg-emerald-500/[0.06] hover:bg-emerald-500 hover:text-white",
            )}
          >
            <Check className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => onStatus(rejected ? "pending" : "rejected")}
            title={rejected ? "Rejected (click to undo)" : "Reject"}
            aria-label="Reject"
            disabled={clip.status === "exported"}
            className={cx(
              "h-8 w-9 rounded-lg border flex items-center justify-center transition-colors disabled:opacity-40",
              rejected ? "bg-red-500 text-white border-red-400" : "text-red-300 border-red-400/25 bg-red-500/[0.06] hover:bg-red-500 hover:text-white",
            )}
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>
    </article>
  )
}

// ------------------------------------------------------------------ page
export const ClipFinder = () => {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const projectId = searchParams.get("project") ? parseInt(searchParams.get("project")!) : null
  const notice = searchParams.get("notice")

  const [projects, setProjects] = useState<Project[] | null>(null)
  const [project, setProject] = useState<Project | null>(null)
  const [clips, setClips] = useState<Clip[] | null>(null)
  const [job, setJob] = useState<JobStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [category, setCategory] = useState<Category>("all")
  const [status, setStatusFilter] = useState<"any" | "pending" | "approved" | "rejected" | "exported">("any")
  const [sort, setSort] = useState<"score" | "time">("score")
  const [previewing, setPreviewing] = useState<Clip | null>(null)

  useEffect(() => {
    if (projectId) return
    api.listProjects().then(setProjects).catch((e) => setError(errorMessage(e)))
  }, [projectId])

  const loadProject = useCallback(async (id: number) => {
    try {
      const [p, c] = await Promise.all([api.getProject(id), api.listClips({ project_id: id })])
      setProject(p)
      setClips(c)
      setError(null)
      if (p.latest_job) setJob({ ...p.latest_job, project_id: id })
    } catch (e) {
      setError(errorMessage(e))
    }
  }, [])

  useEffect(() => {
    setProject(null)
    setClips(null)
    setJob(null)
    if (projectId) loadProject(projectId)
  }, [projectId, loadProject])

  const jobId = job && ACTIVE.includes(job.status) ? job.job_id : null
  useEffect(() => {
    if (!jobId || !projectId) return
    return poll(
      () => api.jobStatus(jobId),
      (s) => {
        setJob(s)
        if (!ACTIVE.includes(s.status)) loadProject(projectId)
      },
      (s) => !ACTIVE.includes(s.status),
      (e) => setError(errorMessage(e)),
    )
  }, [jobId, projectId, loadProject])

  const openConfirm = (id: number) => navigate(`/analyse?project=${id}`)

  const editSource = async () => {
    if (!project) return
    const current = project.source?.url ?? ""
    const input = prompt("YouTube link for this project (reference only; nothing is downloaded).\nLeave empty to remove it.", current)
    if (input === null || input.trim() === current) return
    try {
      setProject(await api.updateProject(project.id, { source_url: input.trim() || null }))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const cancel = async () => {
    if (!job) return
    try {
      await api.cancelJob(job.job_id)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const setStatus = async (clip: Clip, s: "approved" | "rejected" | "pending") => {
    try {
      const updated = await api.updateClip(clip.id, { status: s })
      setClips((cur) => (cur ?? []).map((c) => (c.id === clip.id ? { ...c, ...updated } : c)))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const all = clips ?? []
  const bestCut = useMemo(() => {
    const scores = all.filter((c) => c.status !== "rejected").map((c) => c.score).sort((a, b) => b - a)
    if (!scores.length) return Infinity
    return Math.max(scores[Math.min(scores.length - 1, Math.max(0, Math.ceil(scores.length / 4) - 1))], scores[0] * 0.85)
  }, [all])
  const inCategory = (c: Clip, cat: Category) =>
    cat === "all" ? true : cat === "best" ? c.score >= bestCut && c.status !== "rejected" : !!c.categories?.includes(cat)
  const counts = useMemo(() => Object.fromEntries(CATEGORIES.map((k) => [k.id, all.filter((c) => inCategory(c, k.id)).length])), [all, bestCut])
  const shown = all
    .filter((c) => inCategory(c, category) && (status === "any" || c.status === status))
    .sort((a, b) => (sort === "score" ? b.score - a.score : a.start_time - b.start_time))

  const errorBox = error && (
    <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-500/10 text-sm text-red-200 flex gap-3">
      <AlertCircle className="w-5 h-5 shrink-0" />
      {error}
    </div>
  )

  // ---------- project picker ----------
  if (!projectId) {
    return (
      <div>
        <PageHeader title="AI Clip Finder" subtitle="Pick a project to review the moments ClipPilot found." />
        {errorBox}
        {projects === null ? (
          <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-5">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-56 rounded-2xl" />
            ))}
          </div>
        ) : projects.length === 0 ? (
          <EmptyState
            icon={<Sparkles className="w-6 h-6" />}
            title="No projects yet"
            description="Paste a video link to start creating clips."
            action={
              <Button variant="gradient" leftIcon={<UploadIcon className="w-4 h-4" />} onClick={() => navigate("/upload")}>
                New project
              </Button>
            }
          />
        ) : (
          <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-5">
            {projects.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => setSearchParams({ project: String(p.id) })}
                className="surface overflow-hidden text-left transition-all hover:border-purple-400/30 hover:-translate-y-0.5"
              >
                <ProjectThumb p={p} className="aspect-video" />
                <div className="p-4 flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-slate-100 truncate">{p.name}</p>
                    <p className="text-xs text-slate-500 mt-1">
                      {p.clip_count} clips · {formatTime(p.total_duration)}
                    </p>
                  </div>
                  <StatusBadge status={p.latest_job?.status === "completed" ? "ready" : p.latest_job?.status ?? p.status} />
                </div>
              </button>
            ))}
          </div>
        )}
      </div>
    )
  }

  // ---------- one project ----------
  const running = !!job && ACTIVE.includes(job.status)

  return (
    <div>
      <button type="button" onClick={() => setSearchParams({})} className="text-xs text-slate-400 hover:text-white inline-flex items-center gap-1 mb-4">
        <ArrowLeft className="w-3.5 h-3.5" /> All projects
      </button>
      <PageHeader
        title={<span className="block truncate">{project?.name ?? "Loading…"}</span>}
        subtitle={
          project && (
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
              {project.video && (
                <span>
                  {project.video.filename} · {formatTime(project.video.duration)}
                </span>
              )}
              {project.source ? (
                <a href={project.source.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-purple-300 hover:text-purple-200">
                  <Link2 className="w-3.5 h-3.5" /> {project.source.type === "url" ? "Imported from link" : "YouTube source"}
                </a>
              ) : null}
              {project.source?.type !== "url" && (
                <button type="button" onClick={editSource} className="text-slate-500 hover:text-white underline underline-offset-2">
                  {project.source ? "Edit source" : "Add YouTube link"}
                </button>
              )}
            </span>
          )
        }
        actions={
          project &&
          !running && (
            <>
              {all.some((c) => c.status === "approved" || c.status === "exported") && (
                <Button variant="secondary" onClick={() => navigate("/export")}>
                  Export approved
                </Button>
              )}
              <Button variant={all.length ? "secondary" : "gradient"} leftIcon={all.length ? <RefreshCw className="w-4 h-4" /> : <Sparkles className="w-4 h-4" />} onClick={() => openConfirm(project.id)}>
                {all.length ? "Re-analyse" : "Find clips"}
              </Button>
            </>
          )
        }
      />

      {errorBox}

      {notice === "no_audio" && (
        <div className="mb-6 p-4 rounded-xl border border-amber-400/25 bg-amber-500/10 text-sm text-amber-100 flex gap-3">
          <AlertCircle className="w-5 h-5 shrink-0" />
          <span>
            The video was saved, but it has <b>no audio track</b>, so there's no speech to transcribe. Upload a version that includes sound.
          </span>
        </div>
      )}

      {running && job && <ProcessingPanel job={job} onCancel={cancel} title={project?.name ?? ""} />}

      {job && (job.status === "failed" || job.status === "cancelled") && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/25 bg-red-500/10">
          <p className="font-medium text-slate-100">Analysis {job.status}</p>
          <p className="text-sm text-slate-300 mt-1">{job.message}</p>
        </div>
      )}

      {clips === null && !error ? (
        <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-5">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-80 rounded-2xl" />
          ))}
        </div>
      ) : job?.status === "completed" && all.length === 0 ? (
        <EmptyState icon={<Sparkles className="w-6 h-6" />} title="No clips found" description={job.message || "No clip-length stretch of speech was found."} />
      ) : !job && project && all.length === 0 ? (
        <EmptyState
          icon={<Sparkles className="w-6 h-6" />}
          title="Not analysed yet"
          description="Transcribe this video and find its most interesting moments. You'll confirm before anything starts."
          action={
            <Button variant="gradient" leftIcon={<Sparkles className="w-4 h-4" />} onClick={() => openConfirm(project.id)}>
              Find clips
            </Button>
          }
        />
      ) : all.length > 0 ? (
        <>
          <div className="flex flex-col xl:flex-row xl:items-center gap-3 mb-5">
            <div className="overflow-x-auto -mx-1 px-1">
              <div className="inline-flex gap-1.5">
                {CATEGORIES.map(({ id, label, icon: Icon }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setCategory(id)}
                    disabled={id !== "all" && counts[id] === 0}
                    className={cx(
                      "inline-flex items-center gap-1.5 h-8 px-3 rounded-full text-xs font-medium border whitespace-nowrap transition-colors disabled:opacity-35",
                      category === id ? "bg-white text-slate-900 border-white" : "text-slate-300 border-white/[0.1] hover:border-white/25 hover:text-white",
                    )}
                  >
                    <Icon className="w-3.5 h-3.5" /> {label}
                    <span className={cx("tabular-nums", category === id ? "text-slate-500" : "text-slate-500")}>{counts[id]}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center gap-2 xl:ml-auto">
              <Select value={status} onChange={(e) => setStatusFilter(e.target.value as typeof status)} className="!w-auto !py-1.5 text-xs">
                <option value="any">Any status</option>
                <option value="pending">Suggested</option>
                <option value="approved">Approved</option>
                <option value="exported">Exported</option>
                <option value="rejected">Rejected</option>
              </Select>
              <Tabs
                size="sm"
                active={sort}
                onChange={(v) => setSort(v as "score" | "time")}
                items={[
                  { id: "score", label: "Top score" },
                  { id: "time", label: "Timeline" },
                ]}
              />
            </div>
          </div>
          <p className="text-[11.5px] text-slate-500 mb-5">
            Scores and categories are estimates from the transcript (hooks, questions, stories, energy, pacing; categories use keyword rules). They suggest
            what's likely engaging; they can't predict views.
          </p>
          {shown.length === 0 ? (
            <p className="text-sm text-slate-500 py-12 text-center">No clips match this filter.</p>
          ) : (
            <div className="grid sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-5">
              {shown.map((clip) => (
                <ClipCard
                  key={clip.id}
                  clip={clip}
                  onPreview={() => setPreviewing(clip)}
                  onStatus={(s) => setStatus(clip, s)}
                  onEdit={() => navigate(`/clip-editor?project=${clip.project_id}&clip=${clip.id}`)}
                />
              ))}
            </div>
          )}
        </>
      ) : null}

      {previewing && <PreviewModal clip={previewing} onClose={() => setPreviewing(null)} />}
    </div>
  )
}
