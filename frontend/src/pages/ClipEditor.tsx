import { useEffect, useRef, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { ArrowLeft, Download, Save, Play, Pause, Scissors, AlertCircle, CheckCircle2, Captions, Crop, FileText, Share2 } from "lucide-react"
import {
  Button,
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  Toggle,
  VideoPlayer,
  ProgressBar,
  Badge,
  StatusBadge,
  SkeletonText,
} from "../components/ui"
import { CaptionsPanel } from "../components/CaptionsPanel"
import { MetadataPanel } from "../components/MetadataPanel"
import { SpeakerTimeline } from "../components/SpeakerTimeline"
import { TrimTimeline } from "../components/TrimTimeline"
import { Tabs, cx } from "../components/ui"
import { ExportFormat, useBrandKits, type FormatValue } from "../components/ExportFormat"
import { api, poll, errorMessage, formatTime, type AspectRatio, type CaptionOptions, type Clip, type ClipSource, type ReframeInfo, type ReframeMode, type TightenOptions, type TightenStats, type ExportFile, type ExportStatus, type Project, type Quality, type Resolution, formatBytes, exportLabel } from "../api"

const RATIOS: { value: AspectRatio; text: string; box: string }[] = [
  { value: "9:16", text: "Vertical (Shorts, Reels, TikTok)", box: "w-6 h-9" },
  { value: "1:1", text: "Square", box: "w-7 h-7" },
  { value: "16:9", text: "Landscape", box: "w-9 h-6" },
]

export const ClipEditor = () => {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const clipId = parseInt(searchParams.get("clip") || "0")

  const [clip, setClip] = useState<Clip | null>(null)
  const [project, setProject] = useState<Project | null>(null)
  const [title, setTitle] = useState("")
  const [start, setStart] = useState(0)
  const [end, setEnd] = useState(0)
  const [now, setNow] = useState(0)
  const [aspect, setAspect] = useState<AspectRatio>("9:16")
  const [subtitles, setSubtitles] = useState(true)
  const [captionOptions, setCaptionOptions] = useState<CaptionOptions | null>(null)
  const [reframe, setReframe] = useState<ReframeMode>("auto")
  const [framing, setFraming] = useState<ReframeInfo | null>(null)
  const [checkingFraming, setCheckingFraming] = useState(false)
  const [tighten, setTighten] = useState<TightenOptions>({ remove_pauses: false, max_pause: 0.6, remove_fillers: false })
  const [normalize, setNormalize] = useState(true)
  const [tightStats, setTightStats] = useState<TightenStats | null>(null)
  const [quality, setQuality] = useState<Quality>("medium")
  const [resolution, setResolution] = useState<Resolution>("1080")
  const [fps, setFps] = useState<30 | 60>(30)
  const [brandKitId, setBrandKitId] = useState("")
  const { kits } = useBrandKits()
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [exp, setExp] = useState<ExportStatus | null>(null)
  const [files, setFiles] = useState<ExportFile[]>([])
  const videoRef = useRef<HTMLVideoElement>(null)
  const stopAt = useRef<number | null>(null)
  const [tab, setTab] = useState<"captions" | "format" | "details" | "export">("captions")
  const [playing, setPlaying] = useState(false)
  const [words, setWords] = useState<{ word: string; start: number; end: number }[]>([])
  // Audio-first videos play the clip's section file: player time + offset = source time
  const [source, setSource] = useState<ClipSource | null>(null)
  const [sourceError, setSourceError] = useState<string | null>(null)
  const off = source?.offset ?? 0
  const seek = (t: number) => {
    if (videoRef.current) videoRef.current.currentTime = Math.max(0, t - off)
  }

  useEffect(() => {
    if (!clip) return
    let gone = false
    setSourceError(null)
    api
      .clipSource(clip.id)
      .then((s) => !gone && setSource(s))
      .catch((e) => !gone && setSourceError(errorMessage(e)))
    return () => {
      gone = true
    }
  }, [clip?.id, clip?.start_time, clip?.end_time])

  useEffect(() => {
    if (!clipId) return
    ;(async () => {
      try {
        const c = await api.getClip(clipId)
        const [p, s, last] = await Promise.all([api.getProject(c.project_id), api.getSettings(), api.latestExport(clipId)])
        setClip(c)
        setProject(p)
        setTitle(c.title || "")
        setStart(c.start_time)
        setEnd(c.end_time)
        setAspect(s.aspect_ratio)
        setSubtitles(s.burn_subtitles)
        setQuality(s.video_quality)
        setReframe(s.reframe_mode ?? "auto")
        setTighten({ remove_pauses: s.remove_pauses, max_pause: s.max_pause, remove_fillers: s.remove_fillers })
        setNormalize(s.normalize_audio)
        setResolution(s.export_resolution ?? "1080")
        setFps(s.export_fps === 60 ? 60 : 30)
        setBrandKitId(s.brand_kit_id ?? "")
        if (last.status !== "not_started") setExp(last)
        api.getCaptions(clipId).then((c) => setWords(c.words)).catch(() => undefined)
        setFiles(await api.listExports(clipId))
      } catch (e) {
        setError(errorMessage(e))
      }
    })()
  }, [clipId])

  // Follow a running export
  const runningExport = exp && (exp.status === "pending" || exp.status === "processing") ? exp.export_id : null
  useEffect(() => {
    if (!runningExport) return
    return poll(
      () => api.exportStatus(runningExport),
      (s) => {
        setExp(s)
        if (s.status === "completed") api.listExports(clipId).then(setFiles).catch(() => undefined)
      },
      (s) => s.status !== "pending" && s.status !== "processing",
      (e) => setError(errorMessage(e)),
    )
  }, [runningExport, clipId])

  // Live "saves N s" preview for pause/filler removal (nothing is rendered)
  useEffect(() => {
    if (!clip || !(tighten.remove_pauses || tighten.remove_fillers)) {
      setTightStats(null)
      return
    }
    let alive = true
    api
      .tightenPreview(clip.id, tighten)
      .then((s) => alive && setTightStats(s))
      .catch(() => alive && setTightStats(null))
    return () => {
      alive = false
    }
  }, [clip?.id, clip?.start_time, clip?.end_time, tighten])

  const dirty = clip != null && (title !== (clip.title || "") || start !== clip.start_time || end !== clip.end_time)

  const save = async (): Promise<boolean> => {
    if (!clip) return false
    setSaving(true)
    setError(null)
    try {
      const updated = await api.updateClip(clip.id, { title, start_time: start, end_time: end })
      setClip({ ...clip, ...updated })
      setNotice(updated.warning || "Saved")
      return true
    } catch (e) {
      setError(errorMessage(e))
      return false
    } finally {
      setSaving(false)
    }
  }

  const doExport = async () => {
    if (!clip) return
    if (dirty && !(await save())) return
    setError(null)
    try {
      setExp(
        await api.startExport(clip.id, {
          aspect_ratio: aspect,
          burn_subtitles: subtitles,
          video_quality: quality,
          captions: captionOptions ?? undefined,
          reframe,
          tighten,
          normalize_audio: normalize,
          resolution,
          fps,
          brand_kit_id: brandKitId,
        }),
      )
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const playRange = () => {
    const v = videoRef.current
    if (!v) return
    stopAt.current = end
    v.currentTime = Math.max(0, start - off)
    v.play().catch(() => undefined)
  }

  const onTime = (t: number) => {
    setNow(t)
    if (stopAt.current != null && t >= stopAt.current) {
      videoRef.current?.pause()
      stopAt.current = null
    }
  }

  const videoDuration = Math.min(project?.video?.duration || Infinity, source?.mode === "audio_first" ? source.end : Infinity)
  const minTime = source?.mode === "audio_first" ? source.start : 0
  const nudge = (which: "start" | "end", delta: number) => {
    if (which === "start") setStart((s) => Math.max(minTime, Math.min(+(s + delta).toFixed(2), end - 1)))
    else setEnd((e) => Math.min(videoDuration, Math.max(+(e + delta).toFixed(2), start + 1)))
  }

  if (!clipId) {
    return (
      <div className="text-slate-50">
        <h1 className="text-3xl font-bold">Clip Editor</h1>
        <p className="text-slate-400 mt-2">Open a clip from the AI Clip Finder to edit it.</p>
        <Button className="mt-6" onClick={() => navigate("/clip-finder")}>
          Go to Clip Finder
        </Button>
      </div>
    )
  }

  if (!clip || !project) {
    return (
      <div className="text-slate-50 max-w-xl">
        {error ? <p className="text-red-400">{error}</p> : <SkeletonText lines={4} />}
      </div>
    )
  }

  const exporting = exp && (exp.status === "pending" || exp.status === "processing")
  const timeInput = (value: number, set: (v: number) => void) => (
    <input
      type="number"
      value={value}
      step="0.1"
      min={0}
      onChange={(e) => set(parseFloat(e.target.value) || 0)}
      className="w-full bg-slate-800 border border-slate-600 rounded px-3 py-2 text-slate-100 text-sm focus:ring-2 focus:ring-purple-500 outline-none"
    />
  )

  return (
    <div className="pb-8">
      <div className="flex flex-col lg:flex-row lg:items-center gap-3 mb-6">
        <button type="button" onClick={() => navigate(`/clip-finder?project=${project.id}`)} className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-white/[0.06] self-start lg:self-auto" aria-label="Back to clips">
          <ArrowLeft className="w-5 h-5" />
        </button>
        <div className="flex-1 min-w-0">
          <input
            value={title}
            maxLength={255}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Clip title"
            aria-label="Clip title"
            className="w-full bg-transparent text-xl font-semibold text-slate-50 outline-none border-b border-transparent hover:border-white/10 focus:border-purple-400/60 py-1"
          />
          <div className="text-xs text-slate-500 mt-1 flex flex-wrap items-center gap-2">
            <span className="truncate">{project.name}</span>
            <span>·</span>
            <span className="tabular-nums">{(end - start).toFixed(1)} s</span>
            <span>·</span>
            <span>score {Math.round(clip.score)}/100</span>
            <StatusBadge status={clip.status} />
            {dirty && <span className="text-amber-300">Unsaved changes</span>}
          </div>
        </div>
        <div className="flex gap-2">
          <Button leftIcon={<Save className="w-4 h-4" />} onClick={save} disabled={!dirty || saving} isLoading={saving} variant="secondary">
            Save
          </Button>
          <Button
            variant="gradient"
            leftIcon={<Download className="w-4 h-4" />}
            onClick={() => {
              setTab("export")
              doExport()
            }}
            disabled={!!exporting || clip.status === "rejected"}
          >
            {exporting ? "Exporting…" : "Export"}
          </Button>
        </div>
      </div>

      {error && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300 flex gap-3">
          <AlertCircle className="w-5 h-5 shrink-0" />
          {error}
        </div>
      )}
      {notice && !error && <div className="mb-6 p-3 rounded-xl border border-emerald-500/30 bg-emerald-900/20 text-sm text-emerald-300">{notice}</div>}
      {clip.status === "rejected" && <p className="mb-4 text-sm text-amber-400">This clip is rejected. Approve it in the Clip Finder to export it.</p>}

      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_440px] gap-6 items-start">
        <div className="space-y-6 min-w-0">
          <Card>
            <CardHeader>
              <CardTitle>Preview & trim</CardTitle>
              <CardDescription>Drag the purple handles, or set start and end from the playhead</CardDescription>
            </CardHeader>
            <CardContent>
              {project.video && source && (
                <VideoPlayer ref={videoRef} src={source.url} onTimeUpdate={(t) => onTime(t + off)} onPlayingChange={setPlaying} />
              )}
              {project.video && !source && (
                <div className="aspect-video rounded-xl bg-black/60 flex items-center justify-center text-sm text-slate-400 text-center px-6">
                  {sourceError ? sourceError : "Fetching this clip's section from YouTube…"}
                </div>
              )}
              {source?.mode === "audio_first" && (
                <p className="text-[11px] text-slate-500 mt-2">
                  Low-storage mode: only {formatTime(source.start)}–{formatTime(source.end)} of the video is stored. Save a
                  trim at the edge to fetch more.
                </p>
              )}
              <div className="mt-4">
                <TrimTimeline
                  start={start}
                  end={end}
                  now={now}
                  videoDuration={videoDuration}
                  minTime={minTime}
                  onChange={(a, b) => {
                    setStart(a)
                    setEnd(b)
                  }}
                  onSeek={(t) => {
                    seek(t)
                  }}
                />
              </div>
              <SpeakerTimeline
                clipId={clip.id}
                clipStart={clip.start_time}
                duration={clip.end_time - clip.start_time}
                refreshKey={`${clip.start_time}-${clip.end_time}`}
                onSeek={(t) => {
                  seek(t)
                }}
              />
              <div className="flex flex-wrap items-center gap-2 mt-4">
                <Button size="sm" leftIcon={playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />} onClick={() => (playing ? videoRef.current?.pause() : playRange())}>
                  {playing ? "Pause" : "Play clip"}
                </Button>
                <Button size="sm" variant="outline" leftIcon={<Scissors className="w-4 h-4" />} onClick={() => setStart(Math.min(+now.toFixed(2), end - 1))}>
                  Set start here
                </Button>
                <Button size="sm" variant="outline" leftIcon={<Scissors className="w-4 h-4" />} onClick={() => setEnd(Math.max(+now.toFixed(2), start + 1))}>
                  Set end here
                </Button>
                <span className="text-xs text-slate-500 ml-auto">Playhead {formatTime(now)} ({now.toFixed(1)}s)</span>
              </div>
              <div className="mt-4 grid grid-cols-3 gap-4">
                <div>
                  <label className="text-xs text-slate-400 mb-1 block">Start (s)</label>
                  {timeInput(start, setStart)}
                  <div className="flex gap-1 mt-1">
                    {[-1, -0.5, 0.5, 1].map((d) => (
                      <button key={d} onClick={() => nudge("start", d)} className="flex-1 text-[10px] py-1 rounded bg-slate-800 text-slate-400 hover:text-white">
                        {d > 0 ? "+" : ""}
                        {d}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label className="text-xs text-slate-400 mb-1 block">End (s)</label>
                  {timeInput(end, setEnd)}
                  <div className="flex gap-1 mt-1">
                    {[-1, -0.5, 0.5, 1].map((d) => (
                      <button key={d} onClick={() => nudge("end", d)} className="flex-1 text-[10px] py-1 rounded bg-slate-800 text-slate-400 hover:text-white">
                        {d > 0 ? "+" : ""}
                        {d}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label className="text-xs text-slate-400 mb-1 block">Duration</label>
                  <div className="w-full bg-slate-700 border border-slate-600 rounded px-3 py-2 text-slate-300 text-sm">{(end - start).toFixed(1)}s</div>
                </div>
              </div>

            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Transcript</CardTitle>
              <CardDescription>What is said in this clip, with word timings from Whisper</CardDescription>
            </CardHeader>
            <CardContent>
              {words.length ? (
                <p className="text-[15px] leading-8 text-slate-300">
                  {words.map((w, i) => {
                    const active = now >= w.start && now < w.end
                    const inside = w.start >= start - 0.05 && w.end <= end + 0.05
                    return (
                      <button
                        key={i}
                        type="button"
                        onClick={() => {
                          seek(w.start)
                        }}
                        className={cx(
                          "rounded px-0.5 transition-colors",
                          active ? "bg-purple-500 text-white" : inside ? "hover:bg-white/10 hover:text-white" : "text-slate-600 hover:text-slate-300",
                        )}
                      >
                        {w.word}
                      </button>
                    )
                  })}
                </p>
              ) : (
                <p className="text-sm text-slate-300 leading-relaxed">{clip.text || "No transcript for this range."}</p>
              )}
              <p className="text-[11px] text-slate-500 mt-2">Click a word to jump there. Words outside the trimmed range are dimmed.</p>
              {clip.breakdown && (
                <div className="flex flex-wrap gap-2 mt-4">
                  {Object.entries(clip.breakdown)
                    .filter(([, v]) => v !== 0)
                    .map(([k, v]) => (
                      <Badge key={k} variant={v < 0 ? "warning" : "secondary"}>
                        {k.replace(/_/g, " ")} {v > 0 ? "+" : ""}
                        {Math.round(v)}
                      </Badge>
                    ))}
                </div>
              )}
              {clip.reasons && clip.reasons.length > 0 && (
                <ul className="mt-3 space-y-1 text-xs">
                  {clip.reasons.map((r) => (
                    <li key={r} className={/mid-thought|pauses|earlier context/.test(r) ? "text-amber-300" : "text-emerald-300"}>
                      {r}
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-[11px] text-slate-500 mt-2">
                The score estimates how engaging the moment is likely to be (wording, opening, delivery, pauses). It can't predict how a
                clip will actually perform.
              </p>
            </CardContent>
          </Card>
        </div>

        <div className="space-y-4">
          <Tabs
            className="w-full grid grid-cols-4"
            size="sm"
            active={tab}
            onChange={(t) => setTab(t as typeof tab)}
            items={[
              { id: "captions", label: "Captions", icon: <Captions className="w-3.5 h-3.5" /> },
              { id: "format", label: "Format", icon: <Crop className="w-3.5 h-3.5" /> },
              { id: "details", label: "Details", icon: <FileText className="w-3.5 h-3.5" /> },
              { id: "export", label: "Export", icon: <Share2 className="w-3.5 h-3.5" /> },
            ]}
          />
          <Card className={tab === "format" ? "" : "hidden"}>
            <CardHeader>
              <CardTitle>Shape, framing & audio</CardTitle>
              <CardDescription>Centre-cropped to the chosen shape, rendered on D:</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-3 gap-2">
                {RATIOS.map((r) => (
                  <button
                    key={r.value}
                    onClick={() => setAspect(r.value)}
                    title={r.text}
                    className={
                      "flex flex-col items-center gap-2 p-3 rounded-lg border transition-all " +
                      (aspect === r.value ? "bg-purple-600/20 text-white border-purple-500" : "bg-slate-800 text-slate-300 border-slate-700 hover:border-slate-600")
                    }
                  >
                    <div className="w-10 h-10 flex items-center justify-center">
                      <div className={r.box + " bg-slate-700 rounded-sm border border-slate-500"} />
                    </div>
                    <span className="text-sm font-medium">{r.value}</span>
                  </button>
                ))}
              </div>
              <label className="block text-sm font-medium text-slate-300 mt-5 mb-1">Framing</label>
              <select
                value={reframe}
                onChange={(e) => {
                  setReframe(e.target.value as ReframeMode)
                  setFraming(null)
                }}
                className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
              >
                <option value="auto">Auto: follow faces when found</option>
                <option value="follow">Follow the main face</option>
                <option value="split">Two people stacked (9:16)</option>
                <option value="center">Centre crop</option>
                <option value="manual">My crop position (set in Creator Studio)</option>
              </select>
              <Button
                size="sm"
                variant="outline"
                className="mt-2"
                isLoading={checkingFraming}
                disabled={checkingFraming}
                onClick={async () => {
                  setCheckingFraming(true)
                  setError(null)
                  try {
                    setFraming(await api.reframeInfo(clip.id, aspect, reframe))
                  } catch (e) {
                    setError(errorMessage(e))
                  } finally {
                    setCheckingFraming(false)
                  }
                }}
              >
                Check framing
              </Button>
              {framing && (
                <div className="mt-3">
                  <img src={framing.sheet_url} alt="Planned crop on six frames of the clip" className="w-full rounded-lg border border-slate-700" />
                  <p className="text-xs text-slate-400 mt-2">
                    Using: <b className="text-slate-200">{{ center: "centre crop", follow: "follow main face", split: "two people stacked" }[framing.used]}</b>
                    {framing.face_share != null && <> · faces in {Math.round(framing.face_share * 100)}% of frames</>}
                    {framing.scene_cuts && <> · {framing.scene_cuts.length} scene cut(s)</>}
                    {framing.two_person_share != null && framing.two_person_share > 0 && <> · two people in {Math.round(framing.two_person_share * 100)}%</>}
                    {" "}· analysed in {framing.analysis_seconds}s
                  </p>
                  {framing.note && <p className="text-xs text-amber-300 mt-1">{framing.note}</p>}
                  <p className="text-[11px] text-slate-500 mt-1">Green box = what the video will show; yellow = detected faces.</p>
                </div>
              )}
              <div className="mt-5 pt-4 border-t border-slate-700">
                <Toggle
                  label="Remove pauses"
                  description="Cuts silent gaps between words (sound that isn't silence is kept)"
                  checked={tighten.remove_pauses}
                  onChange={(v) => setTighten((t) => ({ ...t, remove_pauses: v }))}
                />
                {tighten.remove_pauses && (
                  <div className="flex items-center gap-2 mb-3 ml-1">
                    <span className="text-xs text-slate-400">Pauses longer than</span>
                    <select
                      value={tighten.max_pause}
                      onChange={(e) => setTighten((t) => ({ ...t, max_pause: parseFloat(e.target.value) }))}
                      className="bg-slate-900 border border-slate-600 rounded px-2 py-1 text-slate-100 text-xs outline-none"
                    >
                      {[0.4, 0.6, 0.8, 1.0, 1.5].map((v) => (
                        <option key={v} value={v}>
                          {v} s
                        </option>
                      ))}
                    </select>
                  </div>
                )}
                <Toggle
                  label="Remove filler words"
                  description='"um", "uh"… only where Whisper wrote them down'
                  checked={tighten.remove_fillers}
                  onChange={(v) => setTighten((t) => ({ ...t, remove_fillers: v }))}
                />
                {tightStats && (tighten.remove_pauses || tighten.remove_fillers) && (
                  <p className="text-xs text-emerald-300 ml-1 mb-2">
                    {tightStats.removed_seconds > 0
                      ? `Saves ${tightStats.removed_seconds.toFixed(1)} s: ${tightStats.original_seconds.toFixed(1)} → ${tightStats.final_seconds.toFixed(1)} s`
                      : "Nothing to remove in this clip"}
                    {tightStats.removed_pauses > 0 && ` · ${tightStats.removed_pauses} pause(s)`}
                    {tightStats.removed_fillers > 0 && ` · ${tightStats.removed_fillers} filler(s)`}
                    {tightStats.kept_noisy_gaps > 0 && ` · ${tightStats.kept_noisy_gaps} gap(s) kept (not silent)`}
                  </p>
                )}
                <Toggle label="Normalise loudness" description="Even volume at about −14 LUFS, typical for social video" checked={normalize} onChange={setNormalize} />
              </div>
              <label className="block text-sm font-medium text-slate-300 mt-5 mb-1">Quality</label>
              <select
                value={quality}
                onChange={(e) => setQuality(e.target.value as Quality)}
                className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
              >
                <option value="low">Low (smaller file)</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </select>
              <div className="mt-5 pt-4 border-t border-slate-700">
                <ExportFormat
                  value={{ aspect, resolution, fps, brandKitId }}
                  onChange={(v: FormatValue) => {
                    setAspect(v.aspect)
                    setResolution(v.resolution)
                    setFps(v.fps)
                    setBrandKitId(v.brandKitId)
                  }}
                  kits={kits}
                  durations={[end - start]}
                />
              </div>
            </CardContent>
          </Card>

          <div className={tab === "details" ? "" : "hidden"}>
            <MetadataPanel clipId={clip.id} onUseTitle={(t) => setTitle(t)} />
          </div>

          <div className={tab === "captions" ? "" : "hidden"}>
          <CaptionsPanel
            clipId={clip.id}
            aspect={aspect}
            enabled={subtitles}
            onEnabledChange={setSubtitles}
            options={captionOptions}
            onOptionsChange={setCaptionOptions}
            reframe={reframe}
          />
          </div>

          <div className={tab === "export" ? "space-y-4" : "hidden"}>
            <Card>
              <CardHeader>
                <CardTitle>Export this clip</CardTitle>
                <CardDescription>
                  {aspect} · {resolution}p · {fps} fps · {subtitles ? "captions on" : "no captions"} · {reframe} framing. Change these in the Captions and Format tabs.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <Button size="lg" variant="gradient" className="w-full" leftIcon={<Download className="w-4 h-4" />} onClick={doExport} disabled={!!exporting || clip.status === "rejected"} isLoading={!!exporting}>
                  {exporting ? "Rendering on this PC…" : "Export MP4"}
                </Button>
                <p className="text-[11px] text-slate-500 mt-2">Rendered with FFmpeg and saved to ClipPilotData\exports on D:.</p>
              </CardContent>
            </Card>
          {(exp || files.length > 0) && (
            <Card>
              <CardHeader>
                <CardTitle>Exports</CardTitle>
                <CardDescription>Every format you've exported for this clip</CardDescription>
              </CardHeader>
              <CardContent>
                {exp && exp.status !== "completed" && (
                  <div className="mb-4">
                    <div className="flex items-center gap-2 mb-2">
                      <StatusBadge status={exp.status} />
                      {exporting && <span className="text-xs text-slate-400">{exp.message}</span>}
                    </div>
                    {exporting && <ProgressBar value={exp.progress} />}
                    {exp.status === "failed" && <p className="text-xs text-red-400 break-words">{exp.message}</p>}
                  </div>
                )}
                <div className="space-y-3">
                  {files.map((f) => (
                    <div key={f.export_id} className="flex items-center gap-3">
                      <CheckCircle2 className={"w-4 h-4 shrink-0 " + (f.file_exists ? "text-emerald-400" : "text-slate-600")} />
                      <div className="flex-1 min-w-0">
                        <p className="text-sm text-slate-200">{exportLabel(f)}</p>
                        <p className="text-[11px] text-slate-500 break-all" title={f.export_path ?? ""}>
                          {f.file_exists ? `${f.file_name} · ${formatBytes(f.file_size ?? 0)}` : "File was moved or deleted"}
                        </p>
                      </div>
                      {f.file_exists && (
                        <a href={api.downloadUrl(f.export_id)}>
                          <Button leftIcon={<Download className="w-4 h-4" />} size="sm" variant="outline">
                            Download
                          </Button>
                        </a>
                      )}
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
          </div>
        </div>
      </div>
    </div>
  )
}
