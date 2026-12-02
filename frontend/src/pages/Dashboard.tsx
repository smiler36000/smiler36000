import React, {useEffect, useState} from "react"
import { Link, useNavigate } from "react-router-dom"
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
  ArrowRight,
  ChevronRight,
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
  Skeleton,
  SkeletonText,
  ProgressBar,
  StatusBadge,
} from "../components/ui"

interface Project {
  id: number
  name: string
  description: string | null
  status: string
  created_at: string
  updated_at: string
  video_count: number
  clip_count: number
  total_duration: number
}

export const Dashboard = () => {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<Project[]>([])
  const [totalProjects, setTotalProjects] = useState(0)
  const [totalClips, setTotalClips] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    fetch("/api/projects", {
      credentials: "include",
    })
      .then((res) => {
        if (!res.ok) {
          throw new Error(`HTTP error! status: ${res.status}`)
        }
        const contentType = res.headers.get("content-type")
        if (!contentType || !contentType.includes("application/json")) {
          throw new Error(`Expected JSON response but got: ${contentType || "no content-type"}`)
        }
        return res.json()
      })
      .then((data: Project[]) => {
        if (!cancelled) {
          setProjects(data)
          setTotalProjects(data.length)
          setTotalClips(
            data.reduce((sum, p) => sum + (p.clip_count || 0), 0)
          )
          setLoading(false)
        }
      })
      .catch((err) => {
        if (!cancelled) {
          console.error("Failed to fetch projects:", err)
          setError(err.message || "Failed to load projects")
          setLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  const recentProjects = projects
    .slice()
    .sort(
      (a, b) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    )
    .slice(0, 5)

  // Helper to go to clip-finder for a project
  const goToClipFinder = (projectId: number) => {
    navigate(`/clip-finder?project=${projectId}`)
  }

  return (
    <div className="min-h-screen bg-[#0f172a] text-slate-50">
      <div className="pb-8">
        {/* Hero Header */}
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-8">
          <div className="flex-1">
            <h1 className="text-3xl font-bold text-slate-50 tracking-tight">Dashboard</h1>
            <p className="text-slate-400 mt-1">
              Manage your projects and discover AI-powered video clips
            </p>
          </div>
          <div className="flex items-end gap-3">
            <Button
              leftIcon={<Upload className="w-4 h-4" />}
              onClick={() => navigate("/upload")}
              className="w-full lg:w-auto"
            >
              New Project
              </Button>
          </div>
        </div>

        {/* Stat Cards */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
          <StatCard
            title="Total Projects"
            value={totalProjects}
            icon={LayoutDashboard}
            color="purple-500"
          />
          <StatCard
            title="Total Clips"
            value={totalClips}
            icon={Film}
            color="blue-500"
          />
          <StatCard
            title="Processing"
            value="0"
            icon={Activity}
            color="amber-500"
          />
          <StatCard
            title="Exported"
            value="0"
            icon={Download}
            color="emerald-500"
          />
        </div>

        {/* Main Content Area */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Left: Recent Projects */}
          <div className="lg:col-span-2">
            <SectionTitle title="Recent Projects" subtitle="Your most recent video projects" />
            
            {loading ? (
              <div className="space-y-3">
                {Array.from({ length: 3 }).map((_, i) => (
                  <div key={i} className="flex gap-4 p-4 bg-slate-800 rounded-xl border border-slate-700">
                    <div className="w-16 h-10 bg-slate-700 rounded-lg shrink-0" />
                    <div className="flex-1">
                      <SkeletonText lines={2} />
                    </div>
                  </div>
                ))}
              </div>
            ) : projects.length === 0 ? (
              <EmptyState
                icon={<Video className="w-8 h-8" />}
                title="No projects yet"
                description="Upload your first video to start creating AI-powered clips"
                action={
                  <Button
                    leftIcon={<Upload className="w-4 h-4" />}
                    onClick={() => navigate("/upload")}
                    variant="primary"
                  >
                    Upload Video
                  </Button>
                }
              />
            ) : (
              <div className="space-y-3">
                {recentProjects.map((project) => (
                  <Card key={project.id} padded hover borderColor="slate-700">
                    <div className="flex items-center justify-between">
                      <div className="flex-1">
                        <h3 className="font-semibold text-slate-100">{project.name}</h3>
                        <p className="text-sm text-slate-400 truncate">
                          {project.description || "No description"}
                        </p>
                        <div className="flex items-center gap-3 mt-3 text-xs text-slate-500">
                          <span className="flex items-center gap-1">
                            <ClipboardList className="w-3 h-3" />
                            {project.video_count} videos
                          </span>
                          <span className="flex items-center gap-1">
                            <Play className="w-3 h-3" />
                            {project.clip_count} clips
                          </span>
                          <span className="flex items-center gap-1">
                            <Video className="w-3 h-3" />
                            {Math.round(project.total_duration / 60)}m
                          </span>
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <StatusBadge status={project.status} />
                        <button
                          onClick={() => goToClipFinder(project.id)}
                          className="ml-2 p-2 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-400 hover:text-white transition-colors"
                          title="View clips"
                        >
                          <ChevronRight className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  </Card>
                ))}
              </div>
            )}
          </div>

          {/* Right: Quick Actions */}
          <div className="lg:col-span-1">
            <Card>
              <CardHeader>
                <CardTitle>Quick Actions</CardTitle>
                <CardDescription>
                  Create and manage your video clips
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="space-y-3">
                  <Button
                    leftIcon={<Upload className="w-4 h-4" />}
                    onClick={() => navigate("/upload")}
                    variant="primary"
                    className="w-full"
                  >
                    Upload Video
                  </Button>
                  <Button
                    leftIcon={<Sparkles className="w-4 h-4" />}
                    onClick={() => navigate("/clip-finder")}
                    variant="outline"
                    className="w-full"
                  >
                    AI Clip Finder
                  </Button>
                  <Button
                    leftIcon={<Download className="w-4 h-4" />}
                    onClick={() => navigate("/export")}
                    variant="outline"
                    className="w-full"
                  >
                    View Exports
                  </Button>
                  <Button
                    leftIcon={<SettingsIcon className="w-4 h-4" />}
                    onClick={() => navigate("/settings")}
                    variant="outline"
                    className="w-full"
                  >
                    Settings
                  </Button>
                </div>
              </CardContent>
            </Card>

            {/* How it works */}
            <Card>
              <CardHeader>
                <CardTitle>How it works</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="space-y-4">
                  <div className="flex items-start gap-3">
                    <div className="w-6 h-6 rounded-lg bg-purple-600/20 text-purple-500 flex items-center justify-center shrink-0">
                      <span className="text-[10px] font-bold">1</span>
                    </div>
                    <div>
                      <h4 className="font-medium text-slate-100">Upload Video</h4>
                      <p className="text-xs text-slate-500 mt-1">
                        Upload your long-form video (MP4, MOV, MKV, WebM)
                      </p>
                    </div>
                  </div>
                  <div className="flex items-start gap-3">
                    <div className="w-6 h-6 rounded-lg bg-purple-600/20 text-purple-500 flex items-center justify-center shrink-0">
                      <span className="text-[10px] font-bold">2</span>
                    </div>
                    <div>
                      <h4 className="font-medium text-slate-100">AI Analysis</h4>
                      <p className="text-xs text-slate-500 mt-1">
                        AI transcribes and detects interesting moments
                      </p>
                    </div>
                  </div>
                  <div className="flex items-start gap-3">
                    <div className="w-6 h-6 rounded-lg bg-purple-600/20 text-purple-500 flex items-center justify-center shrink-0">
                      <span className="text-[10px] font-bold">3</span>
                    </div>
                    <div>
                      <h4 className="font-medium text-slate-100">Export</h4>
                      <p className="text-xs text-slate-500 mt-1">
                        Edit, add captions, and export vertical clips
                      </p>
                    </div>
                  </div>
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    </div>
  )
}