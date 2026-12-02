import React, {useState, useEffect, useRef} from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  Play,
  Pause,
  Download,
  Upload as UploadIcon,
  Edit2 as Edit,
  Settings as SettingsIcon,
  Sparkles,
  Eye,
  EyeOff,
  ChevronLeft,
  Maximize2 as Maximize,
  Minimize2 as Minimize,
  ArrowLeft,
  Crop,
  Hash,
  Trash2 as Trash,
  Send,
  Mic,
  Volume2 as Volume,
  Clock,
  CheckCircle2 as CheckCircle,
  AlertCircle,
  Loader2 as Loader,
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
  VideoPlayer,
} from "../components/ui"

interface Clip {
  id: string
  project_id: number
  start_time: number
  end_time: number
  duration: number
  title: string
  score: number
  status: string
  thumbnail_path?: string | null
  subtitle_path?: string | null
  export_path?: string | null
}

interface Project {
  id: number
  name: string
  status: string
  video: {
    filename: string
    duration: number
  } | null
}

export const ClipEditor = () => {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const projectId = parseInt(searchParams.get("project") || "0")
  const clipId = parseInt(searchParams.get("clip") || "0")

  const [clip, setClip] = useState<Clip | null>(null)
  const [project, setProject] = useState<Project | null>(null)
  const [videoUrl, setVideoUrl] = useState<string | null>(null)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [isPlaying, setIsPlaying] = useState(false)
  const [exportProgress, setExportProgress] = useState(0)
  const [isExporting, setIsExporting] = useState(false)
  const [aspectRatio, setAspectRatio] = useState<"9:16" | "16:9" | "1:1">("9:16")
  const [burnSubtitles, setBurnSubtitles] = useState(true)
  const [videoRef, setVideoRef] = useState<HTMLVideoElement | null>(null)

  useEffect(() => {
    let cancelled = false
    // Fetch clip data
    Promise.all([
      fetch(`/api/clips/${clipId}`, { credentials: "include" }).then((r) => r.json()),
      fetch(`/api/projects/${projectId}`, { credentials: "include" }).then((r) => r.json()),
    ])
      .then(([clipRes, projectRes]) => {
        if (!cancelled) {
          const clipData: any = clipRes.clips?.[0] || clipRes
          const projectData: any = projectRes
          setClip({
            id: clipData.id,
            project_id: clipData.project_id,
            start_time: clipData.start_time,
            end_time: clipData.end_time,
            duration: clipData.duration,
            title: clipData.title || "",
            score: clipData.score || 0,
            status: clipData.status,
            thumbnail_path: clipData.thumbnail_path,
            subtitle_path: clipData.subtitle_path,
            export_path: clipData.export_path,
          })
          setProject({
            id: projectData.id,
            name: projectData.name,
            status: projectData.status,
            video: projectData.video,
          })
          setVideoUrl(projectData.video?.filename || "")
        }
      })
      .catch((err) => console.error("Failed to load clip:", err))
    return () => { cancelled = true }
  }, [projectId, clipId])

  const handleTimeUpdate = (time: number) => {
    setCurrentTime(time)
  }

  const handleDurationChange = (dur: number) => {
    setDuration(dur)
  }

  const handlePlayPause = () => {
    setIsPlaying((prev) => !prev)
    if (videoRef.current) {
      if (prev) videoRef.current.pause()
      else videoRef.current.play()
    }
  }

  const handleSeek = (time: number) => {
    setCurrentTime(time)
    if (videoRef.current && duration) {
      videoRef.current.currentTime = time
    }
  }

  const handleExport = async () => {
    setIsExporting(true)
    setExportProgress(0)

    try {
      const response = await fetch(`/api/clips/${clipId}/export`, {
        method: "POST",
        credentials: "include",
      })

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}))
        throw new Error(errorData.detail || "Export failed")
      }

      const result = await response.json()
      setExportProgress(0)

      if (response.ok && result.export_id) {
        const checkExport = async () => {
          const statusRes = await fetch(`/api/exports/${result.export_id}/status`, {
            credentials: "include",
          })
          const statusData = await statusRes.json()

          setExportProgress(statusData.progress || 0)

          if (statusData.status === "completed") {
            setIsExporting(false)
          } else if (statusData.status === "failed") {
            setIsExporting(false)
          } else {
            setTimeout(checkExport, 2000)
          }
        }
        checkExport(result.export_id)
      } else {
        setIsExporting(false)
      }
    } catch (err) {
      console.error("Export error:", err)
      setIsExporting(false)
    }
  }

  const handleTimeChange = (field: "start_time" | "end_time", value: number) => {
    setClip((prev) => ({ ...prev, [field]: value }))
  }

  if (!clip || !project) {
    return (
      <div className="min-h-screen bg-[#0f172a] text-slate-50">
        <div className="flex items-center justify-center h-full">
          <div className="flex flex-col items-center gap-4">
            <Skeleton className="w-24 h-24 rounded-full" />
            <h2 className="text-xl font-bold text-slate-50">Loading Clip Editor...</h2>
            <p className="text-sm text-slate-400">Preparing your clip for editing</p>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-[#0f172a] text-slate-50">
      <div className="pb-8">
        {/* Header */}
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-8">
          <div className="flex-1">
            <h1 className="text-3xl font-bold text-slate-50 tracking-tight">Clip Editor</h1>
            <p className="text-slate-400 mt-1">
              {project.name} &bull; {clip.duration}s &bull; {clip.score ? `Score: ${clip.score}/100` : ""}
            </p>
          </div>
          <div className="flex items-end gap-3">
            <Button
              leftIcon={<ArrowLeft className="w-4 h-4" />}
              onClick={() => navigate("/clip-finder")}
              variant="outline"
            >
              Back to Clip Finder
            </Button>
            <Button
              leftIcon={<Download className="w-4 h-4" />}
              onClick={handleExport}
              disabled={isExporting}
              variant="primary"
              className="w-auto"
            >
              {isExporting ? "Exporting..." : "Export Clip"}
            </Button>
          </div>
        </div>

        <div className="max-w-[1400px] mx-auto px-6">
          {/* Video Preview */}
          <Card>
            <CardHeader>
              <CardTitle>Video Preview</CardTitle>
              <CardDescription>
                Preview and adjust your clip boundaries
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="relative aspect-video bg-slate-900 rounded-xl overflow-hidden flex items-center justify-center">
                {videoUrl ? (
                  <VideoPlayer
                    src={`/api/clips/${clip.id}/preview`}
                    currentTime={currentTime}
                    duration={duration}
                    isPlaying={isPlaying}
                    onTimeUpdate={handleTimeUpdate}
                    onDurationChange={handleDurationChange}
                    onPlayPause={handlePlayPause}
                    onSeek={handleSeek}
                  />
                ) : (
                  <div className="flex flex-col items-center justify-center h-full text-slate-500">
                    <Video className="w-12 h-12 mb-3" />
                    <p className="text-sm">Video preview not available</p>
                  </div>
                )}
              </div>
              <div className="mt-4 flex items-center gap-4">
                <div className="flex-1">
                  <label className="text-xs text-slate-400 mb-1 block">Start Time</label>
                  <input
                    type="number"
                    value={clip.start_time}
                    step="0.1"
                    onChange={(e) => handleTimeChange("start_time", parseFloat(e.target.value))}
                    className="w-full bg-slate-800 border border-slate-600 rounded px-3 py-2 text-slate-100 text-sm focus:ring-2 focus:ring-purple-500 outline-none"
                  />
                </div>
                <div className="flex-1">
                  <label className="text-xs text-slate-400 mb-1 block">End Time</label>
                  <input
                    type="number"
                    value={clip.end_time}
                    step="0.1"
                    onChange={(e) => handleTimeChange("end_time", parseFloat(e.target.value))}
                    className="w-full bg-slate-800 border border-slate-600 rounded px-3 py-2 text-slate-100 text-sm focus:ring-2 focus:ring-purple-500 outline-none"
                  />
                </div>
                <div className="flex-1">
                  <label className="text-xs text-slate-400 mb-1 block">Duration</label>
                  <input
                    type="number"
                    value={clip.duration}
                    step="0.1"
                    readOnly
                    className="w-full bg-slate-700 border border-slate-600 rounded px-3 py-2 text-slate-400 text-sm"
                  />
                </div>
              </div>
            </CardContent>
          </Card>

          {/* Settings Panel */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="lg:col-span-2">
              {/* Aspect Ratio */}
              <Card>
                <CardHeader>
                  <CardTitle>Aspect Ratio</CardTitle>
                  <CardDescription>
                    Choose the output format for your clip
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <div className="grid grid-cols-2 gap-3">
                    {[ { label: "9:16", value: "9:16" as const, labelText: "Vertical" },
                      { label: "16:9", value: "16:9" as const, labelText: "Landscape" },
                      { label: "1:1", value: "1:1" as const, labelText: "Square" },
                    ].map((ratio) => (
                      <button
                        key={ratio.value}
                        onClick={() => setAspectRatio(ratio.value)}
                        className={`flex flex-col items-center gap-2 p-3 rounded-lg border transition-all duration-200 ${
                          aspectRatio === ratio.value
                            ? "bg-purple-600/20 text-white border-purple-500"
                            : "bg-slate-800 text-slate-300 border-slate-700 hover:border-slate-600 hover:text-white"
                        }`}
                      >
                        <div className="w-12 h-12 rounded-md bg-slate-900 border border-slate-700 flex items-center justify-center mb-2">
                          {ratio.value === "9:16" ? (
                            <div className="w-6 h-9 bg-slate-700 rounded-sm border border-slate-600" />
                          ) : ratio.value === "16:9" ? (
                            <div className="w-9 h-6 bg-slate-700 rounded-sm border border-slate-600" />
                          ) : (
                            <div className="w-7 h-7 bg-slate-700 rounded border border-slate-600" />
                          )}
                        </div>
                        <span className="text-sm font-medium">{ratio.label}</span>
                        <span className="text-[10px] text-slate-500">{ratio.labelText}</span>
                      </button>
                    ))}
                  </div>
                </CardContent>
              </Card>

              {/* Caption Settings */}
              <Card>
                <CardHeader>
                  <CardTitle>Subtitles</CardTitle>
                  <CardDescription>
                    Add and customize captions for your clip
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <div className="space-y-4">
                    <Toggle
                      label="Burn Captions Into Video"
                      description="Permanently burn captions into the exported video"
                    />
                    <div className="pt-4 border-t border-slate-700">
                      <label className="block text-sm font-medium text-slate-300 mb-1">
                        Caption Font Size
                      </label>
                      <div className="flex gap-2">
                        {[16, 20, 24, 28, 32].map((size) => (
                          <button
                            key={size}
                            onClick={() => {}}
                            className={`w-8 h-8 rounded-lg text-sm font-medium ${
                              size === 24
                                ? "bg-purple-600 text-white"
                                : "bg-slate-800 text-slate-400 hover:text-white"
                            }`}
                          >
                            {size}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                </CardContent>
              </Card>
            </div>

            <div className="lg:col-span-1">
              {/* Export Card */}
              <Card>
                <CardHeader>
                  <CardTitle>Export</CardTitle>
                  <CardDescription>
                    Render your clip as a shareable MP4
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <div className="space-y-4">
                    <Button
                      leftIcon={<Download className="w-4 h-4" />}
                      onClick={handleExport}
                      disabled={isExporting}
                      variant="primary"
                      className="w-full py-3"
                    >
                      {isExporting ? <Loader className="w-4 h-4 mr-2 animate-spin" /> : null} {isExporting ? "Exporting..." : "Export MP4"}
                    </Button>
                    {isExporting && (
                      <div className="space-y-2">
                        <ProgressBar value={exportProgress} color="purple-600" />
                        <p className="text-xs text-slate-400 text-center">
                          Rendering your clip...
                        </p>
                      </div>
                    )}
                    {!isExporting && clip.export_path && (
                      <div className="flex items-center justify-between p-3 rounded-lg bg-slate-800 border border-slate-600">
                        <div>
                          <p className="text-sm text-slate-100">Export Complete</p>
                          <p className="text-xs text-slate-400">Ready to download</p>
                        </div>
                        <Button
                          leftIcon={<Download className="w-3 h-3" />}
                          onClick={() => {
                            const link = document.createElement("a")
                            link.href = clip.export_path!
                            link.download = "clip.mp4"
                            document.body.appendChild(link)
                            link.click()
                            document.body.removeChild(link)
                          }}
                          variant="outline"
                          className="text-sm px-3 py-1.5"
                        >
                          Download MP4
                        </Button>
                      </div>
                    )}
                  </div>
                </CardContent>
              </Card>

              {/* Clip Info */}
              <Card>
                <CardHeader>
                  <CardTitle>Clip Information</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-slate-400">Score</span>
                      <span className="text-sm font-medium text-slate-100">{clip.score}/100</span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-slate-400">Duration</span>
                      <span className="text-sm font-medium text-slate-100">{clip.duration}s</span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-slate-400">Range</span>
                      <span className="text-sm font-medium text-slate-100">
                        {formatTime(clip.start_time)} - {formatTime(clip.end_time)}
                      </span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-slate-400">Status</span>
                      <StatusBadge status={clip.status} />
                    </div>
                  </div>
                </CardContent>
              </Card>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

const formatTime = (seconds: number) => {
  const min = Math.floor(seconds / 60)
  const sec = Math.floor(seconds % 60)
  return `${min}:${sec < 10 ? "0" : ""}${sec}`
}