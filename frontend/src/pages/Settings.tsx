import React, {useState} from "react"
import { Link, useNavigate } from "react-router-dom"
import {
  Sparkles,
  Settings as SettingsIcon,
  Upload,
  Download,
  Clock,
  HardDrive,
  Bell,
  File,
  Layout,
  Palette,
  HelpCircle,
  ShieldCheck,
} from "lucide-react"
import {
  Button,
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  SectionTitle,
  Toggle,
  Tabs,
} from "../components/ui"

export const Settings = () => {
  const navigate = useNavigate()
  const [model, setModel] = useState<"tiny" | "base" | "small">("tiny")
  const [defaultDuration, setDefaultDuration] = useState<{
    min: number
    target: number
    max: number
  }>({ min: 15, target: 30, max: 60 })
  const [aspectRatio, setAspectRatio] = useState<"9:16" | "16:9" | "1:1">("9:16")
  const [maxClips, setMaxClips] = useState(5)
  const [videoQuality, setVideoQuality] = useState<"low" | "medium" | "high">("medium")
  const [storagePath, setStoragePath] = useState("/data/clips")
  const [autoExport, setAutoExport] = useState(false)
  const [notifyOnComplete, setNotifyOnComplete] = useState(true)
  const [saving, setSaving] = useState(false)

  const saveSettings = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    try {
      const response = await fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          model,
          defaultDuration,
          aspectRatio,
          maxClips,
          videoQuality,
          storagePath,
          autoExport,
          notifyOnComplete,
        }),
      })
      const data = await response.json()
      if (!response.ok) {
        alert(data.detail || "Failed to update settings")
      } else {
        alert("Settings saved successfully")
      }
    } catch (err) {
      console.error("Settings update error:", err)
      alert("Failed to update settings")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="min-h-screen bg-[#0f172a] text-slate-50">
      <div className="pb-8">
        <h1 className="text-3xl font-bold text-slate-50 tracking-tight">Settings</h1>
        <p className="text-slate-400 mt-1">
          Configure ClipPilot AI for your workflow
        </p>
      </div>

      <div className="max-w-[1400px] mx-auto px-6">
        <form onSubmit={saveSettings}>
          {/* AI Transcription */}
          <Card>
            <CardHeader>
              <CardTitle>AI Transcription</CardTitle>
              <CardDescription>
                Configure Whisper model for speech recognition
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="space-y-4">
                  <label className="block text-sm font-medium text-slate-300 mb-1">
                    Whisper Model
                  </label>
                  <p className="text-xs text-slate-500">
                    Choose the transcription model size. Smaller models are faster but less accurate.
                  </p>
                  <div className="grid grid-cols-3 gap-2">
                    {[ "tiny", "base", "small" ].map((m) => (
                      <button
                        key={m}
                        onClick={() => setModel(m as "tiny" | "base" | "small")}
                        className={`px-4 py-2 rounded-lg text-sm font-medium transition-all ${
                          model === m
                            ? "bg-purple-600 text-white shadow-lg shadow-purple-900/40"
                            : "bg-slate-800 text-slate-300 border border-slate-600 hover:bg-slate-700 hover:text-white"
                        }`}
                      >
                        {m.charAt(0).toUpperCase() + m.slice(1)}
                      </button>
                    ))}
                  </div>
                  <p className="text-xs text-slate-500 mt-3">
                    Tiny: Fastest, lowest quality &bull;
                    Base: Balanced &bull;
                    Small: Higher quality
                  </p>
                </div>

                <div className="space-y-4 mt-6">
                  <Toggle
                    label="Auto-export clips after analysis"
                    description="Automatically export clips after AI analysis completes"
                    checked={autoExport}
                    onChange={() => setAutoExport(!autoExport)}
                  />
                  <Toggle
                    label="Notify on completion"
                    description="Show desktop notification when processing is complete"
                    checked={notifyOnComplete}
                    onChange={() => setNotifyOnComplete(!notifyOnComplete)}
                  />
                </div>
              </div>
            </CardContent>
          </Card>

          {/* Clip Settings */}
          <Card>
            <CardHeader>
              <CardTitle>Clip Settings</CardTitle>
              <CardDescription>
                Configure automatic clip detection parameters
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="space-y-6">
                  <div>
                    <label className="block text-sm font-medium text-slate-300 mb-1">
                      Min Clip Duration
                    </label>
                    <input
                      type="number"
                      value={defaultDuration.min}
                      onChange={(e) =>
                        setDefaultDuration((prev) => ({
                          ...prev,
                          min: Math.max(5, parseInt(e.target.value) || 5),
                        }))
                      }
                      min="5"
                      max="30"
                      className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 focus:ring-2 focus:ring-purple-500 focus:border-purple-500 outline-none"
                    />
                    <p className="text-xs text-slate-500 mt-1">seconds</p>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-300 mb-1">
                      Target Duration
                    </label>
                    <input
                      type="number"
                      value={defaultDuration.target}
                      onChange={(e) =>
                        setDefaultDuration((prev) => ({
                          ...prev,
                          target: Math.max(5, parseInt(e.target.value) || 5),
                        }))
                      }
                      min="5"
                      max="60"
                      className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 focus:ring-2 focus:ring-purple-500 focus:border-purple-500 outline-none"
                    />
                    <p className="text-xs text-slate-500 mt-1">seconds</p>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-300 mb-1">
                      Max Clip Duration
                    </label>
                    <input
                      type="number"
                      value={defaultDuration.max}
                      onChange={(e) =>
                        setDefaultDuration((prev) => ({
                          ...prev,
                          max: Math.min(60, parseInt(e.target.value) || 60),
                        }))
                      }
                      min="15"
                      max="60"
                      className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 focus:ring-2 focus:ring-purple-500 focus:border-purple-500 outline-none"
                    />
                    <p className="text-xs text-slate-500 mt-1">seconds</p>
                  </div>
                </div>

                <div className="space-y-4">
                  <div>
                    <label className="block text-sm font-medium text-slate-300 mb-1">
                      Default Aspect Ratio
                    </label>
                    <div className="grid grid-cols-3 gap-2">
                      {[ "9:16", "16:9", "1:1" ].map((r) => (
                        <button
                          key={r}
                          onClick={() => setAspectRatio(r as "9:16" | "16:9" | "1:1")}
                          className={`px-3 py-2 rounded-lg text-sm font-medium transition-all ${
                            aspectRatio === r
                              ? "bg-purple-600 text-white shadow-lg shadow-purple-900/40"
                              : "bg-slate-800 text-slate-300 border border-slate-600 hover:bg-slate-700 hover:text-white"
                          }`}
                        >
                          {r}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-slate-300 mb-1">
                      Max Clips Per Video
                    </label>
                    <input
                      type="number"
                      value={maxClips}
                      onChange={(e) =>
                        setMaxClips(Math.max(1, parseInt(e.target.value) || 1))
                      }
                      min="1"
                      max="20"
                      className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 focus:ring-2 focus:ring-purple-500 focus:border-purple-500 outline-none"
                    />
                    <p className="text-xs text-slate-500 mt-1">clips</p>
                  </div>
                </div>
              </div>
            </CardContent>
          </Card>

          {/* Video Quality */}
          <Card>
            <CardHeader>
              <CardTitle>Video Quality</CardTitle>
              <CardDescription>
                Configure output video quality settings
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-3 gap-2">
                {[ "low", "medium", "high" ].map((q) => (
                  <button
                    key={q}
                    onClick={() => setVideoQuality(q as "low" | "medium" | "high")}
                    className={`flex-1 px-4 py-3 rounded-lg text-sm font-medium transition-all ${
                      videoQuality === q
                        ? "bg-purple-600 text-white shadow-lg shadow-purple-900/40"
                        : "bg-slate-800 text-slate-300 border border-slate-600 hover:bg-slate-700 hover:text-white"
                    }`}
                  >
                    {q.charAt(0).toUpperCase() + q.slice(1)}
                  </button>
                ))}
              </div>
              <p className="text-xs text-slate-500 mt-3">
                Lower quality = faster processing and smaller files
              </p>
            </CardContent>
          </Card>

          {/* Storage Management */}
          <Card>
            <CardHeader>
              <CardTitle>Storage Management</CardTitle>
              <CardDescription>
                Configure storage paths and cleanup options
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-slate-300 mb-1">
                    Storage Path
                  </label>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={storagePath}
                      onChange={(e) => setStoragePath(e.target.value)}
                      className="flex-1 bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 focus:ring-2 focus:ring-purple-500 focus:border-purple-500 outline-none"
                    />
                    <button
                      onClick={() => {}}
                      className="px-4 py-2 rounded-lg bg-slate-700 text-slate-300 border border-slate-600 hover:bg-slate-600 transition-colors"
                    >
                      Browse
                    </button>
                  </div>
                  <p className="text-xs text-slate-500 mt-1">
                    Temporary files and exports are stored here
                  </p>
                </div>

                <div className="pt-4 border-t border-slate-700">
                  <Button
                    leftIcon={<Trash2 as Trash className="w-4 h-4" />}
                    variant="danger"
                    className="w-full"
                  >
                    Delete Completed Projects
                  </Button>
                  <Button
                    leftIcon={<ShieldCheck className="w-4 h-4" />}
                    variant="outline"
                    className="w-full"
                  >
                    Clean Temporary Files
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        </form>

        <div className="mt-8 flex justify-end">
          <Button
            type="submit"
            variant="primary"
            className="px-6 py-2"
          >
            {saving ? <Loader className="w-4 h-4 mr-2 animate-spin" /> : null} Save Settings
          </Button>
        </div>
      </div>
    </div>
  )
}

const Trash2 = ({ className }: { className?: string }) => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    width="24"
    height="24"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className={className}
  >
    <polyline points="3 6 5 6 21 6"></polyline>
    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path>
  </svg>
)

const Loader = ({ className }: { className?: string }) => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    width="24"
    height="24"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2"
    strokeLinecap="round"
    strokeLinejoin="round"
    className={className}
  >
    <line x1="12" y1="2" x2="12" y2="6"></line>
    <line x1="12" y1="18" x2="12" y2="22"></line>
    <line x1="4.93" y1="4.93" x2="7.76" y2="7.76"></line>
    <line x1="16.24" y1="16.24" x2="19.07" y2="19.07"></line>
    <line x1="2" y1="12" x2="6" y2="12"></line>
    <line x1="18" y1="12" x2="22" y2="12"></line>
    <line x1="4.93" y1="19.07" x2="7.76" y2="16.24"></line>
    <line x1="16.24" y1="7.76" x2="19.07" y2="4.93"></line>
  </svg>
)