import { useEffect, useState } from "react"
import { createPortal } from "react-dom"
import { X, Copy, Check, Mail, HardDrive, Box } from "lucide-react"
import { Tabs, cx } from "./ui"

const DRIVE_STEPS = [
  "Open drive.google.com and upload the original video (or find it).",
  "Right-click the video file → Share → Share.",
  "Under General access, choose “Anyone with the link” and keep the role as Viewer.",
  "Click Copy link and send it back. Share the video file itself, not a folder.",
]
const DROPBOX_STEPS = [
  "Open dropbox.com and upload the original video (or find it).",
  "Hover the video file → Share → Copy link (the link should allow viewing for anyone with it).",
  "Send the link back. Share the video file itself, not a folder.",
]

const message = (creator: string, you: string, video: string) =>
  `Hi ${creator || "there"},

I'd love to turn ${video ? `your video "${video}"` : "one of your videos"} into short clips (Shorts / Reels / TikTok) with credit to you. Would you give me permission to do that?

If yes, could you share the original video file with me?
• Google Drive: right-click the file → Share → General access: "Anyone with the link" (Viewer) → Copy link
• or Dropbox: Share → Copy link

Please share the video file itself, not a folder. I'll only use it for the clips we agree on, and I'm happy to send you the clips before anything is posted.

Thanks!
${you}`

/** "Request Video Access": how creators can share originals, plus a copyable request message. Optional. */
export const RequestAccessButton = ({ className = "" }: { className?: string }) => {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className={cx("inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-white underline underline-offset-4 decoration-white/20", className)}>
        <Mail className="w-3.5 h-3.5" /> Clipping someone else's video? Request video access
      </button>
      {open && <RequestAccessDialog onClose={() => setOpen(false)} />}
    </>
  )
}

const RequestAccessDialog = ({ onClose }: { onClose: () => void }) => {
  const [tab, setTab] = useState<"drive" | "dropbox">("drive")
  const [creator, setCreator] = useState("")
  const [you, setYou] = useState("")
  const [video, setVideo] = useState("")
  const [copied, setCopied] = useState(false)
  const text = message(creator.trim(), you.trim(), video.trim())

  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose()
    window.addEventListener("keydown", k)
    return () => window.removeEventListener("keydown", k)
  }, [onClose])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard blocked: the text is selectable below */
    }
  }

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="Request video access">
      <div className="absolute inset-0 bg-black/75 backdrop-blur-sm" onClick={onClose} />
      <div className="relative w-full max-w-3xl max-h-[90vh] overflow-y-auto surface p-6 animate-fade-in text-left">
        <div className="flex items-start justify-between gap-4 mb-5">
          <div>
            <h2 className="text-lg font-semibold text-white">Request video access</h2>
            <p className="text-sm text-slate-400 mt-1">
              Creators can share their original video through Google Drive or Dropbox. With their permission and link, ClipPilot turns it into clips in one click.
            </p>
          </div>
          <button type="button" onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10" aria-label="Close">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="grid md:grid-cols-2 gap-6">
          <div>
            <p className="label">How the creator shares the video</p>
            <Tabs
              size="sm"
              active={tab}
              onChange={(t) => setTab(t as "drive" | "dropbox")}
              items={[
                { id: "drive", label: "Google Drive", icon: <HardDrive className="w-3.5 h-3.5" /> },
                { id: "dropbox", label: "Dropbox", icon: <Box className="w-3.5 h-3.5" /> },
              ]}
            />
            <ol className="mt-4 space-y-3">
              {(tab === "drive" ? DRIVE_STEPS : DROPBOX_STEPS).map((s, i) => (
                <li key={i} className="flex gap-3 text-[13px] text-slate-300">
                  <span className="w-5 h-5 shrink-0 rounded-full bg-white/[0.08] text-[11px] font-semibold text-slate-200 flex items-center justify-center">{i + 1}</span>
                  {s}
                </li>
              ))}
            </ol>
            <div className="mt-4 p-3 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] text-xs text-amber-100/90 leading-relaxed">
              {tab === "drive"
                ? "Viewing permission matters: if access is “Restricted”, ClipPilot will get a sign-in page instead of the video. Very large files work too (Drive shows a “can't scan for viruses” page, which ClipPilot accepts like a person clicking “Download anyway”)."
                : "Dropbox links stop working if the creator deletes the link or the file. Ask for a new link if an import says the link is expired."}
            </div>
          </div>

          <div>
            <p className="label">Your message to the creator</p>
            <div className="grid grid-cols-2 gap-2 mb-2">
              <input className="field" placeholder="Creator's name" value={creator} onChange={(e) => setCreator(e.target.value)} />
              <input className="field" placeholder="Your name" value={you} onChange={(e) => setYou(e.target.value)} />
            </div>
            <input className="field mb-2" placeholder="Video title (optional)" value={video} onChange={(e) => setVideo(e.target.value)} />
            <textarea readOnly value={text} rows={12} className="field font-sans text-[12.5px] leading-relaxed resize-none" onFocus={(e) => e.currentTarget.select()} />
            <button
              type="button"
              onClick={copy}
              className="mt-3 w-full inline-flex items-center justify-center gap-2 h-10 rounded-xl text-sm font-semibold bg-white text-slate-950 hover:bg-slate-200"
            >
              {copied ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />} {copied ? "Copied" : "Copy message"}
            </button>
            <p className="text-[11px] text-slate-500 mt-2">Nothing is sent from ClipPilot. Paste it into email, DM or WhatsApp yourself.</p>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
