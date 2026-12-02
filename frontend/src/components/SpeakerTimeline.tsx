import { useEffect, useState } from "react"
import { Users } from "lucide-react"
import { api, speakerColor, type ClipSpeakers } from "../api"

/**
 * Who speaks when inside the clip (from speaker detection). Click a turn to
 * jump the player there. Renders nothing if speakers weren't detected.
 * `refreshKey` should change when the clip's start/end are saved.
 */
export const SpeakerTimeline = ({
  clipId,
  clipStart,
  duration,
  refreshKey,
  onSeek,
}: {
  clipId: number
  clipStart: number
  duration: number
  refreshKey?: string
  onSeek?: (absoluteSeconds: number) => void
}) => {
  const [data, setData] = useState<ClipSpeakers | null>(null)

  useEffect(() => {
    api.clipSpeakers(clipId).then(setData).catch(() => setData(null))
  }, [clipId, refreshKey])

  if (!data?.detected || duration <= 0) return null
  const speakers = Object.keys(data.shares).map(Number)

  return (
    <div className="mt-4">
      <p className="text-xs text-slate-400 mb-1 flex items-center gap-1">
        <Users className="w-3 h-3" /> Speakers in this clip
        <span className="text-slate-500">(experimental, voices are anonymous)</span>
      </p>
      <div className="relative h-4 rounded bg-slate-800 overflow-hidden">
        {data.turns.map((t, i) => (
          <button
            key={i}
            type="button"
            title={`Speaker ${t.speaker + 1}: ${t.start.toFixed(1)}–${t.end.toFixed(1)} s`}
            onClick={() => onSeek?.(clipStart + t.start)}
            className="absolute top-0 h-full hover:brightness-125"
            style={{
              left: `${(t.start / duration) * 100}%`,
              width: `${Math.max(0.4, ((t.end - t.start) / duration) * 100)}%`,
              background: speakerColor(t.speaker),
              opacity: 0.85,
            }}
          />
        ))}
      </div>
      <div className="flex flex-wrap gap-3 mt-1">
        {speakers.length === 0 ? (
          <span className="text-[11px] text-slate-500">No speech detected in this range</span>
        ) : (
          speakers.map((s) => (
            <span key={s} className="text-[11px] text-slate-300 flex items-center gap-1">
              <span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ background: speakerColor(s) }} />
              Speaker {s + 1} · {Math.round((data.shares[String(s)] ?? 0) * 100)}%
            </span>
          ))
        )}
      </div>
    </div>
  )
}
