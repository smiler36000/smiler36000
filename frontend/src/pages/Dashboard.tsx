import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import {
  LayoutDashboard,
  Upload,
  Sparkles,
  Download,
  Film,
  Activity,
  Settings as SettingsIcon,
  ClipboardList,
  Play,
  Video,
  ChevronRight,
  Trash2,
  Link2,
} from "lucide-react"
import {
  Button,
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  StatCard,
  EmptyState,
  SectionTitle,
  SkeletonText,
  StatusBadge,
  ProgressBar,
} from "../components/ui"
import { api, errorMessage, formatTime, type Project } from "../api"

const ACTIVE = ["pending", "transcribing", "analysing"]

export const Dashboard = () => {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<Project[]>([])
  const [exportedCount, setExportedCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    try {
      const [p, exported] = await Promise.all([api.listProjects(), api.listClips({ status: "exported" })])
      setProjects(p)
      setExportedCount(exported.length)
      setError(null)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    // Refresh while something is processing
    const t = setInterval(() => {
      setProjects((cur) => {
        if (cur.some((p) => p.latest_job && ACTIVE.includes(p.latest_job.status))) load()
        return cur
      })
    }, 3000)
    return () => clearInterval(t)
  }, [])

  const deleteProject = async (p: Project) => {
    if (!confirm(`Delete "${p.name}"? This removes its uploaded video, clips and exported files from disk.`)) return
    try {
      await api.deleteProject(p.id)
      load()
    } catch (err) {
      alert(errorMessage(err))
    }
  }

  const processing = projects.filter((p) => p.latest_job && ACTIVE.includes(p.latest_job.status)).length
  const totalClips = projects.reduce((sum, p) => sum + (p.clip_count || 0), 0)

  return (
    <div className="text-slate-50">
      <div className="pb-8">
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-8">
          <div className="flex-1">
            <h1 className="text-3xl font-bold text-slate-50 tracking-tight">Dashboard</h1>
            <p className="text-slate-400 mt-1">Manage your projects and discover AI-powered video clips</p>
          </div>
          <Button leftIcon={<Upload className="w-4 h-4" />} onClick={() => navigate("/upload")}>
            New Project
          </Button>
        </div>

        {error && (
          <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300">{error}</div>
        )}

        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
          <StatCard title="Total Projects" value={projects.length} icon={LayoutDashboard} color="purple-500" />
          <StatCard title="Total Clips" value={totalClips} icon={Film} color="blue-500" />
          <StatCard title="Processing" value={processing} icon={Activity} color="amber-500" />
          <StatCard title="Exported" value={exportedCount} icon={Download} color="emerald-500" />
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2">
            <SectionTitle title="Projects" subtitle="Newest first" />
            {loading ? (
              <div className="space-y-3">
                {Array.from({ length: 3 }).map((_, i) => (
                  <div key={i} className="p-4 bg-slate-800 rounded-xl border border-slate-700">
                    <SkeletonText lines={2} />
                  </div>
                ))}
              </div>
            ) : projects.length === 0 ? (
              <EmptyState
                icon={<Video className="w-8 h-8" />}
                title="No projects yet"
                description="Upload your first video to start creating AI-powered clips"
                action={
                  <Button leftIcon={<Upload className="w-4 h-4" />} onClick={() => navigate("/upload")}>
                    Upload Video
                  </Button>
                }
              />
            ) : (
              <div className="space-y-3">
                {projects.map((project) => {
                  const job = project.latest_job
                  const active = job && ACTIVE.includes(job.status)
                  return (
                    <Card key={project.id} padded hover>
                      <div className="flex items-center justify-between gap-4">
                        <div className="flex-1 min-w-0">
                          <h3 className="font-semibold text-slate-100 truncate">{project.name}</h3>
                          <div className="flex items-center gap-3 mt-2 text-xs text-slate-500">
                            <span className="flex items-center gap-1">
                              <ClipboardList className="w-3 h-3" />
                              {project.video_count} video{project.video_count === 1 ? "" : "s"}
                            </span>
                            <span className="flex items-center gap-1">
                              <Play className="w-3 h-3" />
                              {project.clip_count} clips
                            </span>
                            <span className="flex items-center gap-1">
                              <Video className="w-3 h-3" />
                              {formatTime(project.total_duration)}
                            </span>
                            {project.source && (
                              <a
                                href={project.source.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                title={`Source (reference only): ${project.source.title || project.source.url}`}
                                className="flex items-center gap-1 text-purple-400 hover:text-purple-300"
                              >
                                <Link2 className="w-3 h-3" />
                                {project.source.type === "url" ? "Link source" : "YouTube source"}
                              </a>
                            )}
                          </div>
                          {active && job && (
                            <div className="mt-3">
                              <ProgressBar value={job.progress} />
                              <p className="text-xs text-slate-500 mt-1">{job.message}</p>
                            </div>
                          )}
                          {job?.status === "failed" && <p className="text-xs text-red-400 mt-2 line-clamp-2">{job.message}</p>}
                        </div>
                        <div className="flex items-center gap-2">
                          <StatusBadge status={project.status} />
                          <button
                            onClick={() => deleteProject(project)}
                            className="p-2 rounded-lg bg-slate-700 hover:bg-red-600 text-slate-400 hover:text-white transition-colors"
                            title="Delete project"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => navigate(job ? `/clip-finder?project=${project.id}` : `/analyse?project=${project.id}`)}
                            className="p-2 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-400 hover:text-white transition-colors"
                            title="Open in Clip Finder"
                          >
                            <ChevronRight className="w-4 h-4" />
                          </button>
                        </div>
                      </div>
                    </Card>
                  )
                })}
              </div>
            )}
          </div>

          <div className="lg:col-span-1 space-y-6">
            <Card>
              <CardHeader>
                <CardTitle>Quick Actions</CardTitle>
                <CardDescription>Create and manage your video clips</CardDescription>
              </CardHeader>
              <CardContent>
                <div className="space-y-3">
                  <Button leftIcon={<Upload className="w-4 h-4" />} onClick={() => navigate("/upload")} className="w-full">
                    Upload Video
                  </Button>
                  <Button leftIcon={<Sparkles className="w-4 h-4" />} onClick={() => navigate("/clip-finder")} variant="outline" className="w-full">
                    AI Clip Finder
                  </Button>
                  <Button leftIcon={<Download className="w-4 h-4" />} onClick={() => navigate("/export")} variant="outline" className="w-full">
                    View Exports
                  </Button>
                  <Button leftIcon={<SettingsIcon className="w-4 h-4" />} onClick={() => navigate("/settings")} variant="outline" className="w-full">
                    Settings
                  </Button>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>How it works</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="space-y-4">
                  {[
                    ["Upload Video", "MP4, MOV, MKV or WebM, up to 2 GB. Stored on D:."],
                    ["AI Analysis", "Whisper transcribes locally, then the best 15–60 s moments are scored."],
                    ["Edit & Export", "Trim, approve, then export vertical clips with captions."],
                  ].map(([title, text], i) => (
                    <div key={title} className="flex items-start gap-3">
                      <div className="w-6 h-6 rounded-lg bg-purple-600/20 text-purple-500 flex items-center justify-center shrink-0">
                        <span className="text-[10px] font-bold">{i + 1}</span>
                      </div>
                      <div>
                        <h4 className="font-medium text-slate-100">{title}</h4>
                        <p className="text-xs text-slate-500 mt-1">{text}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    </div>
  )
}
