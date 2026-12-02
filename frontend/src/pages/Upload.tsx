import React, { useState, useEffect, useRef } from "react"
import { useNavigate } from "react-router-dom"
import { Upload as UploadIcon, File, Trash2 as Trash, AlertCircle, ChevronRight } from "lucide-react"
import { Button, Card, CardHeader, CardTitle, CardDescription, CardContent, ProgressBar, Toggle } from "../components/ui"
import { api, errorMessage, formatBytes, type Project } from "../api"

const EXTENSIONS = [".mp4", ".mov", ".mkv", ".webm"]
const MAX_SIZE = 2 * 1024 * 1024 * 1024

export const Upload = () => {
  const navigate = useNavigate()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [progress, setProgress] = useState(0)
  const [stage, setStage] = useState<"idle" | "uploading" | "checking" | "starting">("idle")
  const [projectId, setProjectId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [projects, setProjects] = useState<Project[]>([])
  const [autoAnalyse, setAutoAnalyse] = useState(true)

  useEffect(() => {
    api.listProjects().then(setProjects).catch((err) => setError(errorMessage(err)))
  }, [])

  const pick = (f: File | undefined) => {
    setError(null)
    if (!f) return
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase()
    if (!EXTENSIONS.includes(ext)) return setError("Unsupported format. Use MP4, MOV, MKV or WebM.")
    if (f.size > MAX_SIZE) return setError("File is larger than 2 GB.")
    setFile(f)
  }

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    pick(e.dataTransfer.files?.[0])
  }

  const handleUpload = async () => {
    if (!file) return
    setError(null)
    setProgress(0)
    setStage("uploading")
    try {
      const result = await api.upload(file, projectId, (pct) => {
        setProgress(pct)
        if (pct >= 100) setStage("checking")
      })
      if (autoAnalyse) {
        setStage("starting")
        await api.startProcessing(result.project_id)
      }
      navigate(`/clip-finder?project=${result.project_id}`)
    } catch (err) {
      setError(errorMessage(err))
      setStage("idle")
    }
  }

  const busy = stage !== "idle"
  const stageText = {
    idle: "",
    uploading: `Uploading… ${progress}%`,
    checking: "Checking the video with FFprobe…",
    starting: "Starting AI analysis…",
  }[stage]

  return (
    <div className="text-slate-50">
      <div className="pb-8">
        <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-8">
          <div className="flex-1">
            <h1 className="text-3xl font-bold text-slate-50 tracking-tight">Upload Video</h1>
            <p className="text-slate-400 mt-1">Upload long-form videos to automatically discover shareable clips</p>
          </div>
          <Button leftIcon={<ChevronRight className="w-4 h-4 rotate-180" />} onClick={() => navigate("/")} variant="outline">
            Back to Dashboard
          </Button>
        </div>

        {error && (
          <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 flex items-start gap-3">
            <AlertCircle className="w-5 h-5 text-red-400 shrink-0" />
            <div>
              <p className="text-sm font-medium text-slate-100">Upload problem</p>
              <p className="text-xs text-slate-300">{error}</p>
            </div>
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2">
            <Card>
              <CardHeader>
                <CardTitle>Select Video</CardTitle>
                <CardDescription>Drag and drop or click to select a video file</CardDescription>
              </CardHeader>
              <CardContent>
                <div
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={handleDrop}
                  onClick={() => !busy && fileInputRef.current?.click()}
                  className="border-2 border-dashed border-slate-600 rounded-2xl p-8 text-center cursor-pointer hover:bg-slate-800/50 hover:border-purple-500/50 transition-colors"
                >
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".mp4,.mov,.mkv,.webm,video/*"
                    className="hidden"
                    onChange={(e) => pick(e.target.files?.[0])}
                  />
                  <div className="flex flex-col items-center gap-3">
                    <div className="w-16 h-16 rounded-full bg-slate-800 border border-slate-600 flex items-center justify-center">
                      <UploadIcon className="w-8 h-8 text-purple-500" />
                    </div>
                    <h3 className="text-lg font-semibold text-slate-100">Upload a video file</h3>
                    <p className="text-sm text-slate-400">Supports MP4, MOV, MKV, WebM (up to 2 GB)</p>
                  </div>
                </div>

                {file && (
                  <div className="mt-6 p-4 bg-slate-800/50 rounded-xl border border-slate-700 flex items-start gap-3">
                    <File className="w-5 h-5 text-purple-400 mt-0.5" />
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium text-slate-100 truncate">{file.name}</p>
                      <p className="text-xs text-slate-400">{formatBytes(file.size)}</p>
                    </div>
                    {!busy && (
                      <button onClick={() => setFile(null)} className="text-slate-500 hover:text-red-400" title="Remove">
                        <Trash className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                )}

                {busy && (
                  <div className="mt-6">
                    <ProgressBar value={stage === "uploading" ? progress : 100} />
                    <p className="mt-2 text-xs text-slate-400">{stageText}</p>
                  </div>
                )}

                <div className="mt-6">
                  <Toggle
                    label="Start AI analysis after upload"
                    description="Transcribe with Whisper and find the best clips"
                    checked={autoAnalyse}
                    onChange={setAutoAnalyse}
                    disabled={busy}
                  />
                </div>

                <Button
                  leftIcon={<UploadIcon className="w-4 h-4" />}
                  onClick={handleUpload}
                  disabled={!file || busy}
                  isLoading={busy}
                  className="w-full mt-2"
                >
                  {busy ? stageText : "Start Upload"}
                </Button>
              </CardContent>
            </Card>
          </div>

          <div className="lg:col-span-1 space-y-6">
            <Card>
              <CardHeader>
                <CardTitle>Add to Project</CardTitle>
                <CardDescription>Optionally add this video to an existing project</CardDescription>
              </CardHeader>
              <CardContent>
                <select
                  value={projectId ?? ""}
                  disabled={busy}
                  onChange={(e) => setProjectId(e.target.value === "" ? null : parseInt(e.target.value))}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 focus:ring-2 focus:ring-purple-500 outline-none"
                >
                  <option value="">None (create new project)</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Good to know</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="text-xs text-slate-400 space-y-2 list-disc pl-4">
                  <li>Videos are stored in ClipPilotData\uploads on D:. Nothing leaves your computer.</li>
                  <li>The video needs speech: clips are found from the transcript.</li>
                  <li>Processing runs one video at a time to stay within 8 GB of RAM.</li>
                  <li>The first analysis downloads the Whisper speech model once (~75 MB).</li>
                </ul>
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    </div>
  )
}
