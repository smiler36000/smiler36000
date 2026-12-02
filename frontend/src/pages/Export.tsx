import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { Download, Trash2 as Trash, Video, AlertCircle, ArrowLeft, Edit2 as Edit, FolderOpen } from "lucide-react"
import { Button, Card, CardHeader, CardTitle, CardDescription, CardContent, EmptyState, SkeletonText, Badge } from "../components/ui"
import { api, errorMessage, formatTime, formatBytes, exportLabel, type Clip, type ExportFile } from "../api"
import { BatchExport } from "../components/BatchExport"

/** One clip with every format exported for it. */
interface Row {
  clip: Clip
  files: ExportFile[]
}

export const Export = () => {
  const navigate = useNavigate()
  const [exported, setExported] = useState<Row[]>([])
  const [approved, setApproved] = useState<Clip[]>([])
  const [clips, setClips] = useState<Clip[]>([])
  const [projectNames, setProjectNames] = useState<Record<number, string>>({})
  const [exportsDir, setExportsDir] = useState<string>("")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    try {
      const [allFiles, allClips, settings, projects] = await Promise.all([api.listExports(), api.listClips(), api.getSettings(), api.listProjects()])
      setClips(allClips)
      setProjectNames(Object.fromEntries(projects.map((p) => [p.id, p.name])))
      const byClip = new Map<number, ExportFile[]>()
      for (const f of allFiles) byClip.set(f.clip_id, [...(byClip.get(f.clip_id) ?? []), f])
      const rows: Row[] = allClips.filter((c) => byClip.has(c.id)).map((clip) => ({ clip, files: byClip.get(clip.id)! }))
      const ready = allClips.filter((c) => c.status === "approved" && !byClip.has(c.id))
      setExported(rows)
      setApproved(ready)
      setExportsDir(settings.info?.exports_dir || "")
      setError(null)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  const deleteClip = async (clip: Clip) => {
    if (!confirm(`Delete "${clip.title || "this clip"}" and all of its exported files?`)) return
    try {
      await api.deleteClip(clip.id)
      load()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const editLink = (c: Clip) => `/clip-editor?project=${c.project_id}&clip=${c.id}`

  return (
    <div className="text-slate-50 pb-8">
      <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6 mb-8">
        <div className="flex-1">
          <h1 className="text-3xl font-bold tracking-tight">Exports</h1>
          <p className="text-slate-400 mt-1">Download your rendered clips</p>
          {exportsDir && (
            <p className="text-xs text-slate-500 mt-2 flex items-center gap-1">
              <FolderOpen className="w-3 h-3" /> Saved in {exportsDir}
            </p>
          )}
        </div>
        <Button leftIcon={<ArrowLeft className="w-4 h-4" />} onClick={() => navigate("/")} variant="outline">
          Back to Dashboard
        </Button>
      </div>

      {error && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300 flex gap-3">
          <AlertCircle className="w-5 h-5 shrink-0" />
          {error}
        </div>
      )}

      {loading ? (
        <SkeletonText lines={4} />
      ) : (
        <div className="space-y-8">
          <BatchExport clips={clips} projectNames={projectNames} onFinished={load} />

          <Card>
            <CardHeader>
              <CardTitle>Exported clips</CardTitle>
              <CardDescription>MP4 files rendered to your exports folder</CardDescription>
            </CardHeader>
            <CardContent>
              {exported.length === 0 ? (
                <EmptyState
                  icon={<Video className="w-8 h-8" />}
                  title="No exports yet"
                  description="Open a clip in the editor and press Export Clip"
                  action={<Button onClick={() => navigate("/clip-finder")}>Go to Clip Finder</Button>}
                />
              ) : (
                <div className="divide-y divide-slate-700">
                  {exported.map(({ clip, files }) => (
                    <div key={clip.id} className="py-4 flex items-start gap-4">
                      <div className="flex-1 min-w-0">
                        <p className="font-medium text-slate-100 truncate">{clip.title || `Clip ${clip.id}`}</p>
                        <p className="text-xs text-slate-500">
                          {formatTime(clip.start_time)}–{formatTime(clip.end_time)} · {Math.round(clip.duration)}s
                        </p>
                        <div className="mt-3 space-y-2">
                          {files.map((f) => (
                            <div key={f.export_id} className="flex items-center gap-3">
                              <Badge variant="secondary">{exportLabel(f)}</Badge>
                              <span className="text-xs text-slate-500 truncate flex-1" title={f.export_path ?? ""}>
                                {f.file_exists ? `${f.file_name} · ${formatBytes(f.file_size ?? 0)}` : "File was moved or deleted"}
                              </span>
                              {f.file_exists && (
                                <a href={api.downloadUrl(f.export_id)}>
                                  <Button size="sm" leftIcon={<Download className="w-4 h-4" />}>
                                    Download
                                  </Button>
                                </a>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>
                      <button onClick={() => navigate(editLink(clip))} className="p-2 rounded-lg bg-slate-700 text-slate-300 hover:bg-slate-600" title="Edit / re-export">
                        <Edit className="w-4 h-4" />
                      </button>
                      <button onClick={() => deleteClip(clip)} className="p-2 rounded-lg bg-slate-700 text-slate-300 hover:bg-red-600 hover:text-white" title="Delete">
                        <Trash className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {approved.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Approved, not exported yet</CardTitle>
                <CardDescription>Open one to choose format and export</CardDescription>
              </CardHeader>
              <CardContent>
                <div className="divide-y divide-slate-700">
                  {approved.map((clip) => (
                    <div key={clip.id} className="py-3 flex items-center gap-4">
                      <div className="flex-1 min-w-0">
                        <p className="text-sm text-slate-100 truncate">{clip.title || `Clip ${clip.id}`}</p>
                        <p className="text-xs text-slate-500">{Math.round(clip.duration)}s · score {Math.round(clip.score)}</p>
                      </div>
                      <Button size="sm" variant="outline" onClick={() => navigate(editLink(clip))}>
                        Export…
                      </Button>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  )
}
