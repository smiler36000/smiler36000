import { useEffect, useState } from "react"
import { Sparkles, Copy, Save, RefreshCw, Check, Bot } from "lucide-react"
import { Button, Card, CardHeader, CardTitle, CardDescription, CardContent } from "./ui"
import { api, errorMessage, type ClipMetadata } from "../api"

/**
 * Title suggestions, description and hashtags for one clip.
 * Offline suggestions are extracted from what is said in the clip.
 * "Write with local AI" uses the optional on-device language model.
 */
export const MetadataPanel = ({ clipId, onUseTitle }: { clipId: number; onUseTitle: (t: string) => void }) => {
  const [meta, setMeta] = useState<ClipMetadata | null>(null)
  const [aiAvailable, setAiAvailable] = useState(false)
  const [description, setDescription] = useState("")
  const [tags, setTags] = useState("")
  const [busy, setBusy] = useState<"" | "offline" | "ai" | "save">("")
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const apply = (m: ClipMetadata | null) => {
    setMeta(m)
    setDescription(m?.description ?? "")
    setTags((m?.hashtags ?? []).join(" "))
  }

  useEffect(() => {
    api
      .getClipMetadata(clipId)
      .then((r) => {
        setAiAvailable(r.ai_available)
        apply(r.metadata)
      })
      .catch((e) => setError(errorMessage(e)))
  }, [clipId])

  const regenerate = async (method: "offline" | "ai") => {
    setBusy(method)
    setError(null)
    try {
      const r = await api.generateClipMetadata(clipId, method)
      if ("metadata" in r) {
        apply(r.metadata)
        setBusy("")
        return
      }
      // AI runs as a background job on the worker: poll until it finishes
      for (let i = 0; i < 300; i++) {
        await new Promise((res) => setTimeout(res, 2000))
        const m = await api.getClipMetadata(clipId)
        const st = m.metadata?.ai_status
        if (st === "done" || st === "failed") {
          apply(m.metadata)
          if (st === "failed") setError(m.metadata?.ai_error || "The local AI couldn't write suggestions")
          break
        }
      }
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const save = async () => {
    setBusy("save")
    setError(null)
    try {
      const r = await api.saveClipMetadata(clipId, { description, hashtags: tags.split(/\s+/).filter(Boolean) })
      apply(r.metadata)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy("")
    }
  }

  const copyAll = async () => {
    const text = [description, tags].filter(Boolean).join("\n\n")
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setError("Couldn't copy to the clipboard")
    }
  }

  const dirty = meta != null && (description !== (meta.description ?? "") || tags !== (meta.hashtags ?? []).join(" "))

  return (
    <Card>
      <CardHeader>
        <CardTitle>Title, description &amp; hashtags</CardTitle>
        <CardDescription>
          {meta?.method === "ai" ? "Written by the local AI model from this clip's transcript" : "Picked from what is said in this clip (offline)"}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {meta?.titles && meta.titles.length > 0 && (
          <div className="mb-4">
            <p className="text-xs text-slate-400 mb-2">Title ideas (click to use)</p>
            <div className="space-y-1">
              {meta.titles.map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => onUseTitle(t)}
                  className="block w-full text-left text-sm px-3 py-2 rounded-lg bg-slate-800 border border-slate-700 text-slate-200 hover:border-purple-500"
                >
                  {t}
                </button>
              ))}
            </div>
          </div>
        )}
        <label className="block text-xs text-slate-400 mb-1">Description</label>
        <textarea
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={4}
          className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 text-sm outline-none focus:ring-2 focus:ring-purple-500"
        />
        <label className="block text-xs text-slate-400 mt-3 mb-1">Hashtags (space-separated)</label>
        <input
          value={tags}
          onChange={(e) => setTags(e.target.value)}
          className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 text-sm outline-none focus:ring-2 focus:ring-purple-500"
        />
        <div className="flex flex-wrap gap-2 mt-3">
          <Button size="sm" leftIcon={<Save className="w-4 h-4" />} onClick={save} disabled={!dirty || busy !== ""} isLoading={busy === "save"}>
            Save
          </Button>
          <Button size="sm" variant="outline" leftIcon={copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />} onClick={copyAll} disabled={!description && !tags}>
            {copied ? "Copied" : "Copy"}
          </Button>
          <Button size="sm" variant="ghost" leftIcon={<RefreshCw className="w-4 h-4" />} onClick={() => regenerate("offline")} disabled={busy !== ""} isLoading={busy === "offline"}>
            Suggest again
          </Button>
          <Button
            size="sm"
            variant="secondary"
            leftIcon={aiAvailable ? <Bot className="w-4 h-4" /> : <Sparkles className="w-4 h-4" />}
            onClick={() => regenerate("ai")}
            disabled={!aiAvailable || busy !== ""}
            isLoading={busy === "ai"}
            title={aiAvailable ? "Uses the on-device language model" : "Optional local AI model not installed"}
          >
            Write with local AI
          </Button>
        </div>
        {!aiAvailable && <p className="text-[11px] text-slate-500 mt-2">"Write with local AI" needs the optional on-device model (not installed).</p>}
        {busy === "ai" && (
          <p className="text-[11px] text-blue-300 mt-2">
            The local AI is writing (it loads the model, writes, then frees the memory; usually under a minute). It waits for any
            transcription or export already running.
          </p>
        )}
        {meta?.method === "ai" && meta.ai_timing && busy !== "ai" && (
          <p className="text-[11px] text-amber-300 mt-2">Draft written on this PC in {meta.ai_timing.total_seconds}s by a small local model. It can add things the speaker didn&apos;t say, so check it before posting.</p>
        )}
        {error && <p className="text-xs text-red-400 mt-2">{error}</p>}
        <p className="text-[11px] text-slate-500 mt-2">Saved with each export as a .txt file next to the MP4.</p>
      </CardContent>
    </Card>
  )
}
