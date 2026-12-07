import { useRef } from "react"
import { formatTime } from "../api"

/**
 * Trim timeline: shows the clip inside some context of the source video.
 * Drag the handles to change start/end, click the track to seek.
 */
export const TrimTimeline = ({
  start,
  end,
  now,
  videoDuration,
  minTime = 0,
  onChange,
  onSeek,
}: {
  start: number
  end: number
  now: number
  videoDuration: number
  /** Earliest time that has picture (clip sections of audio-first videos). */
  minTime?: number
  onChange: (start: number, end: number) => void
  onSeek: (t: number) => void
}) => {
  const ref = useRef<HTMLDivElement>(null)
  const len = Math.max(1, end - start)
  const pad = Math.max(5, len * 0.4)
  const vMax = Number.isFinite(videoDuration) && videoDuration > 0 ? videoDuration : end + pad
  const from = Math.max(minTime, start - pad)
  const to = Math.min(vMax, end + pad)
  const span = Math.max(1, to - from)
  const pct = (t: number) => ((Math.min(Math.max(t, from), to) - from) / span) * 100
  const timeAt = (clientX: number) => {
    const r = ref.current!.getBoundingClientRect()
    return from + Math.min(1, Math.max(0, (clientX - r.left) / r.width)) * span
  }

  const drag = (which: "start" | "end") => (e: React.PointerEvent) => {
    e.preventDefault()
    e.stopPropagation()
    const move = (ev: PointerEvent) => {
      const t = +timeAt(ev.clientX).toFixed(2)
      if (which === "start") onChange(Math.max(minTime, Math.min(t, end - 1)), end)
      else onChange(start, Math.min(vMax, Math.max(t, start + 1)))
    }
    const up = () => {
      window.removeEventListener("pointermove", move)
      window.removeEventListener("pointerup", up)
    }
    window.addEventListener("pointermove", move)
    window.addEventListener("pointerup", up)
  }

  const ticks = 6
  return (
    <div className="select-none">
      <div
        ref={ref}
        className="relative h-14 rounded-xl bg-slate-950 border border-white/[0.07] cursor-pointer overflow-hidden"
        onPointerDown={(e) => onSeek(timeAt(e.clientX))}
      >
        {/* waveform-like texture (decorative, not audio data) */}
        <div className="absolute inset-0 opacity-30 bg-[repeating-linear-gradient(90deg,rgba(255,255,255,0.08)_0_2px,transparent_2px_6px)]" />
        <div
          className="absolute top-0 bottom-0 bg-purple-500/20 border-y-2 border-purple-400"
          style={{ left: `${pct(start)}%`, width: `${pct(end) - pct(start)}%` }}
        />
        {(["start", "end"] as const).map((w) => (
          <div
            key={w}
            onPointerDown={drag(w)}
            title={`Drag to change the ${w}`}
            className="absolute top-0 bottom-0 w-3 -ml-1.5 bg-purple-400 rounded-sm cursor-ew-resize flex items-center justify-center hover:bg-purple-300"
            style={{ left: `${pct(w === "start" ? start : end)}%` }}
          >
            <span className="w-0.5 h-5 bg-white/80 rounded" />
          </div>
        ))}
        <div className="absolute top-0 bottom-0 w-0.5 bg-white shadow-[0_0_8px_rgba(255,255,255,0.8)] pointer-events-none" style={{ left: `${pct(now)}%` }} />
      </div>
      <div className="flex justify-between mt-1.5 text-[10.5px] text-slate-500 tabular-nums">
        {Array.from({ length: ticks }).map((_, i) => (
          <span key={i}>{formatTime(from + (span * i) / (ticks - 1))}</span>
        ))}
      </div>
    </div>
  )
}
