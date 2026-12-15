import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { Link, useSearchParams } from "react-router-dom"
import {
  AlertCircle, AlertTriangle, CheckCircle2, ExternalLink, Film, ImageIcon, Loader2, Lock, Search, Send, Sparkles,
  Upload as UploadIcon, Wand2, X, SquarePlay as Youtube,
} from "lucide-react"
import {
  youtubeApi, errorMessage, formatBytes, formatTime,
  type StudioFrame, type ThumbStyle, type YtDraft, type YtLibrary, type YtLibraryClip, type YtPublication, type YtStatus,
  type YtSuggestion, type YtPrivacy,
} from "../api"
import { Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState, PageHeader, ProgressBar, Segmented, Select, SkeletonText, StatusBadge, cx } from "../components/ui"

const when = (iso: string | null) => (iso ? new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z").toLocaleDateString() : "")
const STYLES: ThumbStyle[] = ["bold", "clean", "educational", "podcast", "entertainment", "reaction"]
const TERMINAL = ["completed", "failed", "cancelled"]

const Notice = ({ tone, children, onClose }: { tone: "error" | "ok" | "warn" | "info"; children: React.ReactNode; onClose?: () => void }) => (
  <div className={cx("mb-4 p-3.5 rounded-xl border text-sm flex gap-3 items-start",
    tone === "error" && "border-red-500/30 bg-red-900/20 text-red-200",
    tone === "ok" && "border-emerald-500/30 bg-emerald-900/20 text-emerald-200",
    tone === "warn" && "border-amber-500/30 bg-amber-900/20 text-amber-200",
    tone === "info" && "border-sky-500/30 bg-sky-900/20 text-sky-200")}>
    {tone === "ok" ? <CheckCircle2 className="w-5 h-5 shrink-0" /> : tone === "info" ? <AlertCircle className="w-5 h-5 shrink-0" /> : <AlertTriangle className="w-5 h-5 shrink-0" />}
    <div className="flex-1 min-w-0">{children}</div>
    {onClose && <button className="text-current/70 hover:text-white" onClick={onClose} aria-label="Dismiss"><X className="w-4 h-4" /></button>}
  </div>
)

const PROCESSING_LABEL: Record<string, { label: string; variant: "success" | "info" | "error" | "warning" | "secondary" }> = {
  rendered: { label: "Rendered", variant: "success" },
  rendering: { label: "Rendering", variant: "info" },
  failed: { label: "Render failed", variant: "error" },
  not_rendered: { label: "Not rendered", variant: "secondary" },
  file_missing: { label: "File missing", variant: "warning" },
}

const ytLabel = (p: YtPublication | null) => {
  if (!p) return { label: "Not published", variant: "secondary" as const }
  if (p.status === "completed") return { label: p.privacy_result && p.privacy_result !== p.privacy ? `Published (${p.privacy_result})` : `Published · ${p.privacy}`, variant: "success" as const }
  if (p.status === "failed") return { label: "Upload failed", variant: "error" as const }
  if (p.status === "cancelled") return { label: "Cancelled", variant: "secondary" as const }
  return { label: p.status === "uploading" ? `Uploading ${p.progress}%` : "Queued", variant: "info" as const }
}

// ------------------------------------------------------------------ connection

const ConnectionCard = ({ status, onChange, setError }: { status: YtStatus; onChange: () => void; setError: (e: string | null) => void }) => {
  const [busy, setBusy] = useState(false)
  const c = status.connection
  const connect = async () => {
    setBusy(true)
    try {
      const { url } = await youtubeApi.connect()
      window.location.assign(url)
    } catch (e) {
      setError(errorMessage(e))
      setBusy(false)
    }
  }
  const disconnect = async () => {
    if (!window.confirm("Disconnect this YouTube channel? ClipPilot revokes its access at Google and deletes the stored tokens. Your publishing history stays.")) return
    setBusy(true)
    try {
      await youtubeApi.disconnect()
      onChange()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const q = status.quota
  return (
    <Card className="mb-6">
      <div className="flex flex-col lg:flex-row lg:items-center gap-5">
        <div className="flex items-center gap-4 flex-1 min-w-0">
          {c?.channel_thumbnail ? (
            <img src={c.channel_thumbnail} alt="" referrerPolicy="no-referrer" className="w-14 h-14 rounded-full ring-2 ring-white/10 object-cover" />
          ) : (
            <div className="w-14 h-14 rounded-full bg-red-500/15 flex items-center justify-center"><Youtube className="w-7 h-7 text-red-400" /></div>
          )}
          <div className="min-w-0">
            {!status.configured ? (
              <>
                <p className="text-slate-100 font-medium">YouTube publishing isn't set up yet</p>
                <p className="text-xs text-slate-400 mt-1 max-w-2xl">{status.setup_help}</p>
                <p className="text-xs text-slate-500 mt-1">Redirect URI to register in Google Cloud Console: <code className="text-slate-300">{status.redirect_uri}</code></p>
              </>
            ) : c ? (
              <>
                <p className="text-slate-100 font-medium truncate">{c.channel_title || c.channel_id}</p>
                <p className="text-xs text-slate-400 mt-0.5">
                  {c.status === "active" ? "Connected" : "Needs to be connected again"} · <a className="text-purple-300 hover:text-purple-200" href={c.channel_url} target="_blank" rel="noreferrer">Open channel</a>
                </p>
              </>
            ) : (
              <>
                <p className="text-slate-100 font-medium">Connect your YouTube channel</p>
                <p className="text-xs text-slate-400 mt-1 max-w-2xl">
                  You sign in on Google's own page. ClipPilot asks only to upload videos and to read your channel's name. Your tokens stay encrypted on this {status.server_mode ? "server" : "computer"}.
                </p>
              </>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="text-xs text-slate-400 leading-5" title={q.note}>
            <div><span className="text-slate-200 tabular-nums">{q.uploads_left}</span> of {q.uploads_limit} uploads left today</div>
            <div><span className="text-slate-200 tabular-nums">{q.units_left.toLocaleString()}</span> API units left · resets {new Date(q.resets_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</div>
          </div>
          {status.configured && (!c || c.status !== "active") && (
            <Button variant="gradient" onClick={connect} isLoading={busy} leftIcon={<Youtube className="w-4 h-4" />}>{c ? "Connect again" : "Connect YouTube"}</Button>
          )}
          {c && <Button variant="outline" onClick={disconnect} disabled={busy}>Disconnect</Button>}
        </div>
      </div>
      {c?.status === "needs_reconnect" && <div className="mt-4"><Notice tone="warn">{c.message || "Google no longer accepts ClipPilot's access. Connect again."}</Notice></div>}
      {c?.privacy_locked && (
        <div className="mt-4">
          <Notice tone="warn">
            <p className="font-medium">YouTube is keeping uploads from this app private.</p>
            <p className="text-xs mt-1">{c.message} Videos you send as Public or Unlisted will stay Private until Google approves the app's API audit; you can still change them yourself in YouTube Studio.</p>
          </Notice>
        </div>
      )}
    </Card>
  )
}

// ------------------------------------------------------------------ editor

const chips = (s: string) => s.split(/[,\n]/).map((x) => x.trim()).filter(Boolean)

const ClipEditorPanel = ({ clipId, status, onClose, onSaved }: { clipId: number; status: YtStatus; onClose: () => void; onSaved: () => void }) => {
  const [d, setD] = useState<YtDraft | null>(null)
  const [form, setForm] = useState({ title: "", description: "", hashtags: "", tags: "", category_id: "22", privacy: "private" as YtPrivacy, made_for_kids: false, export_id: null as number | null })
  const [sug, setSug] = useState<YtSuggestion | null>(null)
  const [frames, setFrames] = useState<StudioFrame[] | null>(null)
  const [style, setStyle] = useState<ThumbStyle>("bold")
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const load = useCallback((x: YtDraft) => {
    setD(x)
    setForm({ title: x.title, description: x.description, hashtags: x.hashtags.join(" "), tags: x.tags.join(", "), category_id: x.category_id,
      privacy: x.privacy, made_for_kids: x.made_for_kids, export_id: x.chosen_export_id })
  }, [])
  useEffect(() => {
    setD(null); setSug(null); setFrames(null); setError(null)
    youtubeApi.draft(clipId).then(load).catch((e) => setError(errorMessage(e)))
  }, [clipId, load])

  const run = async (what: string, fn: () => Promise<void>) => {
    setBusy(what); setError(null)
    try { await fn() } catch (e) { setError(errorMessage(e)) } finally { setBusy(null) }
  }
  const save = () => run("save", async () => {
    const x = await youtubeApi.saveDraft(clipId, { title: form.title, description: form.description, hashtags: form.hashtags.split(/\s+/).filter(Boolean),
      tags: chips(form.tags), category_id: form.category_id, privacy: form.privacy, made_for_kids: form.made_for_kids, export_id: form.export_id })
    load(x); setSaved(true); setTimeout(() => setSaved(false), 2000); onSaved()
  })
  const suggest = (ai: boolean) => run(ai ? "ai" : "suggest", async () => setSug(await youtubeApi.suggest(clipId, ai)))
  const thumb = (what: string, fn: () => Promise<unknown>) => run(what, async () => { await fn(); load(await youtubeApi.draft(clipId)); onSaved() })

  if (!d) return <Card><CardContent>{error ? <Notice tone="error">{error}</Notice> : <SkeletonText lines={8} />}</CardContent></Card>
  const titleLen = form.title.length
  return (
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <CardTitle>Publishing details</CardTitle>
            <CardDescription>{d.clip.title || `Clip ${d.clip.id}`} · {formatTime(d.clip.duration)}</CardDescription>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-white" aria-label="Close"><X className="w-5 h-5" /></button>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {error && <Notice tone="error" onClose={() => setError(null)}>{error}</Notice>}
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" leftIcon={<Sparkles className="w-3.5 h-3.5" />} isLoading={busy === "suggest"} onClick={() => suggest(false)}>Suggest from transcript</Button>
          {d.local_ai_available && <Button size="sm" variant="outline" leftIcon={<Wand2 className="w-3.5 h-3.5" />} isLoading={busy === "ai"} onClick={() => suggest(true)}>Ask local AI</Button>}
        </div>
        {sug && (
          <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] p-3 space-y-2 text-xs">
            <p className="text-slate-400">Suggestions from this clip's transcript{sug.ai ? " and the local AI" : ""}. Click one to use it; nothing is applied until you save.</p>
            {sug.ai_note && <p className="text-amber-300">{sug.ai_note}</p>}
            {sug.ai_status === "queued" || sug.ai_status === "running" ? <p className="text-sky-300">Local AI is working; ask again in a minute to see its ideas.</p> : null}
            <div className="flex flex-wrap gap-1.5">
              {[...(sug.ai?.titles || []), ...sug.titles].map((t, i) => (
                <button key={i} className="px-2 py-1 rounded-lg bg-white/[0.05] hover:bg-purple-600/30 text-slate-200 text-left" onClick={() => setForm((f) => ({ ...f, title: t }))}>{t}</button>
              ))}
            </div>
            <div className="flex flex-wrap gap-2">
              {(sug.ai?.description || sug.description) && <Button size="sm" variant="ghost" onClick={() => setForm((f) => ({ ...f, description: sug.ai?.description || sug.description }))}>Use description</Button>}
              {sug.hashtags.length > 0 && <Button size="sm" variant="ghost" onClick={() => setForm((f) => ({ ...f, hashtags: (sug.ai?.hashtags?.length ? sug.ai.hashtags : sug.hashtags).join(" ") }))}>Use hashtags</Button>}
              {sug.tags.length > 0 && <Button size="sm" variant="ghost" onClick={() => setForm((f) => ({ ...f, tags: sug.tags.join(", ") }))}>Use tags</Button>}
            </div>
          </div>
        )}
        <div>
          <label className="label">Title <span className={cx("ml-1", titleLen > 100 ? "text-red-400" : "text-slate-500")}>{titleLen}/100</span></label>
          <input className="field" maxLength={100} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
        </div>
        <div>
          <label className="label">Description</label>
          <textarea className="field min-h-[110px]" maxLength={5000} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="label">Hashtags <span className="text-slate-500">(added to the description)</span></label>
            <input className="field" placeholder="#Topic #Shorts" value={form.hashtags} onChange={(e) => setForm({ ...form, hashtags: e.target.value })} />
          </div>
          <div>
            <label className="label">Tags <span className="text-slate-500">(comma separated, 500 chars)</span></label>
            <input className="field" value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} />
          </div>
          <div>
            <label className="label">Category</label>
            <Select value={form.category_id} onChange={(e) => setForm({ ...form, category_id: e.target.value })}>
              {Object.entries(status.categories).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </Select>
          </div>
          <div>
            <label className="label">Video file</label>
            {d.exports.length === 0 ? (
              <p className="text-xs text-amber-300 mt-2">Not rendered yet. <Link className="underline" to={`/clip-editor?project=${d.clip.project_id}&clip=${d.clip.id}`}>Render it in the Clip Editor</Link> first.</p>
            ) : (
              <Select value={form.export_id ?? ""} onChange={(e) => setForm({ ...form, export_id: e.target.value ? Number(e.target.value) : null })}>
                {d.exports.map((x) => <option key={x.export_id} value={x.export_id}>{x.label} · {formatBytes(x.size)} · {when(x.completed_at)}</option>)}
              </Select>
            )}
          </div>
        </div>
        <div>
          <label className="label">Privacy</label>
          <Segmented<YtPrivacy> value={form.privacy} onChange={(v) => setForm({ ...form, privacy: v })}
            options={[{ value: "public", label: "Public" }, { value: "unlisted", label: "Unlisted" }, { value: "private", label: "Private" }]} />
          {status.connection?.privacy_locked && form.privacy !== "private" && (
            <p className="text-xs text-amber-300 mt-1.5 flex gap-1.5"><Lock className="w-3.5 h-3.5" />YouTube has been setting this app's uploads to private; it will probably do so again.</p>
          )}
        </div>
        <label className="flex items-start gap-2 text-sm text-slate-300">
          <input type="checkbox" className="mt-1" checked={form.made_for_kids} onChange={(e) => setForm({ ...form, made_for_kids: e.target.checked })} />
          <span>Made for kids <span className="block text-xs text-slate-500">YouTube requires every upload to say whether it is made for children (COPPA).</span></span>
        </label>

        <div className="border-t border-white/[0.06] pt-4">
          <label className="label">Thumbnail</label>
          <div className="flex gap-4 items-start">
            <div className="w-48 aspect-video rounded-lg overflow-hidden bg-black/40 ring-1 ring-white/[0.08] shrink-0 flex items-center justify-center">
              {d.thumbnail ? <img src={d.thumbnail.url} alt="" className="w-full h-full object-cover" /> : <span className="text-xs text-slate-500 px-2 text-center">YouTube picks a frame</span>}
            </div>
            <div className="text-xs text-slate-400 space-y-1 min-w-0">
              {d.thumbnail ? (
                <>
                  <p className="text-slate-200">{d.thumbnail.label || d.thumbnail.source}</p>
                  <p>{d.thumbnail.width}×{d.thumbnail.height} · {d.thumbnail.mime === "image/png" ? "PNG" : "JPG"} · {formatBytes(d.thumbnail.size)}</p>
                  {d.thumbnail.warnings.map((w, i) => <p key={i} className="text-amber-300">{w}</p>)}
                  <button className="text-slate-400 hover:text-white underline" onClick={() => thumb("clear", () => youtubeApi.thumbClear(clipId))}>Remove</button>
                </>
              ) : <p>JPG or PNG, up to 2 MB, 16:9 (1280×720) recommended. Custom thumbnails need a channel with verified features.</p>}
            </div>
          </div>
          <div className="flex flex-wrap gap-2 mt-3">
            {d.clip.has_design && <Button size="sm" variant="secondary" isLoading={busy === "current"} onClick={() => thumb("current", () => youtubeApi.thumbCurrent(clipId))}>Use clip's thumbnail</Button>}
            <div className="flex gap-1">
              <Select className="!h-8 !py-0 text-xs w-32" value={style} onChange={(e) => setStyle(e.target.value as ThumbStyle)}>
                {STYLES.map((s) => <option key={s} value={s}>{s}</option>)}
              </Select>
              <Button size="sm" variant="secondary" isLoading={busy === "generate"} onClick={() => thumb("generate", () => youtubeApi.thumbGenerate(clipId, style))}>Generate new</Button>
            </div>
            <Button size="sm" variant="secondary" isLoading={busy === "frames"} onClick={() => run("frames", async () => setFrames((await youtubeApi.frames(clipId)).frames))}>Pick a frame</Button>
            <Button size="sm" variant="secondary" leftIcon={<UploadIcon className="w-3.5 h-3.5" />} isLoading={busy === "upload"} onClick={() => fileRef.current?.click()}>Upload JPG/PNG</Button>
            <input ref={fileRef} type="file" accept="image/jpeg,image/png" className="hidden" onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ""
              if (!f) return
              if (f.size > status.thumbnail_max_bytes) { setError(`That image is ${formatBytes(f.size)}; YouTube accepts up to 2 MB.`); return }
              thumb("upload", () => youtubeApi.thumbUpload(clipId, f))
            }} />
            <Link to={`/studio?project=${d.clip.project_id}&clip=${d.clip.id}&tab=thumbnails`}><Button size="sm" variant="ghost" leftIcon={<ImageIcon className="w-3.5 h-3.5" />}>Open thumbnail editor</Button></Link>
          </div>
          {frames && (
            <div className="grid grid-cols-4 gap-2 mt-3">
              {frames.map((f) => (
                <button key={f.file} className={cx("rounded-lg overflow-hidden ring-1 ring-white/[0.08] hover:ring-purple-400 relative", busy === "frame" && "opacity-50")} disabled={!!busy}
                  onClick={() => thumb("frame", () => youtubeApi.thumbFrame(clipId, f.file))} title={`${f.rel_time.toFixed(1)} s`}>
                  <img src={f.url} alt="" className="w-full aspect-video object-cover" />
                  {f.best && <span className="absolute top-1 left-1 text-[10px] px-1 rounded bg-purple-600 text-white">best</span>}
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="flex items-center gap-3 pt-2">
          <Button onClick={save} isLoading={busy === "save"} disabled={!form.title.trim()}>Save details</Button>
          {saved && <span className="text-xs text-emerald-300">Saved</span>}
          {!d.saved && !saved && <span className="text-xs text-slate-500">Not saved yet: these come from the clip's existing title and Creator Studio choices.</span>}
        </div>
      </CardContent>
    </Card>
  )
}

// ------------------------------------------------------------------ confirmation

const ConfirmDialog = ({ clips, status, onCancel, onConfirm, busy }: { clips: YtLibraryClip[]; status: YtStatus; onCancel: () => void; onConfirm: () => void; busy: boolean }) => {
  const [ok, setOk] = useState(false)
  const pub = clips.filter((c) => c.privacy === "public").length
  const overQuota = clips.length > status.quota.uploads_left
  // Portal: the page wrapper's fade-in leaves a transform, which breaks position: fixed inside it
  return createPortal(
    <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4" role="dialog" aria-modal="true">
      <div className="w-full max-w-2xl max-h-[85vh] flex flex-col rounded-2xl bg-[#12131a] border border-white/[0.08] shadow-2xl">
        <div className="p-5 border-b border-white/[0.06]">
          <h2 className="text-lg font-semibold text-slate-50">Publish {clips.length} video{clips.length === 1 ? "" : "s"} to YouTube?</h2>
          <p className="text-sm text-slate-400 mt-1">To <span className="text-slate-200">{status.connection?.channel_title}</span>. Only the videos listed here will be uploaded.</p>
        </div>
        <div className="overflow-y-auto p-5 space-y-2">
          {clips.map((c) => (
            <div key={c.id} className="flex items-center gap-3 text-sm">
              <img src={c.thumbnail.url || c.frame_url} alt="" className="w-20 aspect-video object-cover rounded-md bg-black/40" />
              <div className="flex-1 min-w-0">
                <p className="text-slate-100 truncate">{c.publish_title || c.title || `Clip ${c.id}`}</p>
                <p className="text-xs text-slate-500">{c.project_name} · {formatTime(c.duration)} · {c.thumbnail.status === "chosen" ? "custom thumbnail" : "YouTube picks the thumbnail"}{!c.draft_saved && " · details not reviewed"}</p>
              </div>
              <Badge variant={c.privacy === "public" ? "warning" : "secondary"}>{c.privacy}</Badge>
            </div>
          ))}
        </div>
        <div className="p-5 border-t border-white/[0.06] space-y-3">
          {pub > 0 && <p className="text-xs text-amber-300">{pub} video{pub === 1 ? " is" : "s are"} set to Public and will be visible to everyone once YouTube finishes processing.</p>}
          {status.connection?.privacy_locked && <p className="text-xs text-amber-300">YouTube has been forcing this app's uploads to private; expect these to arrive as private.</p>}
          {overQuota && <p className="text-xs text-amber-300">Only {status.quota.uploads_left} uploads are left in today's quota. The rest will fail with a quota message and can be retried after it resets.</p>}
          <label className="flex items-start gap-2 text-sm text-slate-300">
            <input type="checkbox" className="mt-1" checked={ok} onChange={(e) => setOk(e.target.checked)} />
            I own the rights to these videos and want ClipPilot to upload them to this channel now.
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
            <Button variant="gradient" leftIcon={<Send className="w-4 h-4" />} disabled={!ok} isLoading={busy} onClick={onConfirm}>Upload {clips.length}</Button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}

// ------------------------------------------------------------------ batch progress

const BatchProgress = ({ items, onRetry, onCancel, onClose }: { items: YtPublication[]; onRetry: (id: number) => void; onCancel: (id: number) => void; onClose: () => void }) => {
  const overall = items.length ? Math.round(items.reduce((a, p) => a + (TERMINAL.includes(p.status) ? 100 : p.progress), 0) / items.length) : 0
  const done = items.filter((p) => TERMINAL.includes(p.status)).length
  const failed = items.filter((p) => p.status === "failed").length
  return (
    <Card className="mb-6">
      <CardHeader>
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle>Publishing {items.length} video{items.length === 1 ? "" : "s"}</CardTitle>
            <CardDescription>{done} of {items.length} finished{failed ? ` · ${failed} failed (retry safely: nothing is uploaded twice)` : ""}. You can leave this page; uploads continue on the {""}server.</CardDescription>
          </div>
          {done === items.length && <Button size="sm" variant="ghost" onClick={onClose}>Close</Button>}
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <ProgressBar value={overall} label="Overall" />
        {items.map((p) => (
          <div key={p.id} className="flex items-center gap-3">
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 text-sm">
                <span className="text-slate-200 truncate">{p.title}</span>
                <StatusBadge status={p.status === "pending" ? "queued" : p.status} />
                {p.thumbnail_status === "failed" && <Badge variant="warning">thumbnail failed</Badge>}
                {p.thumbnail_status === "uploaded" && <Badge variant="success">thumbnail set</Badge>}
              </div>
              {!TERMINAL.includes(p.status) && <ProgressBar value={p.progress} showLabel={false} className="mt-1.5" />}
              {p.message && <p className={cx("text-xs mt-1", p.status === "failed" ? "text-red-300" : "text-slate-500")}>{p.message}</p>}
            </div>
            {p.video_url && <a href={p.video_url} target="_blank" rel="noreferrer"><Button size="sm" variant="outline" rightIcon={<ExternalLink className="w-3.5 h-3.5" />}>Open on YouTube</Button></a>}
            {p.can_retry && <Button size="sm" variant="secondary" onClick={() => onRetry(p.id)}>Retry</Button>}
            {p.can_cancel && <Button size="sm" variant="ghost" onClick={() => onCancel(p.id)}>Cancel</Button>}
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

// ------------------------------------------------------------------ page

export const Publish = () => {
  const [params, setParams] = useSearchParams()
  const [status, setStatus] = useState<YtStatus | null>(null)
  const [lib, setLib] = useState<YtLibrary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ tone: "ok" | "error" | "warn"; text: string } | null>(null)
  const [q, setQ] = useState("")
  const [project, setProject] = useState<number | 0>(0)
  const [sort, setSort] = useState<"newest" | "oldest">("newest")
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [editing, setEditing] = useState<number | null>(null)
  const editorRef = useRef<HTMLDivElement>(null)
  // Below 2xl the editor sits under the clip list: bring it into view when it opens
  useEffect(() => {
    if (editing != null && !window.matchMedia("(min-width: 96rem)").matches) editorRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
  }, [editing])
  const [confirming, setConfirming] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [batch, setBatch] = useState<string | null>(() => sessionStorage.getItem("yt-batch"))
  const [batchItems, setBatchItems] = useState<YtPublication[]>([])

  const refresh = useCallback(() => {
    Promise.all([youtubeApi.status(), youtubeApi.library()])
      .then(([s, l]) => { setStatus(s); setLib(l) })
      .catch((e) => setError(errorMessage(e)))
  }, [])
  useEffect(refresh, [refresh])

  // Back from Google
  useEffect(() => {
    const err = params.get("youtube_error")
    if (params.get("connected")) setNotice({ tone: "ok", text: "YouTube channel connected." })
    else if (err) setNotice({ tone: "error", text: err })
    if (err || params.get("connected")) setParams({}, { replace: true })
  }, [params, setParams])

  // Live progress of the current batch
  useEffect(() => {
    if (!batch) return
    sessionStorage.setItem("yt-batch", batch)
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      try {
        const items = await youtubeApi.publications(batch)
        if (stop) return
        setBatchItems(items)
        if (items.length && items.every((p) => TERMINAL.includes(p.status) && p.thumbnail_status !== "pending")) { refresh(); return }
      } catch (e) {
        if (!stop) setError(errorMessage(e))
      }
      if (!stop) timer = setTimeout(tick, 2000)
    }
    tick()
    return () => { stop = true; clearTimeout(timer) }
  }, [batch, refresh])

  const clips = useMemo(() => {
    if (!lib) return []
    const needle = q.trim().toLowerCase()
    const out = lib.clips.filter((c) => (!project || c.project_id === project) &&
      (!needle || [c.title, c.publish_title, c.project_name].some((x) => (x || "").toLowerCase().includes(needle))))
    out.sort((a, b) => ((a.created_at || "") < (b.created_at || "") ? -1 : 1) * (sort === "newest" ? -1 : 1))
    return out
  }, [lib, q, project, sort])

  const publishable = (c: YtLibraryClip) => c.processing.status === "rendered" && c.youtube?.status !== "completed" && !["pending", "uploading"].includes(c.youtube?.status || "")
  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const chosen = (lib?.clips || []).filter((c) => selected.has(c.id) && publishable(c))
  const canPublish = !!status?.configured && status.connection?.status === "active"

  const doPublish = async () => {
    setPublishing(true)
    try {
      const r = await youtubeApi.publish(chosen.map((c) => c.id))
      setConfirming(false)
      setSelected(new Set())
      if (r.queued.length) { setBatchItems(r.queued); setBatch(r.batch_id) }
      const skipped = r.skipped.map((s) => `${lib?.clips.find((c) => c.id === s.clip_id)?.publish_title || `Clip ${s.clip_id}`}: ${s.reason}`)
      if (skipped.length || r.quota_warning) setNotice({ tone: "warn", text: [r.quota_warning, ...skipped].filter(Boolean).join(" · ") })
      refresh()
    } catch (e) {
      setError(errorMessage(e))
      setConfirming(false)
    } finally {
      setPublishing(false)
    }
  }
  const act = async (fn: () => Promise<unknown>) => {
    try { await fn(); if (batch) setBatchItems(await youtubeApi.publications(batch)); refresh() } catch (e) { setError(errorMessage(e)) }
  }

  return (
    <div className="pb-24">
      <PageHeader eyebrow="YouTube" title="Publish" subtitle="Upload finished clips to your YouTube channel with the official YouTube API. Nothing is uploaded until you confirm."
        actions={<Link to="/youtube-history"><Button variant="outline">Publishing history</Button></Link>} />
      {notice && <Notice tone={notice.tone} onClose={() => setNotice(null)}>{notice.text}</Notice>}
      {error && <Notice tone="error" onClose={() => setError(null)}>{error}</Notice>}
      {!status || !lib ? <SkeletonText lines={8} /> : (
        <>
          <ConnectionCard status={status} onChange={refresh} setError={setError} />
          {batch && batchItems.length > 0 && (
            <BatchProgress items={batchItems} onRetry={(id) => act(() => youtubeApi.retry(id))} onCancel={(id) => act(() => youtubeApi.cancel(id))}
              onClose={() => { setBatch(null); setBatchItems([]); sessionStorage.removeItem("yt-batch") }} />
          )}
          <div className="grid grid-cols-1 2xl:grid-cols-5 gap-6">
            <div className={editing ? "2xl:col-span-3" : "2xl:col-span-5"}>
              <Card>
                <div className="flex flex-col md:flex-row gap-3 mb-4">
                  <div className="relative flex-1">
                    <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
                    <input className="field !pl-9" placeholder="Search clips and projects" value={q} onChange={(e) => setQ(e.target.value)} />
                  </div>
                  <Select className="md:w-56" value={project} onChange={(e) => setProject(Number(e.target.value))}>
                    <option value={0}>All projects ({lib.projects.length})</option>
                    {lib.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </Select>
                  <Select className="md:w-36" value={sort} onChange={(e) => setSort(e.target.value as "newest" | "oldest")}>
                    <option value="newest">Newest first</option>
                    <option value="oldest">Oldest first</option>
                  </Select>
                </div>
                <div className="flex flex-wrap items-center gap-2 mb-4 text-xs">
                  <Button size="sm" variant="ghost" onClick={() => setSelected(new Set(clips.filter(publishable).map((c) => c.id)))}>Select all</Button>
                  <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Deselect all</Button>
                  <Button size="sm" variant="ghost" onClick={() => setSelected(new Set(clips.filter((c) => publishable(c) && !c.youtube).map((c) => c.id)))}>Select only unpublished</Button>
                  <span className="text-slate-400 ml-auto">{chosen.length} selected · {clips.length} clip{clips.length === 1 ? "" : "s"} shown</span>
                </div>
                {lib.clips.length === 0 ? (
                  <EmptyState icon={<Film className="w-8 h-8" />} title="No clips yet" description="Analyse a video to find clips, export them, then publish them here." />
                ) : clips.length === 0 ? (
                  <p className="text-sm text-slate-400 py-8 text-center">No clips match these filters.</p>
                ) : (
                  <div className="divide-y divide-white/[0.05]">
                    {clips.map((c) => {
                      const can = publishable(c)
                      const yt = ytLabel(c.youtube)
                      const pr = PROCESSING_LABEL[c.processing.status]
                      return (
                        <div key={c.id} className={cx("py-3 flex flex-wrap sm:flex-nowrap items-center gap-3", editing === c.id && "bg-purple-500/[0.06] -mx-3 px-3 rounded-xl")}>
                          <input type="checkbox" className="w-4 h-4 shrink-0" checked={selected.has(c.id) && can} disabled={!can} onChange={() => toggle(c.id)}
                            title={can ? "Select" : c.youtube?.status === "completed" ? "Already published to this channel" : c.processing.status !== "rendered" ? "Render (export) this clip first" : "Being published"} />
                          <img src={c.thumbnail.url || c.frame_url} alt="" loading="lazy" className="w-24 sm:w-28 aspect-video object-cover rounded-lg bg-black/40 ring-1 ring-white/[0.06] shrink-0" />
                          <div className="flex-1 min-w-0">
                            <button className="text-sm text-slate-100 hover:text-purple-300 truncate max-w-full text-left" onClick={() => setEditing(c.id)}>{c.publish_title || c.title || `Clip ${c.id}`}</button>
                            <p className="text-xs text-slate-500 truncate">{c.project_name} · {formatTime(c.duration)} · {when(c.created_at)}</p>
                            <div className="flex flex-wrap gap-1.5 mt-1.5">
                              <Badge variant={pr.variant}>{pr.label}{c.processing.status === "rendering" && c.processing.progress != null ? ` ${c.processing.progress}%` : ""}</Badge>
                              <Badge variant={c.thumbnail.status === "chosen" ? "success" : c.thumbnail.status === "design" ? "info" : "secondary"}>
                                {c.thumbnail.status === "chosen" ? "Thumbnail ready" : c.thumbnail.status === "design" ? "Thumbnail design" : "No thumbnail"}
                              </Badge>
                              <Badge variant={yt.variant}>{yt.label}</Badge>
                              {c.youtube?.thumbnail_status === "failed" && <Badge variant="warning">YT thumbnail failed</Badge>}
                            </div>
                          </div>
                          <div className="flex gap-2 shrink-0 w-full sm:w-auto justify-end">
                            {c.youtube?.video_url && <a href={c.youtube.video_url} target="_blank" rel="noreferrer"><Button size="sm" variant="outline" rightIcon={<ExternalLink className="w-3.5 h-3.5" />}>YouTube</Button></a>}
                            {c.processing.status !== "rendered" && <Link to={`/clip-editor?project=${c.project_id}&clip=${c.id}`}><Button size="sm" variant="ghost">Render</Button></Link>}
                            <Button size="sm" variant="secondary" onClick={() => setEditing(c.id)}>Edit details</Button>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </Card>
            </div>
            {editing != null && (
              <div ref={editorRef} className="2xl:col-span-2 scroll-mt-20">
                <div className="2xl:sticky 2xl:top-6">
                  <ClipEditorPanel clipId={editing} status={status} onClose={() => setEditing(null)} onSaved={refresh} />
                </div>
              </div>
            )}
          </div>

          {createPortal(
          <div className="fixed bottom-0 left-0 right-0 lg:left-[248px] z-40 border-t border-white/[0.06] bg-[#0b0c11]/90 backdrop-blur px-6 py-3 flex items-center gap-3">
            <span className="text-sm text-slate-300">{chosen.length} selected</span>
            {!canPublish && <span className="text-xs text-slate-500">{status.configured ? "Connect a YouTube channel to publish." : "Set up a Google OAuth client to publish (YOUTUBE_STUDIO.md)."}</span>}
            <Button className="ml-auto" variant="gradient" leftIcon={publishing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
              disabled={!canPublish || chosen.length === 0} onClick={() => setConfirming(true)}>
              Review & publish {chosen.length || ""}
            </Button>
          </div>, document.body)}
          {confirming && <ConfirmDialog clips={chosen} status={status} busy={publishing} onCancel={() => setConfirming(false)} onConfirm={doPublish} />}
        </>
      )}
    </div>
  )
}
