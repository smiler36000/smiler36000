import React, {useEffect, useState} from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  Download,
  Trash2 as Trash,
  Play,
  Video,
  File,
  Clock,
  AlertCircle,
  CheckCircle2 as CheckCircle,
  Sparkles,
  ArrowLeft,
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

interface Clip {
  id: number
  title: string
  export_path: string | null
  status: string
  duration: number | null
  start_time: number | null
  end_time: number | null
}

export const Export = () => {
  const navigate = useNavigate()
  const [completedClips, setCompletedClips] = useState<Clip[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    const loadExports = async () => {
      try {
        const res = await fetch("/api/clips", { credentials: "include" })
        if (!res.ok) throw new Error(`HTTP error! status: ${res.status}`)
        const contentType = res.headers.get("content-type")
        if (!contentType || !contentType.includes("application/json")) {
          throw new Error(`Expected JSON response but got: ${contentType || "no content-type"}`)
        }
        const data: any = await res.json()
        const clips: Clip[] = (data.clips || []).filter(
          (c: any) => c.export_path && c.status === "completed"
        )
        if (!cancelled) {
          setCompletedClips(clips)
          setLoading(false)
        }
      } catch (err) {
        if (!cancelled) {
          console.error("Failed to fetch clips:", err)
          setError(err.message || "Failed to load exports")
          setLoading(false)
        }
      }
    }
    loadExports()
    return () => { cancelled = true }
  }, [])

  const formatTime = (seconds: number | null) => {
    if (!seconds) return "0:00"
    const min = Math.floor(seconds / 60)
    const sec = Math.floor(seconds % 60)
    return `${min}:${sec < 10 ? "0" : ""}${sec}`
  }

  const downloadClip = (exportPath: string) => {
    const link = document.createElement("a")
    link.href = exportPath
    link.download = "clip.mp4"
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }

  const deleteClip = async (id: number, e: React.MouseEvent) => {
    e.stopPropagation()
    if (!confirm("Are you sure you want to delete this clip?")) return
    try {
      const res = await fetch(`/api/clips/${id}`, {
        method: "DELETE",
        credentials: "include",
      })
      if (res.ok) {
        setCompletedClips((prev) => prev.filter((c) => c.id !== id))
      }
    } catch (err) {
      console.error("Delete failed:", err)
    }
  }

  return (
    <div className="min-h-screen bg-[#0f172a] text-slate-50">
      <div className="pb-8">
        {/* Header */}
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-8">
          <div className="flex-1">
            <h1 className="text-3xl font-bold text-slate-50 tracking-tight">Export</h1>
            <p className="text-slate-400 mt-1">
              Manage and download your exported clips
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

        {error && (
          <Card className="mb-6" borderColor="red-500">
            <CardContent className="p-4">
              <div className="flex items-center gap-3">
                <AlertCircle className="w-5 h-5 text-red-400" />
                <div>
                  <p className="text-sm font-medium text-slate-100">Failed to load clips</p>
                  <p className="text-xs text-slate-400">{error}</p>
                </div>
              </div>
              <button
                onClick={() => window.location.reload()}
                className="mt-3 text-xs text-purple-400 hover:text-purple-300 underline"
              >
                Retry
              </button>
            </CardContent>
          </Card>
        )}

        {/* Export Section */}
        <Card>
          <CardHeader>
            <CardTitle>Export Settings</CardTitle>
            <CardDescription>
              Render your clips as shareable MP4 files
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
              <div className="space-y-3">
                <h3 className="text-sm font-medium text-slate-300 mb-2">Output Format</h3>
                <div className="flex gap-2">
                  <button className="flex-1 px-4 py-2 rounded-lg bg-purple-600 text-white font-medium text-sm">
                    MP4 (H.264 + AAC)
                  </button>
                  <button className="flex-1 px-4 py-2 rounded-lg bg-slate-700 text-slate-300 border border-slate-600 font-medium text-sm">
                    MOV
                  </button>
                </div>
              </div>
              <div className="space-y-3">
                <h3 className="text-sm font-medium text-slate-300 mb-2">Resolution</h3>
                <div className="flex gap-2">
                  <button className="flex-1 px-4 py-2 rounded-lg bg-purple-600 text-white font-medium text-sm">
                    1080x1920 (9:16)
                  </button>
                  <button className="flex-1 px-4 py-2 rounded-lg bg-slate-700 text-slate-300 border border-slate-600 font-medium text-sm">
                    1920x1080 (16:9)
                  </button>
                </div>
              </div>
              <div className="space-y-3">
                <h3 className="text-sm font-medium text-slate-300 mb-2">Quality</h3>
                <div className="flex gap-2">
                  <button className="flex-1 px-4 py-2 rounded-lg bg-purple-600 text-white font-medium text-sm">
                    High
                  </button>
                  <button className="flex-1 px-4 py-2 rounded-lg bg-slate-700 text-slate-300 border border-slate-600 font-medium text-sm">
                    Medium
                  </button>
                </div>
              </div>
            </div>

            <div className="col-span-full mt-6 pt-6 border-t border-slate-700">
              <Button
                leftIcon={<Sparkles className="w-4 h-4" />}
                variant="outline"
                className="w-full"
              >
                Export Selected Clip
              </Button>
            </div>
          </CardContent>
        </Card>

        {/* Completed Clips */}
        <Card>
          <CardHeader>
            <CardTitle>Completed Clips</CardTitle>
            <CardDescription>
              Download your exported short-form videos
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading ? (
              <div className="space-y-3 py-4">
                {Array.from({ length: 3 }).map((_, i) => (
                  <Card key={i} padded>
                    <div className="flex items-center gap-3">
                      <Skeleton className="w-12 h-12 rounded-full shrink-0" />
                      <div className="flex-1">
                        <SkeletonText lines={2} />
                      </div>
                    </div>
                  </Card>
                ))}
              </div>
            ) : completedClips.length === 0 ? (
              <EmptyState
                icon={<Download className="w-8 h-8" />}
                title="No completed clips yet"
                description="Export your first clip to start building your short-form video library"
                action={
                  <Button leftIcon={<Video className="w-4 h-4" />} onClick={() => navigate("/clip-finder")}>
                    Create a Clip
                  </Button>
                }
              />
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                {completedClips.map((clip) => (
                  <Card key={clip.id} padded hover borderColor="slate-700">
                    <div className="flex items-center justify-between p-4">
                      <div className="flex-1">
                        <h3 className="font-semibold text-slate-100 truncate">
                          {clip.title || "Untitled Clip"}
                        </h3>
                        <p className="text-sm text-slate-400 mt-1">
                          {formatTime(clip.duration)} &bull;
                          <StatusBadge status={clip.status} />
                        </p>
                      </div>
                      <div className="flex flex-col items-end gap-2">
                        <button
                          onClick={() => downloadClip(clip.export_path!)}
                          className="text-sm font-medium text-cyan-400 hover:text-cyan-300 underline"
                        >
                          Download MP4
                        </button>
                        <button
                          onClick={(e) => deleteClip(clip.id, e)}
                          className="text-xs text-slate-500 hover:text-red-400"
                        >
                          Delete
                        </button>
                      </div>
                    </div>
                  </Card>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}