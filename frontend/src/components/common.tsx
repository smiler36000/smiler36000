import React from "react"
import { 
  Home,
  Menu, 
  Search,
  Users,
  Clipboard,
  Settings as SettingsIcon,
  LogOut,
  Sun,
  Moon,
  Star,
  Sparkles,
  Box,
  File,
  Play,
  Pause,
  Trash,
  Download,
  Upload as UploadIcon,
  ArrowDown,
  ArrowUp,
  Eye,
  ExternalLink
} from "lucide-react"

export const TopBar = () => {
  return (
    <header className="bg-gray-800 border-b border-gray-700 shadow-lg">
      <div className="max-w-[1400px] mx-auto px-6 h-14 items-center flex flex-row items-center justify-between">
        <div className="flex items-center gap-3">
          <Sun className="w-6 h-6 text-purple-400" />
          <span className="text-xl font-bold text-white">ClipPilot AI</span>
        </div>
        
        <div className="hidden md:flex items-center gap-6">
          <a href="#" className="text-gray-300 hover:text-purple-400 transition-colors">
            <Star className="w-5 h-5" />
            <span className="hidden md:inline">Dashboard</span>
          </a>
          <a href="/upload" className="text-gray-300 hover:text-purple-400 transition-colors">
            <UploadIcon className="w-5 h-5" />
            <span className="hidden md:inline">Upload</span>
          </a>
          <a href="/clip-finder" className="text-gray-300 hover:text-purple-400 transition-colors">
            <Sparkles className="w-5 h-5" />
            <span className="hidden md:inline">AI Clips</span>
          </a>
          <a href="/settings" className="text-gray-300 hover:text-purple-400 transition-colors">
            <SettingsIcon className="w-5 h-5" />
            <span className="hidden md:inline">Settings</span>
          </a>
        </div>
      </div>
    </header>
  )
}

export const SidebarNav = () => {
  return (
    <nav className="bg-gray-800 h-screen border-r border-gray-700">
      <div className="p-6 pt-0">
        <div className="flex items-center gap-3 mb-8">
          <Menu className="w-6 h-6 text-purple-400" />
          <span className="text-lg font-bold text-white">ClipPilot</span>
        </div>
        
        <nav className="space-y-2">
          <button 
            onClick={() => window.location.hash = ""}
            className="flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium text-gray-300 hover:text-white hover:bg-gray-700 transition-colors"
          >
            <Home className="w-5 h-5" />
            <span>Dashboard</span>
          </button>
          <button 
            onClick={() => window.location.hash = "/upload"}
            className="flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium text-gray-300 hover:text-white hover:bg-gray-700 transition-colors"
          >
            <UploadIcon className="w-5 h-5" />
            <span>Upload Video</span>
          </button>
          <button 
            onClick={() => window.location.hash = "/clip-finder"}
            className="flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium text-gray-300 hover:text-white hover:bg-gray-700 transition-colors"
          >
            <Sparkles className="w-5 h-5" />
            <span>AI Clip Finder</span>
          </button>
          <button 
            onClick={() => window.location.hash = "/export"}
            className="flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium text-gray-300 hover:text-white hover:bg-gray-700 transition-colors"
          >
            <Download className="w-5 h-5" />
            <span>Export</span>
          </button>
          <button 
            onClick={() => window.location.hash = "/settings"}
            className="flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium text-gray-300 hover:text-white hover:bg-gray-700 transition-colors"
          >
            <SettingsIcon className="w-5 h-5" />
            <span>Settings</span>
          </button>
        </nav>
      </div>
    </nav>
  )
}