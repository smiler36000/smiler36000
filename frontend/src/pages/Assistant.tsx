import React, { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import {
  AlertCircle, Bot, CheckCircle2, Clock, Download, Film, History as HistoryIcon, Image as ImageIcon, Loader2,
  Music, RotateCcw, Send, Sparkles, Undo2, User, Gauge, XCircle, HelpCircle, Plus,
} from "lucide-react"
import {
  api, errorMessage, formatBytes, formatTime,
  type AssistantAction, type AssistantActivity, type AssistantCapabilities, type AssistantClip,
  type AssistantHistoryItem, type AssistantMessage, type AssistantSession, type ProcessingMode, type Project,
} from "../api"
import { Badge, Button, cx, Segmented, Tabs } from "../components/ui"

const STATUS_STYLE: Record<AssistantAction["status"], { icon: React.ElementType; cls: string; label: string }> = {
  done: { icon: CheckCircle2, cls: "text-emerald-300 border-emerald-400/25 bg-emerald-500/10", label: "Done · verified" },
  queued: { icon: Clock, cls: "text-sky-300 border-sky-400/25 bg-sky-500/10", label: "Queued" },
  failed: { icon: XCircle, cls: "text-red-300 border-red-400/25 bg-red-500/10", label: "Not done" },
  info: { icon: HelpCircle, cls: "text-slate-300 border-white/10 bg-white/[0.04]", label: "Info" },
  needs_input: { icon: AlertCircle, cls: "text-amber-300 border-amber-400/25 bg-amber-500/10", label: "Needs you" },
}

const ACTIVE = ["pending", "processing", "transcribing", "analysing", "downloading", "checking"]

const isBusy = (a: AssistantActivity | null) =>
  !!a && (a.jobs.some((j) => ACTIVE.includes(j.status)) || a.tasks.some((t) => ACTIVE.includes(t.status)) ||
    a.packages.some((p) => ACTIVE.includes(p.status)) || a.clips.some((c) => c.export && ACTIVE.includes(c.export.status)) ||
    (!!a.import && ACTIVE.includes(a.import.status)))

// ---------------------------------------------------------------- chat

const ActionChip = ({ a }: { a: AssistantAction }) => {
  const s = STATUS_STYLE[a.status] || STATUS_STYLE.info
  const Icon = s.icon
  if (a.action === "unknown" || a.action === "stopped") return null
  return (
    <span className={cx("inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border text-[10.5px] font-medium", s.cls)}>
      <Icon className="w-3 h-3" /> {a.action.replace(/_/g, " ")} · {s.label}
    </span>
  )
}

const Bubble = ({ m }: { m: AssistantMessage }) => {
  const mine = m.role === "user"
  return (
    <div className={cx("flex gap-2", mine && "flex-row-reverse")}>
      <div className={cx("w-6 h-6 rounded-full flex items-center justify-center shrink-0 mt-0.5",
        mine ? "bg-white/10" : "bg-brand-gradient")}>
        {mine ? <User className="w-3.5 h-3.5 text-slate-300" /> : <Bot className="w-3.5 h-3.5 text-white" />}
      </div>
      <div className={cx("max-w-[85%] rounded-xl px-3 py-2 text-[13px] leading-relaxed whitespace-pre-wrap break-words",
        mine ? "bg-purple-600/80 text-white" : "bg-white/[0.05] border border-white/[0.06] text-slate-200")}>
        {m.text}
        {!mine && m.actions?.length > 0 && (
          <div className="flex flex-wrap gap-1 mt-2">{m.actions.map((a, i) => <ActionChip key={i} a={a} />)}</div>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- activity

const ActivityFeed = ({ a }: { a: AssistantActivity | null }) => {
  if (!a) return null
  const rows: { key: string; label: string; status: string; progress: number; message: string | null }[] = []
  if (a.import && a.import.status !== "completed") rows.push({ key: "imp", label: "YouTube retrieval", ...a.import })
  for (const j of a.jobs.slice(0, 1)) if (ACTIVE.includes(j.status) || j.status === "failed") rows.push({ key: `j${j.id}`, label: "Finding clips", ...j })
  for (const t of a.tasks) if (ACTIVE.includes(t.status) || t.status === "failed") rows.push({ key: `t${t.id}`, label: t.kind === "thumbnails" ? "Thumbnails" : t.kind, ...t })
  for (const c of a.clips) if (c.export && (ACTIVE.includes(c.export.status) || c.export.status === "failed"))
    rows.push({ key: `e${c.export.export_id}`, label: `Render clip ${c.rank}`, ...c.export })
  for (const p of a.packages) if (ACTIVE.includes(p.status)) rows.push({ key: `p${p.id}`, label: `YouTube package (clip #${p.clip_id})`, ...p })
  const last = a.jobs[0]
  const lastNote = last && last.status === "completed" && !rows.length ? (
    <div className="text-xs text-slate-400 mb-2">
      <p className="flex items-center gap-1.5"><CheckCircle2 className="w-3 h-3 text-emerald-400" /> Last clip search: {last.message}</p>
      {last.timings?.selection_notes?.map((n, i) => <p key={i} className="text-amber-200/80 mt-1">{n}</p>)}
    </div>
  ) : null
  if (!rows.length) return <>{lastNote}<p className="text-xs text-slate-500">Nothing running.</p></>
  return (
    <div className="space-y-2">
      {rows.slice(0, 12).map((r) => (
        <div key={r.key} className="text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-slate-300 truncate flex items-center gap-1.5">
              {r.status === "failed" ? <XCircle className="w-3 h-3 text-red-400" /> :
                r.status === "pending" ? <Clock className="w-3 h-3 text-slate-500" /> : <Loader2 className="w-3 h-3 animate-spin text-purple-300" />}
              {r.label}
            </span>
            <span className="text-slate-500 tabular-nums">{r.status === "pending" ? "waiting" : r.status === "failed" ? "failed" : `${r.progress}%`}</span>
          </div>
          {r.status !== "pending" && r.status !== "failed" && (
            <div className="h-1 mt-1 rounded-full bg-white/[0.06] overflow-hidden"><div className="h-full bg-brand-gradient" style={{ width: `${r.progress}%` }} /></div>
          )}
          {r.message && <p className={cx("mt-0.5 truncate", r.status === "failed" ? "text-red-300/80" : "text-slate-500")} title={r.message}>{r.message}</p>}
        </div>
      ))}
    </div>
  )
}

const ClipStateBadge = ({ c }: { c: AssistantClip }) => {
  const e = c.export
  if (!e) return <Badge variant="default">not rendered</Badge>
  if (e.status === "completed") return <Badge variant="success">rendered</Badge>
  if (e.status === "processing") return <Badge variant="warning">rendering {e.progress}%</Badge>
  if (e.status === "pending") return <Badge variant="default">waiting</Badge>
  if (e.status === "missing") return <Badge variant="error">file missing</Badge>
  return <Badge variant="error">{e.status}</Badge>
}

// ---------------------------------------------------------------- preview

const Preview = ({ clip, activity }: { clip: AssistantClip | null; activity: AssistantActivity | null }) => {
  const ref = useRef<HTMLVideoElement>(null)
  const [showSource, setShowSource] = useState(false)
  useEffect(() => { setShowSource(false) }, [clip?.id, clip?.export?.url])
  if (!clip) {
    return (
      <div className="aspect-video rounded-xl bg-black/40 ring-1 ring-white/[0.06] flex items-center justify-center text-sm text-slate-500">
        {activity?.clips.length === 0 ? "No clips yet — ask the assistant to find some." : "Select a clip below."}
      </div>
    )
  }
  const rendered = clip.export?.file_ok && clip.export.url && !showSource
  const video = activity?.videos?.find((v) => v.id === clip.video_id)
  const src = rendered ? `${clip.export!.url}?v=${clip.export!.export_id}` : video ? `${video.stream_url}#t=${clip.start.toFixed(2)},${clip.end.toFixed(2)}` : ""
  const vertical = rendered && (clip.plan.aspect || "9:16") === "9:16"
  return (
    <div className="space-y-2">
      <div className={cx("mx-auto bg-black rounded-xl overflow-hidden ring-1 ring-white/[0.06]", vertical ? "h-[46vh] aspect-[9/16]" : "aspect-video max-h-[46vh]")}>
        {src ? (
          <video key={src} ref={ref} src={src} controls preload="metadata" className="w-full h-full object-contain"
            onTimeUpdate={(e) => { if (!rendered && e.currentTarget.currentTime >= clip.end) e.currentTarget.pause() }} />
        ) : <div className="h-full flex items-center justify-center text-xs text-slate-500">No preview available</div>}
      </div>
      <div className="flex items-center justify-between text-xs text-slate-500">
        <span>{rendered ? `Rendered file · ${clip.export?.file_name}` : "Original video (edits show after rendering)"}</span>
        {clip.export?.file_ok && (
          <button className="text-purple-300 hover:text-purple-200" onClick={() => setShowSource((s) => !s)}>
            {showSource ? "Show rendered clip" : "Show original"}
          </button>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- properties

const Row = ({ k, v }: { k: string; v: React.ReactNode }) => (
  <div className="flex justify-between gap-3 text-xs py-1 border-b border-white/[0.04]">
    <span className="text-slate-500 shrink-0">{k}</span><span className="text-slate-200 text-right min-w-0 break-words">{v}</span>
  </div>
)

const Properties = ({ clip, projectId }: { clip: AssistantClip | null; projectId: number | null }) => {
  if (!clip) return <p className="text-xs text-slate-500">Select a clip to see its settings.</p>
  const p = clip.plan || {}
  const t = p.tighten || {}
  return (
    <div className="space-y-3">
      <div>
        <p className="text-sm font-medium text-slate-100">{clip.title || `Clip ${clip.rank}`}</p>
        <p className="text-xs text-slate-500">Clip {clip.rank} · {formatTime(clip.duration)} · score {Math.round(clip.score)} · {formatTime(clip.start)}–{formatTime(clip.end)}</p>
      </div>
      {clip.thumbnail_url && <img src={clip.thumbnail_url} alt="Thumbnail" className="w-full rounded-lg ring-1 ring-white/10" />}
      <div>
        <Row k="Format" v={p.aspect || "default"} />
        <Row k="Framing" v={p.reframe ? (p.reframe === "manual" && clip.reframe_x != null ? `manual (${Math.round(clip.reframe_x * 100)}%)` : p.reframe) : "default"} />
        <Row k="Captions" v={p.captions === false ? "off" : `${clip.captions.style || "default"}${clip.captions.position ? ` · ${clip.captions.position}` : ""}`} />
        <Row k="Pauses" v={t.remove_pauses ? `removed (> ${t.max_pause ?? 0.5}s)` : "default"} />
        <Row k="Filler words" v={t.remove_fillers ? "removed" : "default"} />
        <Row k="Audio" v={p.normalize_audio ? "levelled (−14 LUFS)" : p.normalize_audio === false ? "as recorded" : "default"} />
        <Row k="Music" v={p.music ? `${Math.round((p.music.volume || 0) * 100)}% volume` : "none"} />
        <Row k="Fades" v={p.fades ? "in/out" : "none"} />
      </div>
      {clip.export && (
        <div className="rounded-lg bg-white/[0.03] border border-white/[0.06] p-2.5 space-y-1">
          <div className="flex items-center justify-between"><span className="text-xs text-slate-400">Latest render</span><ClipStateBadge c={clip} /></div>
          {clip.export.file_ok && (
            <>
              <p className="text-xs text-slate-500">{clip.export.size ? formatBytes(clip.export.size) : ""}{clip.export.render_seconds ? ` · rendered in ${clip.export.render_seconds.toFixed(1)} s` : ""}</p>
              <a href={clip.export.url!} download className="inline-flex items-center gap-1 text-xs text-purple-300 hover:text-purple-200"><Download className="w-3 h-3" /> Download MP4</a>
            </>
          )}
          {clip.export.status === "failed" && <p className="text-xs text-red-300/80">{clip.export.message}</p>}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <Link to={`/clip-editor?clip=${clip.id}`} className="text-xs text-purple-300 hover:text-purple-200">Open in Clip Editor →</Link>
        <Link to={`/studio?project=${projectId}&clip=${clip.id}&tab=thumbnails`} className="text-xs text-purple-300 hover:text-purple-200">Creator Studio →</Link>
      </div>
    </div>
  )
}

const Performance = ({ a }: { a: AssistantActivity | null }) => {
  const job = a?.jobs.find((j) => j.timings)
  const renders = (a?.clips || []).filter((c) => c.export?.render_seconds)
  if (!job && !renders.length) return <p className="text-xs text-slate-500">Timings appear after clips are found or rendered.</p>
  const tm = job?.timings
  const avg = renders.length ? renders.reduce((s, c) => s + (c.export!.render_seconds || 0), 0) / renders.length : 0
  return (
    <div className="space-y-3">
      {tm && (
        <div>
          <p className="text-xs font-medium text-slate-300 mb-1">Last analysis ({tm.processing_mode || "balanced"} mode)</p>
          {Object.entries(tm.stages || {}).map(([k, v]) => <Row key={k} k={k} v={`${v.toFixed(1)} s`} />)}
          <Row k="Total" v={`${(tm.total_seconds || 0).toFixed(1)} s`} />
          <Row k="Whisper" v={`${tm.whisper_model || "?"}, beam ${tm.beam_size ?? "?"}${tm.transcript_reused ? " (transcript reused)" : ""}`} />
          <Row k="Peak RAM" v={tm.peak_memory_mb ? `${tm.peak_memory_mb} MB` : "n/a"} />
          <Row k="Peak temp" v={`${tm.peak_temp_mb ?? 0} MB`} />
          <Row k="Clips" v={`${tm.found_clips ?? "?"} of ${tm.requested_clips ?? "?"} requested`} />
          {tm.selection_notes?.map((n, i) => <p key={i} className="text-[11px] text-amber-200/80 mt-1">{n}</p>)}
          {tm.memory_note && <p className="text-[10.5px] text-slate-500 mt-1">{tm.memory_note}</p>}
        </div>
      )}
      {renders.length > 0 && (
        <div>
          <p className="text-xs font-medium text-slate-300 mb-1">Renders</p>
          <Row k="Clips rendered" v={renders.length} />
          <Row k="Average render" v={`${avg.toFixed(1)} s`} />
        </div>
      )}
    </div>
  )
}

const HistoryPanel = ({ items, onRestore, onUndo, busy }: { items: AssistantHistoryItem[]; onRestore: (n: number) => void; onUndo: () => void; busy: boolean }) => (
  <div className="space-y-2">
    <Button size="sm" variant="secondary" leftIcon={<Undo2 className="w-3.5 h-3.5" />} onClick={onUndo} disabled={busy || !items.some((i) => !i.undone)}>Undo last edit</Button>
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs py-1">
        <span className="text-slate-400">0. Original</span>
        <button className="text-purple-300 hover:text-purple-200 disabled:opacity-40" disabled={busy || !items.length} onClick={() => onRestore(0)}>restore</button>
      </div>
      {items.map((h, i) => (
        <div key={h.group_id} className="flex items-center justify-between gap-2 text-xs py-1 border-t border-white/[0.04]">
          <span className={cx("truncate", h.undone ? "text-slate-600 line-through" : "text-slate-300")} title={h.label}>{i + 1}. {h.label} <span className="text-slate-500">({h.clips.length} clip{h.clips.length !== 1 ? "s" : ""})</span></span>
          {!h.undone && i < items.length - 1 && (
            <button className="text-purple-300 hover:text-purple-200 shrink-0" disabled={busy} onClick={() => onRestore(i + 1)}>restore</button>
          )}
        </div>
      ))}
    </div>
    <p className="text-[10.5px] text-slate-500">Restoring changes settings only; your original video is never modified. Rendered clips are re-rendered.</p>
  </div>
)

// ---------------------------------------------------------------- page

export const Assistant = () => {
  const [params, setParams] = useSearchParams()
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState<number | null>(params.get("project") ? parseInt(params.get("project")!) : null)
  const [session, setSession] = useState<AssistantSession | null>(null)
  const [messages, setMessages] = useState<AssistantMessage[]>([])
  const [activity, setActivity] = useState<AssistantActivity | null>(null)
  const [history, setHistory] = useState<AssistantHistoryItem[]>([])
  const [caps, setCaps] = useState<AssistantCapabilities | null>(null)
  const [activeClip, setActiveClip] = useState<number | null>(null)
  const [text, setText] = useState("")
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [panel, setPanel] = useState<"properties" | "history" | "performance">("properties")
  const chatEnd = useRef<HTMLDivElement>(null)
  const musicInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    api.assistantCapabilities().then(setCaps).catch(() => undefined)
    api.listProjects().then((ps) => {
      setProjects(ps)
      setProjectId((cur) => cur ?? ps.find((p) => p.clip_count > 0)?.id ?? ps[0]?.id ?? null)
    }).catch((e) => setError(errorMessage(e)))
  }, [])

  // One conversation per video (the latest one is reopened)
  useEffect(() => {
    let alive = true
    setSession(null)
    setMessages([])
    setActivity(null)
    const load = async () => {
      try {
        let s = projectId ? await api.assistantFind(projectId) : null
        if (!s) s = await api.assistantCreate(projectId)
        if (!alive) return
        setSession(s)
        setMessages(s.messages || [])
        setActiveClip(s.active_clip_id)
      } catch (e) {
        if (alive) setError(errorMessage(e))
      }
    }
    load()
    if (projectId) setParams({ project: String(projectId) }, { replace: true })
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId])

  const refresh = useCallback(async () => {
    if (!session) return
    try {
      const [a, h] = await Promise.all([api.assistantActivity(session.id), api.assistantHistory(session.id)])
      setActivity(a)
      setHistory(h)
      // An import started from the chat finished: follow it to its video
      if (a.project_id && a.project_id !== projectId) {
        setProjectId(a.project_id)
        api.listProjects().then(setProjects).catch(() => undefined)
      }
    } catch (e) {
      setError(errorMessage(e))
    }
  }, [session, projectId])

  useEffect(() => {
    if (!session) return
    refresh()
    const t = setInterval(refresh, isBusy(activity) ? 2000 : 6000)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session, refresh, isBusy(activity)])

  useEffect(() => { chatEnd.current?.scrollIntoView({ behavior: "smooth" }) }, [messages.length, sending])

  const clips = activity?.clips || []
  const clip = useMemo(() => clips.find((c) => c.id === activeClip) || clips[0] || null, [clips, activeClip])

  const selectClip = (id: number) => {
    setActiveClip(id)
    if (session) api.assistantUpdate(session.id, { active_clip_id: id }).catch(() => undefined)
  }

  const send = async (msg?: string) => {
    const t = (msg ?? text).trim()
    if (!t || !session || sending) return
    setText("")
    setSending(true)
    setError(null)
    setMessages((m) => [...m, { id: -Date.now(), role: "user", text: t, actions: [], created_at: null }])
    try {
      const r = await api.assistantSend(session.id, t, clip?.id ?? null)
      setMessages((m) => [...m.filter((x) => x.id > 0 || x.text !== t), { id: r.message.id - 1, role: "user", text: t, actions: [], created_at: null }, r.message])
      setSession((s) => (s ? { ...s, ...r.session } : s))
      const sel = r.message.actions.find((a) => a.action === "select" && a.status === "done")
      if (sel?.clips[0]) setActiveClip(sel.clips[0])
      refresh()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSending(false)
    }
  }

  const runHistory = async (fn: () => Promise<{ message: AssistantMessage }>) => {
    setSending(true)
    try {
      const r = await fn()
      setMessages((m) => [...m, r.message])
      refresh()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSending(false)
    }
  }

  const setMode = async (m: ProcessingMode) => {
    if (!session) return
    try {
      const s = await api.assistantUpdate(session.id, { mode: m })
      setSession((cur) => (cur ? { ...cur, ...s } : cur))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const uploadMusic = async (f: File) => {
    if (!session) return
    try {
      const m = await api.assistantUploadMusic(session.id, f)
      setSession((s) => (s ? { ...s, music: m } : s))
      setMessages((ms) => [...ms, { id: -Date.now(), role: "assistant", text: `Added “${m.name}” as your music track. Say "add background music" to put it under clips.`, actions: [], created_at: null }])
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const examples = caps?.examples || []

  return (
    <div className="flex flex-col h-[calc(100vh-7rem)] min-h-[640px] -mt-2">
      {/* top bar */}
      <div className="flex flex-wrap items-center gap-3 mb-3">
        <div className="flex items-center gap-2">
          <Sparkles className="w-5 h-5 text-purple-300" />
          <h1 className="text-lg font-semibold text-slate-50">AI Editing Assistant</h1>
        </div>
        <select className="field !w-auto max-w-xs !py-1.5 text-sm" value={projectId ?? ""} onChange={(e) => setProjectId(e.target.value ? parseInt(e.target.value) : null)}>
          {projects.length === 0 && <option value="">No videos yet</option>}
          {projects.map((p) => <option key={p.id} value={p.id}>{p.source?.title || p.name} ({p.clip_count} clips)</option>)}
        </select>
        <Button size="sm" variant="ghost" leftIcon={<Plus className="w-3.5 h-3.5" />} onClick={async () => {
          const s = await api.assistantCreate(projectId)
          setSession(s); setMessages([])
        }}>New conversation</Button>
        <div className="ml-auto flex items-center gap-2">
          <Gauge className="w-4 h-4 text-slate-500" />
          <Segmented<ProcessingMode> className="w-64" value={session?.mode || "balanced"} onChange={setMode}
            options={(["fast", "balanced", "high"] as ProcessingMode[]).map((m) => ({ value: m, label: caps?.modes[m]?.label || m, title: caps?.modes[m]?.note }))} />
        </div>
      </div>
      {error && (
        <div className="mb-2 text-xs text-red-300 bg-red-500/10 border border-red-400/20 rounded-lg px-3 py-2 flex items-center justify-between">
          <span>{error}</span><button onClick={() => setError(null)}>✕</button>
        </div>
      )}

      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-[340px_minmax(0,1fr)_300px] gap-3">
        {/* chat */}
        <div className="flex flex-col min-h-0 rounded-xl border border-white/[0.06] bg-white/[0.02]">
          <div className="flex-1 overflow-y-auto p-3 space-y-3">
            {messages.length === 0 && (
              <div className="text-xs text-slate-400 space-y-2">
                <p>Tell me what to do with {session?.project_title ? `“${session.project_title}”` : "your video"} — or paste a YouTube link (only videos you own or have permission to use).</p>
                <p className="text-slate-500">I understand editing instructions with local rules — no paid AI and nothing leaves this PC. Every edit is checked before I call it done, and you can undo it.</p>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {examples.map((ex) => (
                    <button key={ex} onClick={() => send(ex)} className="px-2 py-1 rounded-md bg-white/[0.05] border border-white/[0.08] text-slate-300 hover:bg-white/[0.09]">{ex}</button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m) => <Bubble key={m.id} m={m} />)}
            {sending && (
              <div className="flex items-center gap-2 text-xs text-slate-400"><Loader2 className="w-3.5 h-3.5 animate-spin text-purple-300" /> Working on it…</div>
            )}
            <div ref={chatEnd} />
          </div>
          <div className="border-t border-white/[0.06] p-2 space-y-2">
            <div className="flex items-center gap-1.5">
              <Button size="sm" variant="ghost" leftIcon={<Undo2 className="w-3.5 h-3.5" />} disabled={sending || !history.some((h) => !h.undone)} onClick={() => session && runHistory(() => api.assistantUndo(session.id))}>Undo</Button>
              <Button size="sm" variant="ghost" leftIcon={<Music className="w-3.5 h-3.5" />} onClick={() => musicInput.current?.click()} title="Add a music track you own or have a licence for">
                {session?.music ? "Change music" : "Music"}
              </Button>
              <input ref={musicInput} type="file" accept=".mp3,.wav,.m4a,.aac,.ogg,.flac" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) uploadMusic(f); e.target.value = "" }} />
              {session?.music && <span className="text-[10.5px] text-slate-500 truncate" title={session.music.name}>♪ {session.music.name}</span>}
            </div>
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); send() }}>
              <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} placeholder={clip ? `e.g. "add karaoke captions" (clip ${clip.rank} selected)` : "e.g. find 15 interesting clips"}
                className="field flex-1 resize-none !py-2 text-sm"
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send() } }} disabled={!session} />
              <Button type="submit" variant="gradient" disabled={!text.trim() || sending || !session} className="self-end" leftIcon={<Send className="w-4 h-4" />}>Send</Button>
            </form>
          </div>
        </div>

        {/* preview + timeline */}
        <div className="flex flex-col min-h-0 gap-3">
          <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3 flex-1 min-h-0 overflow-auto">
            <Preview clip={clip} activity={activity} />
          </div>
          <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-2">
            <div className="flex items-center justify-between px-1 mb-1.5">
              <span className="text-xs font-medium text-slate-300 flex items-center gap-1.5"><Film className="w-3.5 h-3.5" /> Clips ({clips.length}) · best first</span>
              {clips.length > 0 && <span className="text-[10.5px] text-slate-500">{clips.filter((c) => c.export?.file_ok).length} rendered</span>}
            </div>
            <div className="flex gap-2 overflow-x-auto pb-1">
              {clips.length === 0 && <p className="text-xs text-slate-500 px-1 py-4">No clips yet.</p>}
              {clips.map((c) => (
                <button key={c.id} onClick={() => selectClip(c.id)}
                  className={cx("shrink-0 w-36 text-left rounded-lg border p-1.5 transition-colors",
                    clip?.id === c.id ? "border-purple-400/60 bg-purple-500/10" : "border-white/[0.06] hover:bg-white/[0.04]")}>
                  <div className="relative aspect-video rounded-md overflow-hidden bg-black mb-1">
                    <img src={c.thumbnail_url || c.preview_thumb} alt="" className="w-full h-full object-cover" loading="lazy" />
                    <span className="absolute top-1 left-1 text-[10px] font-semibold px-1 rounded bg-black/70 text-white">{c.rank}</span>
                    <span className="absolute bottom-1 right-1 text-[10px] px-1 rounded bg-black/70 text-white tabular-nums">{formatTime(c.duration)}</span>
                    {c.thumbnail_url && <ImageIcon className="absolute top-1 right-1 w-3 h-3 text-white/80" />}
                  </div>
                  <p className="text-[11px] text-slate-200 truncate">{c.title || `Clip ${c.rank}`}</p>
                  <div className="mt-0.5"><ClipStateBadge c={c} /></div>
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* properties */}
        <div className="flex flex-col min-h-0 rounded-xl border border-white/[0.06] bg-white/[0.02]">
          <div className="p-2 border-b border-white/[0.06]">
            <Tabs size="sm" active={panel} onChange={(t) => setPanel(t as typeof panel)} items={[
              { id: "properties", label: "Properties" },
              { id: "history", label: "History", icon: <HistoryIcon className="w-3.5 h-3.5" /> },
              { id: "performance", label: "Speed" },
            ]} />
          </div>
          <div className="flex-1 overflow-y-auto p-3">
            {panel === "properties" && <Properties clip={clip} projectId={projectId} />}
            {panel === "history" && session && (
              <HistoryPanel items={history} busy={sending} onUndo={() => runHistory(() => api.assistantUndo(session.id))}
                onRestore={(n) => runHistory(() => api.assistantRestore(session.id, n))} />
            )}
            {panel === "performance" && <Performance a={activity} />}
          </div>
          <div className="border-t border-white/[0.06] p-3">
            <p className="text-xs font-medium text-slate-300 mb-2 flex items-center gap-1.5"><RotateCcw className="w-3.5 h-3.5" /> Activity</p>
            <ActivityFeed a={activity} />
          </div>
        </div>
      </div>
    </div>
  )
}
