import { useEffect, useMemo, useState } from "react"
import { Layers, XCircle, CheckCircle2, Loader2, Clock } from "lucide-react"
import { Button, Card, CardHeader, CardTitle, CardDescription, CardContent, Toggle } from "./ui"
import { ExportFormat, useBrandKits, type FormatValue } from "./ExportFormat"
import { api, errorMessage, type BatchExportItem, type Clip, type Quality, type ReframeMode, type Settings } from "../api"

/**
 * "Export all approved clips" of one project with one set of options.
 * The exports run one after another on the background worker.
 */
export const BatchExport = ({ clips, projectNames, onFinished }: { clips: Clip[]; projectNames: Record<number, string>; onFinished: () => void }) => {
  const { kits } = useBrandKits()
  const ready = useMemo(() => clips.filter((c) => c.status === "approved" || c.status === "exported"), [clips])
  const projectIds = useMemo(() => [...new Set(ready.map((c) => c.project_id))], [ready])
  const [projectId, setProjectId] = useState<number | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [format, setFormat] = useState<FormatValue>({ aspect: "9:16", resolution: "1080", fps: 30, brandKitId: "" })
  const [quality, setQuality] = useState<Quality>("medium")
  const [captions, setCaptions] = useState(true)
  const [reframe, setReframe] = useState<ReframeMode>("auto")
  const [pauses, setPauses] = useState(false)
  const [normalize, setNormalize] = useState(true)
  const [onlyNew, setOnlyNew] = useState(false)
  const [items, setItems] = useState<BatchExportItem[]>([])
  const [skipped, setSkipped] = useState<string[]>([])
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .getSettings()
      .then((s) => {
        setSettings(s)
        setFormat({ aspect: s.aspect_ratio, resolution: s.export_resolution ?? "1080", fps: s.export_fps === 60 ? 60 : 30, brandKitId: s.brand_kit_id ?? "" })
        setQuality(s.video_quality)
        setCaptions(s.burn_subtitles)
        setReframe(s.reframe_mode ?? "auto")
        setPauses(s.remove_pauses)
        setNormalize(s.normalize_audio)
      })
      .catch((e) => setError(errorMessage(e)))
  }, [])

  useEffect(() => {
    if (projectId == null || !projectIds.includes(projectId)) setProjectId(projectIds[0] ?? null)
  }, [projectIds])

  const selected = ready.filter((c) => c.project_id === projectId && (!onlyNew || c.status === "approved"))
  const active = items.some((i) => i.status === "pending" || i.status === "processing")

  // Poll the batch while anything is waiting or rendering
  useEffect(() => {
    if (!active) return
    const ids = items.map((i) => i.export_id)
    const t = window.setInterval(async () => {
      try {
        const next = await api.batchStatus(ids)
        setItems(next)
        if (!next.some((i) => i.status === "pending" || i.status === "processing")) onFinished()
      } catch {
        /* keep polling; the backend may be busy */
      }
    }, 2000)
    return () => window.clearInterval(t)
  }, [active, items.map((i) => i.export_id).join(",")])

  const start = async () => {
    if (projectId == null || selected.length === 0) return
    setStarting(true)
    setError(null)
    setSkipped([])
    try {
      const r = await api.batchExport(
        projectId,
        {
          aspect_ratio: format.aspect,
          resolution: format.resolution,
          fps: format.fps,
          brand_kit_id: format.brandKitId,
          video_quality: quality,
          burn_subtitles: captions,
          reframe,
          tighten: { remove_pauses: pauses, max_pause: settings?.max_pause ?? 0.6, remove_fillers: settings?.remove_fillers ?? false },
          normalize_audio: normalize,
        },
        selected.map((c) => c.id),
      )
      setItems(r.queued)
      setSkipped(r.skipped.map((s) => `${s.clip_title || `Clip ${s.clip_id}`}: ${s.reason}`))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setStarting(false)
    }
  }

  const cancel = async () => {
    try {
      await api.batchCancel(items.map((i) => i.export_id))
      setItems(await api.batchStatus(items.map((i) => i.export_id)))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  if (ready.length === 0) return null
  const done = items.filter((i) => i.status === "completed").length

  return (
    <Card>
      <CardHeader>
        <CardTitle>Export all approved clips</CardTitle>
        <CardDescription>Same options for every clip. They are rendered one at a time, so the PC stays usable.</CardDescription>
      </CardHeader>
      <CardContent>
        <div className="grid grid-cols-1 lg:grid-cols-[3fr_2fr] gap-6">
          <div className="space-y-4">
            {projectIds.length > 1 && (
              <div>
                <label className="block text-xs text-slate-400 mb-1">Project</label>
                <select
                  value={projectId ?? ""}
                  onChange={(e) => setProjectId(parseInt(e.target.value))}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 text-sm outline-none"
                >
                  {projectIds.map((id) => (
                    <option key={id} value={id}>
                      {projectNames[id] ?? `Project ${id}`}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <ExportFormat value={format} onChange={setFormat} kits={kits} durations={selected.map((c) => c.duration)} showAspect />
          </div>
          <div>
            <Toggle label="Burn in captions" description="Each clip keeps its own caption style" checked={captions} onChange={setCaptions} />
            <Toggle label="Remove pauses" description={`Silent gaps longer than ${settings?.max_pause ?? 0.6} s`} checked={pauses} onChange={setPauses} />
            <Toggle label="Normalise loudness" description="About −14 LUFS" checked={normalize} onChange={setNormalize} />
            <Toggle label="Only clips not exported yet" description="Skip clips that already have an export" checked={onlyNew} onChange={setOnlyNew} />
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2 gap-3 mt-2">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Framing</label>
                <select value={reframe} onChange={(e) => setReframe(e.target.value as ReframeMode)} className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 text-sm outline-none">
                  <option value="auto">Auto (follow faces)</option>
                  <option value="center">Centre crop</option>
                  <option value="follow">Follow main face</option>
                  <option value="split">Two people stacked (9:16)</option>
                </select>
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Quality</label>
                <select value={quality} onChange={(e) => setQuality(e.target.value as Quality)} className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 text-sm outline-none">
                  <option value="low">Low</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                </select>
              </div>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 mt-6">
          <Button leftIcon={<Layers className="w-4 h-4" />} onClick={start} isLoading={starting} disabled={starting || active || selected.length === 0}>
            Export {selected.length} clip{selected.length === 1 ? "" : "s"}
          </Button>
          {active && (
            <Button variant="outline" leftIcon={<XCircle className="w-4 h-4" />} onClick={cancel}>
              Cancel waiting
            </Button>
          )}
          {items.length > 0 && (
            <span className="text-sm text-slate-400">
              {done} of {items.length} done
            </span>
          )}
        </div>

        {items.length > 0 && (
          <div className="mt-4 divide-y divide-slate-700/60">
            {items.map((i) => (
              <div key={i.export_id} className="py-2 flex items-center gap-3 text-sm">
                {i.status === "completed" ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                ) : i.status === "processing" ? (
                  <Loader2 className="w-4 h-4 text-blue-300 animate-spin shrink-0" />
                ) : i.status === "pending" ? (
                  <Clock className="w-4 h-4 text-slate-500 shrink-0" />
                ) : (
                  <XCircle className={"w-4 h-4 shrink-0 " + (i.status === "failed" ? "text-red-400" : "text-slate-500")} />
                )}
                <span className="flex-1 truncate text-slate-200">{i.clip_title || `Clip ${i.clip_id}`}</span>
                <span className={"text-xs " + (i.status === "failed" ? "text-red-400" : "text-slate-500")} title={i.message ?? ""}>
                  {i.status === "completed" ? "Done" : i.status === "processing" ? "Rendering…" : i.status === "pending" ? "Waiting" : i.status === "failed" ? "Failed" : "Cancelled"}
                </span>
                {(i.status === "failed" || i.status === "cancelled") && (
                  <button
                    type="button"
                    className="text-xs text-purple-300 hover:text-purple-200"
                    onClick={async () => {
                      try {
                        const r = await api.retryExport(i.export_id)
                        setItems((cur) => cur.map((x) => (x.export_id === i.export_id ? { ...x, ...r, clip_title: i.clip_title } : x)))
                      } catch (e) {
                        setError(errorMessage(e))
                      }
                    }}
                  >
                    Retry
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
        {items.some((i) => i.status === "failed") && (
          <p className="text-xs text-red-400 mt-2">Hover “Failed” to see why. The other clips are not affected.</p>
        )}
        {skipped.length > 0 && <p className="text-xs text-amber-300 mt-2">Skipped: {skipped.join("; ")}</p>}
        {error && <p className="text-xs text-red-400 mt-2">{error}</p>}
      </CardContent>
    </Card>
  )
}
