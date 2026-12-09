import { useEffect, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { Sparkles, X, Clock, Film, AlertCircle, Info, ImageOff, Link2, HardDrive } from "lucide-react"
import { Button, Card, CardHeader, CardTitle, CardDescription, CardContent, SkeletonText, Toggle, PageHeader } from "../components/ui"
import { type ProcessingMode, api, errorMessage, formatTime, formatBytes, type AnalysisPreview, type AnalysisPreviewVideo, type LengthPreset } from "../api"

/** "about 40 s", "about 3 min" */
const approx = (s: number) => (s < 90 ? `about ${Math.max(5, Math.round(s / 5) * 5)} s` : `about ${Math.round(s / 60)} min`)
const range = (lo: number, hi: number) => (hi < 90 ? `${lo}–${hi} s` : `${Math.max(1, Math.round(lo / 60))}–${Math.max(1, Math.round(hi / 60))} min`)

/** Video preview with a still-image fallback for formats the browser can't play. */
const Preview = ({ v }: { v: AnalysisPreviewVideo }) => {
  const [useStill, setUseStill] = useState(!v.browser_playable_likely)
  const [stillFailed, setStillFailed] = useState(false)

  if (useStill) {
    return (
      <div>
        <div className="bg-black rounded-xl overflow-hidden aspect-video flex items-center justify-center">
          {stillFailed ? (
            <div className="text-slate-500 text-sm flex flex-col items-center gap-2">
              <ImageOff className="w-8 h-8" /> No preview image available
            </div>
          ) : (
            <img src={v.thumbnail_url} alt="Still frame from the video" className="w-full h-full object-contain" onError={() => setStillFailed(true)} />
          )}
        </div>
        <p className="text-xs text-amber-300 mt-2 flex gap-2">
          <Info className="w-4 h-4 shrink-0" />
          This video ({v.video_codec ?? "unknown format"}) can't play in the browser, so a still image is shown. Analysis and export still work.
        </p>
      </div>
    )
  }
  return (
    <div className="bg-black rounded-2xl overflow-hidden aspect-video ring-1 ring-white/[0.07]">
      <video
        src={v.stream_url}
        poster={v.thumbnail_url}
        controls
        preload="metadata"
        className="w-full h-full object-contain"
        onError={() => setUseStill(true)}
        // Some codecs load audio but no picture: fall back to the still image
        onLoadedMetadata={(e) => e.currentTarget.videoWidth === 0 && setUseStill(true)}
      />
    </div>
  )
}

export const AnalysisConfirm = () => {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const projectId = parseInt(params.get("project") || "0")
  const [data, setData] = useState<AnalysisPreview | null>(null)
  const [retranscribe, setRetranscribe] = useState(false)
  const [lengthPreset, setLengthPreset] = useState<LengthPreset | null>(null)
  const [detectSpeakers, setDetectSpeakers] = useState<boolean | null>(null)
  const [numSpeakers, setNumSpeakers] = useState<number | null>(null)
  const [starting, setStarting] = useState(false)
  const [clipCount, setClipCount] = useState<number | null>(null)
  const [keepExisting, setKeepExisting] = useState(false)
  const [mode, setMode] = useState<ProcessingMode | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!projectId) return
    api
      .analysisPreview(projectId, retranscribe)
      .then((d) => {
        setData(d)
        setError(null)
      })
      .catch((e) => setError(errorMessage(e)))
  }, [projectId, retranscribe])

  const start = async () => {
    setStarting(true)
    setError(null)
    try {
      await api.startProcessing(projectId, {
        retranscribe,
        length_preset: lengthPreset,
        detect_speakers: !!data?.speakers.available && (detectSpeakers ?? data.speakers.default_on),
        num_speakers: numSpeakers,
        clip_count: clipCount,
        keep_existing: keepExisting,
        processing_mode: mode,
      })
      navigate(`/clip-finder?project=${projectId}`)
    } catch (e) {
      setError(errorMessage(e))
      setStarting(false)
    }
  }

  // Cancel: nothing starts and the imported video stays in its project
  const cancel = () => navigate(`/clip-finder?project=${projectId}`)

  if (!projectId) {
    return (
      <div className="text-slate-50">
        <h1 className="text-3xl font-bold">Ready to analyse</h1>
        <p className="text-slate-400 mt-2">Open a project to analyse it.</p>
      </div>
    )
  }
  if (!data) {
    return <div className="text-slate-50 max-w-xl">{error ? <p className="text-red-400">{error}</p> : <SkeletonText lines={5} />}</div>
  }

  const est = data.estimate
  const noAudio = data.videos.some((v) => !v.has_audio)
  const badFile = data.videos.some((v) => !v.file_ok)
  const basisText = {
    history: `Based on ${est.history_samples} previous analys${est.history_samples === 1 ? "is" : "es"} on this computer.`,
    measured_default: "Based on a test run on this laptop; it becomes more accurate as you analyse more videos.",
    rough_default: `Rough estimate: the "${est.model}" model hasn't been used on this computer yet.`,
    transcript_reused: "The saved transcript will be reused, so only clip finding runs.",
  }[est.basis]

  return (
    <div className="pb-8">
      <PageHeader
        eyebrow="Step 2 of 4 · Review"
        title="Ready to analyse"
        subtitle="Check the video, then start AI analysis. Nothing runs until you press Start."
      />

      {error && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300 flex gap-3">
          <AlertCircle className="w-5 h-5 shrink-0" />
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-[1.25fr_1fr] gap-6">
        <div className="space-y-4">
          {data.videos.map((v) => (
            <Preview key={v.id} v={v} />
          ))}
        </div>

        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle className="break-words">{data.title}</CardTitle>
              <CardDescription>
                {data.title !== data.project_name ? `Project: ${data.project_name}` : "Project"}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-3 gap-3 mb-5">
                {[
                  { icon: Film, label: "Duration", value: formatTime(data.total_duration) },
                  { icon: HardDrive, label: "File size", value: formatBytes(data.videos.reduce((s, v) => s + (v.file_size || 0), 0)) },
                  { icon: Clock, label: "Estimated", value: approx(est.seconds).replace("about ", "~") },
                ].map(({ icon: Icon, label, value }) => (
                  <div key={label} className="rounded-xl border border-white/[0.07] bg-white/[0.03] p-3">
                    <Icon className="w-4 h-4 text-purple-300" />
                    <p className="text-[11px] text-slate-500 mt-2">{label}</p>
                    <p className="text-base font-semibold text-slate-50 tabular-nums">{value}</p>
                  </div>
                ))}
              </div>
              <dl className="space-y-3 text-sm">
                {data.videos.map((v) => (
                  <div key={v.id} className="flex items-start gap-3">
                    <span className="w-4" />
                    <dt className="text-slate-400 w-28 shrink-0">File</dt>
                    <dd className="text-slate-300 text-xs break-all">
                      {v.filename} · {v.width && v.height ? `${v.width}×${v.height} · ` : ""}
                      {formatBytes(v.file_size)}
                    </dd>
                  </div>
                ))}
                {data.source && (
                  <div className="flex items-start gap-3">
                    <Link2 className="w-4 h-4 text-slate-500 mt-0.5" />
                    <dt className="text-slate-400 w-28 shrink-0">Source</dt>
                    <dd className="text-xs break-all">
                      <a href={data.source.url} target="_blank" rel="noopener noreferrer" className="text-purple-300 hover:text-purple-200 underline underline-offset-2">
                        {data.source.title || data.source.url}
                      </a>
                    </dd>
                  </div>
                )}
                <div className="flex items-start gap-3">
                  <Clock className="w-4 h-4 text-slate-500 mt-0.5" />
                  <dt className="text-slate-400 w-28 shrink-0">Estimated time</dt>
                  <dd>
                    <span className="text-slate-100">{approx(est.seconds)}</span>
                    <span className="text-slate-500 text-xs"> (likely {range(est.low, est.high)})</span>
                    <p className="text-xs text-slate-500 mt-1">{basisText}</p>
                  </dd>
                </div>
              </dl>

              <ul className="mt-4 space-y-2 text-xs text-slate-400 list-disc pl-5">
                <li>
                  Whisper model: <b className="text-slate-300">{est.model}</b> (change in Settings).{" "}
                  {!est.model_downloaded && (
                    <span className="text-amber-300">
                      First use downloads it (~{est.model_download_mb} MB) to D:; that download time isn't included above.
                    </span>
                  )}
                </li>
                {(data.queue_ahead.analyses > 0 || data.queue_ahead.exports > 0) && (
                  <li className="text-amber-300">
                    Waits for {data.queue_ahead.analyses} analysis and {data.queue_ahead.exports} export job(s) already queued (one job runs at a time
                    to stay within 8 GB of RAM).
                  </li>
                )}
                <li>
                  Finds up to {clipCount ?? data.settings.max_clips} clips of {data.settings.min_clip_duration}–{data.settings.max_clip_duration} s.
                  Fewer are returned when the video doesn't have that many strong, separate moments (no padding with weak clips).
                </li>
                {data.existing_clips.total > 0 && (
                  <li>
                    Re-analysis: {data.existing_clips.replaceable} untouched suggestion(s) will be replaced; {data.existing_clips.kept} clip(s) you
                    approved, rejected, edited or exported are kept.
                  </li>
                )}
              </ul>

              <div className="mt-4 grid sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs text-slate-400 mb-1">How many clips</label>
                  <div className="flex flex-wrap gap-2">
                    {[null, 5, 10, 15, 20, 30].map((n) => (
                      <button key={n ?? "default"} type="button" disabled={starting} onClick={() => setClipCount(n)}
                        className={"px-3 py-1.5 rounded-lg text-xs border " + (clipCount === n ? "bg-purple-600/20 border-purple-500 text-white" : "bg-slate-800 border-slate-700 text-slate-300 hover:border-slate-500")}>
                        {n == null ? `Settings (${data.settings.max_clips})` : n}
                      </button>
                    ))}
                    <input type="number" min={1} max={50} placeholder="other" disabled={starting}
                      className="w-20 px-2 py-1.5 rounded-lg text-xs bg-slate-800 border border-slate-700 text-slate-200"
                      value={clipCount != null && ![5, 10, 15, 20, 30].includes(clipCount) ? clipCount : ""}
                      onChange={(e) => { const v = parseInt(e.target.value); setClipCount(Number.isFinite(v) ? Math.max(1, Math.min(50, v)) : null) }} />
                  </div>
                  {data.existing_clips.total > 0 && (
                    <label className="flex items-center gap-2 mt-2 text-xs text-slate-300">
                      <input type="checkbox" checked={keepExisting} disabled={starting} onChange={(e) => setKeepExisting(e.target.checked)} />
                      Keep all {data.existing_clips.total} current clips and find additional ones
                    </label>
                  )}
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Speed</label>
                  <div className="flex flex-wrap gap-2">
                    {([[null, "Settings"], ["fast", "Fast"], ["balanced", "Balanced"], ["high", "High quality"]] as const).map(([k, label]) => (
                      <button key={k ?? "default"} type="button" disabled={starting} onClick={() => setMode(k)}
                        className={"px-3 py-1.5 rounded-lg text-xs border " + (mode === k ? "bg-purple-600/20 border-purple-500 text-white" : "bg-slate-800 border-slate-700 text-slate-300 hover:border-slate-500")}>
                        {label}
                      </button>
                    ))}
                  </div>
                  <p className="text-[11px] text-slate-500 mt-1">
                    {mode === "fast" ? "Fastest transcription (beam 1); renders at 720p." : mode === "high" ? "Most careful transcription (beam 5); slower." : "Beam 2 transcription; renders at 1080p."}
                  </p>
                </div>
              </div>

              <div className="mt-4">
                <label className="block text-xs text-slate-400 mb-1">Clip length</label>
                <div className="flex flex-wrap gap-2">
                  {([[null, `Settings (${data.settings.min_clip_duration}-${data.settings.max_clip_duration} s)`] as const, ...Object.entries(data.length_presets)]).map(
                    ([key, label]) => (
                      <button
                        key={key ?? "default"}
                        type="button"
                        disabled={starting}
                        onClick={() => setLengthPreset(key as LengthPreset | null)}
                        className={
                          "px-3 py-1.5 rounded-lg text-xs border " +
                          (lengthPreset === key ? "bg-purple-600/20 border-purple-500 text-white" : "bg-slate-800 border-slate-700 text-slate-300 hover:border-slate-500")
                        }
                      >
                        {label}
                      </button>
                    ),
                  )}
                </div>
              </div>

              {(est.transcript_reusable || retranscribe) && (
                <div className="mt-4">
                  <Toggle
                    label="Transcribe again"
                    description="Off: reuse the saved transcript (much faster)"
                    checked={retranscribe}
                    onChange={setRetranscribe}
                    disabled={starting}
                  />
                </div>
              )}

              {data.speakers.available ? (
                <div className="mt-4">
                  <Toggle
                    label="Detect speakers (experimental)"
                    description={
                      data.speakers.done && !retranscribe
                        ? `Already done for this video (${data.speakers.found.join(", ")} speaker(s) found); reused unless you change the count`
                        : `Who speaks when. Adds ${approx(data.speakers.extra_seconds)}. Helps clip choice in interviews and podcasts`
                    }
                    checked={detectSpeakers ?? data.speakers.default_on}
                    onChange={setDetectSpeakers}
                    disabled={starting}
                  />
                  {(detectSpeakers ?? data.speakers.default_on) && (
                    <div className="flex items-center gap-2 ml-1">
                      <span className="text-xs text-slate-400">Number of speakers</span>
                      <select
                        value={numSpeakers ?? ""}
                        onChange={(e) => setNumSpeakers(e.target.value ? parseInt(e.target.value) : null)}
                        className="bg-slate-900 border border-slate-600 rounded px-2 py-1 text-slate-100 text-xs outline-none"
                      >
                        <option value="">Detect automatically</option>
                        {[1, 2, 3, 4, 5, 6].map((n) => (
                          <option key={n} value={n}>
                            {n}
                          </option>
                        ))}
                      </select>
                      <span className="text-[11px] text-slate-500">Setting it when you know it is more accurate.</span>
                    </div>
                  )}
                </div>
              ) : (
                <p className="mt-4 text-[11px] text-slate-500">Speaker detection: optional models not installed.</p>
              )}

              {noAudio && (
                <p className="mt-4 text-sm text-amber-300 flex gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  This video has no audio track, so there's no speech to analyse. Import a version with sound.
                </p>
              )}
              {badFile && <p className="mt-4 text-sm text-red-400">The video file can't be read. Try uploading it again.</p>}
              {data.already_running_job && (
                <p className="mt-4 text-sm text-blue-300">
                  Analysis is already running for this project.{" "}
                  <button className="underline" onClick={() => navigate(`/clip-finder?project=${projectId}`)}>
                    Watch progress
                  </button>
                </p>
              )}

              <div className="flex gap-3 mt-6">
                <Button size="lg" variant="gradient" leftIcon={<Sparkles className="w-4 h-4" />} onClick={start} disabled={!data.can_analyse || starting} isLoading={starting} className="flex-1">
                  Start AI Analysis
                </Button>
                <Button size="lg" leftIcon={<X className="w-4 h-4" />} variant="outline" onClick={cancel} disabled={starting}>
                  Cancel
                </Button>
              </div>
              <p className="text-xs text-slate-500 mt-3">Cancel keeps the video in this project. You can start analysis later.</p>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  )
}
