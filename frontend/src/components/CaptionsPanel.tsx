import { useEffect, useState } from "react"
import { Captions, Eye, FileText, Loader2, RotateCcw, Save, AlertCircle } from "lucide-react"
import { Button, Card, CardHeader, CardTitle, CardDescription, CardContent, Toggle, Badge } from "./ui"
import { CaptionLivePreview } from "./CaptionLivePreview"
import { api, errorMessage, type AspectRatio, type CaptionOptions, type CaptionStyle, type CaptionWord, type ReframeMode } from "../api"

const STYLE_HINTS: Record<CaptionStyle, string> = {
  clean: "White, outlined, short phrases",
  highlight: "Spoken word lights up",
  pop: "1–2 words pop in",
  boxed: "Text on a dark box",
  bold: "Big upper-case impact",
  minimal: "Small, subtle",
  karaoke: "Words fill as they're spoken",
  podcast: "Longer lines on a dark bar",
}
const ACCENTS = ["#FFD400", "#22C55E", "#22D3EE", "#F472B6", "#FB923C", "#FFFFFF"]

/**
 * Caption style + text editing for one clip. All rendering is done locally by
 * FFmpeg/libass; "Preview" renders a real few-second clip with these settings.
 */
export const CaptionsPanel = ({
  clipId,
  aspect,
  enabled,
  onEnabledChange,
  options,
  onOptionsChange,
  reframe,
}: {
  clipId: number
  aspect: AspectRatio
  reframe?: ReframeMode
  enabled: boolean
  onEnabledChange: (v: boolean) => void
  options: CaptionOptions | null
  onOptionsChange: (o: CaptionOptions) => void
}) => {
  const [styles, setStyles] = useState<Record<CaptionStyle, string> | null>(null)
  const [words, setWords] = useState<CaptionWord[]>([])
  const [savedWords, setSavedWords] = useState<string>("")
  const [edited, setEdited] = useState(false)
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState<"" | "preview" | "save" | "reset">("")
  const [preview, setPreview] = useState<{ url: string; seconds: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [speakerCount, setSpeakerCount] = useState(0)
  const [fonts, setFonts] = useState<string[]>([])

  useEffect(() => {
    api
      .getSettings()
      .then((s) => setFonts(s.caption_fonts ?? []))
      .catch(() => undefined)
    api
      .clipSpeakers(clipId)
      .then((sp) => setSpeakerCount(sp.detected ? sp.count : 0))
      .catch(() => setSpeakerCount(0))
    api
      .getCaptions(clipId)
      .then((c) => {
        setStyles(c.styles)
        setWords(c.words)
        setSavedWords(JSON.stringify(c.words))
        setEdited(c.edited)
        onOptionsChange(c.options)
      })
      .catch((e) => setError(errorMessage(e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clipId])

  if (!options || !styles) {
    return (
      <Card>
        <CardContent className="p-6 text-sm text-slate-400">{error ?? "Loading captions…"}</CardContent>
      </Card>
    )
  }

  const set = <K extends keyof CaptionOptions>(k: K, v: CaptionOptions[K]) => {
    setPreview(null)
    onOptionsChange({ ...options, [k]: v })
  }

  const runPreview = async () => {
    setBusy("preview")
    setError(null)
    try {
      const r = await api.captionPreview(clipId, options, aspect, reframe)
      setPreview({ url: r.url, seconds: r.render_seconds })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const dirtyWords = JSON.stringify(words) !== savedWords
  const saveWords = async () => {
    setBusy("save")
    setError(null)
    try {
      const c = await api.saveCaptionWords(clipId, words)
      setWords(c.words)
      setSavedWords(JSON.stringify(c.words))
      setEdited(c.edited)
      setPreview(null)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }
  const resetWords = async () => {
    if (!confirm("Discard your caption text changes and use the transcript again?")) return
    setBusy("reset")
    try {
      const c = await api.resetCaptionWords(clipId)
      setWords(c.words)
      setSavedWords(JSON.stringify(c.words))
      setEdited(c.edited)
      setPreview(null)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const select = "field"

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Captions className="w-5 h-5" /> Captions {edited && <Badge variant="info">text edited</Badge>}
        </CardTitle>
        <CardDescription>Word-timed captions from the transcript, burned into the video</CardDescription>
      </CardHeader>
      <CardContent>
        <Toggle label="Burn in captions" checked={enabled} onChange={onEnabledChange} />

        <div className={enabled ? "" : "opacity-40 pointer-events-none"}>
          <div className="rounded-xl bg-slate-950 border border-white/[0.06] p-4 mb-4">
            <CaptionLivePreview options={options} words={words} aspect={aspect} poster={api.clipThumbUrl({ id: clipId, start_time: words[0]?.start ?? 0 })} />
          </div>
          <p className="label">Presets</p>
          <div className="grid grid-cols-2 gap-2 mt-2">
            {(Object.keys(styles) as CaptionStyle[]).map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => set("style", s)}
                className={
                  "text-left px-3 py-2 rounded-lg border transition-all " +
                  (options.style === s ? "bg-purple-600/20 border-purple-500 text-white" : "bg-slate-800 border-slate-700 text-slate-300 hover:border-slate-500")
                }
              >
                <span
                  className="text-sm font-bold block"
                  style={{
                    color: s === "bold" ? options.accent_color : "#fff",
                    textTransform: s === "bold" ? "uppercase" : undefined,
                    fontWeight: s === "minimal" ? 500 : 800,
                    background: s === "boxed" ? "rgba(0,0,0,.55)" : undefined,
                    display: "inline-block",
                    padding: s === "boxed" ? "0 4px" : 0,
                  }}
                >
                  {s === "highlight" ? (
                    <>
                      {styles[s].split(" ")[0]} <span style={{ color: options.accent_color }}>{styles[s].split(" ").slice(1).join(" ")}</span>
                    </>
                  ) : (
                    styles[s]
                  )}
                </span>
                <p className="text-[11px] text-slate-500">{STYLE_HINTS[s]}</p>
              </button>
            ))}
          </div>

          <div className="grid grid-cols-2 gap-3 mt-4">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Position</label>
              <select value={options.position} onChange={(e) => set("position", e.target.value as CaptionOptions["position"])} className={select}>
                <option value="bottom">Lower third</option>
                <option value="middle">Middle</option>
                <option value="top">Top</option>
              </select>
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Size</label>
              <select value={options.size} onChange={(e) => set("size", e.target.value as CaptionOptions["size"])} className={select}>
                <option value="small">Small</option>
                <option value="medium">Medium</option>
                <option value="large">Large</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 mt-4">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Font</label>
              <select value={options.font ?? ""} onChange={(e) => set("font", e.target.value || null)} className={select}>
                <option value="">Style default</option>
                {fonts.map((f) => (
                  <option key={f} value={f} style={{ fontFamily: f }}>
                    {f}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Text colour</label>
              <div className="flex items-center gap-2">
                <input type="color" value={options.text_color} onChange={(e) => set("text_color", e.target.value.toUpperCase())} className="w-10 h-9 rounded-lg bg-transparent border border-white/10 cursor-pointer" />
                <span className="text-xs text-slate-400 font-mono">{options.text_color}</span>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 mt-4">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Outline</label>
              <select value={options.outline ?? "auto"} onChange={(e) => set("outline", e.target.value as CaptionOptions["outline"])} className={select}>
                <option value="auto">Style default</option>
                <option value="none">None</option>
                <option value="thin">Thin</option>
                <option value="thick">Thick</option>
              </select>
            </div>
            <div className="flex items-end">
              <Toggle label="Background box" checked={!!options.box_background || options.style === "boxed" || options.style === "podcast"} onChange={(v) => set("box_background", v)} disabled={options.style === "boxed" || options.style === "podcast"} />
            </div>
          </div>

          <div className="mt-4">
            <label className="block text-xs text-slate-400 mb-1">Highlight colour (spoken and key words)</label>
            <div className="flex gap-2">
              {ACCENTS.map((c) => (
                <button
                  key={c}
                  type="button"
                  title={c}
                  onClick={() => set("accent_color", c)}
                  className={"w-7 h-7 rounded-full border-2 " + (options.accent_color.toUpperCase() === c ? "border-white" : "border-slate-700")}
                  style={{ background: c }}
                />
              ))}
            </div>
          </div>

          <div className="mt-4 space-y-1">
            <Toggle label="Colour key words" description="Numbers and emphasis words get the accent colour" checked={options.highlight_keywords} onChange={(v) => set("highlight_keywords", v)} />
            <Toggle label="UPPER CASE" checked={options.uppercase || options.style === "bold"} onChange={(v) => set("uppercase", v)} disabled={options.style === "bold"} />
            {speakerCount >= 2 && (
              <Toggle
                label="Colour by speaker"
                description={options.style === "bold" ? "Not used with the Bold style" : `${speakerCount} speakers in this clip: each gets its own colour (from speaker detection)`}
                checked={!!options.speaker_colors}
                onChange={(v) => set("speaker_colors", v)}
                disabled={options.style === "bold"}
              />
            )}
          </div>

          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" leftIcon={busy === "preview" ? <Loader2 className="w-4 h-4 animate-spin" /> : <Eye className="w-4 h-4" />} onClick={runPreview} disabled={busy !== ""}>
              {busy === "preview" ? "Rendering with FFmpeg…" : "Render exact preview"}
            </Button>
            <Button size="sm" variant="outline" leftIcon={<FileText className="w-4 h-4" />} onClick={() => setEditing((v) => !v)}>
              {editing ? "Hide text editor" : "Edit caption text"}
            </Button>
          </div>

          {preview && (
            <div className="mt-3">
              <video key={preview.url} src={preview.url} controls autoPlay muted loop className="w-full max-h-96 bg-black rounded-lg" />
              <p className="text-[11px] text-slate-500 mt-1">Real render of the first seconds ({aspect}, low quality), took {preview.seconds}s.</p>
            </div>
          )}

          {editing && (
            <div className="mt-4 p-3 rounded-lg bg-slate-900/60 border border-slate-700">
              <p className="text-xs text-slate-400 mb-2">
                Fix any word Whisper got wrong. Timings stay the same; clearing a word removes it. Saved edits are kept if you re-analyse.
              </p>
              {words.length === 0 ? (
                <p className="text-sm text-slate-500">No speech in this clip.</p>
              ) : (
                <div className="flex flex-wrap gap-1 max-h-64 overflow-y-auto">
                  {words.map((w, i) => (
                    <input
                      key={i}
                      value={w.word}
                      title={`${w.start.toFixed(2)}–${w.end.toFixed(2)} s`}
                      size={Math.max(2, w.word.length)}
                      onChange={(e) => setWords((cur) => cur.map((x, j) => (j === i ? { ...x, word: e.target.value } : x)))}
                      className="bg-slate-800 border border-slate-700 rounded px-1 py-0.5 text-sm text-slate-100 focus:border-purple-500 outline-none"
                    />
                  ))}
                </div>
              )}
              <div className="flex gap-2 mt-3">
                <Button size="sm" leftIcon={<Save className="w-4 h-4" />} onClick={saveWords} disabled={!dirtyWords || busy !== ""} isLoading={busy === "save"}>
                  Save text
                </Button>
                {edited && (
                  <Button size="sm" variant="ghost" leftIcon={<RotateCcw className="w-4 h-4" />} onClick={resetWords} disabled={busy !== ""}>
                    Back to transcript
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>

        <div className="mt-4 flex gap-3 text-xs">
          <a href={api.captionFileUrl(clipId, "srt")} className="text-purple-400 hover:text-purple-300 underline">
            Download .srt
          </a>
          <a href={api.captionFileUrl(clipId, "vtt")} className="text-purple-400 hover:text-purple-300 underline">
            Download .vtt
          </a>
          <span className="text-slate-500">(an .srt is also saved next to each export)</span>
        </div>
        {error && (
          <p className="text-xs text-red-400 mt-3 flex gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            {error}
          </p>
        )}
      </CardContent>
    </Card>
  )
}
