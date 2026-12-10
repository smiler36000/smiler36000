import { useEffect, useMemo, useState } from "react"
import { ZipLink } from "../components/ZipLink"
import { useAuth } from "../components/auth"
import { useNavigate, useSearchParams } from "react-router-dom"
import {
  AlertCircle, Brain, Captions as CaptionsIcon, CheckCircle2, Clapperboard, Copy, Crop, Download, Eye, FileArchive, FolderOpen,
  Image as ImageIcon, Loader2, Package, RefreshCw, Save, Scissors, Search, Sparkles, Type, X,
} from "lucide-react"
import {
  Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState, PageHeader, ProgressBar, Segmented, Tabs, Toggle, cx,
} from "../components/ui"
import { CaptionsPanel } from "../components/CaptionsPanel"
import { ThumbnailEditor } from "../components/studio/ThumbnailEditor"
import {
  api, errorMessage, formatBytes, formatTime, poll,
  type AspectRatio, type CaptionOptions, type Clip, type FramingInfo, type PackagePreset, type Project, type ReframeMode,
  type StudioOptions, type StudioSelection, type StudioState, type ThumbStyle, type YouTubePackage,
} from "../api"

type Tab = "clips" | "thumbnails" | "seo" | "captions" | "editing" | "export"

const TABS = [
  { id: "clips", label: "Clips", icon: <Clapperboard className="w-4 h-4" /> },
  { id: "thumbnails", label: "Thumbnails", icon: <ImageIcon className="w-4 h-4" /> },
  { id: "seo", label: "Titles & SEO", icon: <Type className="w-4 h-4" /> },
  { id: "captions", label: "Captions", icon: <CaptionsIcon className="w-4 h-4" /> },
  { id: "editing", label: "Video editing", icon: <Crop className="w-4 h-4" /> },
  { id: "export", label: "Export", icon: <Package className="w-4 h-4" /> },
]

const copy = (text: string) => navigator.clipboard?.writeText(text).catch(() => undefined)

const CopyButton = ({ text, label = "Copy" }: { text: string; label?: string }) => {
  const [done, setDone] = useState(false)
  return (
    <button
      type="button"
      onClick={() => {
        copy(text)
        setDone(true)
        setTimeout(() => setDone(false), 1200)
      }}
      className="inline-flex items-center gap-1 text-[11px] text-purple-300 hover:text-white"
    >
      {done ? <CheckCircle2 className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />} {done ? "Copied" : label}
    </button>
  )
}

/** Editable list of chips (tags / hashtags). */
const ChipEditor = ({ values, onChange, prefix = "", placeholder }: { values: string[]; onChange: (v: string[]) => void; prefix?: string; placeholder: string }) => {
  const [draft, setDraft] = useState("")
  const add = () => {
    const v = draft.trim()
    if (v) onChange([...values, prefix && !v.startsWith(prefix) ? prefix + v : v])
    setDraft("")
  }
  return (
    <div className="flex flex-wrap gap-1.5 p-2 rounded-xl bg-white/[0.03] border border-white/[0.08]">
      {values.map((v, i) => (
        <span key={i} className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded-full bg-purple-600/20 text-purple-100">
          {v}
          <button type="button" onClick={() => onChange(values.filter((_, j) => j !== i))} aria-label={`Remove ${v}`}>
            <X className="w-3 h-3" />
          </button>
        </span>
      ))}
      <input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault()
            add()
          }
        }}
        onBlur={add}
        placeholder={placeholder}
        className="flex-1 min-w-[120px] bg-transparent text-sm text-slate-100 outline-none px-1"
      />
    </div>
  )
}

// ---------------------------------------------------------------- Titles & SEO

const SeoPanel = ({ state, onState }: { state: StudioState; onState: (s: StudioState) => void }) => {
  const gen = state.studio.generated
  const [sel, setSel] = useState<StudioSelection>(state.studio.selected ?? {})
  const [busy, setBusy] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  useEffect(() => setSel(state.studio.selected ?? {}), [state.clip.id, state.studio.selected])

  const set = <K extends keyof StudioSelection>(k: K, v: StudioSelection[K]) => {
    setNote(null)
    setSel((s) => ({ ...s, [k]: v }))
  }
  const run = async (what: string, fn: () => Promise<StudioState>, msg: string) => {
    setBusy(what)
    setError(null)
    try {
      onState(await fn())
      setNote(msg)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }
  const save = (apply_title = false) =>
    run(apply_title ? "apply" : "save", () => api.studioSaveSeo(state.clip.id, { ...sel, apply_title }), apply_title ? "Saved, and the clip was renamed." : "Saved.")

  if (!gen) {
    return (
      <Card>
        <CardContent className="p-8 text-center">
          <Brain className="w-8 h-8 mx-auto text-purple-300 mb-3" />
          <p className="text-slate-200 font-medium">Analyse this clip's transcript</p>
          <p className="text-sm text-slate-400 mt-1 max-w-md mx-auto">
            Topic, hook, titles, description, tags and hashtags are extracted from what is actually said. Runs offline in under a second.
          </p>
          <Button className="mt-4" leftIcon={<Sparkles className="w-4 h-4" />} isLoading={busy === "analyse"} onClick={() => run("analyse", () => api.studioAnalyse(state.clip.id), "Analysis ready.")}>
            Analyse clip
          </Button>
          {error && <p className="text-sm text-red-400 mt-3">{error}</p>}
        </CardContent>
      </Card>
    )
  }

  const a = gen.analysis
  const titleList = (kind: "title_shorts" | "title_long", options: string[], max: number, label: string) => (
    <div>
      <div className="flex items-center justify-between">
        <p className="label">{label}</p>
        <span className={cx("text-[11px]", (sel[kind]?.length ?? 0) > max ? "text-amber-400" : "text-slate-500")}>
          {sel[kind]?.length ?? 0}/{max}
        </span>
      </div>
      <input className="field" value={sel[kind] ?? ""} onChange={(e) => set(kind, e.target.value)} maxLength={100} />
      <div className="mt-2 space-y-1">
        {options.map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => set(kind, t)}
            className={cx("block w-full text-left text-sm px-3 py-1.5 rounded-lg border", sel[kind] === t ? "border-purple-500 bg-purple-600/15 text-white" : "border-white/[0.06] text-slate-300 hover:border-white/20")}
          >
            {t}
          </button>
        ))}
      </div>
    </div>
  )

  return (
    <div className="grid xl:grid-cols-[minmax(0,1fr)_380px] gap-5">
      <div className="space-y-4">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Titles</CardTitle>
            <CardDescription>Built from sentences in the clip. Click one to use it, or type your own.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            {titleList("title_shorts", gen.titles_shorts, 60, "Shorts title (about 60 characters show on phones)")}
            {titleList("title_long", gen.titles_long, 100, "Regular video title (YouTube limit 100)")}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="text-base">Description</CardTitle>
              <CopyButton text={sel.description ?? ""} />
            </div>
            <CardDescription>Replace <code className="text-purple-300">[Add your links here]</code> with your own links. ClipPilot never adds links or facts that weren't in the clip.</CardDescription>
          </CardHeader>
          <CardContent>
            <textarea className="field min-h-[240px] font-mono text-[13px]" value={sel.description ?? ""} onChange={(e) => set("description", e.target.value)} maxLength={5000} />
            <p className="text-[11px] text-slate-500 mt-1">{(sel.description ?? "").length}/5000</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Tags, hashtags & search phrases</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div>
              <div className="flex justify-between"><p className="label">Tags (Enter to add)</p><CopyButton text={(sel.tags ?? []).join(", ")} /></div>
              <ChipEditor values={sel.tags ?? []} onChange={(v) => set("tags", v)} placeholder="Add a tag" />
              <p className="text-[11px] text-slate-500 mt-1">{(sel.tags ?? []).join(",").length}/500 characters</p>
            </div>
            <div>
              <div className="flex justify-between"><p className="label">Hashtags</p><CopyButton text={(sel.hashtags ?? []).join(" ")} /></div>
              <ChipEditor values={sel.hashtags ?? []} onChange={(v) => set("hashtags", v)} prefix="#" placeholder="#hashtag" />
            </div>
            <div>
              <div className="flex justify-between"><p className="label">Search phrases spoken in the clip</p><CopyButton text={gen.search_phrases.join("\n")} /></div>
              <div className="flex flex-wrap gap-1.5">
                {gen.search_phrases.map((p) => <Badge key={p} variant="default"><Search className="w-3 h-3 mr-1 inline" />{p}</Badge>)}
              </div>
            </div>
          </CardContent>
        </Card>
        <div className="flex flex-wrap gap-2">
          <Button leftIcon={<Save className="w-4 h-4" />} onClick={() => save(false)} isLoading={busy === "save"}>Save</Button>
          <Button variant="secondary" onClick={() => save(true)} isLoading={busy === "apply"}>Save and rename clip</Button>
          <Button variant="ghost" leftIcon={<RefreshCw className="w-4 h-4" />} onClick={() => run("analyse", () => api.studioAnalyse(state.clip.id), "Re-analysed. Your saved choices were kept.")} isLoading={busy === "analyse"}>
            Re-analyse
          </Button>
          {note && <span className="text-sm text-emerald-400 self-center">{note}</span>}
          {error && <span className="text-sm text-red-400 self-center">{error}</span>}
        </div>
      </div>

      <Card className="self-start">
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2"><Brain className="w-4 h-4" /> Content analysis</CardTitle>
          <CardDescription>{a.note}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {[
            ["Main topic", a.main_topic],
            ["Key message", a.key_message],
            ["Strongest hook", a.best_hook],
          ].map(([k, v]) => (
            <div key={k}>
              <p className="label">{k}</p>
              <p className="text-slate-200">{v || "—"}</p>
            </div>
          ))}
          <div>
            <p className="label">Keywords</p>
            <div className="flex flex-wrap gap-1">{a.keywords.map((k) => <Badge key={k}>{k}</Badge>)}</div>
          </div>
          <div>
            <p className="label">Thumbnail text ideas (spoken words)</p>
            <div className="flex flex-wrap gap-1">
              {gen.thumbnail_texts.map((t) => (
                <button key={t} type="button" onClick={() => set("thumbnail_text", t)} className={cx("text-xs px-2 py-1 rounded-lg border", sel.thumbnail_text === t ? "border-purple-500 text-white" : "border-white/10 text-slate-300")}>
                  {t}
                </button>
              ))}
            </div>
          </div>
          {a.categories.length > 0 && (
            <div>
              <p className="label">Categories</p>
              <p className="text-slate-300 capitalize">{a.categories.join(", ")}</p>
            </div>
          )}
          <div>
            <p className="label">Likely audience</p>
            <ul className="text-slate-300 list-disc pl-4">{a.suggested_audience.map((x) => <li key={x}>{x}</li>)}</ul>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}

// ---------------------------------------------------------------- Video editing (framing)

const FramingPanel = ({ state, onState }: { state: StudioState; onState: (s: StudioState) => void }) => {
  const navigate = useNavigate()
  const [info, setInfo] = useState<FramingInfo | null>(null)
  const [preset, setPreset] = useState<PackagePreset>("shorts")
  const [x, setX] = useState(state.reframe_x ?? 0.5)
  const [busy, setBusy] = useState("")
  const [preview, setPreview] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)

  useEffect(() => {
    api.studioFraming(state.clip.id).then(setInfo).catch((e) => setError(errorMessage(e)))
  }, [state.clip.id])

  const frac = info?.crop_fraction[preset] ?? 1
  const left = Math.max(0, Math.min(1 - frac, x - frac / 2))
  const aspect: AspectRatio = preset === "shorts" ? "9:16" : preset === "square" ? "1:1" : "16:9"

  const save = async () => {
    setBusy("save")
    try {
      await api.studioSaveFraming(state.clip.id, x)
      onState({ ...state, reframe_x: x })
      setNote("Saved. Choose “My crop position” when exporting.")
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }
  const renderPreview = async () => {
    setBusy("preview")
    setError(null)
    try {
      await api.studioSaveFraming(state.clip.id, x)
      onState({ ...state, reframe_x: x })
      const r = await api.captionPreview(state.clip.id, {}, aspect, "manual")
      setPreview(r.url)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  return (
    <div className="grid xl:grid-cols-[minmax(0,1fr)_360px] gap-5">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">Crop position</CardTitle>
          <CardDescription>
            Slide the window to choose what stays in frame. “Auto” framing (face following with the on-device YuNet detector) is also available at export; this sets a fixed position you control.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Segmented<PackagePreset>
            value={preset}
            onChange={setPreset}
            className="max-w-md mb-4"
            options={[
              { value: "shorts", label: "Shorts 9:16" },
              { value: "square", label: "Square 1:1" },
              { value: "standard", label: "Standard 16:9" },
            ]}
          />
          {!info ? (
            <p className="text-sm text-slate-400 flex items-center gap-2">{error ?? <><Loader2 className="w-4 h-4 animate-spin" /> Loading frame…</>}</p>
          ) : (
            <>
              <div className="relative w-full rounded-xl overflow-hidden ring-1 ring-white/10 bg-black" style={{ aspectRatio: `${info.src[0]} / ${info.src[1]}` }}>
                <img src={info.frame_url} alt="" className="absolute inset-0 w-full h-full object-cover" />
                {frac < 0.999 && (
                  <>
                    <div className="absolute inset-y-0 left-0 bg-black/65" style={{ width: `${left * 100}%` }} />
                    <div className="absolute inset-y-0 right-0 bg-black/65" style={{ width: `${(1 - left - frac) * 100}%` }} />
                    <div className="absolute inset-y-0 border-2 border-purple-400" style={{ left: `${left * 100}%`, width: `${frac * 100}%` }} />
                  </>
                )}
              </div>
              {frac >= 0.999 ? (
                <p className="text-sm text-slate-400 mt-3">The video already has this shape, so nothing is cropped sideways.</p>
              ) : (
                <input type="range" min={0} max={1} step={0.005} value={x} onChange={(e) => { setX(parseFloat(e.target.value)); setNote(null) }} className="w-full mt-3 accent-purple-500" />
              )}
              <p className="text-[11px] text-slate-500 mt-1">Source {info.src[0]}×{info.src[1]} · keeps {Math.round(frac * 100)}% of the width</p>
              <div className="flex flex-wrap gap-2 mt-3">
                <Button size="sm" leftIcon={<Save className="w-4 h-4" />} onClick={save} isLoading={busy === "save"}>Save position</Button>
                <Button size="sm" variant="secondary" leftIcon={<Eye className="w-4 h-4" />} onClick={renderPreview} isLoading={busy === "preview"}>Render real preview</Button>
                <Button size="sm" variant="ghost" onClick={() => { setX(0.5); api.studioSaveFraming(state.clip.id, null).then(() => onState({ ...state, reframe_x: null })) }}>Reset to centre</Button>
              </div>
              {note && <p className="text-xs text-emerald-400 mt-2">{note}</p>}
              {error && <p className="text-xs text-red-400 mt-2">{error}</p>}
            </>
          )}
        </CardContent>
      </Card>
      <div className="space-y-4">
        {preview && (
          <Card>
            <CardContent className="p-4">
              <video key={preview} src={preview} controls autoPlay muted loop className="w-full max-h-[520px] bg-black rounded-lg" />
              <p className="text-[11px] text-slate-500 mt-1">FFmpeg render of the first seconds with this crop ({aspect}).</p>
            </CardContent>
          </Card>
        )}
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2"><Scissors className="w-4 h-4" /> Trim, pauses & branding</CardTitle>
            <CardDescription>Start/end trimming, pause and filler removal, audio levelling and brand kits live in the Clip Editor.</CardDescription>
          </CardHeader>
          <CardContent>
            <Button variant="secondary" onClick={() => navigate(`/clip-editor?project=${state.clip.project_id}&clip=${state.clip.id}`)}>Open Clip Editor</Button>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- Export / Prepare for YouTube

const ExportPanel = ({ state, options, captionOptions }: { state: StudioState; options: StudioOptions; captionOptions: CaptionOptions | null }) => {
  const navigate = useNavigate()
  const auth = useAuth()
  const [preset, setPreset] = useState<PackagePreset>(state.clip.duration <= 180 ? "shorts" : "standard")
  const [reframe, setReframe] = useState<ReframeMode>(state.reframe_x != null ? "manual" : "auto")
  const [burn, setBurn] = useState(true)
  const [thumbStyle, setThumbStyle] = useState<ThumbStyle>("bold")
  const [packages, setPackages] = useState<YouTubePackage[]>([])
  const [running, setRunning] = useState<YouTubePackage | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState("")
  const [exportMsg, setExportMsg] = useState<string | null>(null)

  const load = () => api.studioPackages(state.clip.id).then((r) => {
    setPackages(r.packages)
    const live = r.packages.find((p) => p.status === "pending" || p.status === "processing")
    setRunning(live ?? null)
  }).catch((e) => setError(errorMessage(e)))
  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.clip.id])
  useEffect(() => {
    if (!running) return
    return poll(
      () => api.studioPackageStatus(running.id),
      (p) => setRunning(p),
      (p) => {
        const done = p.status !== "pending" && p.status !== "processing"
        if (done) {
          setRunning(null)
          load()
        }
        return done
      },
      (e) => setError(errorMessage(e)),
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running?.id])

  const start = async () => {
    setError(null)
    setBusy("pkg")
    try {
      const p = await api.studioPackage(state.clip.id, {
        preset, reframe, burn_captions: burn, captions: captionOptions ?? undefined, thumbnail_style: thumbStyle,
      })
      setRunning(p)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }
  const mp4Only = async () => {
    setBusy("mp4")
    try {
      await api.startExport(state.clip.id, {
        aspect_ratio: options.presets[preset].aspect, reframe, burn_subtitles: burn, captions: captionOptions ?? undefined, resolution: "1080",
      })
      setExportMsg("Export queued. It appears in Export Studio when done.")
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const tooLong = preset === "shorts" && state.clip.duration > 180

  return (
    <div className="grid xl:grid-cols-[minmax(0,1fr)_420px] gap-5">
      <Card>
        <CardHeader>
          <CardTitle className="text-base flex items-center gap-2"><Package className="w-4 h-4" /> Prepare for YouTube</CardTitle>
          <CardDescription>
            Renders the video and writes the thumbnail, title, description, tags, hashtags and subtitles into one folder on D:. {options.publishing.note}
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid sm:grid-cols-3 gap-2">
            {(Object.keys(options.presets) as PackagePreset[]).map((k) => {
              const p = options.presets[k]
              return (
                <button
                  key={k}
                  type="button"
                  onClick={() => setPreset(k)}
                  className={cx("text-left p-3 rounded-xl border", preset === k ? "border-purple-500 bg-purple-600/15" : "border-white/[0.08] hover:border-white/20")}
                >
                  <p className="text-sm font-semibold text-slate-100">{p.label}</p>
                  <p className="text-xs text-slate-400">{p.aspect} · {p.size[0]}×{p.size[1]}</p>
                  <p className="text-[11px] text-slate-500">MP4 · H.264 + AAC</p>
                </button>
              )
            })}
          </div>
          {tooLong && (
            <p className="text-xs text-amber-300 flex gap-1.5"><AlertCircle className="w-4 h-4 shrink-0" /> This clip is {formatTime(state.clip.duration)}; YouTube only treats vertical videos up to 3 minutes as Shorts.</p>
          )}
          <div className="grid sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="label">Framing</span>
              <select className="field" value={reframe} onChange={(e) => setReframe(e.target.value as ReframeMode)}>
                <option value="auto">Auto: follow faces when found</option>
                <option value="follow">Follow the main face</option>
                <option value="split">Two people stacked (9:16)</option>
                <option value="center">Centre crop</option>
                <option value="manual" disabled={state.reframe_x == null}>My crop position{state.reframe_x == null ? " (set it in Video editing)" : ""}</option>
              </select>
            </label>
            <label className="block">
              <span className="label">Thumbnail (if you haven't saved a design)</span>
              <select className="field" value={thumbStyle} onChange={(e) => setThumbStyle(e.target.value as ThumbStyle)} disabled={!!state.thumbnail_spec}>
                {(Object.keys(options.thumbnail_styles) as ThumbStyle[]).map((s) => <option key={s} value={s}>{options.thumbnail_styles[s]}</option>)}
              </select>
              {state.thumbnail_spec && <span className="text-[11px] text-emerald-400">Using your saved thumbnail design</span>}
            </label>
          </div>
          <Toggle label="Burn in captions" description={`Style: ${captionOptions?.style ?? "clip default"} (change it in the Captions tab). .srt and .vtt files are included either way.`} checked={burn} onChange={setBurn} />
          {!state.studio.selected && <p className="text-xs text-slate-400">No title chosen yet: the analysis will run automatically and use its first suggestions.</p>}
          <div className="flex flex-wrap gap-2">
            <Button variant="gradient" leftIcon={<Package className="w-4 h-4" />} onClick={start} isLoading={busy === "pkg"} disabled={!!running}>Prepare for YouTube</Button>
            <Button variant="secondary" leftIcon={<Download className="w-4 h-4" />} onClick={mp4Only} isLoading={busy === "mp4"}>Export MP4 only</Button>
            <Button variant="ghost" onClick={() => navigate("/export")}>Open Export Studio</Button>
          </div>
          {exportMsg && <p className="text-xs text-emerald-400">{exportMsg}</p>}
          {error && <p className="text-sm text-red-400">{error}</p>}
          {running && (
            <div className="p-3 rounded-xl bg-white/[0.03] border border-white/[0.08]">
              <ProgressBar value={running.progress} label={running.message ?? "Working…"} />
              <Button size="sm" variant="ghost" className="mt-2" onClick={() => api.studioCancelPackage(running.id).catch((e) => setError(errorMessage(e)))}>Cancel</Button>
            </div>
          )}
        </CardContent>
      </Card>

      <Card className="self-start">
        <CardHeader>
          <CardTitle className="text-base">Packages</CardTitle>
          <CardDescription>Ready-to-upload folders in ClipPilotData\exports\youtube</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {packages.length === 0 && <p className="text-sm text-slate-500">None yet.</p>}
          {packages.map((p) => (
            <div key={p.id} className="p-3 rounded-xl border border-white/[0.08]">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm text-slate-200">{options.presets[p.preset]?.label ?? p.preset}</span>
                <Badge variant={p.status === "completed" ? "success" : p.status === "failed" ? "error" : "default"}>{p.status}</Badge>
              </div>
              <p className="text-xs text-slate-400 mt-1">{p.message}</p>
              {p.status === "completed" && p.folder_exists && (
                <>
                  <ul className="mt-2 text-xs text-slate-400 space-y-0.5">
                    {Object.entries(p.files).map(([name, size]) => (
                      <li key={name} className="flex justify-between gap-2">
                        <a className="text-purple-300 hover:text-white truncate" href={api.studioPackageFileUrl(p.id, name, true)}>{name}</a>
                        <span>{formatBytes(size)}</span>
                      </li>
                    ))}
                  </ul>
                  <div className="flex flex-wrap gap-2 mt-2">
                    <ZipLink spec={{ package_id: p.id }} href={api.studioPackageZipUrl(p.id)} className="text-xs text-purple-300 hover:text-white"><span className="inline-flex items-center gap-1 cursor-pointer"><FileArchive className="w-3.5 h-3.5" /> Download .zip</span></ZipLink>
{!auth.enabled && (
                    <button type="button" onClick={() => api.studioOpenPackage(p.id).catch((e) => setError(errorMessage(e)))} className="inline-flex items-center gap-1 text-xs text-purple-300 hover:text-white">
                      <FolderOpen className="w-3.5 h-3.5" /> Open folder
                    </button>)}
                  </div>
                </>
              )}
              {p.status === "completed" && !p.folder_exists && <p className="text-xs text-amber-300 mt-1">The folder was moved or deleted.</p>}
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  )
}

// ---------------------------------------------------------------- page

export const CreatorStudio = () => {
  const [params, setParams] = useSearchParams()
  const clipId = parseInt(params.get("clip") || "0")
  const tab = (params.get("tab") as Tab) || (clipId ? "thumbnails" : "clips")
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState<number>(parseInt(params.get("project") || "0"))
  const [clips, setClips] = useState<Clip[] | null>(null)
  const [options, setOptions] = useState<StudioOptions | null>(null)
  const [state, setState] = useState<StudioState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [captionOpts, setCaptionOpts] = useState<CaptionOptions | null>(null)
  const [captionAspect, setCaptionAspect] = useState<AspectRatio>("9:16")
  const [burn, setBurn] = useState(true)
  const [capNote, setCapNote] = useState<string | null>(null)

  const go = (changes: Record<string, string | number | null>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) (v == null || v === 0 ? next.delete(k) : next.set(k, String(v)))
    setParams(next, { replace: true })
  }

  useEffect(() => {
    api.studioOptions().then(setOptions).catch((e) => setError(errorMessage(e)))
    api.listProjects().then((ps) => {
      const withClips = ps.filter((p) => p.clip_count > 0)
      setProjects(withClips)
      setProjectId((cur) => cur || withClips[0]?.id || 0)
    }).catch((e) => setError(errorMessage(e)))
  }, [])

  useEffect(() => {
    if (!projectId) return
    setClips(null)
    api.listClips({ project_id: projectId }).then((cs) => setClips(cs.sort((a, b) => b.score - a.score))).catch((e) => setError(errorMessage(e)))
  }, [projectId])

  useEffect(() => {
    if (!clipId) return setState(null)
    setState(null)
    setCaptionOpts(null)
    api.studioState(clipId).then((s) => {
      setState(s)
      if (s.clip.project_id !== projectId) setProjectId(s.clip.project_id)
    }).catch((e) => setError(errorMessage(e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clipId])

  const selectedClip = useMemo(() => clips?.find((c) => c.id === clipId), [clips, clipId])

  if (error && !options) return <EmptyState icon={<AlertCircle className="w-8 h-8" />} title="Creator Studio couldn't load" description={error} />

  return (
    <div>
      <PageHeader
        eyebrow="YouTube"
        title="Creator Studio"
        subtitle="Thumbnails, titles, descriptions, tags, captions and upload-ready packages, all made on this PC from your clip."
        actions={
          state && (
            <div className="text-right">
              <p className="text-sm text-slate-200 max-w-xs truncate">{state.clip.title || `Clip ${state.clip.id}`}</p>
              <p className="text-xs text-slate-500">{formatTime(state.clip.duration)} · clip #{state.clip.id}</p>
            </div>
          )
        }
      />
      <div className="overflow-x-auto mb-5">
        <Tabs items={TABS} active={tab} onChange={(t) => go({ tab: t })} />
      </div>

      {tab !== "clips" && !clipId && (
        <EmptyState icon={<Clapperboard className="w-8 h-8" />} title="Choose a clip first" description="Pick a clip in the Clips tab." action={<Button onClick={() => go({ tab: "clips" })}>Go to Clips</Button>} />
      )}

      {tab === "clips" && (
        <div>
          <div className="flex flex-wrap items-center gap-3 mb-4">
            <span className="label !mb-0">Project</span>
            <select className="field max-w-sm" value={projectId} onChange={(e) => setProjectId(parseInt(e.target.value))}>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.clip_count} clips)</option>)}
            </select>
          </div>
          {projects.length === 0 && <EmptyState icon={<Clapperboard className="w-8 h-8" />} title="No clips yet" description="Analyse a video first; its clips appear here." />}
          {!clips && projectId > 0 && <p className="text-sm text-slate-400 flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Loading clips…</p>}
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
            {clips?.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => go({ clip: c.id, project: c.project_id, tab: "thumbnails" })}
                className={cx("text-left rounded-2xl overflow-hidden border bg-white/[0.02] transition-all", c.id === clipId ? "border-purple-500 ring-2 ring-purple-500/40" : "border-white/[0.08] hover:border-white/20")}
              >
                <img src={api.clipThumbUrl(c)} alt="" className="w-full aspect-video object-cover bg-slate-900" loading="lazy" />
                <div className="p-3">
                  <p className="text-sm text-slate-100 line-clamp-2">{c.title || `Clip ${c.id}`}</p>
                  <p className="text-xs text-slate-500 mt-1">{formatTime(c.duration)} · score {Math.round(c.score)} · {c.status}</p>
                </div>
              </button>
            ))}
          </div>
          {selectedClip && <p className="text-xs text-slate-500 mt-4">Selected: {selectedClip.title}</p>}
        </div>
      )}

      {clipId > 0 && !state && tab !== "clips" && <p className="text-sm text-slate-400 flex items-center gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Loading clip…</p>}

      {state && options && tab === "thumbnails" && (
        <ThumbnailEditor
          key={state.clip.id}
          clipId={state.clip.id}
          styles={options.thumbnail_styles}
          fonts={options.thumbnail_fonts}
          suggestions={[...new Set([state.studio.selected?.thumbnail_text, ...(state.studio.generated?.thumbnail_texts ?? [])].filter(Boolean) as string[])]}
          saved={state.thumbnail_spec}
        />
      )}
      {state && tab === "seo" && <SeoPanel state={state} onState={setState} />}
      {state && tab === "captions" && (
        <div className="grid xl:grid-cols-[minmax(0,1fr)_320px] gap-5">
          <CaptionsPanel clipId={state.clip.id} aspect={captionAspect} enabled={burn} onEnabledChange={setBurn} options={captionOpts} onOptionsChange={(o) => { setCaptionOpts(o); setCapNote(null) }} reframe={state.reframe_x != null ? "manual" : undefined} />
          <Card className="self-start">
            <CardHeader>
              <CardTitle className="text-base">Caption format</CardTitle>
              <CardDescription>Preview shape and saving. Captions are word-timed from Whisper; fix wrong words with “Edit caption text”.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <Segmented<AspectRatio> value={captionAspect} onChange={setCaptionAspect} options={[{ value: "9:16", label: "9:16" }, { value: "1:1", label: "1:1" }, { value: "16:9", label: "16:9" }]} />
              <Button size="sm" leftIcon={<Save className="w-4 h-4" />} disabled={!captionOpts} onClick={() => captionOpts && api.saveCaptionSettings(state.clip.id, captionOpts).then(() => setCapNote("Saved as this clip's caption style.")).catch((e) => setCapNote(errorMessage(e)))}>
                Save as clip default
              </Button>
              {capNote && <p className="text-xs text-emerald-400">{capNote}</p>}
              <p className="text-[11px] text-slate-500">The Export tab uses the style shown here.</p>
            </CardContent>
          </Card>
        </div>
      )}
      {state && tab === "editing" && <FramingPanel state={state} onState={setState} />}
      {state && options && tab === "export" && <ExportPanel state={state} options={options} captionOptions={captionOpts} />}
    </div>
  )
}
