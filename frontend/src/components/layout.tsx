import React from "react"
import { NavLink, useLocation, useNavigate } from "react-router-dom"
import { useAuth } from "./auth"
import {
  LayoutDashboard,
  FolderKanban,
  Sparkles,
  Download,
  Settings as SettingsIcon,
  History as HistoryIcon,
  Plus,
  Menu,
  X,
  HardDrive,
  Cpu,
  Clapperboard,
  Bot,
  Image as ImageIcon,
  LogOut,
  WifiOff,
  UserCircle2,
  SquarePlay,
  ListChecks,
} from "lucide-react"
import { Button, cx } from "./ui"
import { api, apiUrl, formatBytes } from "../api"

// --------------------------------------------------------------- brand
export const Logo = ({ compact = false }: { compact?: boolean }) => (
  <div className="flex items-center gap-2.5 select-none">
    <div className="relative w-8 h-8 rounded-[10px] bg-brand-gradient flex items-center justify-center shadow-[0_6px_20px_-6px_rgba(108,80,255,0.9)]">
      {/* play + spark mark */}
      <svg viewBox="0 0 24 24" className="w-[18px] h-[18px] text-white" fill="currentColor" aria-hidden="true">
        <path d="M8 5.5v13a1 1 0 0 0 1.53.85l10-6.5a1 1 0 0 0 0-1.7l-10-6.5A1 1 0 0 0 8 5.5Z" />
        <path d="M4 3.2 4.6 4.6 6 5.2 4.6 5.8 4 7.2 3.4 5.8 2 5.2l1.4-.6L4 3.2Z" opacity=".85" />
      </svg>
    </div>
    {!compact && (
      <div className="leading-none">
        <span className="text-[15px] font-semibold tracking-tight text-white">ClipPilot</span>
        <span className="ml-1 text-[11px] font-semibold px-1.5 py-0.5 rounded-md bg-purple-500/15 text-purple-200 border border-purple-400/25 align-middle">AI</span>
      </div>
    )}
  </div>
)

// --------------------------------------------------------------- local engine status
const useEngineStatus = () => {
  const [state, setState] = React.useState<{ ok: boolean | null; busy: boolean }>({ ok: null, busy: false })
  React.useEffect(() => {
    let alive = true
    const check = () =>
      fetch(apiUrl("/api/health"), { credentials: "include" })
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
  return state
}

const EngineCard = () => {
  const s = useEngineStatus()
  const [drive, setDrive] = React.useState<{ free: number; total: number; path: string } | null>(null)
  React.useEffect(() => {
    const load = () =>
      api
        .storage()
        .then((x) => setDrive({ free: x.drive.free_bytes, total: x.drive.total_bytes, path: x.drive.path }))
        .catch(() => undefined)
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [])
  const used = drive ? 1 - drive.free / Math.max(1, drive.total) : 0
  const dot = s.ok == null ? "bg-slate-500" : s.ok ? (s.busy ? "bg-amber-400 animate-pulse" : "bg-emerald-400") : "bg-red-500"
  const text = s.ok == null ? "Connecting…" : s.ok ? (s.busy ? "Working on a job" : "Ready") : "Engine offline"
  return (
    <div className="rounded-xl border border-white/[0.06] bg-white/[0.025] p-3.5 space-y-3">
      <div className="flex items-center gap-2.5">
        <Cpu className="w-4 h-4 text-slate-400" />
        <div className="min-w-0 flex-1">
          <p className="text-[11px] text-slate-500 leading-none">Local AI engine</p>
          <p className="text-xs font-medium text-slate-200 mt-1 flex items-center gap-1.5">
            <span className={cx("w-1.5 h-1.5 rounded-full", dot)} />
            {text}
          </p>
        </div>
      </div>
      {drive && (
        <div>
          <div className="flex items-center justify-between text-[11px] text-slate-500 mb-1.5">
            <span className="flex items-center gap-1.5">
              <HardDrive className="w-3 h-3" /> Storage {drive.path.replace(/\\$/, "")}
            </span>
            <span className="tabular-nums">{formatBytes(drive.free)} free</span>
          </div>
          <div className="h-1.5 rounded-full bg-white/[0.06] overflow-hidden">
            <div className={cx("h-full rounded-full", used > 0.9 ? "bg-red-400" : "bg-brand-gradient")} style={{ width: `${Math.round(used * 100)}%` }} />
          </div>
        </div>
      )}
      <p className="text-[10.5px] leading-relaxed text-slate-500">Whisper + FFmpeg run on this PC. No uploads, no subscription.</p>
    </div>
  )
}

// --------------------------------------------------------------- account (server mode only)
const AccountCard = ({ onNavigate }: { onNavigate?: () => void }) => {
  const { enabled, user, signOut } = useAuth()
  const navigate = useNavigate()
  if (!enabled || !user) return null
  return (
    <div className="flex items-center gap-2 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3 py-2">
      <button className="flex items-center gap-2 min-w-0 flex-1 text-left" title="Account"
        onClick={() => { navigate("/account"); onNavigate?.() }}>
        <UserCircle2 className="w-5 h-5 text-slate-400 shrink-0" />
        <span className="min-w-0">
          <span className="block text-[13px] text-slate-200 truncate">{user.username}</span>
          <span className="block text-[10.5px] text-slate-500">{user.role === "admin" ? "Administrator" : "Account"}</span>
        </span>
      </button>
      <button onClick={signOut} className="p-1.5 rounded-md text-slate-400 hover:text-white hover:bg-white/[0.06]" title="Sign out">
        <LogOut className="w-4 h-4" />
      </button>
    </div>
  )
}

// --------------------------------------------------------------- navigation
const NAV: { group: string; items: { label: string; icon: React.ElementType; path: string; match?: string[] }[] }[] = [
  {
    group: "Workspace",
    items: [
      { label: "Dashboard", icon: LayoutDashboard, path: "/" },
      { label: "My Videos", icon: FolderKanban, path: "/projects", match: ["/analyse"] },
      { label: "AI Editing Assistant", icon: Bot, path: "/assistant" },
      { label: "Clips", icon: Sparkles, path: "/clip-finder", match: ["/clip-editor"] },
      { label: "Thumbnails", icon: ImageIcon, path: "/thumbnails" },
      { label: "Creator Studio", icon: Clapperboard, path: "/studio" },
      { label: "Exports", icon: Download, path: "/export" },
      { label: "Publish to YouTube", icon: SquarePlay, path: "/publish" },
      { label: "Publishing history", icon: ListChecks, path: "/youtube-history" },
    ],
  },
  {
    group: "System",
    items: [
      { label: "Activity", icon: HistoryIcon, path: "/history" },
      { label: "Settings", icon: SettingsIcon, path: "/settings" },
    ],
  },
]

const isActive = (pathname: string, path: string, match?: string[]) =>
  path === "/" ? pathname === "/" : pathname.startsWith(path) || !!match?.some((m) => pathname.startsWith(m))

const SidebarContent = ({ onNavigate }: { onNavigate?: () => void }) => {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  return (
    <div className="flex flex-col h-full">
      <div className="h-16 px-5 flex items-center">
        <Logo />
      </div>
      <div className="px-4 pb-2">
        <Button
          variant="gradient"
          className="w-full"
          leftIcon={<Plus className="w-4 h-4" />}
          onClick={() => {
            navigate("/upload")
            onNavigate?.()
          }}
        >
          New project
        </Button>
      </div>
      <nav className="flex-1 overflow-y-auto px-3 py-3 space-y-6">
        {NAV.map((g) => (
          <div key={g.group}>
            <p className="px-3 mb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-slate-500">{g.group}</p>
            <div className="space-y-0.5">
              {g.items.map((item) => {
                const active = isActive(pathname, item.path, item.match)
                const Icon = item.icon
                return (
                  <NavLink
                    key={item.path}
                    to={item.path}
                    onClick={onNavigate}
                    className={cx(
                      "group relative flex items-center gap-3 px-3 h-9 rounded-lg text-[13.5px] font-medium transition-colors",
                      active ? "bg-white/[0.07] text-white" : "text-slate-400 hover:text-slate-100 hover:bg-white/[0.04]",
                    )}
                  >
                    {active && <span className="absolute left-0 top-2 bottom-2 w-[3px] rounded-r-full bg-brand-gradient" />}
                    <Icon className={cx("w-[17px] h-[17px]", active ? "text-purple-300" : "text-slate-500 group-hover:text-slate-300")} />
                    {item.label}
                  </NavLink>
                )
              })}
            </div>
          </div>
        ))}
      </nav>
      <div className="p-4 space-y-3">
        <AccountCard onNavigate={onNavigate} />
        <EngineCard />
      </div>
    </div>
  )
}

const TITLES: [string, string][] = [
  ["/clip-editor", "Clip Editor"],
  ["/clip-finder", "Clips"],
  ["/projects", "My Videos"],
  ["/assistant", "AI Editing Assistant"],
  ["/thumbnails", "Thumbnails"],
  ["/upload", "New project"],
  ["/analyse", "Ready to analyse"],
  ["/export", "Exports"],
  ["/studio", "Creator Studio"],
  ["/history", "Activity"],
  ["/settings", "Settings"],
  ["/account", "Account"],
  ["/", "Dashboard"],
]

// --------------------------------------------------------------- server unavailable
// Shown when a request can't reach the server (stopped, restarting, or the
// network is down). Checks again every 5 s and hides itself when it's back.
const OfflineBanner = () => {
  const [down, setDown] = React.useState(false)
  React.useEffect(() => {
    const onDown = () => setDown(true)
    window.addEventListener("clippilot:offline", onDown)
    return () => window.removeEventListener("clippilot:offline", onDown)
  }, [])
  React.useEffect(() => {
    if (!down) return
    const t = window.setInterval(async () => {
      try {
        const r = await fetch(apiUrl("/api/health"), { cache: "no-store" })
        if (r.ok) setDown(false)
      } catch { /* still down */ }
    }, 5000)
    return () => window.clearInterval(t)
  }, [down])
  if (!down) return null
  return (
    <div role="alert" className="shrink-0 px-4 sm:px-6 lg:px-8 py-2.5 bg-amber-500/10 border-b border-amber-400/25 text-sm text-amber-200 flex items-center gap-2">
      <WifiOff className="w-4 h-4 shrink-0" />
      <span>Can't reach the ClipPilot server right now. It may be restarting. Everything already saved is safe, and this page reconnects by itself.</span>
    </div>
  )
}

export const Layout = ({ children }: { children: React.ReactNode }) => {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [open, setOpen] = React.useState(false)
  const title = TITLES.find(([p]) => (p === "/" ? pathname === "/" : pathname.startsWith(p)))?.[1] ?? "ClipPilot AI"
  const editor = pathname.startsWith("/clip-editor")

  React.useEffect(() => setOpen(false), [pathname])
  React.useEffect(() => {
    document.title = `${title} · ClipPilot AI`
  }, [title])

  return (
    <div className="h-screen flex overflow-hidden bg-slate-950 text-slate-100">
      {/* desktop sidebar */}
      <aside className="hidden lg:flex w-[248px] shrink-0 flex-col border-r border-white/[0.06] bg-slate-950">
        <SidebarContent />
      </aside>

      {/* mobile drawer */}
      {open && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-[264px] bg-slate-950 border-r border-white/[0.08] animate-fade-in">
            <button className="absolute top-4 right-3 p-2 text-slate-400 hover:text-white" onClick={() => setOpen(false)} aria-label="Close menu">
              <X className="w-5 h-5" />
            </button>
            <SidebarContent onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}

      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-16 shrink-0 flex items-center gap-3 px-4 sm:px-6 lg:px-8 border-b border-white/[0.06] bg-slate-950/80 backdrop-blur-md sticky top-0 z-30">
          <button className="lg:hidden p-2 -ml-2 text-slate-300 hover:text-white" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu className="w-5 h-5" />
          </button>
          <div className="lg:hidden">
            <Logo compact />
          </div>
          <h2 className="text-[15px] font-semibold text-slate-100 truncate">{title}</h2>
          <div className="flex-1" />
          {pathname !== "/upload" && (
            <Button size="sm" variant="secondary" leftIcon={<Plus className="w-3.5 h-3.5" />} onClick={() => navigate("/upload")} className="hidden sm:inline-flex">
              New project
            </Button>
          )}
        </header>
        <OfflineBanner />
        <main className="flex-1 overflow-y-auto">
          <div className={cx("mx-auto px-4 sm:px-6 lg:px-8 py-6 lg:py-8 animate-fade-in", editor ? "max-w-[1600px]" : "max-w-[1320px]")} key={pathname}>
            {children}
          </div>
        </main>
      </div>
    </div>
  )
}

export { Button }
