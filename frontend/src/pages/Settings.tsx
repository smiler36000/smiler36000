import React, { useEffect, useState } from "react"
import { Save, AlertCircle, CheckCircle2 } from "lucide-react"
import { PageHeader, Button, Card, CardHeader, CardTitle, CardDescription, CardContent, Toggle, SkeletonText } from "../components/ui"
import { api, errorMessage, type AspectRatio, type Quality, type Resolution, type Settings as SettingsT } from "../api"
import { BrandKitPanel } from "../components/BrandKitPanel"

const MODELS: { id: SettingsT["whisper_model"]; text: string }[] = [
  { id: "tiny", text: "Fastest, ~75 MB, lowest RAM" },
  { id: "base", text: "Balanced, ~145 MB" },
  { id: "small", text: "Most accurate, ~480 MB, slower" },
]

const numberInput = (label: string, value: number, onChange: (v: number) => void, min: number, max: number) => (
  <div>
    <label className="block text-sm font-medium text-slate-300 mb-1">{label}</label>
    <input
      type="number"
      min={min}
      max={max}
      value={value}
      onChange={(e) => onChange(parseInt(e.target.value) || 0)}
      className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none focus:ring-2 focus:ring-purple-500"
    />
  </div>
)

export const Settings = () => {
  const [s, setS] = useState<SettingsT | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    api.getSettings().then(setS).catch((e) => setError(errorMessage(e)))
  }, [])

  const set = <K extends keyof SettingsT>(key: K, value: SettingsT[K]) => {
    setSaved(false)
    setS((cur) => (cur ? { ...cur, [key]: value } : cur))
  }

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!s) return
    setSaving(true)
    setError(null)
    try {
      // brand_kit_id is set by the Brand kits panel itself
      const { info: _info, caption_styles: _styles, brand_kit_id: _kit, read_only: _ro, personal: _p, server_fields: _sf,
        can_edit_server: _ces, ...changes } = s
      // Server mode: only an administrator changes the server-wide fields
      if (s.personal && !s.can_edit_server) for (const k of s.server_fields || []) delete (changes as any)[k]
      setS(await api.saveSettings(changes))
      setSaved(true)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  const locked = !!s?.personal && !s?.can_edit_server

  if (!s) {
    return <div className="text-slate-50 max-w-xl">{error ? <p className="text-red-400">{error}</p> : <SkeletonText lines={5} />}</div>
  }

  return (
    <div className="pb-8 max-w-4xl">
      <PageHeader title="Settings" subtitle={s.personal
        ? "Your defaults for analysis, captions and exports. Saved to your account; other people on this server have their own."
        : "Defaults for analysis, captions and exports. Saved to settings.json in ClipPilotData on D:."} />
      {locked && (
        <div className="mb-6 p-4 rounded-xl border border-sky-400/25 bg-sky-500/10 text-sm text-sky-200">
          The transcription model and speaker detection apply to everyone on this server, so only an administrator
          can change them. Everything else on this page is yours to set.
        </div>
      )}
      <nav className="flex gap-2 overflow-x-auto pb-2 mb-6 sticky top-0 z-10 bg-slate-950/90 backdrop-blur py-2">
          <a href="#ai" className="px-3 h-8 inline-flex items-center rounded-full text-xs font-medium border border-white/[0.1] text-slate-300 hover:text-white hover:border-white/25 whitespace-nowrap">AI Transcription</a>
          <a href="#detection" className="px-3 h-8 inline-flex items-center rounded-full text-xs font-medium border border-white/[0.1] text-slate-300 hover:text-white hover:border-white/25 whitespace-nowrap">Clip Detection</a>
          <a href="#export" className="px-3 h-8 inline-flex items-center rounded-full text-xs font-medium border border-white/[0.1] text-slate-300 hover:text-white hover:border-white/25 whitespace-nowrap">Export Defaults</a>
          <a href="#format" className="px-3 h-8 inline-flex items-center rounded-full text-xs font-medium border border-white/[0.1] text-slate-300 hover:text-white hover:border-white/25 whitespace-nowrap">Export Format</a>
          <a href="#audio" className="px-3 h-8 inline-flex items-center rounded-full text-xs font-medium border border-white/[0.1] text-slate-300 hover:text-white hover:border-white/25 whitespace-nowrap">Pauses & Audio</a>
          <a href="#captions" className="px-3 h-8 inline-flex items-center rounded-full text-xs font-medium border border-white/[0.1] text-slate-300 hover:text-white hover:border-white/25 whitespace-nowrap">Caption Defaults</a>
          <a href="#storage" className="px-3 h-8 inline-flex items-center rounded-full text-xs font-medium border border-white/[0.1] text-slate-300 hover:text-white hover:border-white/25 whitespace-nowrap">System</a>
          <a href="#brand" className="px-3 h-8 inline-flex items-center rounded-full text-xs font-medium border border-white/[0.1] text-slate-300 hover:text-white hover:border-white/25 whitespace-nowrap">Brand kits</a>
      </nav>
      <div className="hidden">
      <p className="text-slate-400 mt-1 mb-8">Saved to settings.json in your ClipPilotData folder</p>
      </div>

      <form onSubmit={save} className="space-y-6">
        <Card id="ai" className="scroll-mt-6">
          <CardHeader>
            <CardTitle>AI Transcription</CardTitle>
            <CardDescription>Whisper runs locally on the CPU. A new model downloads once on first use.</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {MODELS.map((m) => (
                <button
                  type="button"
                  key={m.id}
                  onClick={() => set("whisper_model", m.id)}
                  disabled={locked}
                  className={
                    "text-left px-4 py-3 rounded-lg border transition-all " +
                    (s.whisper_model === m.id ? "bg-purple-600/20 border-purple-500 text-white" : "bg-slate-800 border-slate-600 text-slate-300 hover:bg-slate-700")
                  }
                >
                  <span className="font-medium capitalize">{m.id}</span>
                  <p className="text-xs text-slate-400 mt-1">{m.text}</p>
                </button>
              ))}
            </div>
            <p className="text-xs text-slate-500 mt-3">On 8 GB of RAM, tiny or base is recommended.</p>
            <div className="mt-4 pt-4 border-t border-slate-700">
              <Toggle
                label="Detect speakers by default (experimental)"
                description="Who speaks when, for interviews and podcasts. Runs after transcription (about 0.2× the video length, ~200 MB RAM). You can switch it per video on the Ready-to-analyse screen."
                checked={s.detect_speakers}
                onChange={(v) => set("detect_speakers", v)}
                disabled={locked}
              />
            </div>
          </CardContent>
        </Card>

        <Card id="detection" className="scroll-mt-6">
          <CardHeader>
            <CardTitle>Clip Detection</CardTitle>
            <CardDescription>Applied the next time a video is analysed</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              {numberInput("Min length (s)", s.min_clip_duration, (v) => set("min_clip_duration", v), 5, 120)}
              {numberInput("Ideal length (s)", s.target_clip_duration, (v) => set("target_clip_duration", v), 5, 180)}
              {numberInput("Max length (s)", s.max_clip_duration, (v) => set("max_clip_duration", v), 10, 180)}
              {numberInput("Clips per video", s.max_clips, (v) => set("max_clips", v), 1, 20)}
            </div>
          </CardContent>
        </Card>

        <Card id="export" className="scroll-mt-6">
          <CardHeader>
            <CardTitle>Export Defaults</CardTitle>
            <CardDescription>Pre-selected in the Clip Editor; you can change them per clip</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Aspect ratio</label>
                <select
                  value={s.aspect_ratio}
                  onChange={(e) => set("aspect_ratio", e.target.value as AspectRatio)}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
                >
                  <option value="9:16">9:16 Vertical (1080×1920)</option>
                  <option value="1:1">1:1 Square (1080×1080)</option>
                  <option value="16:9">16:9 Landscape (1920×1080)</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Framing</label>
                <select
                  value={s.reframe_mode}
                  onChange={(e) => set("reframe_mode", e.target.value as SettingsT["reframe_mode"])}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
                >
                  <option value="auto">Auto: follow faces when found</option>
                  <option value="follow">Follow the main face</option>
                  <option value="split">Two people stacked (9:16)</option>
                  <option value="center">Centre crop</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Quality</label>
                <select
                  value={s.video_quality}
                  onChange={(e) => set("video_quality", e.target.value as Quality)}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
                >
                  <option value="low">Low (smaller files)</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                </select>
              </div>
            </div>
            <div className="mt-5">
              <Toggle label="Burn in captions" description="Word-timed captions from the transcript" checked={s.burn_subtitles} onChange={(v) => set("burn_subtitles", v)} />
            </div>
          </CardContent>
        </Card>

        <Card id="format" className="scroll-mt-6">
          <CardHeader>
            <CardTitle>Export Format</CardTitle>
            <CardDescription>Defaults for exports; each export can change them</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Resolution</label>
                <select
                  value={s.export_resolution}
                  onChange={(e) => set("export_resolution", e.target.value as Resolution)}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
                >
                  <option value="1080">1080p (Full HD)</option>
                  <option value="720">720p (smaller, faster)</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Frame rate</label>
                <select
                  value={s.export_fps}
                  onChange={(e) => set("export_fps", parseInt(e.target.value) === 60 ? 60 : 30)}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
                >
                  <option value={30}>30 fps</option>
                  <option value={60}>60 fps when the video has it</option>
                </select>
                <p className="text-[11px] text-slate-500 mt-1">60 fps is only used for 50/60 fps videos; others export at 30 fps.</p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card id="audio" className="scroll-mt-6">
          <CardHeader>
            <CardTitle>Pauses &amp; Audio</CardTitle>
            <CardDescription>Defaults for exports; each export can change them in the Clip Editor</CardDescription>
          </CardHeader>
          <CardContent>
            <Toggle label="Remove pauses" description="Cut silent gaps between words" checked={s.remove_pauses} onChange={(v) => set("remove_pauses", v)} />
            <div className="flex items-center gap-2 mb-3 ml-1">
              <span className="text-xs text-slate-400">Pauses longer than</span>
              <select
                value={s.max_pause}
                onChange={(e) => set("max_pause", parseFloat(e.target.value))}
                className="bg-slate-900 border border-slate-600 rounded px-2 py-1 text-slate-100 text-xs outline-none"
              >
                {[0.4, 0.6, 0.8, 1.0, 1.5].map((v) => (
                  <option key={v} value={v}>
                    {v} s
                  </option>
                ))}
              </select>
            </div>
            <Toggle label="Remove filler words" description='"um", "uh"… where Whisper transcribed them' checked={s.remove_fillers} onChange={(v) => set("remove_fillers", v)} />
            <Toggle label="Normalise loudness" description="About −14 LUFS" checked={s.normalize_audio} onChange={(v) => set("normalize_audio", v)} />
          </CardContent>
        </Card>

        <Card id="captions" className="scroll-mt-6">
          <CardHeader>
            <CardTitle>Caption Defaults</CardTitle>
            <CardDescription>Used for new clips; each clip can change them in the Clip Editor</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Style</label>
                <select
                  value={s.caption_style}
                  onChange={(e) => set("caption_style", e.target.value as SettingsT["caption_style"])}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
                >
                  {Object.entries(s.caption_styles ?? {}).map(([k, label]) => (
                    <option key={k} value={k}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Position</label>
                <select
                  value={s.caption_position}
                  onChange={(e) => set("caption_position", e.target.value as SettingsT["caption_position"])}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
                >
                  <option value="bottom">Lower third</option>
                  <option value="middle">Middle</option>
                  <option value="top">Top</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-300 mb-1">Size</label>
                <select
                  value={s.caption_size}
                  onChange={(e) => set("caption_size", e.target.value as SettingsT["caption_size"])}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 outline-none"
                >
                  <option value="small">Small</option>
                  <option value="medium">Medium</option>
                  <option value="large">Large</option>
                </select>
              </div>
            </div>
            <div className="mt-5">
              <Toggle label="Colour key words" description="Numbers and emphasis words get the accent colour" checked={s.caption_keywords} onChange={(v) => set("caption_keywords", v)} />
              <Toggle label="UPPER CASE captions" checked={s.caption_uppercase} onChange={(v) => set("caption_uppercase", v)} />
            </div>
          </CardContent>
        </Card>

        {s.info && (
          <Card id="storage" className="scroll-mt-6">
            <CardHeader>
              <CardTitle>System</CardTitle>
              <CardDescription>Where ClipPilot keeps its files (set in .env)</CardDescription>
            </CardHeader>
            <CardContent>
              <dl className="grid grid-cols-1 md:grid-cols-[160px_1fr] gap-x-4 gap-y-2 text-sm">
                {Object.entries(s.info).map(([k, v]) => (
                  <React.Fragment key={k}>
                    <dt className="text-slate-400">{k.replace(/_/g, " ")}</dt>
                    <dd className="text-slate-200 font-mono text-xs break-all">{v}</dd>
                  </React.Fragment>
                ))}
              </dl>
            </CardContent>
          </Card>
        )}

        {error && (
          <div className="p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300 flex gap-3">
            <AlertCircle className="w-5 h-5 shrink-0" />
            {error}
          </div>
        )}
        <div className="flex items-center gap-4">
          <Button type="submit" leftIcon={<Save className="w-4 h-4" />} isLoading={saving}>
            Save Settings
          </Button>
          {saved && (
            <span className="text-sm text-emerald-400 flex items-center gap-1">
              <CheckCircle2 className="w-4 h-4" /> Saved
            </span>
          )}
        </div>
      </form>

      <div className="mt-8 scroll-mt-6" id="brand">
        <BrandKitPanel />
      </div>
    </div>
  )
}
