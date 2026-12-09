import { useEffect, useState } from "react"
import type { CaptionOptions, CaptionWord } from "../api"

const SAMPLE = "This is how your captions will look on the clip".split(" ")
const WORDS: Record<string, number> = { clean: 4, highlight: 4, pop: 2, boxed: 5, bold: 3, minimal: 6, karaoke: 4, podcast: 8 }
const SIZE: Record<string, number> = { small: 0.8, medium: 1, large: 1.25 }

/**
 * Animated approximation of the caption style, drawn in the browser so it
 * updates instantly. The exported video is rendered by FFmpeg/libass;
 * "Render exact preview" shows the real result.
 */
export const CaptionLivePreview = ({
  options,
  words,
  aspect,
  poster,
}: {
  options: CaptionOptions
  words: CaptionWord[]
  aspect: string
  poster?: string
}) => {
  const list = (words.length ? words.map((w) => w.word) : SAMPLE).slice(0, 24)
  const per = options.words_per_line || WORDS[options.style] || 4
  const [i, setI] = useState(0)
  useEffect(() => {
    const t = setInterval(() => setI((x) => (x + 1) % list.length), options.style === "pop" ? 330 : 380)
    return () => clearInterval(t)
  }, [list.length, options.style])

  const chunkStart = Math.floor(i / per) * per
  const chunk = list.slice(chunkStart, chunkStart + per)
  const current = i - chunkStart
  const style = options.style
  const bold = style === "bold"
  const upper = options.uppercase || bold
  const base = bold ? options.accent_color : options.text_color
  const accent = bold ? options.text_color : options.accent_color
  const font = options.font || (bold ? "Arial Black" : style === "podcast" ? "Segoe UI Semibold" : "Arial")
  const boxed = style === "boxed" || style === "podcast" || !!options.box_background
  const outline = options.outline === "none" ? "none" : options.outline === "thick" ? "0 0 3px #000, 0 0 5px #000, 0 0 7px #000" : "0 0 2px #000, 0 0 3px #000, 0 2px 4px rgba(0,0,0,.6)"
  const fontSize = (style === "minimal" ? 13 : style === "bold" ? 20 : style === "pop" ? 19 : 16) * SIZE[options.size]
  const box = aspect === "9:16" ? "aspect-[9/16] w-[190px]" : aspect === "1:1" ? "aspect-square w-[240px]" : "aspect-video w-full"
  const pos = options.position === "top" ? "top-[14%]" : options.position === "middle" ? "top-1/2 -translate-y-1/2" : "bottom-[20%]"

  return (
    <div className={`relative mx-auto rounded-xl overflow-hidden ring-1 ring-white/10 bg-gradient-to-br from-slate-700 via-slate-800 to-slate-950 ${box}`}>
      {poster && <img src={poster} alt="" className="absolute inset-0 w-full h-full object-cover opacity-80" />}
      <div className={`absolute left-[6%] right-[6%] text-center ${pos}`}>
        <span
          key={style === "pop" ? i : chunkStart}
          className={style === "pop" ? "inline-block animate-caption-pop" : "inline-block"}
          style={{
            fontFamily: `"${font}", Arial, sans-serif`,
            fontWeight: style === "minimal" ? 500 : 800,
            fontSize,
            lineHeight: 1.25,
            color: base,
            textShadow: boxed ? "none" : outline,
            background: boxed ? "rgba(0,0,0,0.6)" : "transparent",
            padding: boxed ? "2px 8px" : 0,
            borderRadius: 6,
          }}
        >
          {chunk.map((w, k) => {
            // karaoke: words fill in the accent colour as they are spoken
            const lit = (style === "highlight" && k === current) || (style === "karaoke" && k <= current)
            return (
              <span key={k} style={{ color: lit ? accent : undefined }}>
                {upper ? w.toUpperCase() : w}
                {k < chunk.length - 1 ? " " : ""}
              </span>
            )
          })}
        </span>
      </div>
      <span className="absolute top-2 left-2 text-[9px] font-medium uppercase tracking-wider text-white/70 bg-black/40 rounded px-1.5 py-0.5">Live · approx.</span>
    </div>
  )
}
