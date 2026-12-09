import { useEffect, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { ImageIcon, Loader2, Sparkles } from "lucide-react"
import { api, errorMessage, formatTime, type AssistantActivity, type AssistantSession, type Project } from "../api"
import { Button, EmptyState, PageHeader, Select } from "../components/ui"

const STYLES = ["bold", "clean", "educational", "podcast", "entertainment", "reaction"]

/** Every clip's thumbnail for one video; making them goes through the assistant (a real queued task). */
export const Thumbnails = () => {
  const [params, setParams] = useSearchParams()
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState<number>(parseInt(params.get("project") || "0"))
  const [session, setSession] = useState<AssistantSession | null>(null)
  const [activity, setActivity] = useState<AssistantActivity | null>(null)
  const [style, setStyle] = useState("bold")
  const [note, setNote] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.listProjects().then((ps) => {
      const withClips = ps.filter((p) => p.clip_count > 0)
      setProjects(withClips)
      setProjectId((cur) => cur || withClips[0]?.id || 0)
    }).catch((e) => setError(errorMessage(e)))
  }, [])

  useEffect(() => {
    if (!projectId) return
    setParams({ project: String(projectId) }, { replace: true })
    setActivity(null)
    let alive = true
    ;(async () => {
      try {
        const s = (await api.assistantFind(projectId)) || (await api.assistantCreate(projectId))
        if (alive) setSession(s)
      } catch (e) {
        if (alive) setError(errorMessage(e))
      }
    })()
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId])

  const task = activity?.tasks.find((t) => t.kind === "thumbnails" && ["pending", "processing"].includes(t.status))
  useEffect(() => {
    if (!session) return
    const load = () => api.assistantActivity(session.id).then(setActivity).catch((e) => setError(errorMessage(e)))
    load()
    const t = setInterval(load, task ? 2000 : 8000)
    return () => clearInterval(t)
  }, [session, !!task])

  const makeAll = async () => {
    if (!session) return
    setNote(null)
    try {
      const r = await api.assistantSend(session.id, `create ${style} thumbnails for all clips`, null)
      setNote(r.message.text)
      setActivity(await api.assistantActivity(session.id))
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <div>
      <PageHeader eyebrow="YouTube" title="Thumbnails"
        subtitle="1280×720 thumbnails made from real frames of each clip and words actually spoken in it. Revise them in the AI Editing Assistant or design them by hand in Creator Studio."
        actions={
          <>
            <Select value={projectId} onChange={(e) => setProjectId(parseInt(e.target.value))} className="max-w-xs">
              {projects.map((p) => <option key={p.id} value={p.id}>{p.source?.title || p.name}</option>)}
            </Select>
            <Select value={style} onChange={(e) => setStyle(e.target.value)}>
              {STYLES.map((s) => <option key={s} value={s}>{s}</option>)}
            </Select>
            <Button variant="gradient" leftIcon={task ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />} disabled={!session || !!task || !activity?.clips.length} onClick={makeAll}>
              {task ? `Making thumbnails ${task.progress}%` : "Create for all clips"}
            </Button>
          </>
        } />
      {error && <p className="text-sm text-red-300 mb-3">{error}</p>}
      {note && <p className="text-sm text-slate-300 mb-3 whitespace-pre-wrap">{note}</p>}
      {!projects.length && <EmptyState icon={<ImageIcon className="w-8 h-8" />} title="No clips yet" description="Find clips in a video first." />}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
        {activity?.clips.map((c) => (
          <div key={c.id} className="rounded-xl border border-white/[0.06] bg-white/[0.02] overflow-hidden">
            <div className="aspect-video bg-black/50 flex items-center justify-center">
              {c.thumbnail_url ? <img src={c.thumbnail_url} alt={c.title || ""} className="w-full h-full object-cover" loading="lazy" />
                : <span className="text-xs text-slate-500">No thumbnail yet</span>}
            </div>
            <div className="p-3">
              <p className="text-sm text-slate-100 truncate">{c.rank}. {c.title || `Clip ${c.rank}`}</p>
              <p className="text-xs text-slate-500">{formatTime(c.duration)}</p>
              <div className="flex gap-3 mt-2 text-xs">
                <Link className="text-purple-300 hover:text-purple-200" to={`/assistant?project=${projectId}`}>Revise with assistant</Link>
                <Link className="text-purple-300 hover:text-purple-200" to={`/studio?project=${projectId}&clip=${c.id}&tab=thumbnails`}>Design by hand</Link>
                {c.thumbnail_url && <a className="text-purple-300 hover:text-purple-200" href={c.thumbnail_url} download={`thumbnail_clip_${c.id}.jpg`}>Download</a>}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
