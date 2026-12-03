import React, { useState, useEffect, useRef } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { Upload as UploadIcon, FileVideo, X, AlertCircle, MonitorPlay, Globe, HardDrive, ShieldCheck, Sparkles, CheckCircle2 } from "lucide-react"
import { Button, PageHeader, ProgressBar, Select, cx } from "../components/ui"
import { YouTubeSource, type ConfirmedSource } from "../components/YouTubeSource"
import { UrlImport } from "../components/UrlImport"
import { api, errorMessage, formatBytes, formatTime, type Project } from "../api"

const EXTENSIONS = [".mp4", ".mov", ".mkv", ".webm"]
const MAX_SIZE = 2 * 1024 * 1024 * 1024
type Mode = "file" | "youtube" | "link"

const MODES: { id: Mode; icon: React.ElementType; title: string; text: string }[] = [
  { id: "file", icon: HardDrive, title: "Upload from computer", text: "MP4, MOV, MKV or WebM up to 2 GB" },
  { id: "youtube", icon: MonitorPlay, title: "Import from YouTube", text: "Your own video via Studio or Takeout" },
  { id: "link", icon: Globe, title: "From a link", text: "Free-licence sites or your own files" },
]

/** Reads duration and resolution in the browser (no upload needed). */
const useLocalVideoInfo = (file: File | null) => {
  const [info, setInfo] = useState<{ duration: number; width: number; height: number; preview: string } | null>(null)
  useEffect(() => {
    setInfo(null)
    if (!file) return
    const url = URL.createObjectURL(file)
    const v = document.createElement("video")
    v.preload = "metadata"
    v.onloadedmetadata = () => setInfo({ duration: v.duration, width: v.videoWidth, height: v.videoHeight, preview: url })
    v.onerror = () => setInfo({ duration: 0, width: 0, height: 0, preview: "" })
    v.src = url
    return () => URL.revokeObjectURL(url)
  }, [file])
  return info
}

export const Upload = () => {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [progress, setProgress] = useState(0)
  const [stage, setStage] = useState<"idle" | "uploading" | "checking">("idle")
  const [projectId, setProjectId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [projects, setProjects] = useState<Project[]>([])
  const [dragging, setDragging] = useState(false)
  const initial = params.get("mode")
  const [mode, setMode] = useState<Mode>(initial === "youtube" || initial === "link" ? initial : "file")
  const [source, setSource] = useState<ConfirmedSource | null>(null)
  const info = useLocalVideoInfo(file)

  useEffect(() => {
    api.listProjects().then(setProjects).catch((err) => setError(errorMessage(err)))
  }, [])

  const pick = (f: File | undefined) => {
    setError(null)
    if (!f) return
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase()
    if (!EXTENSIONS.includes(ext)) return setError("Unsupported format. Use MP4, MOV, MKV or WebM.")
    if (f.size > MAX_SIZE) return setError("File is larger than 2 GB.")
    if (f.size === 0) return setError("This file is empty.")
    setFile(f)
  }

  const handleUpload = async () => {
    if (!file) return
    setError(null)
    setProgress(0)
    setStage("uploading")
    try {
      const src = mode === "youtube" && source ? { url: source.url, title: source.title } : undefined
      const result = await api.upload(
        file,
        projectId,
        (pct) => {
          setProgress(pct)
          if (pct >= 100) setStage("checking")
        },
        src,
      )
      // Never start analysis here: the user reviews the video on the
      // "Ready to analyse" screen and starts it explicitly (or cancels).
      navigate(`/analyse?project=${result.project_id}`)
    } catch (err) {
      setError(errorMessage(err))
      setStage("idle")
    }
  }

  const busy = stage !== "idle"
  const youtube = mode === "youtube"
  const canPickFile = !youtube || source !== null

  return (
    <div>
      <PageHeader
        eyebrow="New project"
        title="Bring in a video"
        subtitle="ClipPilot works best with speech: podcasts, interviews, talks, lessons and vlogs. Everything stays on this computer."
      />

      {/* mode picker */}
      <div className="grid sm:grid-cols-3 gap-3 mb-8">
        {MODES.map(({ id, icon: Icon, title, text }) => (
          <button
            key={id}
            type="button"
            disabled={busy}
            onClick={() => setMode(id)}
            className={cx(
              "relative text-left rounded-2xl border p-4 transition-all",
              mode === id ? "border-purple-400/50 bg-purple-500/[0.08] shadow-[var(--shadow-glow)]" : "border-white/[0.07] bg-slate-900 hover:border-white/[0.14]",
            )}
          >
            <div className="flex items-center gap-3">
              <div className={cx("w-10 h-10 rounded-xl flex items-center justify-center", mode === id ? "bg-brand-gradient text-white" : "bg-white/[0.05] text-slate-300")}>
                <Icon className="w-5 h-5" />
              </div>
              <div className="min-w-0">
                <p className="text-sm font-semibold text-slate-50">{title}</p>
                <p className="text-xs text-slate-400 mt-0.5">{text}</p>
              </div>
            </div>
            {mode === id && <CheckCircle2 className="w-4 h-4 text-purple-300 absolute top-3 right-3" />}
          </button>
        ))}
      </div>

      {error && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-500/10 flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-red-400 shrink-0" />
          <p className="text-sm text-red-200">{error}</p>
        </div>
      )}

      {mode === "link" ? (
        <UrlImport initialUrl={params.get("url") ?? ""} />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-6">
            {youtube && (
              <section className="surface p-5 sm:p-6">
                <StepTitle n={1} title="Paste your YouTube link and get the file" text="Saved as the project's source. ClipPilot never downloads from YouTube." />
                <YouTubeSource value={source} onChange={setSource} disabled={busy} initialUrl={params.get("url") ?? undefined} />
              </section>
            )}

            <section className={cx("surface p-5 sm:p-6", !canPickFile && "opacity-50 pointer-events-none")}>
              {youtube && <StepTitle n={2} title="Select the video file you downloaded" text={canPickFile ? "The MP4 from YouTube Studio or Google Takeout" : "Check a YouTube link first"} />}
              <div
                onDragOver={(e) => {
                  e.preventDefault()
                  setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault()
                  setDragging(false)
                  pick(e.dataTransfer.files?.[0])
                }}
                onClick={() => !busy && canPickFile && fileInputRef.current?.click()}
                className={cx(
                  "relative rounded-2xl border-2 border-dashed px-6 py-12 text-center cursor-pointer transition-all overflow-hidden",
                  dragging ? "border-purple-400 bg-purple-500/[0.08]" : "border-white/[0.1] hover:border-purple-400/50 hover:bg-white/[0.02]",
                )}
              >
                <div className="absolute inset-0 bg-grid opacity-40 pointer-events-none" />
                <input ref={fileInputRef} type="file" accept=".mp4,.mov,.mkv,.webm,video/*" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
                <div className="relative flex flex-col items-center gap-3">
                  <div className="w-14 h-14 rounded-2xl bg-brand-gradient flex items-center justify-center shadow-[0_10px_30px_-10px_rgba(108,80,255,0.9)]">
                    <UploadIcon className="w-6 h-6 text-white" />
                  </div>
                  <p className="text-base font-semibold text-slate-50">{dragging ? "Drop to add" : youtube ? "Drop your downloaded video here" : "Drag and drop a video"}</p>
                  <p className="text-sm text-slate-400">
                    or <span className="text-purple-300 underline underline-offset-2">browse files</span> · MP4, MOV, MKV, WebM · up to 2 GB
                  </p>
                </div>
              </div>

              {file && (
                <div className="mt-5 p-3 rounded-xl border border-white/[0.07] bg-white/[0.03] flex items-center gap-4">
                  <div className="w-28 aspect-video rounded-lg overflow-hidden bg-black shrink-0 flex items-center justify-center">
                    {info?.preview ? <video src={info.preview} muted className="w-full h-full object-cover" /> : <FileVideo className="w-6 h-6 text-slate-500" />}
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium text-slate-100 truncate">{file.name}</p>
                    <p className="text-xs text-slate-400 mt-1">
                      {formatBytes(file.size)}
                      {info && info.duration > 0 && ` · ${formatTime(info.duration)}`}
                      {info && info.width > 0 && ` · ${info.width}×${info.height}`}
                      {info && info.duration === 0 && " · preview not available in the browser (still fine to import)"}
                    </p>
                  </div>
                  {!busy && (
                    <button type="button" onClick={() => setFile(null)} className="p-2 rounded-lg text-slate-500 hover:text-red-300 hover:bg-red-500/10" aria-label="Remove file">
                      <X className="w-4 h-4" />
                    </button>
                  )}
                </div>
              )}

              {busy && (
                <div className="mt-5">
                  <ProgressBar value={stage === "uploading" ? progress : 100} label={stage === "uploading" ? "Uploading to ClipPilotData on D:" : "Checking the video with FFprobe…"} />
                </div>
              )}

              <div className="flex flex-col sm:flex-row sm:items-center gap-3 mt-6">
                <Button
                  size="lg"
                  variant="gradient"
                  leftIcon={<UploadIcon className="w-4 h-4" />}
                  onClick={handleUpload}
                  disabled={!file || busy || !canPickFile}
                  isLoading={busy}
                  className="sm:min-w-[200px]"
                >
                  {busy ? (stage === "uploading" ? `Uploading ${progress}%` : "Checking…") : youtube ? "Import selected file" : "Upload video"}
                </Button>
                <p className="text-xs text-slate-500">Next you'll see the video and an estimated time. AI analysis only starts when you press Start.</p>
              </div>
              {youtube && source && (
                <p className="text-xs text-slate-500 mt-3 break-all">
                  The project will record its source as {source.title ? `"${source.title}" – ` : ""}
                  {source.url}. ClipPilot can't verify the file matches the link.
                </p>
              )}
            </section>
          </div>

          <aside className="space-y-6">
            <section className="surface p-5">
              <h3 className="text-[15px] font-semibold mb-1">Add to a project</h3>
              <p className="text-[13px] text-slate-400 mb-4">Optional: put this video in an existing project.</p>
              <Select value={projectId ?? ""} disabled={busy} onChange={(e) => setProjectId(e.target.value === "" ? null : parseInt(e.target.value))}>
                <option value="">Create a new project</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </section>
            <section className="surface p-5">
              <h3 className="text-[15px] font-semibold mb-4 flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-purple-300" /> What happens next
              </h3>
              <ol className="space-y-3.5">
                {[
                  ["Review", "Check the video, length and estimated time"],
                  ["Analyse", "Whisper transcribes locally and moments are scored"],
                  ["Edit", "Trim, reframe, style captions"],
                  ["Export", "MP4s saved to D:, ready to post"],
                ].map(([t, d], i) => (
                  <li key={t} className="flex gap-3">
                    <span className="w-6 h-6 shrink-0 rounded-full bg-white/[0.06] border border-white/[0.08] text-[11px] font-semibold text-slate-300 flex items-center justify-center">{i + 1}</span>
                    <div>
                      <p className="text-sm font-medium text-slate-100">{t}</p>
                      <p className="text-xs text-slate-500">{d}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </section>
            <section className="rounded-2xl border border-emerald-400/15 bg-emerald-500/[0.05] p-4 flex gap-3">
              <ShieldCheck className="w-5 h-5 text-emerald-300 shrink-0" />
              <p className="text-xs text-emerald-100/80 leading-relaxed">Videos are stored in ClipPilotData\uploads on D:. Nothing is sent to the cloud, and processing runs one job at a time to stay within 8 GB of RAM.</p>
            </section>
          </aside>
        </div>
      )}
    </div>
  )
}

const StepTitle = ({ n, title, text }: { n: number; title: string; text: string }) => (
  <div className="flex items-start gap-3 mb-5">
    <span className="w-7 h-7 shrink-0 rounded-full bg-brand-gradient text-white text-xs font-semibold flex items-center justify-center">{n}</span>
    <div>
      <h3 className="text-[15px] font-semibold text-slate-50">{title}</h3>
      <p className="text-[13px] text-slate-400 mt-0.5">{text}</p>
    </div>
  </div>
)
