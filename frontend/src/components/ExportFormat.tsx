import { useEffect, useState } from "react"
import { api, type AspectRatio, type BrandKit, type Resolution } from "../api"

export interface FormatValue {
  aspect: AspectRatio
  resolution: Resolution
  fps: 30 | 60
  /** "" = no branding */
  brandKitId: string
}

/** Quick presets. Upload limits change; these were the published ones in 2025. */
export const PLATFORM_PRESETS: { id: string; label: string; aspect: AspectRatio; maxSeconds?: number; note: string }[] = [
  { id: "shorts", label: "YouTube Shorts", aspect: "9:16", maxSeconds: 180, note: "9:16 · up to 3 min" },
  { id: "reels", label: "Instagram Reels", aspect: "9:16", maxSeconds: 180, note: "9:16 · up to 3 min" },
  { id: "tiktok", label: "TikTok", aspect: "9:16", maxSeconds: 600, note: "9:16 · up to 10 min" },
  { id: "youtube", label: "YouTube video", aspect: "16:9", note: "16:9 landscape" },
  { id: "square", label: "Square post", aspect: "1:1", note: "1:1 feed post" },
]

/** Loads the brand kits once; returns [kits, defaultKitId]. */
export const useBrandKits = () => {
  const [kits, setKits] = useState<BrandKit[]>([])
  const [defaultId, setDefaultId] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  useEffect(() => {
    api
      .brandKits()
      .then((d) => {
        setKits(d.kits)
        setDefaultId(d.default_kit_id)
      })
      .catch(() => undefined)
      .finally(() => setLoaded(true))
  }, [])
  return { kits, defaultId, loaded }
}

const selectCls = "w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 text-sm outline-none"

/**
 * Platform presets + resolution + frame rate + brand kit.
 * `durations` (seconds) are used only to warn about platform length limits.
 */
export const ExportFormat = ({
  value,
  onChange,
  kits,
  durations = [],
  showAspect = false,
}: {
  value: FormatValue
  onChange: (v: FormatValue) => void
  kits: BrandKit[]
  durations?: number[]
  showAspect?: boolean
}) => {
  const [preset, setPreset] = useState<string>("")
  const p = PLATFORM_PRESETS.find((x) => x.id === preset)
  const tooLong = p?.maxSeconds ? durations.filter((d) => d > p.maxSeconds!).length : 0
  const kit = kits.find((k) => k.id === value.brandKitId)

  return (
    <div className="space-y-4">
      <div>
        <label className="block text-sm font-medium text-slate-300 mb-1">Made for</label>
        <div className="flex flex-wrap gap-2">
          {PLATFORM_PRESETS.map((x) => (
            <button
              key={x.id}
              type="button"
              title={x.note}
              onClick={() => {
                setPreset(x.id)
                onChange({ ...value, aspect: x.aspect, resolution: "1080" })
              }}
              className={
                "px-2.5 py-1 rounded-lg border text-xs " +
                (preset === x.id && value.aspect === x.aspect ? "bg-purple-600/20 text-white border-purple-500" : "bg-slate-800 text-slate-300 border-slate-700 hover:border-slate-600")
              }
            >
              {x.label}
            </button>
          ))}
        </div>
        {p && <p className="text-[11px] text-slate-500 mt-1">{p.note} (limits can change; check the app before posting)</p>}
        {tooLong > 0 && (
          <p className="text-[11px] text-amber-300 mt-1">
            {tooLong === 1 && durations.length === 1 ? "This clip is" : `${tooLong} clip(s) are`} longer than {Math.round(p!.maxSeconds! / 60)} min, the {p!.label} limit.
          </p>
        )}
      </div>
      <div className={`grid gap-3 ${showAspect ? "grid-cols-3" : "grid-cols-2"}`}>
        {showAspect && (
          <div>
            <label className="block text-xs text-slate-400 mb-1">Shape</label>
            <select value={value.aspect} onChange={(e) => onChange({ ...value, aspect: e.target.value as AspectRatio })} className={selectCls}>
              <option value="9:16">9:16 vertical</option>
              <option value="1:1">1:1 square</option>
              <option value="16:9">16:9 landscape</option>
            </select>
          </div>
        )}
        <div>
          <label className="block text-xs text-slate-400 mb-1">Resolution</label>
          <select value={value.resolution} onChange={(e) => onChange({ ...value, resolution: e.target.value as Resolution })} className={selectCls}>
            <option value="1080">1080p</option>
            <option value="720">720p</option>
          </select>
        </div>
        <div>
          <label className="block text-xs text-slate-400 mb-1">Frame rate</label>
          <select value={value.fps} onChange={(e) => onChange({ ...value, fps: parseInt(e.target.value) === 60 ? 60 : 30 })} className={selectCls}>
            <option value={30}>30 fps</option>
            <option value={60}>60 fps*</option>
          </select>
        </div>
      </div>
      {value.fps === 60 && <p className="text-[11px] text-slate-500 -mt-2">* only if the original video is 50/60 fps; otherwise 30 fps is used (no fake frames).</p>}
      <div>
        <label className="block text-xs text-slate-400 mb-1">Brand kit</label>
        <select value={value.brandKitId} onChange={(e) => onChange({ ...value, brandKitId: e.target.value })} className={selectCls}>
          <option value="">No branding</option>
          {kits.map((k) => (
            <option key={k.id} value={k.id}>
              {k.name}
            </option>
          ))}
        </select>
        {kit && (
          <p className="text-[11px] text-slate-500 mt-1">
            {[
              kit.logo ? `logo ${kit.logo_position.replace("-", " ")}` : null,
              kit.use_caption_colors ? "brand caption colours" : null,
              kit.intro ? `intro ${kit.intro.duration.toFixed(1)} s` : null,
              kit.outro ? `outro ${kit.outro.duration.toFixed(1)} s` : null,
            ]
              .filter(Boolean)
              .join(" · ") || "This kit is empty: add a logo or intro in Settings"}
          </p>
        )}
        {kits.length === 0 && <p className="text-[11px] text-slate-500 mt-1">Create a brand kit in Settings to add a logo, colours or an intro/outro.</p>}
      </div>
    </div>
  )
}
