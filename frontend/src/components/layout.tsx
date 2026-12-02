import React from "react"
import { Link, useLocation, useNavigate } from "react-router-dom"
import {
  Home,
  LayoutDashboard,
  Upload,
  Download,
  Film,
  Crop,
  Activity,
  Settings as SettingsIcon,
  LogOut,
  User,
  Sun,
  Sparkles,
  Menu,
  ChevronLeft,
  Maximize2 as Maximize,
  Minimize2 as Minimize,
  ArrowLeft,
} from "lucide-react"
import { Button } from "./ui"

export const TopBar = () => {
  const [userMenuOpen, setUserMenuOpen] = React.useState(false)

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
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-800 border border-slate-700 text-xs text-slate-300 hover:bg-slate-700 transition-colors cursor-pointer hidden md:flex">
            <Sun className="w-4 h-4 text-purple-400" />
            <span className="font-medium">ClipPilot AI</span>
          </div>
          <div className="w-8 h-8 rounded-full bg-slate-700 flex items-center justify-center cursor-pointer hover:bg-slate-600 transition-colors">
            <User className="w-4 h-4 text-white" />
          </div>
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
        <div className="flex items-center gap-3 px-3 py-2 rounded-lg bg-slate-800 border border-slate-700 cursor-pointer hover:bg-slate-700 transition-colors">
          <SettingsIcon className="w-4 h-4 text-purple-400" />
          <span className="text-sm font-medium text-slate-200">Settings</span>
        </div>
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