import React from "react"
import { useLocation, useNavigate } from "react-router-dom"
import {
  Home,
  Upload,
  Download,
  Settings as SettingsIcon,
  Sun,
  Sparkles,
  History as HistoryIcon,
} from "lucide-react"
import { Button } from "./ui"

/** Polls /api/health so the user can see whether the backend is running. */
const BackendStatus = () => {
  const [state, setState] = React.useState<{ ok: boolean | null; busy: boolean }>({ ok: null, busy: false })
  React.useEffect(() => {
    let alive = true
    const check = () =>
      fetch("/api/health")
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then((d) => alive && setState({ ok: true, busy: !!d.worker_busy }))
        .catch(() => alive && setState({ ok: false, busy: false }))
    check()
    const t = setInterval(check, 5000)
    return () => {
      alive = false
      clearInterval(t)
    }
  }, [])
  const color = state.ok == null ? "bg-slate-500" : state.ok ? (state.busy ? "bg-amber-400 animate-pulse" : "bg-emerald-400") : "bg-red-500"
  const text = state.ok == null ? "Connecting…" : state.ok ? (state.busy ? "Backend busy" : "Backend ready") : "Backend offline"
  return (
    <div
      className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-800 border border-slate-700 text-xs text-slate-300"
      title={state.ok === false ? "Start it: backend\\venv\\Scripts\\python.exe -m uvicorn app.main:app --port 8000" : "Local backend on port 8000"}
    >
      <span className={"w-2 h-2 rounded-full " + color} />
      <span className="font-medium">{text}</span>
    </div>
  )
}

export const TopBar = () => {
  return (
    <header className="bg-slate-900 border-b border-slate-700 sticky top-0 z-50">
      <div className="flex items-center justify-between px-6 py-3 h-16">
        {/* Left: Logo */}
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-purple-600 to-cyan-500 flex items-center justify-center shadow-lg shadow-purple-900/30">
            <Sun className="w-5 h-5 text-white" />
          </div>
          <span className="text-xl font-bold text-slate-50 tracking-tight">ClipPilot<span className="text-purple-500">AI</span></span>
        </div>

        {/* Right: User & actions */}
        <div className="flex items-center gap-4">
          <BackendStatus />
        </div>
      </div>
    </header>
  )
}

export const SidebarNav = () => {
  const navigate = useNavigate()
  const location = useLocation()

  const navItems = [
    { id: "dashboard", label: "Dashboard", icon: <Home className="w-5 h-5" />, path: "/" },
    { id: "upload", label: "Upload Video", icon: <Upload className="w-5 h-5" />, path: "/upload" },
    { id: "clip-finder", label: "AI Clip Finder", icon: <Sparkles className="w-5 h-5" />, path: "/clip-finder" },
    { id: "export", label: "Exports", icon: <Download className="w-5 h-5" />, path: "/export" },
    { id: "history", label: "History", icon: <HistoryIcon className="w-5 h-5" />, path: "/history" },
    { id: "settings", label: "Settings", icon: <SettingsIcon className="w-5 h-5" />, path: "/settings" },
  ]

  const isActive = (path: string) => location.pathname === path

  return (
    <aside className="bg-slate-900 border-r border-slate-800 h-screen hidden lg:block flex flex-col z-40 sticky top-0">
      {/* Logo */}
      <div className="p-6 border-b border-slate-800">
        <div className="flex items-center gap-3">
          <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-purple-600 to-cyan-500 flex items-center justify-center">
            <Sun className="w-4 h-4 text-white" />
          </div>
          <span className="text-sm font-bold text-slate-50 tracking-tight">ClipPilot<span className="text-purple-500">AI</span></span>
        </div>
      </div>

      <nav className="flex-1 overflow-y-auto p-4 space-y-1">
        {navItems.map((item) => {
          const active = isActive(item.path)
          return (
            <button
              key={item.id}
              onClick={() => navigate(item.path)}
              className={`flex items-center gap-3 px-4 py-3 rounded-xl text-sm font-medium transition-all duration-200 ${
                active
                  ? "bg-purple-600 text-white shadow-lg shadow-purple-900/40"
                  : "text-slate-400 hover:bg-slate-800 hover:text-white"
              }`}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          )
        })}
      </nav>

      {/* Bottom: Shortcuts */}
      <div className="p-4 border-t border-slate-800">
        <p className="px-3 text-[11px] leading-relaxed text-slate-500">
          100% local: Whisper + FFmpeg on this PC. Files stay in ClipPilotData on D:.
        </p>
      </div>
    </aside>
  )
}

export const Layout = ({ children }: { children: React.ReactNode }) => {
  return (
    <div className="min-h-screen bg-[#0f172a] text-slate-50">
      <div className="flex h-screen overflow-hidden">
        <SidebarNav />
        <div className="flex-1 flex flex-col overflow-hidden">
          <TopBar />
          <main className="flex-1 overflow-y-auto p-6 lg:p-8">
            {children}
          </main>
        </div>
      </div>
    </div>
  )
}

// Export a standalone version for pages that don't use layout wrapper
export { Button }