import { useSearchParams } from "react-router-dom"
import { Sparkles, ShieldCheck, Globe, HardDrive, MonitorPlay } from "lucide-react"
import { UrlImport } from "../components/UrlImport"

/** New project: paste a video link → Get clips. (The old file-upload flow was removed from the UI.) */
export const Upload = () => {
  const [params] = useSearchParams()
  return (
    <div className="max-w-4xl mx-auto pt-4 sm:pt-10">
      <div className="text-center mb-8">
        <p className="inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-purple-200 bg-purple-500/10 border border-purple-400/20 rounded-full px-3 py-1 mb-5">
          <Sparkles className="w-3.5 h-3.5" /> New project
        </p>
        <h1 className="text-3xl sm:text-4xl font-semibold tracking-tight text-white">Paste a link. Get clips.</h1>
        <p className="text-slate-400 mt-3 text-[15px]">ClipPilot fetches the video, transcribes it on this PC and finds the best moments automatically.</p>
      </div>

      <UrlImport initialUrl={params.get("url") ?? ""} compact />

      <div className="grid sm:grid-cols-3 gap-3 mt-12">
        {[
          { icon: HardDrive, t: "Your own files", d: "Dropbox and Google Drive share links, or a direct link on your own site (you confirm permission)." },
          { icon: Globe, t: "Free-licence sites", d: "Internet Archive, Wikimedia Commons, NASA, Pexels, Pixabay." },
          { icon: MonitorPlay, t: "YouTube", d: "Not downloadable by other apps. Export your own video in YouTube Studio, then share it via Dropbox or Drive." },
        ].map(({ icon: Icon, t, d }) => (
          <div key={t} className="surface p-4">
            <Icon className="w-5 h-5 text-purple-300" />
            <p className="text-sm font-semibold text-slate-100 mt-3">{t}</p>
            <p className="text-xs text-slate-400 mt-1 leading-relaxed">{d}</p>
          </div>
        ))}
      </div>
      <p className="text-xs text-slate-500 mt-6 flex items-center justify-center gap-2">
        <ShieldCheck className="w-4 h-4 text-emerald-400" /> https only, private networks blocked, 2 GB limit. Videos, models and exports stay on D:.
      </p>
    </div>
  )
}
