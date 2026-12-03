import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { History as HistoryIcon, HardDrive, AlertCircle } from "lucide-react"
import { PageHeader, Card, CardHeader, CardTitle, CardDescription, CardContent, SkeletonText, StatusBadge, Badge, EmptyState } from "../components/ui"
import { api, errorMessage, formatBytes, formatTime, type HistoryItem, type StorageInfo } from "../api"

const when = (iso: string | null) => (iso ? new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z").toLocaleString() : "")
const took = (s: number | null) => (s == null ? "" : s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`)

export const History = () => {
  const navigate = useNavigate()
  const [items, setItems] = useState<HistoryItem[] | null>(null)
  const [storage, setStorage] = useState<StorageInfo | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    Promise.all([api.history(200), api.storage()])
      .then(([h, s]) => {
        setItems(h)
        setStorage(s)
      })
      .catch((e) => setError(errorMessage(e)))
  }, [])

  const usedTotal = storage ? Object.values(storage.folders).reduce((a, f) => a + f.bytes, 0) : 0

  return (
    <div className="pb-8">
      <PageHeader title="Activity" subtitle="Every analysis and export on this computer, newest first, with how long it took." />
      <div className="hidden">
      <p className="text-slate-400 mt-1 mb-8">Every analysis and export on this computer, newest first</p>
      </div>

      {error && (
        <div className="mb-6 p-4 rounded-xl border border-red-500/30 bg-red-900/20 text-sm text-red-300 flex gap-3">
          <AlertCircle className="w-5 h-5 shrink-0" />
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div className="xl:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle>Processing history</CardTitle>
              <CardDescription>Analysis jobs and exports</CardDescription>
            </CardHeader>
            <CardContent>
              {items === null ? (
                <SkeletonText lines={6} />
              ) : items.length === 0 ? (
                <EmptyState icon={<HistoryIcon className="w-8 h-8" />} title="Nothing yet" description="Analyses and exports will appear here." />
              ) : (
                <div className="divide-y divide-slate-700">
                  {items.map((i) => (
                    <div key={`${i.kind}-${i.id}`} className="py-3 flex items-start gap-3">
                      <Badge variant={i.kind === "analysis" ? "info" : "secondary"}>{i.kind === "analysis" ? "Analysis" : "Export"}</Badge>
                      <div className="flex-1 min-w-0">
                        <button
                          className="text-sm text-slate-100 hover:text-purple-300 text-left truncate max-w-full"
                          disabled={!i.project_id}
                          onClick={() => i.project_id && navigate(`/clip-finder?project=${i.project_id}`)}
                        >
                          {i.kind === "export" ? `${i.clip_title || `Clip ${i.clip_id}`} · ${i.aspect_ratio ?? ""}` : i.project_name}
                        </button>
                        <p className="text-xs text-slate-500">
                          {i.kind === "export" && <>{i.project_name} · </>}
                          {when(i.created_at)}
                          {i.took_seconds != null && <> · took {took(i.took_seconds)}</>}
                          {i.kind === "analysis" && i.whisper_model && <> · Whisper {i.whisper_model}</>}
                          {i.kind === "analysis" && i.transcript_reused && <> · transcript reused</>}
                          {i.kind === "analysis" && i.video_seconds ? <> · {formatTime(i.video_seconds)} of video</> : null}
                        </p>
                        {i.message && i.status !== "completed" && <p className="text-xs text-slate-400 mt-1 line-clamp-2">{i.message}</p>}
                        {i.kind === "analysis" && i.status === "completed" && i.message && <p className="text-xs text-slate-400 mt-1">{i.message}</p>}
                        {i.kind === "export" && i.status === "completed" && i.file_exists === false && (
                          <p className="text-xs text-amber-300 mt-1">File was moved or deleted</p>
                        )}
                      </div>
                      <StatusBadge status={i.status} />
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        <div>
          <Card>
            <CardHeader>
              <CardTitle>Storage on D:</CardTitle>
              <CardDescription>Space used by ClipPilot's folders</CardDescription>
            </CardHeader>
            <CardContent>
              {!storage ? (
                <SkeletonText lines={5} />
              ) : (
                <>
                  <dl className="space-y-2 text-sm">
                    {Object.entries(storage.folders).map(([name, f]) => (
                      <div key={name} className="flex justify-between gap-3" title={f.path}>
                        <dt className="text-slate-400 capitalize">{name}</dt>
                        <dd className="text-slate-200">
                          {formatBytes(f.bytes)} <span className="text-slate-500 text-xs">({f.files} files)</span>
                        </dd>
                      </div>
                    ))}
                    <div className="flex justify-between gap-3 border-t border-slate-700 pt-2">
                      <dt className="text-slate-300">Total</dt>
                      <dd className="text-slate-100">{formatBytes(usedTotal)}</dd>
                    </div>
                  </dl>
                  <p className="text-xs text-slate-500 mt-4 flex items-center gap-2">
                    <HardDrive className="w-3 h-3" />
                    {formatBytes(storage.drive.free_bytes)} free of {formatBytes(storage.drive.total_bytes)} on {storage.drive.path}
                  </p>
                </>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  )
}
