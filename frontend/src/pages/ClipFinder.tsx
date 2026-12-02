import { useCallback, useEffect, useRef, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  Sparkles,
  Video,
  Upload as UploadIcon,
  ArrowLeft,
  AlertCircle,
  ThumbsUp,
  ThumbsDown,
  Edit2 as Edit,
  Play,
  XCircle,
  RefreshCw,
} from "lucide-react"
import {
  Button,
  Card,
  CardContent,
  EmptyState,
  SectionTitle,
  StatusBadge,
  ProgressBar,
  Badge,
  VideoPlayer,
  SkeletonText,
} from "../components/ui"
import { api, poll, errorMessage, formatTime, type Clip, type JobStatus, type Project } from "../api"

const ACTIVE = ["pending", "transcribing", "analysing"]

export const ClipFinder = () => {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const projectId = searchParams.get("project") ? parseInt(searchParams.get("project")!) : null
  const notice = searchParams.get("notice")

  const [projects, setProjects] = useState<Project[] | null>(null)
  const [project, setProject] = useState<Project | null>(null)
  const [clips, setClips] = useState<Clip[]>([])
  const [job, setJob] = useState<JobStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const videoRef = useRef<HTMLVideoElement>(null)

  // Project list (no project selected)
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
    setClips([])
    setJob(null)
    if (projectId) loadProject(projectId)
  }, [projectId, loadProject])

  // Poll the running job; reload clips when it finishes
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

  /** Analysis never starts from here: open the "Ready to analyse" screen. */
  const openConfirm = (id: number) => navigate(`/analyse?project=${id}`)

  /** Add, change or remove the project's YouTube source link (reference only). */
  const editSource = async () => {
    if (!project) return
    const current = project.source?.url ?? ""
    const input = prompt(
      "YouTube link for this project (reference only; nothing is downloaded).\nLeave empty to remove it.",
      current,
    )
    if (input === null || input.trim() === current) return
    try {
      const updated = await api.updateProject(project.id, { source_url: input.trim() || null })
      setProject(updated)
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

  const setStatus = async (clip: Clip, status: "approved" | "rejected" | "pending") => {
    try {
      const updated = await api.updateClip(clip.id, { status })
      setClips((cur) => cur.map((c) => (c.id === clip.id ? { ...c, ...updated } : c)))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const preview = (clip: Clip) => {
    const v = videoRef.current
    if (!v) return
    v.currentTime = clip.start_time
    v.play().catch(() => undefined)
    window.scrollTo({ top: 0, behavior: "smooth" })
  }

  // Stop preview at the clip's end
  const [previewEnd, setPreviewEnd] = useState<number | null>(null)
  const onTime = (t: number) => {
    if (previewEnd != null && t >= previewEnd) {
      videoRef.current?.pause()
      setPreviewEnd(null)
    }
  }

  const errorBox = error && (
    <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300 flex gap-3">
      <AlertCircle className="w-5 h-5 shrink-0" />
      {error}
    </div>
  )

  // ---------- Project picker ----------
  if (!projectId) {
    return (
      <div className="text-slate-50 pb-8">
        <h1 className="text-3xl font-bold tracking-tight">AI Clip Finder</h1>
        <p className="text-slate-400 mt-1 mb-8">Automatically discover interesting moments in your videos</p>
        {errorBox}
        {projects === null ? (
          <SkeletonText lines={3} />
        ) : projects.length === 0 ? (
          <EmptyState
            icon={<Video className="w-8 h-8" />}
            title="No projects yet"
            description="Upload your first video to start creating AI-powered clips"
            action={
              <Button leftIcon={<UploadIcon className="w-4 h-4" />} onClick={() => navigate("/upload")}>
                Upload Video
              </Button>
            }
          />
        ) : (
          <>
            <SectionTitle title="Select a Project" subtitle="Open a project to see or find its clips" />
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {projects.map((p) => (
                <Card key={p.id} padded hover>
                  <div className="flex items-center justify-between gap-3">
                    <button className="text-left flex-1 min-w-0" onClick={() => setSearchParams({ project: String(p.id) })}>
                      <h3 className="font-semibold text-slate-100 truncate">{p.name}</h3>
                      <p className="text-xs text-slate-500 mt-1">
                        {p.clip_count} clips · {formatTime(p.total_duration)}
                      </p>
                    </button>
                    <StatusBadge status={p.status} />
                    <Button size="sm" variant="outline" onClick={() => setSearchParams({ project: String(p.id) })}>
                      Open
                    </Button>
                  </div>
                </Card>
              ))}
            </div>
          </>
        )}
      </div>
    )
  }

  // ---------- One project ----------
  const running = job && ACTIVE.includes(job.status)
  const visibleClips = clips.slice().sort((a, b) => b.score - a.score)

  return (
    <div className="text-slate-50 pb-8">
      <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-6">
        <div className="flex-1 min-w-0">
          <h1 className="text-3xl font-bold tracking-tight truncate">{project?.name ?? "Loading…"}</h1>
          <p className="text-slate-400 mt-1">
            {project?.video ? `${project.video.filename} · ${formatTime(project.video.duration)}` : "No video"}
          </p>
          {project && (
            <p className="text-xs text-slate-500 mt-1 flex flex-wrap items-center gap-2">
              {project.source ? (
                <>
                  <span>{project.source.type === "url" ? "Imported from" : "Source: YouTube"}</span>
                  <a href={project.source.url} target="_blank" rel="noopener noreferrer" className="text-purple-400 hover:text-purple-300 underline break-all">
                    {project.source.title || project.source.url}
                  </a>
                </>
              ) : (
                <span>No source link</span>
              )}
              {project.source?.type !== "url" && (
                <button onClick={editSource} className="text-slate-400 hover:text-white underline">
                  {project.source ? "Edit" : "Add YouTube link"}
                </button>
              )}
            </p>
          )}
        </div>
        <div className="flex gap-3">
          <Button leftIcon={<ArrowLeft className="w-4 h-4" />} onClick={() => setSearchParams({})} variant="outline">
            All projects
          </Button>
          {project && !running && (
            <Button leftIcon={clips.length ? <RefreshCw className="w-4 h-4" /> : <Sparkles className="w-4 h-4" />} onClick={() => openConfirm(project.id)}>
              {clips.length ? "Re-analyse" : "Find Clips"}
            </Button>
          )}
        </div>
      </div>

      {errorBox}

      {notice === "no_audio" && (
        <div className="mb-6 p-4 rounded-xl border border-amber-500/30 bg-amber-900/20 text-sm text-amber-200 flex gap-3">
          <AlertCircle className="w-5 h-5 shrink-0" />
          <span>
            The video was saved, but it has <b>no audio track</b>, so there's no speech to transcribe and analysis wasn't started.
            Upload a version of the video that includes sound.
          </span>
        </div>
      )}

      {project?.video && (
        <div className="mb-6 max-w-3xl">
          <VideoPlayer ref={videoRef} src={api.videoUrl(project.video.id)} onTimeUpdate={onTime} />
        </div>
      )}

      {running && job && (
        <Card className="mb-6">
          <CardContent className="p-6">
            <div className="flex items-center justify-between gap-3 mb-4">
              <div className="flex items-center gap-3">
                <Sparkles className="w-5 h-5 text-purple-500 animate-pulse" />
                <h3 className="font-medium text-slate-100">AI analysis in progress</h3>
                <StatusBadge status={job.status} />
              </div>
              <Button size="sm" variant="ghost" leftIcon={<XCircle className="w-4 h-4" />} onClick={cancel}>
                Cancel
              </Button>
            </div>
            <ProgressBar value={job.progress} />
            <p className="text-sm text-slate-400 mt-2">{job.message}</p>
          </CardContent>
        </Card>
      )}

      {job && (job.status === "failed" || job.status === "cancelled") && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20">
          <p className="font-medium text-slate-100">Analysis {job.status}</p>
          <p className="text-sm text-slate-300 mt-1">{job.message}</p>
        </div>
      )}

      {job?.status === "completed" && clips.length === 0 && (
        <EmptyState icon={<Sparkles className="w-8 h-8" />} title="No clips found" description={job.message || "No clip-length stretch of speech was found."} />
      )}

      {!job && project && clips.length === 0 && (
        <EmptyState
          icon={<Sparkles className="w-8 h-8" />}
          title="Not analysed yet"
          description="Transcribe this video and find its most interesting moments"
          action={
            <Button leftIcon={<Sparkles className="w-4 h-4" />} onClick={() => openConfirm(project.id)}>
              Find Clips
            </Button>
          }
        />
      )}

      {visibleClips.length > 0 && (
        <>
          <SectionTitle title="Recommended Clips" subtitle={`${visibleClips.length} moments, best score first. Scores are keyword/structure heuristics.`} />
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
            {visibleClips.map((clip) => (
              <Card key={clip.id} padded={false} hover className={clip.status === "rejected" ? "opacity-50" : ""}>
                <CardContent className="p-5">
                  <div className="flex items-start justify-between gap-2 mb-3">
                    <div className="min-w-0">
                      <h3 className="font-medium text-slate-100 line-clamp-2">
                        {clip.title || `Clip ${formatTime(clip.start_time)}–${formatTime(clip.end_time)}`}
                      </h3>
                      <div className="flex items-center gap-2 mt-2">
                        <Badge variant={clip.score > 70 ? "success" : clip.score > 40 ? "warning" : "default"}>{Math.round(clip.score)}/100</Badge>
                        <span className="text-xs text-slate-500">{Math.round(clip.duration)}s</span>
                        <StatusBadge status={clip.status} />
                      </div>
                    </div>
                  </div>
                  {clip.speakers != null && clip.speakers > 0 && (
                    <p className="text-[11px] text-sky-300 mb-1">{clip.speakers === 1 ? "1 speaker" : `${clip.speakers} speakers`}</p>
                  )}
                  <p className="text-xs text-slate-400 line-clamp-4 mb-3">{clip.text}</p>
                  {clip.reasons && clip.reasons.length > 0 && (
                    <ul className="mb-4 space-y-0.5">
                      {clip.reasons.slice(0, 3).map((r) => (
                        <li key={r} className={"text-[11px] " + (/mid-thought|pauses|earlier context|cut off/.test(r) ? "text-amber-300" : "text-emerald-300")}>
                          {/mid-thought|pauses|earlier context|cut off/.test(r) ? "– " : "+ "}
                          {r}
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="flex justify-between items-center">
                    <span className="text-xs text-slate-500">
                      {formatTime(clip.start_time)} – {formatTime(clip.end_time)}
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => {
                          setPreviewEnd(clip.end_time)
                          preview(clip)
                        }}
                        className="p-2 rounded-lg bg-slate-700 text-slate-300 hover:bg-slate-600 hover:text-white"
                        title="Preview"
                      >
                        <Play className="w-4 h-4" />
                      </button>
                      <button
                        onClick={() => setStatus(clip, clip.status === "approved" ? "pending" : "approved")}
                        className={"p-2 rounded-lg border transition-colors " + (clip.status === "approved" ? "bg-emerald-500 text-white border-emerald-500" : "bg-emerald-900/20 text-emerald-400 border-emerald-500/20 hover:bg-emerald-500 hover:text-white")}
                        title="Approve"
                      >
                        <ThumbsUp className="w-4 h-4" />
                      </button>
                      <button
                        onClick={() => setStatus(clip, clip.status === "rejected" ? "pending" : "rejected")}
                        className={"p-2 rounded-lg border transition-colors " + (clip.status === "rejected" ? "bg-red-500 text-white border-red-500" : "bg-red-900/20 text-red-400 border-red-500/20 hover:bg-red-500 hover:text-white")}
                        title="Reject"
                      >
                        <ThumbsDown className="w-4 h-4" />
                      </button>
                      <button
                        onClick={() => navigate(`/clip-editor?project=${clip.project_id}&clip=${clip.id}`)}
                        className="p-2 rounded-lg bg-purple-600 text-white hover:bg-purple-500"
                        title="Edit & export"
                      >
                        <Edit className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
