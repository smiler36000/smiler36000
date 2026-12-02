import React, {useState, useEffect} from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  Upload as UploadIcon,
  File,
  ChevronRight,
  Play,
  Eye,
  Clock,
  AlertCircle,
  CheckCircle2 as CheckCircle,
  Scissors,
  Trash2 as Trash,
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

interface ProjectOption {
  id: number
  name: string
  status: string
}

export const Upload = () => {
  const navigate = useNavigate()
  const fileInputRef = React.createRef<HTMLInputElement>()
  const [files, setFiles] = useState<File[]>([])
  const [progress, setProgress] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [projectId, setProjectId] = useState<number | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [projects, setProjects] = useState<ProjectOption[]>([])

  useEffect(() => {
    fetch("/api/projects", { credentials: "include" })
      .then((res) => res.json())
      .then((data: ProjectOption[]) => setProjects(data))
      .catch((err) => console.error("Failed to load projects:", err))
  }, [])

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(e.target.files || [])
    setFiles(selected)
    setUploadError(null)
  }

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault()
  }

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    const dropped = Array.from(e.dataTransfer.files || []).filter((f) =>
      f.type.startsWith("video/")
    )
    if (dropped.length > 0) {
      setFiles(dropped)
      setUploadError(null)
    }
  }

  const handleUpload = async () => {
    if (files.length === 0) return
    setUploading(true)
    setProgress(0)
    setUploadError(null)

    try {
      const formData = new FormData()
      formData.append("file", files[0])
      if (projectId) {
        formData.append("project_id", projectId.toString())
      }

      const response = await fetch("/api/upload", {
        method: "POST",
        body: formData,
        credentials: "include",
      })

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}))
        throw new Error(errorData.detail || "Upload failed")
      }

      const result = await response.json()
      setUploading(false)

      if (response.ok && result.project_id) {
        navigate(`/clip-finder?project=${result.project_id}`)
      } else {
        navigate("/clip-finder")
      }
    } catch (err) {
      console.error("Upload error:", err)
      setUploadError(err.message || "Upload failed")
      setUploading(false)
    }
  }

  const cancelUpload = () => {
    setFiles([])
    setProgress(0)
    setUploading(false)
    setUploadError(null)
  }

  const formatBytes = (bytes: number): string => {
    if (bytes === 0) return "0 Bytes"
    const k = 1024
    const sizes = ["Bytes", "KB", "MB", "GB"]
    const i = Math.floor(Math.log(bytes) / Math.log(k))
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`
  }

  return (
    <div className="min-h-screen bg-[#0f172a] text-slate-50">
      <div className="pb-8">
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-8">
          <div className="flex-1">
            <h1 className="text-3xl font-bold text-slate-50 tracking-tight">Upload Video</h1>
            <p className="text-slate-400 mt-1">
              Upload long-form videos to automatically discover shareable clips
            </p>
          </div>
          <div className="flex items-end gap-3">
            <Button
              leftIcon={<ChevronRight className="w-4 h-4 rotate-180" />}
              onClick={() => navigate("/")}
              variant="outline"
            >
              Back to Dashboard
            </Button>
          </div>
        </div>

        {uploadError && (
          <Card className="mb-6" borderColor="red-500">
            <CardContent className="p-4">
              <div className="flex items-center gap-3">
                <AlertCircle className="w-5 h-5 text-red-400" />
                <div>
                  <p className="text-sm font-medium text-slate-100">Upload failed</p>
                  <p className="text-xs text-slate-400">{uploadError}</p>
                </div>
              </div>
              <button
                onClick={cancelUpload}
                className="mt-3 text-xs text-purple-400 hover:text-purple-300 underline"
              >
                Try again
              </button>
            </CardContent>
          </Card>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Upload Zone */}
          <div className="lg:col-span-2">
            <Card>
              <CardHeader>
                <CardTitle>Select Video</CardTitle>
                <CardDescription>
                  Drag and drop or click to select a video file
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div
                  onDragOver={handleDragOver}
                  onDrop={handleDrop}
                  onClick={() => fileInputRef.current?.click()}
                  className="border-2 border-dashed border-slate-600 rounded-2xl p-8 text-center cursor-pointer hover:bg-slate-800/50 hover:border-purple-500/50 transition-colors relative"
                >
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="video/mp4,video/mov,video/x-mkv,video/webm"
                    className="hidden"
                    onChange={handleFileSelect}
                  />
                  <div className="flex flex-col items-center gap-3">
                    <div className="w-16 h-16 rounded-full bg-slate-800 border border-slate-600 flex items-center justify-center">
                      <UploadIcon className="w-8 h-8 text-purple-500" />
                    </div>
                    <h3 className="text-lg font-semibold text-slate-100">Upload a video file</h3>
                    <p className="text-sm text-slate-400">
                      Supports MP4, MOV, MKV, WebM (up to 2GB)
                    </p>
                  </div>
                </div>

                {files.length > 0 && (
                  <div className="mt-6 p-4 bg-slate-800/50 rounded-xl border border-slate-700">
                    <div className="flex items-start gap-3">
                      <File className="w-5 h-5 text-purple-400 mt-0.5" />
                      <div className="flex-1">
                        <p className="text-sm font-medium text-slate-100 truncate">
                          {files[0].name}
                        </p>
                        <p className="text-xs text-slate-400">
                          {formatBytes(files[0].size)}
                        </p>
                      </div>
                      <button
                        onClick={() => setFiles([])}
                        className="text-slate-500 hover:text-red-400"
                      >
                        <Trash className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                )}

                {uploading && (
                  <div className="mt-6">
                    <ProgressBar value={progress} color="purple-600" />
                    <div className="mt-3 flex items-center gap-2 text-xs text-slate-400">
                      <span>{uploading ? "Uploading..." : "Processing..."}</span>
                    </div>
                  </div>
                )}

                <div className="mt-6 flex gap-3">
                  <Button
                    leftIcon={<UploadIcon className="w-4 h-4" />}
                    onClick={handleUpload}
                    disabled={!files.length || uploading}
                    variant="primary"
                    className="w-full"
                  >
                    {uploading ? "Uploading..." : "Start Upload"}
                  </Button>
                  <button
                    onClick={cancelUpload}
                    disabled={!files.length || !uploading}
                    className="w-full px-4 py-2 rounded-lg text-sm font-medium text-slate-400 hover:bg-slate-700 transition-colors border border-slate-600"
                  >
                    Cancel
                  </button>
                </div>
              </CardContent>
            </Card>
          </div>

          <div className="lg:col-span-1">
            <Card>
              <CardHeader>
                <CardTitle>Add to Project</CardTitle>
                <CardDescription>
                  Optionally add this video to an existing project
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="space-y-3">
                  <label className="block text-sm font-medium text-slate-300 mb-1">
                    Project
                  </label>
                  <select
                    value={projectId || ""}
                    onChange={(e) =>
                      setProjectId(
                        e.target.value === "" ? null : parseInt(e.target.value)
                      )
                    }
                    className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 focus:ring-2 focus:ring-purple-500 focus:border-purple-500 outline-none"
                  >
                    <option value="">None (create new project)</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.status})
                      </option>
                    ))}
                  </select>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Supported Formats</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-2 gap-3">
                  {[".mp4", ".mov", ".mkv", ".webm"].map((ext) => (
                    <div key={ext} className="flex items-center gap-2 px-3 py-2 rounded-lg bg-slate-800 border border-slate-700">
                      <File className="w-3 h-3 text-purple-400" />
                      <span className="text-sm text-slate-300 font-mono">{ext}</span>
                    </div>
                  ))}
                </div>
                <p className="text-xs text-slate-500 mt-3">
                  Max file size: 2GB. For best results, use videos under 30 minutes.
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>What happens next?</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="space-y-3">
                  <div className="flex items-start gap-3">
                    <div className="w-6 h-6 rounded-lg bg-purple-600/20 text-purple-500 flex items-center justify-center shrink-0">
                      <span className="text-[10px] font-bold">1</span>
                    </div>
                    <div>
                      <h4 className="font-medium text-slate-100">Upload</h4>
                      <p className="text-xs text-slate-500 mt-1">
                        Your video is uploaded securely to local storage
                      </p>
                    </div>
                  </div>
                  <div className="flex items-start gap-3">
                    <div className="w-6 h-6 rounded-lg bg-purple-600/20 text-purple-500 flex items-center justify-center shrink-0">
                      <span className="text-[10px] font-bold">2</span>
                    </div>
                    <div>
                      <h4 className="font-medium text-slate-100">Transcribe</h4>
                      <p className="text-xs text-slate-500 mt-1">
                        AI transcribes speech and detects scene changes
                      </p>
                    </div>
                  </div>
                  <div className="flex items-start gap-3">
                    <div className="w-6 h-6 rounded-lg bg-purple-600/20 text-purple-500 flex items-center justify-center shrink-0">
                      <span className="text-[10px] font-bold">3</span>
                    </div>
                    <div>
                      <h4 className="font-medium text-slate-100">Discover Clips</h4>
                      <p className="text-xs text-slate-500 mt-1">
                        AI identifies interesting moments for short-form videos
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