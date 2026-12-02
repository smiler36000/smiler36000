import React from "react"
import {
  Play,
  Pause,
  Download,
  Upload as UploadIcon,
  Trash2 as Trash,
  Edit2 as Edit,
  Settings as SettingsIcon,
  Sparkles,
  Eye,
  EyeOff,
  ChevronLeft,
  ChevronRight,
  Clock,
  CheckCircle2 as CheckCircle,
  AlertCircle,
  Loader2 as Loader,
  Film,
  Crop,
  BarChart3 as BarChart,
  Activity,
  Link,
  Copy,
  MoreHorizontal,
  Menu,
  Maxmimize as Maximize,
  Minimize,
  Volume2 as Volume,
  Mic,
  Hash,
} from "lucide-react"

// ============================================
// Button
// ============================================
export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "outline" | "ghost" | "danger" | "success"
  size?: "sm" | "md" | "lg"
  isLoading?: boolean
  leftIcon?: React.ReactNode
  rightIcon?: React.ReactNode
}

export const Button = ({
  variant = "primary",
  size = "md",
  isLoading = false,
  leftIcon,
  rightIcon,
  children,
  className = "",
  disabled = false,
  ...props
}: ButtonProps) => {
  const baseStyles = "rounded-lg font-medium transition-all duration-200 disabled:opacity-50 disabled:pointer-events-none"
  const variantStyles: Record<string, string> = {
    primary: "bg-purple-600 text-white hover:bg-purple-500 shadow-lg shadow-purple-900/20",
    secondary: "bg-slate-800 text-white hover:bg-slate-700 border border-slate-700",
    outline: "bg-transparent border border-slate-600 text-slate-300 hover:border-purple-500 hover:text-purple-400",
    ghost: "bg-transparent text-slate-400 hover:bg-slate-800 hover:text-white",
    danger: "bg-red-600 text-white hover:bg-red-500",
    success: "bg-emerald-600 text-white hover:bg-emerald-500",
  }
  const sizeStyles: Record<string, string> = {
    sm: "px-3 py-1.5 text-xs",
    md: "px-4 py-2 text-sm",
    lg: "px-6 py-3 text-base",
  }

  if (isLoading) {
    return (
      <button
        disabled
        className={baseStyles + " " + variantStyles[variant] + " " + sizeStyles[size] + " " + className + " flex items-center gap-2"}
        {...props}
      >
        <Loader className="w-4 h-4 animate-spin" />
        <span>Loading...</span>
      </button>
    )
  }

  return (
    <button className={baseStyles + " " + variantStyles[variant] + " " + sizeStyles[size] + " " + className} {...props}>
      {leftIcon && <span className="flex items-center">{leftIcon}</span>}
      {children}
      {rightIcon && <span className="flex items-center">{rightIcon}</span>}
    </button>
  )
}

// ============================================
// Card
// ============================================
export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  padded?: boolean
  hover?: boolean
  borderColor?: string
}

export const Card = ({ children, padded = true, hover = false, borderColor, className = "", ...props }: CardProps) => {
  return (
    <div
      className={
        "bg-slate-800 border border-slate-700 rounded-xl " +
        (padded ? "p-6" : "p-0") +
        " " +
        (hover ? "hover:border-purple-500/50 hover:shadow-lg hover:shadow-purple-900/10 transition-all duration-300" : "") +
        (borderColor ? " border-" + borderColor : "") +
        " " +
        className
      }
      {...props}
    >
      {children}
    </div>
  )
}

// ============================================
// CardHeader, CardTitle, CardDescription, CardContent
// ============================================
export const CardHeader = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <div className={"mb-4 " + className}>{children}</div>
)

export const CardTitle = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <h3 className={"text-lg font-semibold text-slate-100 " + className}>{children}</h3>
)

export const CardDescription = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <p className={"text-sm text-slate-400 mt-1 " + className}>{children}</p>
)

export const CardContent = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <div className={className}>{children}</div>
)

// ============================================
// Input
// ============================================
export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string
  error?: string
  helper?: string
}

export const Input = ({ label, error, helper, className = "", ...props }: InputProps) => {
  return (
    <div className="mb-4">
      {label && <label className="block text-sm font-medium text-slate-300 mb-1.5">{label}</label>}
      <input
        className={
          "w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-slate-100 focus:ring-2 focus:ring-purple-500 focus:border-purple-500 outline-none transition-all" +
          (error ? " border-red-500" : "") +
          " " +
          className
        }
        {...props}
      />
      {error && <p className="text-xs text-red-400 mt-1">{error}</p>}
      {helper && <p className="text-xs text-slate-500 mt-1">{helper}</p>}
    </div>
  )
}

// ============================================
// Badge
// ============================================
export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: "default" | "success" | "warning" | "error" | "info" | "secondary"
}

export const Badge = ({ variant = "default", children, className = "", ...props }: BadgeProps) => {
  const variantStyles: Record<string, string> = {
    default: "bg-slate-700 text-slate-300",
    success: "bg-emerald-900/20 text-emerald-400 border border-emerald-500/20",
    warning: "bg-amber-900/20 text-amber-400 border border-amber-500/20",
    error: "bg-red-900/20 text-red-400 border border-red-500/20",
    info: "bg-blue-900/20 text-blue-400 border border-blue-500/20",
    secondary: "bg-slate-800 text-slate-400 border border-slate-700",
  }
  return (
    <span
      className={
        "inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium border " +
        variantStyles[variant] +
        " " +
        className
      }
      {...props}
    >
      {children}
    </span>
  )
}

// ============================================
// ProgressBar
// ============================================
export interface ProgressBarProps extends React.HTMLAttributes<HTMLDivElement> {
  value: number
  color?: string
  showLabel?: boolean
}

export const ProgressBar = ({ value, color = "purple-600", showLabel = true, className = "", ...props }: ProgressBarProps) => {
  return (
    <div className={"flex flex-col gap-2 " + className} {...props}>
      <div className="flex items-baseline justify-between text-xs font-medium text-slate-400 mb-1">
        <span>Processing</span>
        <span>{Math.round(value)}%</span>
      </div>
      <div className="w-full bg-slate-700 rounded-full h-2.5 overflow-hidden">
        <div
          className={"h-full rounded-full transition-all duration-500 bg-" + color}
          style={{ width: value + "%" }}
        />
      </div>
      {showLabel && <div className="text-[10px] text-slate-500">{Math.round(value)}% complete</div>}
    </div>
  )
}

// ============================================
// StatCard
// ============================================
export interface StatCardProps {
  title: string
  value: string | number
  icon: React.ReactNode
  color?: string
  trend?: string
  trendUp?: boolean
}

export const StatCard = ({ title, value, icon: Icon, color = "purple-500", trend, trendUp }: StatCardProps) => {
  return (
    <Card padded={false}>
      <div className="p-6">
        <div className="flex items-baseline justify-between">
          <div>
            <p className="text-sm text-slate-400">{title}</p>
            <h3 className="text-3xl font-bold text-slate-50 mt-1">{value}</h3>
          </div>
          <div className={"w-10 h-10 rounded-lg bg-" + color + "/10 text-" + color + " flex items-center justify-center"}>
            <Icon className="w-5 h-5" />
          </div>
        </div>
        {trend && (
          <p className={"mt-2 text-xs font-medium " + (trendUp ? "text-emerald-400" : "text-red-400")}>
            {trendUp ? "↑" : "↓"} {trend}
          </p>
        )}
      </div>
    </Card>
  )
}

// ============================================
// EmptyState
// ============================================
export interface EmptyStateProps {
  icon: React.ReactNode
  title: string
  description: string
  action?: React.ReactNode
  color?: string
}

export const EmptyState = ({ icon: Icon, title, description, action, color = "slate-500" }: EmptyStateProps) => {
  return (
    <Card>
      <div className="p-8 text-center">
        <div className={"w-16 h-16 rounded-lg bg-" + color + "/10 text-" + color + " mx-auto mb-4 flex items-center justify-center"}>
          <Icon className="w-8 h-8" />
        </div>
        <h3 className="text-lg font-bold text-slate-100 mb-2">{title}</h3>
        <p className="text-sm text-slate-400 mb-6">{description}</p>
        {action && <div>{action}</div>}
      </div>
    </Card>
  )
}

// ============================================
// Spinner
// ============================================
export const Spinner = ({ className = "w-6 h-6" }: { className?: string }) => (
  <Loader className={className + " animate-spin text-purple-500"} />
)

// ============================================
// SectionHeader
// ============================================
export interface SectionHeaderProps {
  title: string
  subtitle?: string
  action?: React.ReactNode
}

export const SectionHeader = ({ title, subtitle, action }: SectionHeaderProps) => {
  return (
    <div className="flex flex-col gap-1 mb-6">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-xl font-bold text-slate-100">{title}</h2>
        {action}
      </div>
      {subtitle && <p className="text-sm text-slate-400">{subtitle}</p>}
    </div>
  )
}

// ============================================
// VideoProgress / Timeline
// ============================================
export interface TimelineMarker {
  time: number
  label: string
  score: number
  type: "hook" | "highlight" | "ending"
}

export interface ClipSegmentProps {
  start: number
  end: number
  selected: boolean
  onSelect: () => void
  score?: number
}

export const ClipSegment = ({ start, end, crop, selected, onSelect, score }: ClipSegmentProps) => {
  const width = Math.max(end - start, 5)
  const color = score && score > 70 ? "purple-500" : score && score > 40 ? "blue-500" : "slate-500"
  return (
    <button
      onClick={onSelect}
      className={
        "absolute top-2 bottom-2 rounded-sm border border-white/50 hover:border-white cursor-pointer transition-all " +
        (selected
          ? "ring-2 ring-purple-500 shadow-[0_0_15px_rgba(168,85,247,0.5)]"
          : "opacity-80 hover:opacity-100") +
        " bg-" + color
      }
      style={{ left: start * 100 + "%", width: width + "%" }}
      title={start + "s - " + end + "s" + (score ? " (Score: " + score + ")" : "")}
    />
  )
}

// ============================================
// Toggle
// ============================================
export interface ToggleProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string
  description?: string
  checked?: boolean
  onChange?: (checked: boolean) => void
}

export const Toggle = ({ label, description, className = "", ...props }: ToggleProps) => {
  return (
    <div className={"flex items-center gap-4 mb-3 " + className}>
      <div className="relative inline-flex w-11 h-6 bg-slate-700 rounded-full peer cursor-pointer transition-colors duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-purple-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-slate-900">
        <span
          className="pointer-events-none block w-5 h-5 rounded-full bg-white shadow ring-0 transition-transform duration-200 peer-checked:translate-x-5"
          aria-hidden="true"
        />
      </div>
      <div>
        <label className="text-sm font-medium text-slate-200">{label}</label>
        {description && <p className="text-xs text-slate-500">{description}</p>}
      </div>
      <input type="checkbox" className="peer sr-only" {...props} />
    </div>
  )
}

// ============================================
// Tabs
// ============================================
export interface TabItem {
  id: string
  label: string
  icon?: React.ReactNode
}

export interface TabsProps {
  items: TabItem[]
  active: string
  onChange: (id: string) => void
}

export const Tabs = ({ items, active, onChange }: TabsProps) => {
  return (
    <div className="flex bg-slate-800/50 rounded-lg p-1 border border-slate-700">
      {items.map((item) => (
        <button
          key={item.id}
          onClick={() => onChange(item.id)}
          className={
            "px-4 py-2 rounded-md text-sm font-medium transition-all " +
            (active === item.id
              ? "bg-slate-700 text-white shadow-sm"
              : "text-slate-400 hover:text-slate-200 hover:bg-slate-700/50")
          }
        >
          {item.icon && <span className="mr-2 w-4 h-4">{item.icon}</span>}
          {item.label}
        </button>
      ))}
    </div>
  )
}

// ============================================
// VideoPlayer
// ============================================
export interface VideoPlayerProps {
  src: string
  onTimeUpdate?: (time: number) => void
  onDurationChange?: (duration: number) => void
  currentTime?: number
  duration?: number
  isPlaying?: boolean
  onPlayPause?: () => void
  onSeek?: (time: number) => void
}

export const VideoPlayer = ({
  src,
  onTimeUpdate,
  onDurationChange,
  currentTime,
  duration,
  isPlaying,
  onPlayPause,
  onSeek,
}: VideoPlayerProps) => {
  const videoRef = React.useRef<HTMLVideoElement>(null)

  const handleTimeUpdate = () => {
    if (videoRef.current) {
      onTimeUpdate?.(videoRef.current.currentTime)
    }
  }

  const handleSeek = (e: React.ChangeEvent<HTMLInputElement>) => {
    const value = parseFloat(e.target.value)
    if (videoRef.current && duration) {
      videoRef.current.currentTime = (value / 100) * duration
      onSeek?.(videoRef.current.currentTime)
    }
  }

  return (
    <div className="bg-slate-900 rounded-xl overflow-hidden aspect-video relative group">
      <video
        ref={videoRef}
        className="w-full h-full object-cover"
        src={src}
        onTimeUpdate={handleTimeUpdate}
        onDurationChange={(e) => onDurationChange?.(e.target.duration)}
        controlsList="nodownload"
      />
      <div className="absolute inset-0 flex items-end bg-gradient-to-t from-slate-900/80 to-transparent p-4 opacity-0 group-hover:opacity-100 transition-opacity duration-300">
        <div className="flex items-center gap-4 w-full">
          <button
            onClick={onPlayPause}
            className="flex items-center gap-2 p-2 rounded-lg bg-black/60 hover:bg-black/80"
          >
            {isPlaying ? <Pause className="w-5 h-5 text-white" /> : <Play className="w-5 h-5 text-white" />}
            <span className="text-xs font-medium text-white">{isPlaying ? "Pause" : "Play"}</span>
          </button>
          <input
            type="range"
            min="0"
            max="100"
            value={currentTime && duration ? (currentTime / duration) * 100 : 0}
            onChange={handleSeek}
            className="flex-1 h-1 bg-slate-600 rounded-lg appearance-none cursor-pointer accent-purple-500"
          />
          <span className="text-xs text-slate-300 w-12 text-right">
            {currentTime ? formatTime(currentTime) : "0:00"}
          </span>
        </div>
      </div>
    </div>
  )
}

function formatTime(seconds: number): string {
  const min = Math.floor(seconds / 60)
  const sec = Math.floor(seconds % 60)
  return min + ":" + (sec < 10 ? "0" : "") + sec
}

// ============================================
// SectionTitle
// ============================================
export interface SectionTitleProps {
  title: string
  subtitle?: string
}

export const SectionTitle = ({ title, subtitle }: SectionTitleProps) => {
  return (
    <div className="flex flex-col gap-1 mb-6">
      <h2 className="text-2xl font-bold text-slate-50">{title}</h2>
      {subtitle && <p className="text-sm text-slate-400">{subtitle}</p>}
    </div>
  )
}

// ============================================
// StatusBadge
// ============================================
export interface StatusBadgeProps {
  status: string
}

export const StatusBadge = ({ status }: StatusBadgeProps) => {
  const styles: Record<string, string> = {
    pending: "bg-slate-900/50 text-slate-400 border border-slate-700",
    uploading: "bg-blue-900/20 text-blue-400 border border-blue-500/20 animate-pulse",
    transcribing: "bg-blue-900/20 text-blue-400 border border-blue-500/20 animate-pulse",
    analysing: "bg-blue-900/20 text-blue-400 border border-blue-500/20 animate-pulse",
    analyzing: "bg-blue-900/20 text-blue-400 border border-blue-500/20 animate-pulse",
    clipping: "bg-blue-900/20 text-blue-400 border border-blue-500/20 animate-pulse",
    exporting: "bg-blue-900/20 text-blue-400 border border-blue-500/20 animate-pulse",
    completed: "bg-emerald-900/20 text-emerald-400 border border-emerald-500/20",
    failed: "bg-red-900/20 text-red-400 border border-red-500/20",
    cancelled: "bg-slate-900 text-slate-500 border border-slate-700",
  }
  return (
    <span
      className={
        "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border capitalize " +
        (styles[status] || styles.secondary)
      }
    >
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  )
}

// ============================================
// Skeleton
// ============================================
export const Skeleton = ({ className = "h-4" }: { className?: string }) => {
  return <div className={className + " bg-slate-700 rounded animate-pulse"} />
}

export const SkeletonText = ({ lines = 3 }: { lines?: number }) => {
  return (
    <div className="flex flex-col gap-3">
      {Array.from({ length: lines }).map((_, i) => (
        <div
          key={i}
          className={"h-4 bg-slate-700 rounded " + (i === lines - 1 ? "w-2/3" : "w-full")}
        />
      ))}
    </div>
  )
}