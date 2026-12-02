import React, {useEffect, useState} from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  Sparkles,
  Play,
  Download,
  Edit2 as Edit,
  Trash2 as Trash,
  Video,
  Clock,
  AlertCircle,
  CheckCircle2 as CheckCircle,
  Scissors,
  Crop,
  Hash,
  BarChart3 as BarChart,
  Star,
  ThumbsUp,
  ThumbsDown,
  ChevronRight,
  ArrowLeft,
  Upload as UploadIcon,
} from "lucide-react"
import {
  Button,
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  SectionTitle,
  EmptyState,
  Skeleton,
  SkeletonText,
  ProgressBar,
  StatusBadge,
} from "../components/ui"

interface Project {
  id: number
  name: string
  status: string
}

interface ClipCandidate {
  id: string
  start_time: number
  end_time: number
  duration: number
  text: string
  score: number
  breakdown: {
    duration: number
    hooks: number
    questions: number
    excitement: number
    surprise: number
    storytelling: number
    reactions: number
    emotional: number
    completeness: number
    ending: number
  }
}

export const ClipFinder = () => {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [projects, setProjects] = useState<Project[]>([])
  const [currentProject, setCurrentProject] = useState<{
    id: number
    name: string
    video: { filename: string; duration: number } | null
    transcript: any
    clips: ClipCandidate[]
    status: "idle" | "transcribing" | "analysing" | "clipping" | "exporting" | "completed" | "failed"
    progress: number
    message?: string
  } | null>(null)
  const [selectedClip, setSelectedClip] = useState<ClipCandidate | null>(null)

  const initialProjectId = searchParams.get("project")
  const [activeTab, setActiveTab] = useState("discover")

  useEffect(() => {
    let cancelled = false
    fetch("/api/projects", { credentials: "include" })
      .then((res) => res.json())
      .then((data: Project[]) => {
        if (!cancelled) setProjects(data)
      })
      .catch((err) => console.error("Failed to fetch projects:", err))
    return () => { cancelled = true }
  }, [])

  // Auto-select project if passed via URL
  useEffect(() => {
    if (initialProjectId && !currentProject) {
      const project = projects.find((p) => p.id === parseInt(initialProjectId))
      if (project) {
        setCurrentProject({
          id: project.id,
          name: project.name,
          video: { filename: "", duration: 0 },
          transcript: null,
          clips: [],
          status: "idle",
          progress: 0,
        })
      }
    }
  }, [initialProjectId, currentProject, projects])

  const startAnalysis = async (projectId: number) => {
    setCurrentProject((prev) => ({
      ...prev,
      id: projectId,
      status: "transcribing",
      progress: 0,
    }))

    try {
      const transResponse = await fetch(`/api/process/${projectId}`, {
        method: "POST",
        credentials: "include",
      })

      if (!transResponse.ok) {
        const errorData = await transResponse.json().catch(() => ({}))
        throw new Error(errorData.detail || "Transcription failed")
      }

      const data = await transResponse.json()
      if (data.job_id) {
        const checkStatus = async (jobId: number) => {
          const statusRes = await fetch(`/api/process/${jobId}/status`, {
            credentials: "include",
          })
          const statusData = await statusRes.json()

          setCurrentProject((prev) => ({
            ...prev!,
            status: statusData.status as any,
            progress: statusData.progress || 0,
            message: statusData.message,
          }))

          if (statusData.status === "completed") {
            const clipsRes = await fetch(`/api/clips/${projectId}`, {
              credentials: "include",
            })
            const clipsData = await clipsRes.json()
            setCurrentProject((prev) => ({
              ...prev!,
              status: "completed",
              clips: clipsData.clips || [],
            }))
          } else if (statusData.status === "failed") {
            setCurrentProject((prev) => ({
              ...prev!,
              status: "failed",
              message: statusData.message,
            }))
          } else {
            setTimeout(() => checkStatus(jobId), 2000)
          }
        }
        checkStatus(data.job_id)
      }
    } catch (err) {
      console.error("Analysis error:", err)
      setCurrentProject((prev) => ({
        ...prev!,
        status: "failed",
        message: err.message || "Analysis failed",
      }))
    }
  }

  const approveClip = (clipId: string) => {
    setCurrentProject((prev) => ({
      ...prev!,
      clips: prev!.clips.map((c) =>
        c.id === clipId ? { ...c, status: "approved" as const } : c
      ),
    }))
  }

  const rejectClip = (clipId: string) => {
    setCurrentProject((prev) => ({
      ...prev!,
      clips: prev!.clips.map((c) =>
        c.id === clipId ? { ...c, status: "rejected" as const } : c
      ),
    }))
  }

  const formatTime = (seconds: number) => {
    const min = Math.floor(seconds / 60)
    const sec = Math.floor(seconds % 60)
    return `${min}:${sec < 10 ? "0" : ""}${sec}`
  }

  return (
    <div className="min-h-screen bg-[#0f172a] text-slate-50">
      {!currentProject ? (
        <>
        <div className="pb-8">
          <h1 className="text-3xl font-bold text-slate-50 tracking-tight">AI Clip Finder</h1>
          <p className="text-slate-400 mt-1">
            Automatically discover interesting moments in your videos
          </p>
        </div>

        <div className="max-w-[1400px] mx-auto px-6">
          {projects.length === 0 && (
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
          )}

          {projects.length > 0 && (
            <>
            <SectionTitle title="Select a Project" subtitle="Choose a video to analyze" />
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {projects.map((proj) => (
                <Card key={proj.id} padded hover borderColor="slate-700">
                  <div className="flex items-center justify-between p-4">
                    <div>
                      <h3 className="font-semibold text-slate-100">{proj.name}</h3>
                      <StatusBadge status={proj.status} />
                    </div>
                    <button
                      onClick={() => startAnalysis(proj.id)}
                      className="ml-2 p-2 rounded-lg bg-slate-700 hover:bg-slate-600 text-slate-400 hover:text-white transition-colors"
                      title="Start analysis"
                    >
                      <Sparkles className="w-4 h-4" />
                    </button>
                  </div>
                </Card>
              ))}
            </div>
            </>
          )}
        </div>
        </>
      ) : (
        <div className="pb-8">
          <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-8">
            <div className="flex-1">
              <h1 className="text-3xl font-bold text-slate-50 tracking-tight">{currentProject.name}</h1>
              <p className="text-slate-400 mt-1">
                {currentProject.video?.filename || "No video"} &bull;
                {currentProject.video?.duration ? Math.round(currentProject.video.duration / 60) + "m" : ""}
              </p>
            </div>
            <div className="flex items-end gap-3">
              <Button
                leftIcon={<ArrowLeft className="w-4 h-4" />}
                onClick={() => navigate("/")}
                variant="outline"
              >
                Back to Dashboard
              </Button>
            </div>
          </div>

          <div className="max-w-[1400px] mx-auto px-6">
            <Card>
              <CardContent className="p-6">
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div>
                    <h2 className="text-xl font-bold text-slate-100">{currentProject.name}</h2>
                    <p className="text-sm text-slate-400">
                      {currentProject.video?.filename || "No video"} &bull;
                      {currentProject.video?.duration ? Math.round(currentProject.video.duration / 60) + "m" : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <StatusBadge status={currentProject.status} />
                    {currentProject.progress > 0 && (
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium text-slate-300">
                          {Math.round(currentProject.progress)}%
                        </span>
                        <div className="w-32 h-2 bg-slate-700 rounded-full overflow-hidden">
                          <div className="h-full bg-purple-600 rounded-full transition-all duration-300" style={{ width: `${currentProject.progress}%` }} />
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>

            <div className="mt-6">
              <div className="flex bg-slate-800/50 rounded-lg p-1 border border-slate-700">
                {[ { id: "discover", label: "Discover Clips", icon: <Sparkles className="w-4 h-4" /> },
                  { id: "editor", label: "Clip Editor", icon: <Crop className="w-4 h-4" /> },
                  { id: "subtitles", label: "Captions", icon: <Hash className="w-4 h-4" /> },
                ].map((item) => (
                  <button
                    key={item.id}
                    onClick={() => setActiveTab(item.id)}
                    className={`flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium transition-all ${
                      activeTab === item.id
                        ? "bg-purple-600 text-white shadow-sm"
                        : "text-slate-400 hover:text-slate-200 hover:bg-slate-700/50"
                    }`}
                  >
                    {item.icon}
                    {item.label}
                  </button>
                ))}
              </div>
            </div>

            {activeTab === "discover" && (
              <div className="mt-6">
                {currentProject.status === "transcribing" || currentProject.status === "analysing" || currentProject.status === "clipping" || currentProject.status === "exporting" ? (
                  <div className="bg-slate-800 rounded-xl p-6 border border-slate-700">
                    <div className="flex items-center gap-3 mb-4">
                      <Sparkles className="w-5 h-5 text-purple-500 animate-pulse" />
                      <h3 className="font-medium text-slate-100">AI Analysis in Progress</h3>
                    </div>
                    <ProgressBar value={currentProject.progress} color="purple-600" />
                    <p className="text-sm text-slate-400 mt-2">
                      {currentProject.status === "transcribing" ? "Transcribing speech..." :
                       currentProject.status === "analysing" ? "AI analyzing clips..." :
                       currentProject.status === "clipping" ? "Generating clips..." :
                       currentProject.status === "exporting" ? "Exporting clips..." : "Processing..."}
                    </p>
                  </div>
                ) : currentProject.status === "failed" ? (
                  <Card borderColor="red-500">
                    <CardContent className="p-6">
                      <div className="flex items-center gap-3">
                        <AlertCircle className="w-5 h-5 text-red-400" />
                        <div>
                          <h3 className="font-medium text-slate-100">Analysis Failed</h3>
                          <p className="text-sm text-slate-400 mt-1">{currentProject.message || "An error occurred during analysis"}</p>
                        </div>
                      </div>
                      <Button onClick={() => startAnalysis(currentProject.id)} variant="outline" className="mt-4">
                        Try Again
                      </Button>
                    </CardContent>
                  </Card>
                ) : currentProject.clips.length > 0 ? (
                  <>
                    <SectionTitle title="Recommended Clips" subtitle={`${currentProject.clips.length} interesting moments detected`} />
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
                      {currentProject.clips.map((clip) => {
                        const isSelected = selectedClip?.id === clip.id
                        return (
                          <Card
                            key={clip.id}
                            padded={false}
                            hover
                            borderColor={isSelected ? "purple-500" : "slate-700"}
                            className={`group ${isSelected ? "border-purple-500/50 shadow-lg shadow-purple-900/10" : ""}`}
                          >
                            <CardContent className="p-5">
                              <div className="flex items-start justify-between mb-3">
                                <div>
                                  <h3 className="font-medium text-slate-100 line-clamp-1">
                                    {clip.title || `Clip ${formatTime(clip.start_time)} - ${formatTime(clip.end_time)}`}
                                  </h3>
                                  <div className="flex items-center gap-2 mt-1">
                                    <Badge variant={clip.score > 70 ? "success" : clip.score > 40 ? "warning" : "default"}>
                                      {Math.round(clip.score)}/100
                                    </Badge>
                                    <span className="text-xs text-slate-500">{formatTime(clip.duration)}</span>
                                  </div>
                                </div>
                                <button
                                  onClick={() => setSelectedClip(clip)}
                                  className="w-8 h-8 rounded-lg bg-slate-700 hover:bg-slate-600 flex items-center justify-center text-slate-300 hover:text-white transition-colors"
                                >
                                  <ChevronRight className="w-4 h-4" />
                                </button>
                              </div>
                              <p className="text-xs text-slate-400 line-clamp-3 mb-4">
                                {clip.text.substring(0, 150)}{clip.text.length > 150 ? "..." : ""}
                              </p>
                              <div className="flex justify-between items-center">
                                <div className="flex items-center gap-1 text-xs text-slate-500">
                                  <span>{formatTime(clip.start_time)}</span>
                                  <span className="text-slate-600">-</span>
                                  <span>{formatTime(clip.end_time)}</span>
                                </div>
                                <div className="flex items-center gap-2">
                                  <button
                                    onClick={() => approveClip(clip.id)}
                                    className="p-2 rounded-lg bg-emerald-900/20 text-emerald-400 border border-emerald-500/20 hover:bg-emerald-500 hover:text-white transition-colors"
                                    title="Approve"
                                  >
                                    <ThumbsUp className="w-4 h-4" />
                                  </button>
                                  <button
                                    onClick={() => rejectClip(clip.id)}
                                    className="p-2 rounded-lg bg-red-900/20 text-red-400 border border-red-500/20 hover:bg-red-500 hover:text-white transition-colors"
                                    title="Reject"
                                  >
                                    <ThumbsDown className="w-4 h-4" />
                                  </button>
                                  <button
                                    onClick={() => navigate(`/clip-editor?project=${currentProject.id}&clip=${clip.id}`)}
                                    className="p-2 rounded-lg bg-slate-700 text-slate-400 hover:bg-slate-600 hover:text-white transition-colors"
                                    title="Edit Clip"
                                  >
                                    <Edit className="w-4 h-4" />
                                  </button>
                                </div>
                              </div>
                            </CardContent>
                          </Card>
                        )
                      })}
                    </div>
                  </>
                ) : (
                  <EmptyState
                    icon={<Sparkles className="w-8 h-8" />}
                    title="No clips detected yet"
                    description="Start AI analysis to discover interesting moments in your video"
                    action={
                      <Button leftIcon={<Sparkles className="w-4 h-4" />} onClick={() => startAnalysis(currentProject.id)}>
                        Start Analysis
                      </Button>
                    }
                  />
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}