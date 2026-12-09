import { useEffect, useRef, useState } from "react"
import {
  AlertTriangle, ArrowDown, ArrowUp, ArrowUpRight, Circle, Download, ImagePlus, Loader2, RefreshCw, Save, Square, Trash2, Type, Wand2,
} from "lucide-react"
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Toggle, cx } from "../ui"
import { api, errorMessage, type StudioFrame, type ThumbLayer, type ThumbSpec, type ThumbStyle } from "../../api"

const OVERLAYS = [
  ["none", "None"],
  ["darken", "Darken"],
  ["gradient_bottom", "Gradient (bottom)"],
  ["gradient_left", "Gradient (left)"],
  ["vignette", "Vignette"],
] as const

const clamp = (v: number, a = 0, b = 1) => Math.max(a, Math.min(b, v))

const newText = (text: string): ThumbLayer => ({
  type: "text", text: text || "YOUR TEXT", x: 0.05, y: 0.6, max_width: 0.5, size: 110, font: "Impact", color: "#FFFFFF",
  outline: 8, outline_color: "#000000", shadow: true, background: null, padding: 16, align: "left", uppercase: true, rotation: 0,
})

/** The layer's anchor points (fractions of the canvas) for the drag handles. */
function handles(l: ThumbLayer): { key: string; x: number; y: number }[] {
  if (l.type === "arrow") return [{ key: "start", x: l.x1, y: l.y1 }, { key: "end", x: l.x2, y: l.y2 }]
  return [{ key: "pos", x: l.x ?? 0, y: l.y ?? 0 }]
}

/**
 * 1280×720 thumbnail editor. The picture is always rendered by the backend
 * (Pillow) from the same spec that is exported, so the preview is exact.
 * Positions are edited by dragging handles over the preview.
 */
export const ThumbnailEditor = ({
  clipId,
  styles,
  fonts,
  suggestions,
  saved,
}: {
  clipId: number
  styles: Record<ThumbStyle, string>
  fonts: string[]
  suggestions: string[]
  saved: ThumbSpec | null
}) => {
  const [spec, setSpec] = useState<ThumbSpec | null>(saved)
  const [frames, setFrames] = useState<StudioFrame[] | null>(null)
  const [img, setImg] = useState<string | null>(null)
  const [warnings, setWarnings] = useState<string[]>([])
  const [rendering, setRendering] = useState(false)
  const [busy, setBusy] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [sel, setSel] = useState(0)
  const [pickT, setPickT] = useState(0)
  const [savedNote, setSavedNote] = useState<string | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const drag = useRef<{ layer: number; key: string } | null>(null)
  const uploadBg = useRef<HTMLInputElement>(null)
  const uploadLayer = useRef<HTMLInputElement>(null)

  // Real frames from the clip, scored (sharpness, exposure, faces)
  useEffect(() => {
    setFrames(null)
    api
      .studioFrames(clipId)
      .then((r) => {
        setFrames(r.frames)
        if (!saved) auto("bold")
      })
      .catch((e) => setError(errorMessage(e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clipId])

  // Re-render the exact preview shortly after every change
  useEffect(() => {
    if (!spec) return
    let cancelled = false
    const t = setTimeout(async () => {
      setRendering(true)
      try {
        const r = await api.studioThumbPreview(clipId, spec)
        if (cancelled) return
        setImg((old) => {
          if (old) URL.revokeObjectURL(old)
          return URL.createObjectURL(r.blob)
        })
        setWarnings(r.warnings)
        setError(null)
      } catch (e) {
        if (!cancelled) setError(errorMessage(e))
      } finally {
        if (!cancelled) setRendering(false)
      }
    }, 300)
    return () => {
      cancelled = true
      clearTimeout(t)
    }
  }, [spec, clipId])

  const auto = async (style: ThumbStyle, frame?: string) => {
    setBusy("auto")
    try {
      const text = spec?.layers.find((l) => l.type === "text")?.text
      const r = await api.studioAutoThumb(clipId, style, { frame, text: spec ? text : undefined })
      setSpec(r.spec)
      setSel(Math.max(0, r.spec.layers.findIndex((l) => l.type === "text")))
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  if (!spec) {
    return (
      <Card>
        <CardContent className="p-6 text-sm text-slate-400 flex items-center gap-2">
          {error ? <AlertTriangle className="w-4 h-4 text-amber-400" /> : <Loader2 className="w-4 h-4 animate-spin" />}
          {error ?? "Picking the best real frames from the clip…"}
        </CardContent>
      </Card>
    )
  }

  const update = (fn: (s: ThumbSpec) => ThumbSpec) => {
    setSavedNote(null)
    setSpec((s) => (s ? fn(structuredClone(s)) : s))
  }
  const setBg = (k: keyof ThumbSpec["background"], v: unknown) => update((s) => ({ ...s, background: { ...s.background, [k]: v } }))
  const setLayer = (i: number, k: string, v: unknown) =>
    update((s) => {
      s.layers[i] = { ...s.layers[i], [k]: v }
      return s
    })
  const addLayer = (l: ThumbLayer) =>
    update((s) => {
      s.layers.push(l)
      setSel(s.layers.length - 1)
      return s
    })
  const removeLayer = (i: number) =>
    update((s) => {
      s.layers.splice(i, 1)
      setSel(0)
      return s
    })
  const moveLayer = (i: number, d: -1 | 1) =>
    update((s) => {
      const j = i + d
      if (j < 0 || j >= s.layers.length) return s
      ;[s.layers[i], s.layers[j]] = [s.layers[j], s.layers[i]]
      setSel(j)
      return s
    })

  const applyFrame = (f: StudioFrame) =>
    update((s) => ({ ...s, background: { ...s.background, type: "frame", frame: f.file, time: f.time, upload: null, focus_x: f.faces[0]?.x ?? 0.5, focus_y: f.faces[0]?.y ?? 0.5 } }))

  const pickFrameAt = async () => {
    setBusy("frame")
    try {
      const f = await api.studioFrameAt(clipId, pickT)
      setFrames((cur) => (cur && !cur.some((x) => x.file === f.file) ? [...cur, f] : cur))
      applyFrame(f)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const upload = async (file: File | undefined, asBackground: boolean) => {
    if (!file) return
    setBusy("upload")
    try {
      const r = await api.studioUpload(file)
      if (asBackground) update((s) => ({ ...s, background: { ...s.background, type: "upload", upload: r.id } }))
      else addLayer({ type: "image", upload: r.id, x: 0.65, y: 0.08, w: 0.28 })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const download = async (format: "jpg" | "png") => {
    setBusy(format)
    try {
      const r = await api.studioThumbExport(clipId, { ...spec, format }, format)
      const url = URL.createObjectURL(r.blob)
      const a = document.createElement("a")
      a.href = url
      a.download = `clip_${clipId}_thumbnail.${format}`
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 2000)
      setSavedNote(`Downloaded, and a copy saved to ${r.savedTo}`)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const save = async () => {
    setBusy("save")
    try {
      await api.studioSaveThumb(clipId, spec)
      setSavedNote("Saved. The YouTube package will use this design.")
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  // ---- dragging handles over the preview
  const onMove = (e: React.PointerEvent) => {
    if (!drag.current || !box.current) return
    const r = box.current.getBoundingClientRect()
    const x = clamp((e.clientX - r.left) / r.width)
    const y = clamp((e.clientY - r.top) / r.height)
    const { layer, key } = drag.current
    if (key === "start") update((s) => ((s.layers[layer] = { ...s.layers[layer], x1: x, y1: y }), s))
    else if (key === "end") update((s) => ((s.layers[layer] = { ...s.layers[layer], x2: x, y2: y }), s))
    else update((s) => ((s.layers[layer] = { ...s.layers[layer], x, y }), s))
  }

  const L = spec.layers[sel]
  const bg = spec.background
  const num = (label: string, value: number, onChange: (v: number) => void, min: number, max: number, step: number) => (
    <label className="block">
      <span className="flex justify-between text-xs text-slate-400 mb-1">
        {label} <span className="font-mono text-slate-500">{Number(value).toFixed(step < 1 ? 2 : 0)}</span>
      </span>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(parseFloat(e.target.value))} className="w-full accent-purple-500" />
    </label>
  )
  const color = (label: string, value: string, onChange: (v: string) => void) => (
    <label className="block">
      <span className="block text-xs text-slate-400 mb-1">{label}</span>
      <input type="color" value={(value || "#FFFFFF").slice(0, 7)} onChange={(e) => onChange(e.target.value.toUpperCase())} className="w-10 h-9 rounded-lg bg-transparent border border-white/10 cursor-pointer" />
    </label>
  )

  return (
    <div className="grid xl:grid-cols-[minmax(0,1fr)_380px] gap-5">
      <div className="space-y-4 min-w-0">
        <Card>
          <CardContent className="p-4">
            <div
              ref={box}
              className="relative w-full aspect-video rounded-xl overflow-hidden bg-slate-950 ring-1 ring-white/10 select-none touch-none"
              onPointerMove={onMove}
              onPointerUp={() => (drag.current = null)}
              onPointerLeave={() => (drag.current = null)}
            >
              {img && <img src={img} alt="Thumbnail preview" className="absolute inset-0 w-full h-full" draggable={false} />}
              {spec.layers.map((l, i) =>
                handles(l).map((h) => (
                  <button
                    key={`${i}-${h.key}`}
                    type="button"
                    title={`Drag to move (${l.type})`}
                    onPointerDown={(e) => {
                      e.preventDefault()
                      // keep receiving moves while dragging, even off the handle
                      e.currentTarget.setPointerCapture?.(e.pointerId)
                      setSel(i)
                      drag.current = { layer: i, key: h.key }
                    }}
                    className={cx(
                      "absolute w-4 h-4 -ml-2 -mt-2 rounded-full border-2 cursor-move shadow",
                      i === sel ? "bg-purple-500 border-white" : "bg-white/70 border-purple-600",
                    )}
                    style={{ left: `${h.x * 100}%`, top: `${h.y * 100}%` }}
                  />
                )),
              )}
              {rendering && <Loader2 className="absolute top-3 right-3 w-5 h-5 animate-spin text-white/80" />}
              <span className="absolute bottom-2 left-2 text-[10px] uppercase tracking-wider text-white/70 bg-black/50 rounded px-1.5 py-0.5">1280×720 · exact render</span>
            </div>
            <p className="text-[11px] text-slate-500 mt-2">Drag the dots to move text, shapes and images. Text always stays inside a 3% safe margin.</p>
            {warnings.length > 0 && (
              <ul className="mt-2 space-y-1">
                {warnings.map((w, i) => (
                  <li key={i} className="text-xs text-amber-300 flex gap-1.5">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" /> {w}
                  </li>
                ))}
              </ul>
            )}
            <div className="flex flex-wrap gap-2 mt-3">
              <Button size="sm" leftIcon={<Save className="w-4 h-4" />} onClick={save} isLoading={busy === "save"}>Save design</Button>
              <Button size="sm" variant="secondary" leftIcon={<Download className="w-4 h-4" />} onClick={() => download("jpg")} isLoading={busy === "jpg"}>Download JPG</Button>
              <Button size="sm" variant="secondary" leftIcon={<Download className="w-4 h-4" />} onClick={() => download("png")} isLoading={busy === "png"}>Download PNG</Button>
            </div>
            {savedNote && <p className="text-xs text-emerald-400 mt-2">{savedNote}</p>}
            {error && <p className="text-xs text-red-400 mt-2">{error}</p>}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Frame</CardTitle>
            <CardDescription>Real frames from the clip, ranked by sharpness, exposure and visible faces. ★ = best.</CardDescription>
          </CardHeader>
          <CardContent>
            {!frames ? (
              <p className="text-sm text-slate-400 flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Reading frames…</p>
            ) : (
              <div className="grid grid-cols-4 lg:grid-cols-8 gap-2">
                {frames.map((f) => (
                  <button
                    key={f.file}
                    type="button"
                    onClick={() => applyFrame(f)}
                    title={`${f.rel_time.toFixed(1)} s · score ${f.score}${f.faces.length ? ` · ${f.faces.length} face(s)` : ""}`}
                    className={cx("relative rounded-lg overflow-hidden ring-2", bg.type === "frame" && bg.frame === f.file ? "ring-purple-500" : "ring-transparent hover:ring-white/30")}
                  >
                    <img src={f.url} alt="" className="w-full aspect-video object-cover" />
                    <span className="absolute bottom-0.5 left-1 text-[10px] text-white drop-shadow">{f.best ? "★ " : ""}{f.rel_time.toFixed(1)}s</span>
                  </button>
                ))}
              </div>
            )}
            <div className="flex flex-wrap items-end gap-3 mt-4">
              <label className="block">
                <span className="block text-xs text-slate-400 mb-1">Pick a moment (seconds into the clip)</span>
                <input type="number" min={0} step={0.1} value={pickT} onChange={(e) => setPickT(parseFloat(e.target.value) || 0)} className="field w-32" />
              </label>
              <Button size="sm" variant="secondary" onClick={pickFrameAt} isLoading={busy === "frame"}>Use this frame</Button>
              <Button size="sm" variant="outline" leftIcon={<ImagePlus className="w-4 h-4" />} onClick={() => uploadBg.current?.click()} isLoading={busy === "upload"}>
                Upload background image
              </Button>
              <input ref={uploadBg} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => upload(e.target.files?.[0], true)} />
            </div>
            <div className="grid sm:grid-cols-3 gap-3 mt-4">
              {num("Zoom", bg.zoom, (v) => setBg("zoom", v), 1, 3, 0.05)}
              {num("Focus left/right", bg.focus_x, (v) => setBg("focus_x", v), 0, 1, 0.01)}
              {num("Focus up/down", bg.focus_y, (v) => setBg("focus_y", v), 0, 1, 0.01)}
              {num("Brightness", bg.brightness, (v) => setBg("brightness", v), 0.5, 1.6, 0.05)}
              {num("Contrast", bg.contrast, (v) => setBg("contrast", v), 0.5, 1.8, 0.05)}
              {num("Saturation", bg.saturation, (v) => setBg("saturation", v), 0, 2, 0.05)}
            </div>
            <div className="grid sm:grid-cols-3 gap-3 mt-3">
              <label className="block">
                <span className="block text-xs text-slate-400 mb-1">Overlay</span>
                <select className="field" value={spec.overlay.type} onChange={(e) => update((s) => ({ ...s, overlay: { ...s.overlay, type: e.target.value } }))}>
                  {OVERLAYS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </label>
              {num("Overlay strength", spec.overlay.strength, (v) => update((s) => ({ ...s, overlay: { ...s.overlay, strength: v } })), 0, 1, 0.05)}
              {num("Border", spec.border.width, (v) => update((s) => ({ ...s, border: { ...s.border, width: v } })), 0, 40, 1)}
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="space-y-4">
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2"><Wand2 className="w-4 h-4" /> Style</CardTitle>
            <CardDescription>Applies a layout to the current frame and text. Nothing is generated or invented.</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 gap-2">
              {(Object.keys(styles) as ThumbStyle[]).map((s) => (
                <button
                  key={s}
                  type="button"
                  disabled={busy === "auto"}
                  onClick={() => auto(s, bg.type === "frame" ? bg.frame ?? undefined : undefined)}
                  className={cx("text-left px-3 py-2 rounded-lg border text-sm", spec.style === s ? "bg-purple-600/20 border-purple-500 text-white" : "bg-slate-800 border-slate-700 text-slate-300 hover:border-slate-500")}
                >
                  {styles[s]}
                </button>
              ))}
            </div>
            <Button size="sm" variant="ghost" className="mt-2" leftIcon={<RefreshCw className="w-4 h-4" />} onClick={() => auto(spec.style)} isLoading={busy === "auto"}>
              Auto: best frame + text
            </Button>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Layers</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="flex flex-wrap gap-1.5 mb-3">
              <Button size="sm" variant="secondary" leftIcon={<Type className="w-4 h-4" />} onClick={() => addLayer(newText(suggestions[0] ?? ""))}>Text</Button>
              <Button size="sm" variant="secondary" leftIcon={<Square className="w-4 h-4" />} onClick={() => addLayer({ type: "rect", x: 0.1, y: 0.1, w: 0.3, h: 0.2, color: "#FFE60066", fill: true, width: 8 })}>Highlight</Button>
              <Button size="sm" variant="secondary" leftIcon={<Circle className="w-4 h-4" />} onClick={() => addLayer({ type: "ellipse", x: 0.4, y: 0.3, w: 0.2, h: 0.35, color: "#FFE600", fill: false, width: 10 })}>Circle</Button>
              <Button size="sm" variant="secondary" leftIcon={<ArrowUpRight className="w-4 h-4" />} onClick={() => addLayer({ type: "arrow", x1: 0.3, y1: 0.75, x2: 0.45, y2: 0.5, color: "#FF2D2D", width: 18 })}>Arrow</Button>
              <Button size="sm" variant="secondary" leftIcon={<ImagePlus className="w-4 h-4" />} onClick={() => uploadLayer.current?.click()}>Image</Button>
              <input ref={uploadLayer} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => upload(e.target.files?.[0], false)} />
            </div>
            <div className="space-y-1">
              {spec.layers.map((l, i) => (
                <div key={i} className={cx("flex items-center gap-1 rounded-lg px-2 py-1 text-sm", i === sel ? "bg-purple-600/20 text-white" : "text-slate-300 hover:bg-white/5")}>
                  <button type="button" className="flex-1 text-left truncate" onClick={() => setSel(i)}>
                    {l.type === "text" ? `“${l.text}”` : l.type}
                  </button>
                  <button type="button" className="p-1 text-slate-400 hover:text-white" onClick={() => moveLayer(i, -1)} aria-label="Move down"><ArrowDown className="w-3.5 h-3.5" /></button>
                  <button type="button" className="p-1 text-slate-400 hover:text-white" onClick={() => moveLayer(i, 1)} aria-label="Move up"><ArrowUp className="w-3.5 h-3.5" /></button>
                  <button type="button" className="p-1 text-slate-400 hover:text-red-400" onClick={() => removeLayer(i)} aria-label="Delete layer"><Trash2 className="w-3.5 h-3.5" /></button>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>

        {L && (
          <Card>
            <CardHeader>
              <CardTitle className="text-base capitalize">{L.type === "rect" ? "Highlight box" : L.type}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {L.type === "text" && (
                <>
                  <textarea className="field min-h-[64px]" value={L.text} onChange={(e) => setLayer(sel, "text", e.target.value)} />
                  {suggestions.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {suggestions.map((s) => (
                        <button key={s} type="button" onClick={() => setLayer(sel, "text", s)} className="text-[11px] px-2 py-0.5 rounded-full bg-white/5 border border-white/10 text-slate-300 hover:border-purple-400">
                          {s}
                        </button>
                      ))}
                    </div>
                  )}
                  <p className="text-[11px] text-slate-500">Suggestions are phrases spoken in the clip.</p>
                  <div className="grid grid-cols-2 gap-3">
                    <label className="block">
                      <span className="block text-xs text-slate-400 mb-1">Font</span>
                      <select className="field" value={L.font} onChange={(e) => setLayer(sel, "font", e.target.value)}>
                        {fonts.map((f) => <option key={f} value={f}>{f}</option>)}
                      </select>
                    </label>
                    <label className="block">
                      <span className="block text-xs text-slate-400 mb-1">Align</span>
                      <select className="field" value={L.align} onChange={(e) => setLayer(sel, "align", e.target.value)}>
                        <option value="left">Left</option>
                        <option value="center">Centre</option>
                        <option value="right">Right</option>
                      </select>
                    </label>
                  </div>
                  {num("Size (px)", L.size, (v) => setLayer(sel, "size", v), 40, 200, 2)}
                  {num("Max width", L.max_width, (v) => setLayer(sel, "max_width", v), 0.2, 1, 0.01)}
                  {num("Outline", L.outline, (v) => setLayer(sel, "outline", v), 0, 20, 1)}
                  {num("Rotation", L.rotation ?? 0, (v) => setLayer(sel, "rotation", v), -15, 15, 1)}
                  <div className="flex gap-4">
                    {color("Text", L.color, (v) => setLayer(sel, "color", v))}
                    {color("Outline", L.outline_color, (v) => setLayer(sel, "outline_color", v))}
                    {color("Box", L.background || "#000000", (v) => setLayer(sel, "background", v + "CC"))}
                  </div>
                  <Toggle label="Background box" checked={!!L.background} onChange={(v) => setLayer(sel, "background", v ? "#000000CC" : null)} />
                  <Toggle label="Shadow" checked={!!L.shadow} onChange={(v) => setLayer(sel, "shadow", v)} />
                  <Toggle label="UPPER CASE" checked={!!L.uppercase} onChange={(v) => setLayer(sel, "uppercase", v)} />
                </>
              )}
              {(L.type === "rect" || L.type === "ellipse") && (
                <>
                  {num("Width", L.w, (v) => setLayer(sel, "w", v), 0.02, 1, 0.01)}
                  {num("Height", L.h, (v) => setLayer(sel, "h", v), 0.02, 1, 0.01)}
                  {num("Line width", L.width, (v) => setLayer(sel, "width", v), 1, 30, 1)}
                  <div className="flex gap-4 items-end">
                    {color("Colour", L.color, (v) => setLayer(sel, "color", v + (L.fill ? "66" : "")))}
                    <Toggle label="Filled (see-through)" checked={!!L.fill} onChange={(v) => setLayer(sel, "fill", v)} />
                  </div>
                </>
              )}
              {L.type === "arrow" && (
                <>
                  {num("Thickness", L.width, (v) => setLayer(sel, "width", v), 4, 40, 1)}
                  {color("Colour", L.color, (v) => setLayer(sel, "color", v))}
                  <p className="text-[11px] text-slate-500">Drag the two dots to set where the arrow starts and points.</p>
                </>
              )}
              {L.type === "image" && (
                <>
                  <img src={api.studioUploadUrl(L.upload)} alt="" className="max-h-24 rounded bg-slate-800" />
                  {num("Width", L.w, (v) => setLayer(sel, "w", v), 0.05, 1, 0.01)}
                </>
              )}
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  )
}
