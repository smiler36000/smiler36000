import { useEffect, useMemo, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  Upload,
  MonitorPlay as Youtube,
  Sparkles,
  Film,
  Download,
  Clapperboard,
  HardDrive,
  ArrowRight,
  FolderKanban,
  Activity,
  CheckCircle2,
  XCircle,
  Loader2,
  Wand2,
  Captions,
  Crop,
  Globe,
  Link2,
} from "lucide-react"
import { Button, StatCard, EmptyState, Skeleton, StatusBadge, ProgressBar, ScoreRing, cx } from "../components/ui"
import { api, errorMessage, formatBytes, formatTime, type Clip, type HistoryItem, type Project, type StorageInfo } from "../api"

const ACTIVE = ["pending", "transcribing", "analysing"]

const timeAgo = (iso: string | null | undefined) => {
  if (!iso) return ""
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z").getTime()
  const s = Math.max(0, (Date.now() - d) / 1000)
  if (s < 60) return "just now"
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return `${Math.floor(s / 86400)} d ago`
}

/** Project cover: first video's still frame, with a graceful fallback. */
export const ProjectThumb = ({ p, className = "" }: { p: Project; className?: string }) => {
  const [failed, setFailed] = useState(false)
  return (
    <div className={cx("relative overflow-hidden bg-slate-800 bg-grid", className)}>
      {p.cover_video_id && !failed ? (
        <img src={api.videoThumbUrl(p.cover_video_id)} alt="" loading="lazy" onError={() => setFailed(true)} className="absolute inset-0 w-full h-full object-cover" />
      ) : (
        <div className="absolute inset-0 flex items-center justify-center text-slate-600">
          <Film className="w-7 h-7" />
        </div>
      )}
    </div>
  )
}

export const Dashboard = () => {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<Project[]>([])
  const [clips, setClips] = useState<Clip[]>([])
  const [history, setHistory] = useState<HistoryItem[]>([])
  const [storage, setStorage] = useState<StorageInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [link, setLink] = useState("")
  const startFromLink = () => {
    const u = link.trim()
    if (!u) return navigate("/upload")
    const yt = /(^|\.|\/\/)(youtube\.com|youtu\.be|youtube-nocookie\.com)\//i.test(u)
    navigate(`/upload?mode=${yt ? "youtube" : "link"}&url=${encodeURIComponent(u)}`)
  }

  const load = async () => {
    try {
      const [p, c, h] = await Promise.all([api.listProjects(), api.listClips(), api.history(30)])
      setProjects(p)
      setClips(c)
      setHistory(h)
      setError(null)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    api.storage().then(setStorage).catch(() => undefined)
  }, [])

  // refresh while something is processing
  const busy = projects.some((p) => p.latest_job && ACTIVE.includes(p.latest_job.status))
  useEffect(() => {
    if (!busy) return
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [busy])

  const stats = useMemo(() => {
    const analysed = projects.filter((p) => p.latest_job?.status === "completed" || p.status === "ready").length
    const exportsDone = history.filter((h) => h.kind === "export" && h.status === "completed").length
    const visible = clips.filter((c) => c.status !== "rejected")
    return {
      analysed,
      clips: visible.length,
      approved: clips.filter((c) => c.status === "approved" || c.status === "exported").length,
      exported: clips.filter((c) => c.status === "exported").length,
      exportsDone,
      hours: projects.reduce((s, p) => s + (p.total_duration || 0), 0),
    }
  }, [projects, clips, history])

  const recentClips = useMemo(
    () =>
      [...clips]
        .filter((c) => c.status !== "rejected")
        .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || "") || b.score - a.score)
        .slice(0, 6),
    [clips],
  )
  const processing = projects.filter((p) => p.latest_job && ACTIVE.includes(p.latest_job.status))
  const used = storage
    ? Object.entries(storage.folders)
        .filter(([k]) => ["uploads", "exports", "models"].includes(k))
        .map(([k, v]) => ({ k, bytes: v.bytes }))
    : []

  return (
    <div>
      {/* hero: link-first, like the input bars of leading clipping apps */}
      <section className="relative overflow-hidden rounded-3xl border border-white/[0.07] bg-slate-900 mb-8">
        <div className="absolute inset-0 bg-grid opacity-50" />
        <div className="absolute -top-32 left-1/2 -translate-x-1/2 w-[640px] h-[360px] rounded-full bg-purple-600/25 blur-[120px]" />
        <div className="relative px-6 py-12 sm:py-16 text-center">
          <p className="inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-purple-200 bg-purple-500/10 border border-purple-400/20 rounded-full px-3 py-1 mb-5">
            <Sparkles className="w-3.5 h-3.5" /> Free · local · private
          </p>
          <h1 className="text-3xl sm:text-5xl leading-[1.08] font-semibold tracking-tight text-white max-w-3xl mx-auto">
            Turn long videos into <span className="text-gradient">viral-ready clips</span>
          </h1>
          <p className="text-slate-400 mt-4 max-w-xl mx-auto text-[15px] leading-relaxed">
            Transcribe, find the best moments, reframe to vertical and caption them, all on this computer.
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              startFromLink()
            }}
            className="mt-8 max-w-2xl mx-auto flex items-center gap-2 p-1.5 pl-4 rounded-full bg-slate-950/80 border border-white/[0.12] focus-within:border-purple-400/60 shadow-[0_20px_60px_-20px_rgba(108,80,255,0.6)]"
          >
            <Link2 className="w-4 h-4 text-slate-500 shrink-0" />
            <input
              value={link}
              onChange={(e) => setLink(e.target.value)}
              placeholder="Paste a YouTube or video link, or upload a file"
              aria-label="Video link"
              className="flex-1 min-w-0 bg-transparent outline-none text-sm text-slate-100 placeholder:text-slate-500 py-2"
            />
            <button
              type="button"
              onClick={() => navigate("/upload?mode=file")}
              className="hidden sm:inline-flex items-center gap-1.5 h-10 px-4 rounded-full text-sm font-medium text-slate-300 hover:text-white hover:bg-white/[0.06]"
            >
              <Upload className="w-4 h-4" /> Upload
            </button>
            <button type="submit" className="inline-flex items-center gap-1.5 h-10 px-5 rounded-full text-sm font-semibold bg-white text-slate-950 hover:bg-slate-200 transition-colors">
              <Wand2 className="w-4 h-4" /> Get clips
            </button>
          </form>
          <p className="text-[11px] text-slate-500 mt-3">
            YouTube links open the guided flow for your own videos (nothing is downloaded from YouTube). Other https links use the safe link import.
          </p>
          <div className="flex flex-wrap justify-center gap-2 mt-7">
            {[
              { icon: Sparkles, t: "AI clipping" },
              { icon: Captions, t: "Animated captions" },
              { icon: Crop, t: "Face-tracking reframe" },
              { icon: Youtube, t: "YouTube workflow" },
              { icon: Globe, t: "100% local" },
            ].map(({ icon: Icon, t }) => (
              <span key={t} className="inline-flex items-center gap-1.5 h-8 px-3 rounded-full text-xs text-slate-300 bg-white/[0.04] border border-white/[0.08]">
                <Icon className="w-3.5 h-3.5 text-purple-300" /> {t}
              </span>
            ))}
          </div>
        </div>
      </section>

      {error && <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-500/10 text-sm text-red-300">{error}</div>}

      {/* stats */}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-4 mb-8">
        <StatCard title="Videos analysed" value={loading ? "–" : stats.analysed} icon={Clapperboard} color="purple-500" hint={`${formatTime(stats.hours)} of video in ${projects.length} project(s)`} />
        <StatCard title="Clips generated" value={loading ? "–" : stats.clips} icon={Film} color="cyan-500" hint={`${stats.approved} approved`} />
        <StatCard title="Clips exported" value={loading ? "–" : stats.exported} icon={Download} color="emerald-500" hint={`${stats.exportsDone} export file(s) rendered`} />
        <StatCard
          title="Free space"
          value={storage ? formatBytes(storage.drive.free_bytes) : "–"}
          icon={HardDrive}
          color="amber-500"
          hint={storage ? `on ${storage.drive.path.replace(/\\$/, "")} of ${formatBytes(storage.drive.total_bytes)}` : "checking storage…"}
        />
      </div>

      {/* processing now */}
      {processing.length > 0 && (
        <section className="surface p-5 mb-8 border-sky-400/20">
          <div className="flex items-center gap-2 mb-4">
            <Loader2 className="w-4 h-4 text-sky-300 animate-spin" />
            <h2 className="text-[15px] font-semibold">Processing now</h2>
          </div>
          <div className="space-y-4">
            {processing.map((p) => (
              <Link key={p.id} to={`/clip-finder?project=${p.id}`} className="block group">
                <div className="flex items-center justify-between gap-3 mb-2">
                  <span className="text-sm font-medium text-slate-100 truncate group-hover:text-white">{p.name}</span>
                  <StatusBadge status={p.latest_job!.status} />
                </div>
                <ProgressBar value={p.latest_job!.progress} label={p.latest_job!.message || "Working"} />
              </Link>
            ))}
          </div>
        </section>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* recent projects */}
        <section className="xl:col-span-2">
          <div className="flex items-end justify-between mb-4">
            <div>
              <h2 className="text-[15px] font-semibold text-slate-50">Recent projects</h2>
              <p className="text-[13px] text-slate-400 mt-0.5">Pick up where you left off</p>
            </div>
            <Link to="/projects" className="text-xs text-slate-400 hover:text-white inline-flex items-center gap-1">
              All projects <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>
          {loading ? (
            <div className="grid sm:grid-cols-2 gap-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-56 rounded-2xl" />
              ))}
            </div>
          ) : projects.length === 0 ? (
            <EmptyState
              icon={<FolderKanban className="w-6 h-6" />}
              title="No projects yet"
              description="Upload a video with speech (a podcast, interview, talk or vlog) and ClipPilot will find the best moments."
              action={
                <Button variant="gradient" leftIcon={<Upload className="w-4 h-4" />} onClick={() => navigate("/upload")}>
                  Create your first project
                </Button>
              }
            />
          ) : (
            <div className="grid sm:grid-cols-2 gap-4">
              {projects.slice(0, 4).map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => navigate(p.latest_job || p.clip_count ? `/clip-finder?project=${p.id}` : `/analyse?project=${p.id}`)}
                  className="surface text-left overflow-hidden group transition-all hover:border-purple-400/30 hover:-translate-y-0.5"
                >
                  <ProjectThumb p={p} className="aspect-video" />
                  <div className="p-4">
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-sm font-medium text-slate-100 truncate">{p.name}</p>
                      <StatusBadge status={p.latest_job?.status === "completed" ? "ready" : p.latest_job?.status ?? p.status} />
                    </div>
                    <p className="text-xs text-slate-500 mt-1.5">
                      {formatTime(p.total_duration)} · {p.clip_count} clip{p.clip_count === 1 ? "" : "s"} · {timeAgo(p.created_at)}
                    </p>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        {/* activity + storage */}
        <aside className="space-y-6">
          <section className="surface p-5">
            <div className="flex items-center justify-between mb-4">
              <h2 className="text-[15px] font-semibold flex items-center gap-2">
                <Activity className="w-4 h-4 text-slate-400" /> Activity
              </h2>
              <Link to="/history" className="text-xs text-slate-400 hover:text-white">
                See all
              </Link>
            </div>
            {history.length === 0 ? (
              <p className="text-sm text-slate-500">Analyses and exports will show up here.</p>
            ) : (
              <ol className="space-y-3.5">
                {history.slice(0, 6).map((h) => (
                  <li key={`${h.kind}-${h.id}`} className="flex gap-3">
                    <div className="mt-0.5">
                      {h.status === "completed" ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                      ) : ACTIVE.includes(h.status) || h.status === "processing" ? (
                        <Loader2 className="w-4 h-4 text-sky-300 animate-spin" />
                      ) : (
                        <XCircle className="w-4 h-4 text-slate-500" />
                      )}
                    </div>
                    <div className="min-w-0">
                      <p className="text-[13px] text-slate-200 truncate">
                        {h.kind === "analysis" ? "Analysed" : "Exported"} <span className="text-slate-400">{h.kind === "analysis" ? h.project_name : h.clip_title || "a clip"}</span>
                      </p>
                      <p className="text-[11px] text-slate-500">
                        {timeAgo(h.completed_at || h.created_at)}
                        {h.took_seconds != null && ` · took ${Math.round(h.took_seconds)} s`}
                        {h.status !== "completed" && ` · ${h.status}`}
                      </p>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>

          <section className="surface p-5">
            <h2 className="text-[15px] font-semibold flex items-center gap-2 mb-4">
              <HardDrive className="w-4 h-4 text-slate-400" /> Storage on {storage?.drive.path.replace(/\\$/, "") ?? "D:"}
            </h2>
            {!storage ? (
              <Skeleton className="h-16" />
            ) : (
              <div className="space-y-3">
                {used.map((u) => (
                  <div key={u.k} className="flex items-center justify-between text-[13px]">
                    <span className="text-slate-400 capitalize">{u.k === "uploads" ? "Source videos" : u.k === "exports" ? "Exported clips" : "AI models"}</span>
                    <span className="text-slate-200 tabular-nums">{formatBytes(u.bytes)}</span>
                  </div>
                ))}
                <div className="pt-3 border-t border-white/[0.06] flex items-center justify-between text-[13px]">
                  <span className="text-slate-400">Free</span>
                  <span className="text-emerald-300 tabular-nums">{formatBytes(storage.drive.free_bytes)}</span>
                </div>
              </div>
            )}
          </section>
        </aside>
      </div>

      {/* recent clips */}
      {recentClips.length > 0 && (
        <section className="mt-10">
          <div className="flex items-end justify-between mb-4">
            <div>
              <h2 className="text-[15px] font-semibold text-slate-50">Recent clips</h2>
              <p className="text-[13px] text-slate-400 mt-0.5">Jump straight into the editor</p>
            </div>
            <Link to="/clip-finder" className="text-xs text-slate-400 hover:text-white inline-flex items-center gap-1">
              Clip Finder <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-4">
            {recentClips.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => navigate(`/clip-editor?project=${c.project_id}&clip=${c.id}`)}
                className="group text-left"
              >
                <div className="relative aspect-[9/12] rounded-xl overflow-hidden bg-slate-800 ring-1 ring-white/[0.06] group-hover:ring-purple-400/40 transition">
                  <img src={api.clipThumbUrl(c)} alt="" loading="lazy" className="absolute inset-0 w-full h-full object-cover" />
                  <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-transparent" />
                  <div className="absolute top-2 right-2">
                    <ScoreRing score={c.score} size={34} />
                  </div>
                  <span className="absolute bottom-2 left-2 text-[11px] font-medium text-white/90 bg-black/50 rounded px-1.5 py-0.5 tabular-nums">
                    {formatTime(c.duration)}
                  </span>
                </div>
                <p className="text-[13px] text-slate-200 mt-2 line-clamp-2 leading-snug group-hover:text-white">{c.title || `Clip ${c.id}`}</p>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}
