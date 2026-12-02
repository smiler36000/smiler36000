import { useEffect, useRef, useState } from "react"
import { Plus, Trash2, Upload, X, Star, Image as ImageIcon, Film } from "lucide-react"
import { Button, Card, CardHeader, CardTitle, CardDescription, CardContent, Toggle } from "./ui"
import { api, errorMessage, type BrandKit, type BrandKits, type LogoPosition } from "../api"

const POSITIONS: { value: LogoPosition; text: string }[] = [
  { value: "top-left", text: "Top left" },
  { value: "top-right", text: "Top right" },
  { value: "bottom-left", text: "Bottom left" },
  { value: "bottom-right", text: "Bottom right" },
]

/** 9:16 mock-up of where the logo will sit (same %-of-width maths as the renderer). */
export const LogoPreview = ({ kit, aspect = "9:16" }: { kit: BrandKit; aspect?: "9:16" | "1:1" | "16:9" }) => {
  const box = { "9:16": "w-36 aspect-[9/16]", "1:1": "w-48 aspect-square", "16:9": "w-64 aspect-video" }[aspect]
  const m = `${kit.logo_margin}%`
  const pos = kit.logo_position
  return (
    <div className={`relative ${box} rounded-lg overflow-hidden border border-slate-700 bg-gradient-to-br from-slate-600 via-slate-800 to-slate-900`}>
      <div className="absolute inset-x-0 bottom-[12%] text-center text-[9px] font-bold text-white/80">Caption text here</div>
      {kit.logo && (
        <img
          src={api.brandLogoUrl(kit)}
          alt="Logo position"
          className="absolute"
          style={{
            width: `${kit.logo_size}%`,
            opacity: kit.logo_opacity,
            top: pos.startsWith("top") ? `calc(${m} * var(--ar, 1))` : undefined,
            bottom: pos.startsWith("bottom") ? `calc(${m} * var(--ar, 1))` : undefined,
            left: pos.endsWith("left") ? m : undefined,
            right: pos.endsWith("right") ? m : undefined,
            // vertical margin in the renderer is a % of the WIDTH too
            ["--ar" as string]: aspect === "9:16" ? 9 / 16 : aspect === "16:9" ? 16 / 9 : 1,
          }}
        />
      )}
    </div>
  )
}

export const BrandKitPanel = () => {
  const [data, setData] = useState<BrandKits | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [kit, setKit] = useState<BrandKit | null>(null)
  const [busy, setBusy] = useState<string>("")
  const [error, setError] = useState<string | null>(null)
  const saveTimer = useRef<number | undefined>(undefined)
  const pending = useRef<{ id: string; changes: Partial<BrandKit> } | null>(null)

  const load = async (select?: string | null) => {
    try {
      const d = await api.brandKits()
      setData(d)
      const id = select !== undefined ? select : selected ?? d.default_kit_id ?? d.kits[0]?.id ?? null
      setSelected(id)
      setKit(d.kits.find((k) => k.id === id) ?? null)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  useEffect(() => {
    load()
    return () => {
      flush() // save anything still waiting when leaving the page
    }
  }, [])

  const flush = async () => {
    window.clearTimeout(saveTimer.current)
    const p = pending.current
    pending.current = null
    if (!p) return
    try {
      const saved = await api.updateBrandKit(p.id, p.changes)
      setData((d) => (d ? { ...d, kits: d.kits.map((k) => (k.id === saved.id ? saved : k)) } : d))
      setError(null)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const pick = async (id: string) => {
    await flush()
    setSelected(id)
    setKit(data?.kits.find((k) => k.id === id) ?? null)
    setError(null)
  }

  /** Update locally at once, save shortly after (sliders fire many changes). */
  const change = (changes: Partial<BrandKit>) => {
    if (!kit) return
    setKit({ ...kit, ...changes })
    // several quick changes (e.g. dragging two sliders) are saved together
    const prev = pending.current?.id === kit.id ? pending.current.changes : {}
    pending.current = { id: kit.id, changes: { ...prev, ...changes } }
    window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(flush, 400)
  }

  const create = async () => {
    setBusy("create")
    try {
      const k = await api.createBrandKit(`Brand ${(data?.kits.length ?? 0) + 1}`)
      await load(k.id)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const remove = async () => {
    if (!kit || !confirm(`Delete the brand kit "${kit.name}" and the logo/intro/outro uploaded to it?`)) return
    try {
      await api.deleteBrandKit(kit.id)
      await load(null)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const setDefault = async (id: string | null) => {
    try {
      await api.saveSettings({ brand_kit_id: id })
      setData((d) => (d ? { ...d, default_kit_id: id } : d))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const upload = async (slot: "logo" | "intro" | "outro", file: File | undefined) => {
    if (!kit || !file) return
    setBusy(slot)
    setError(null)
    try {
      const saved = await api.uploadBrandFile(kit.id, slot, file)
      setKit(saved)
      setData((d) => (d ? { ...d, kits: d.kits.map((k) => (k.id === saved.id ? saved : k)) } : d))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const clear = async (slot: "logo" | "intro" | "outro") => {
    if (!kit) return
    try {
      const saved = await api.removeBrandFile(kit.id, slot)
      setKit(saved)
      setData((d) => (d ? { ...d, kits: d.kits.map((k) => (k.id === saved.id ? saved : k)) } : d))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const isDefault = !!kit && data?.default_kit_id === kit.id

  return (
    <Card>
      <CardHeader>
        <CardTitle>Brand kits</CardTitle>
        <CardDescription>Logo watermark, caption colours and an optional intro/outro, added when you export. Stored on D:.</CardDescription>
      </CardHeader>
      <CardContent>
        <div className="flex flex-wrap gap-2 mb-4">
          {data?.kits.map((k) => (
            <button
              key={k.id}
              type="button"
              onClick={() => pick(k.id)}
              className={
                "px-3 py-1.5 rounded-lg border text-sm flex items-center gap-1 " +
                (k.id === selected ? "bg-purple-600/20 text-white border-purple-500" : "bg-slate-800 text-slate-300 border-slate-700 hover:border-slate-600")
              }
            >
              {data.default_kit_id === k.id && <Star className="w-3 h-3 text-amber-300" />}
              {k.name}
            </button>
          ))}
          <Button size="sm" variant="outline" leftIcon={<Plus className="w-4 h-4" />} onClick={create} isLoading={busy === "create"} disabled={busy !== ""}>
            New kit
          </Button>
        </div>

        {!kit ? (
          <p className="text-sm text-slate-400">No brand kit yet. Exports have no logo or intro until you create one.</p>
        ) : (
          <div className="space-y-5">
            <div className="flex flex-wrap items-end gap-3">
              <div className="flex-1 min-w-[12rem]">
                <label className="block text-xs text-slate-400 mb-1">Name</label>
                <input
                  value={kit.name}
                  onChange={(e) => change({ name: e.target.value })}
                  className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 text-sm outline-none focus:ring-2 focus:ring-purple-500"
                />
              </div>
              <Button size="sm" variant={isDefault ? "secondary" : "outline"} leftIcon={<Star className="w-4 h-4" />} onClick={() => setDefault(isDefault ? null : kit.id)}>
                {isDefault ? "Default for exports" : "Use by default"}
              </Button>
              <Button size="sm" variant="ghost" leftIcon={<Trash2 className="w-4 h-4" />} onClick={remove}>
                Delete
              </Button>
            </div>

            {/* Logo */}
            <div className="pt-4 border-t border-slate-700">
              <p className="text-sm font-medium text-slate-200 mb-3 flex items-center gap-2">
                <ImageIcon className="w-4 h-4" /> Logo watermark
              </p>
              <div className="flex flex-wrap gap-6">
                <LogoPreview kit={kit} />
                <div className="flex-1 min-w-[14rem] space-y-3">
                  <div className="flex gap-2">
                    <label className="inline-flex">
                      <input type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={(e) => upload("logo", e.target.files?.[0])} />
                      <span className="cursor-pointer inline-flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm bg-slate-700 text-slate-100 hover:bg-slate-600">
                        <Upload className="w-4 h-4" /> {busy === "logo" ? "Uploading…" : kit.logo ? "Replace logo" : "Upload logo"}
                      </span>
                    </label>
                    {kit.logo && (
                      <Button size="sm" variant="ghost" leftIcon={<X className="w-4 h-4" />} onClick={() => clear("logo")}>
                        Remove
                      </Button>
                    )}
                  </div>
                  <p className="text-[11px] text-slate-500">PNG with a transparent background works best. JPG/WebP also OK (max 5 MB).</p>
                  {kit.logo && (
                    <>
                      <div className="grid grid-cols-2 gap-2">
                        {POSITIONS.map((p) => (
                          <button
                            key={p.value}
                            type="button"
                            onClick={() => change({ logo_position: p.value })}
                            className={
                              "px-2 py-1 rounded border text-xs " +
                              (kit.logo_position === p.value ? "bg-purple-600/20 text-white border-purple-500" : "bg-slate-800 text-slate-300 border-slate-700")
                            }
                          >
                            {p.text}
                          </button>
                        ))}
                      </div>
                      <Slider label="Size" value={kit.logo_size} min={5} max={40} step={1} unit="% of width" onChange={(v) => change({ logo_size: v })} />
                      <Slider label="Opacity" value={Math.round(kit.logo_opacity * 100)} min={10} max={100} step={5} unit="%" onChange={(v) => change({ logo_opacity: v / 100 })} />
                      <Slider label="Margin" value={kit.logo_margin} min={0} max={15} step={0.5} unit="%" onChange={(v) => change({ logo_margin: v })} />
                      {kit.logo_position.startsWith("bottom") && (
                        <p className="text-[11px] text-amber-300">Bottom corners can overlap captions placed at the bottom.</p>
                      )}
                    </>
                  )}
                </div>
              </div>
            </div>

            {/* Caption colours */}
            <div className="pt-4 border-t border-slate-700">
              <Toggle
                label="Use brand caption colours"
                description="Replaces each clip's caption colours when exporting with this kit"
                checked={kit.use_caption_colors}
                onChange={(v) => change({ use_caption_colors: v })}
              />
              {kit.use_caption_colors && (
                <div className="flex gap-6 ml-1">
                  <ColorField label="Text" value={kit.text_color} onChange={(v) => change({ text_color: v })} />
                  <ColorField label="Highlight" value={kit.accent_color} onChange={(v) => change({ accent_color: v })} />
                </div>
              )}
            </div>

            {/* Intro / outro */}
            <div className="pt-4 border-t border-slate-700 space-y-3">
              <p className="text-sm font-medium text-slate-200 flex items-center gap-2">
                <Film className="w-4 h-4" /> Intro &amp; outro <span className="text-xs text-slate-500 font-normal">(optional, up to {data?.max_bumper_seconds ?? 15} s each)</span>
              </p>
              {(["intro", "outro"] as const).map((slot) => {
                const b = kit[slot]
                return (
                  <div key={slot} className="flex flex-wrap items-center gap-3">
                    <span className="w-14 text-sm text-slate-300 capitalize">{slot}</span>
                    {b ? (
                      <span className="text-xs text-slate-400">
                        {b.duration.toFixed(1)} s · {b.width}×{b.height} · {b.has_audio ? "with sound" : "no sound (silence added)"}
                      </span>
                    ) : (
                      <span className="text-xs text-slate-500">None</span>
                    )}
                    <label className="inline-flex">
                      <input type="file" accept="video/mp4,video/quicktime,video/webm,video/x-matroska,.mkv,.m4v" className="hidden" onChange={(e) => upload(slot, e.target.files?.[0])} />
                      <span className="cursor-pointer inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs bg-slate-700 text-slate-100 hover:bg-slate-600">
                        <Upload className="w-3 h-3" /> {busy === slot ? "Uploading…" : b ? "Replace" : "Upload"}
                      </span>
                    </label>
                    {b && (
                      <button type="button" onClick={() => clear(slot)} className="text-xs text-slate-400 hover:text-red-300">
                        Remove
                      </button>
                    )}
                  </div>
                )
              })}
              <p className="text-[11px] text-slate-500">
                Fitted to the export size without stretching (black bars if the shape differs). The logo and captions appear on the clip only, not on the intro/outro.
              </p>
            </div>
          </div>
        )}
        {error && <p className="text-xs text-red-400 mt-3">{error}</p>}
      </CardContent>
    </Card>
  )
}

const Slider = ({ label, value, min, max, step, unit, onChange }: { label: string; value: number; min: number; max: number; step: number; unit: string; onChange: (v: number) => void }) => (
  <label className="block">
    <span className="flex justify-between text-xs text-slate-400 mb-1">
      <span>{label}</span>
      <span>
        {value} {unit}
      </span>
    </span>
    <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(parseFloat(e.target.value))} className="w-full accent-purple-500" />
  </label>
)

const ColorField = ({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) => (
  <label className="flex items-center gap-2 text-xs text-slate-300">
    <input type="color" value={value} onChange={(e) => onChange(e.target.value.toUpperCase())} className="w-8 h-8 rounded bg-transparent border border-slate-600" />
    {label} <span className="text-slate-500">{value}</span>
  </label>
)
