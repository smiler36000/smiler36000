import React from "react"
import { Loader2 as Loader } from "lucide-react"

/** Join class names, skipping falsy values. */
export const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ")

// ============================================
// Button
// ============================================
export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "outline" | "ghost" | "danger" | "success" | "gradient"
  size?: "sm" | "md" | "lg"
  isLoading?: boolean
  leftIcon?: React.ReactNode
  rightIcon?: React.ReactNode
}

const BUTTON_VARIANTS: Record<string, string> = {
  primary:
    "bg-purple-600 text-white hover:bg-purple-500 shadow-[0_1px_0_0_rgba(255,255,255,0.18)_inset,0_6px_18px_-6px_rgba(108,80,255,0.7)]",
  gradient:
    "bg-brand-gradient text-white hover:brightness-110 shadow-[0_1px_0_0_rgba(255,255,255,0.25)_inset,0_10px_30px_-10px_rgba(108,80,255,0.9)]",
  secondary: "bg-white/[0.06] text-slate-100 hover:bg-white/[0.1] border border-white/[0.08]",
  outline: "bg-transparent border border-white/[0.12] text-slate-200 hover:border-purple-400/60 hover:text-white hover:bg-white/[0.03]",
  ghost: "bg-transparent text-slate-400 hover:bg-white/[0.06] hover:text-white",
  danger: "bg-red-600/90 text-white hover:bg-red-500",
  success: "bg-emerald-600 text-white hover:bg-emerald-500",
}
const BUTTON_SIZES: Record<string, string> = {
  sm: "h-8 px-3 text-xs gap-1.5 rounded-lg",
  md: "h-10 px-4 text-sm gap-2 rounded-xl",
  lg: "h-12 px-6 text-[15px] gap-2.5 rounded-xl",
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
  type = "button",
  ...props
}: ButtonProps) => (
  <button
    type={type}
    disabled={disabled || isLoading}
    className={cx(
      "inline-flex items-center justify-center font-medium whitespace-nowrap select-none transition-all duration-150 active:scale-[0.98]",
      "disabled:opacity-45 disabled:pointer-events-none",
      BUTTON_VARIANTS[variant],
      BUTTON_SIZES[size],
      className,
    )}
    {...props}
  >
    {isLoading ? <Loader className="w-4 h-4 animate-spin" /> : leftIcon && <span className="flex items-center">{leftIcon}</span>}
    {children}
    {!isLoading && rightIcon && <span className="flex items-center">{rightIcon}</span>}
  </button>
)

// ============================================
// Card
// ============================================
export interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  padded?: boolean
  hover?: boolean
  borderColor?: string
}

export const Card = ({ children, padded = true, hover = false, className = "", borderColor: _b, ...props }: CardProps) => (
  <div
    className={cx(
      "surface",
      padded && "p-5 sm:p-6",
      hover && "transition-all duration-200 hover:border-purple-400/30 hover:-translate-y-0.5",
      className,
    )}
    {...props}
  >
    {children}
  </div>
)

export const CardHeader = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <div className={cx("mb-5", className)}>{children}</div>
)

export const CardTitle = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <h3 className={cx("text-[15px] font-semibold text-slate-50 tracking-tight", className)}>{children}</h3>
)

export const CardDescription = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <p className={cx("text-[13px] text-slate-400 mt-1 leading-relaxed", className)}>{children}</p>
)

export const CardContent = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <div className={className}>{children}</div>
)

// ============================================
// Page header
// ============================================
export const PageHeader = ({
  title,
  subtitle,
  eyebrow,
  actions,
  className = "",
}: {
  title: React.ReactNode
  subtitle?: React.ReactNode
  eyebrow?: React.ReactNode
  actions?: React.ReactNode
  className?: string
}) => (
  <div className={cx("flex flex-col md:flex-row md:items-end justify-between gap-4 mb-7", className)}>
    <div className="min-w-0">
      {eyebrow && <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-purple-300/90 mb-2">{eyebrow}</p>}
      <h1 className="text-2xl sm:text-[28px] font-semibold text-slate-50 tracking-tight">{title}</h1>
      {subtitle && <p className="text-sm text-slate-400 mt-1.5 max-w-2xl">{subtitle}</p>}
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2 shrink-0">{actions}</div>}
  </div>
)

// ============================================
// Input / Select
// ============================================
export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string
  error?: string
  helper?: string
}

export const Input = ({ label, error, helper, className = "", ...props }: InputProps) => (
  <div className="mb-4">
    {label && <label className="label">{label}</label>}
    <input className={cx("field", error && "border-red-500/70", className)} {...props} />
    {error && <p className="text-xs text-red-400 mt-1">{error}</p>}
    {helper && <p className="text-xs text-slate-500 mt-1">{helper}</p>}
  </div>
)

export const Select = ({ className = "", children, ...props }: React.SelectHTMLAttributes<HTMLSelectElement>) => (
  <select className={cx("field cursor-pointer", className)} {...props}>
    {children}
  </select>
)

// ============================================
// Badge
// ============================================
export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: "default" | "success" | "warning" | "error" | "info" | "secondary" | "accent"
}

const BADGE: Record<string, string> = {
  default: "bg-white/[0.06] text-slate-300 border-white/[0.08]",
  secondary: "bg-white/[0.04] text-slate-400 border-white/[0.06]",
  success: "bg-emerald-500/10 text-emerald-300 border-emerald-400/20",
  warning: "bg-amber-500/10 text-amber-300 border-amber-400/20",
  error: "bg-red-500/10 text-red-300 border-red-400/20",
  info: "bg-sky-500/10 text-sky-300 border-sky-400/20",
  accent: "bg-purple-500/12 text-purple-200 border-purple-400/25",
}

export const Badge = ({ variant = "default", children, className = "", ...props }: BadgeProps) => (
  <span
    className={cx("inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-medium border", BADGE[variant], className)}
    {...props}
  >
    {children}
  </span>
)

// ============================================
// ProgressBar
// ============================================
export interface ProgressBarProps extends React.HTMLAttributes<HTMLDivElement> {
  value: number
  color?: string
  showLabel?: boolean
  label?: React.ReactNode
}

export const ProgressBar = ({ value, showLabel = true, label, className = "", color: _c, ...props }: ProgressBarProps) => {
  const v = Math.max(0, Math.min(100, value || 0))
  return (
    <div className={cx("flex flex-col gap-1.5", className)} {...props}>
      {showLabel && (
        <div className="flex items-baseline justify-between text-xs text-slate-400">
          <span>{label ?? "Progress"}</span>
          <span className="tabular-nums text-slate-300">{Math.round(v)}%</span>
        </div>
      )}
      <div className="w-full bg-white/[0.06] rounded-full h-2 overflow-hidden">
        <div className="h-full rounded-full bg-brand-gradient transition-[width] duration-500 ease-out" style={{ width: v + "%" }} />
      </div>
    </div>
  )
}

// ============================================
// StatCard
// ============================================
export interface StatCardProps {
  title: string
  value: string | number
  icon: React.ReactNode | React.ElementType
  color?: string
  trend?: string
  trendUp?: boolean
  hint?: React.ReactNode
}

const STAT_TONES: Record<string, string> = {
  "purple-500": "from-purple-500/25 to-purple-500/5 text-purple-200",
  "cyan-500": "from-cyan-400/25 to-cyan-400/5 text-cyan-200",
  "emerald-500": "from-emerald-400/25 to-emerald-400/5 text-emerald-200",
  "amber-500": "from-amber-400/25 to-amber-400/5 text-amber-200",
  "pink-500": "from-pink-400/25 to-pink-400/5 text-pink-200",
}

export const StatCard = ({ title, value, icon, color = "purple-500", trend, trendUp, hint }: StatCardProps) => {
  const iconNode = React.isValidElement(icon) ? icon : React.createElement(icon as React.ElementType, { className: "w-[18px] h-[18px]" })
  return (
    <div className="surface p-5 relative overflow-hidden">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[13px] text-slate-400">{title}</p>
          <p className="text-[28px] leading-tight font-semibold text-slate-50 mt-1 tabular-nums tracking-tight">{value}</p>
        </div>
        <div className={cx("w-10 h-10 rounded-xl bg-gradient-to-br border border-white/[0.06] flex items-center justify-center", STAT_TONES[color] ?? STAT_TONES["purple-500"])}>
          {iconNode}
        </div>
      </div>
      {trend && <p className={cx("mt-2 text-xs font-medium", trendUp ? "text-emerald-400" : "text-red-400")}>{trend}</p>}
      {hint && <p className="mt-2 text-xs text-slate-500">{hint}</p>}
    </div>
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

export const EmptyState = ({ icon, title, description, action }: EmptyStateProps) => (
  <div className="surface bg-grid px-6 py-12 text-center">
    <div className="w-14 h-14 rounded-2xl bg-purple-500/10 border border-purple-400/20 text-purple-200 mx-auto mb-4 flex items-center justify-center">
      {icon}
    </div>
    <h3 className="text-base font-semibold text-slate-50 mb-1.5">{title}</h3>
    <p className="text-sm text-slate-400 mb-6 max-w-md mx-auto">{description}</p>
    {action && <div className="flex justify-center">{action}</div>}
  </div>
)

// ============================================
// Spinner
// ============================================
export const Spinner = ({ className = "w-6 h-6" }: { className?: string }) => <Loader className={className + " animate-spin text-purple-400"} />

// ============================================
// Section headers
// ============================================
export interface SectionHeaderProps {
  title: string
  subtitle?: string
  action?: React.ReactNode
}

export const SectionHeader = ({ title, subtitle, action }: SectionHeaderProps) => (
  <div className="flex items-end justify-between gap-3 mb-4">
    <div>
      <h2 className="text-[15px] font-semibold text-slate-50">{title}</h2>
      {subtitle && <p className="text-[13px] text-slate-400 mt-0.5">{subtitle}</p>}
    </div>
    {action}
  </div>
)

export interface SectionTitleProps {
  title: string
  subtitle?: string
}

export const SectionTitle = ({ title, subtitle }: SectionTitleProps) => <SectionHeader title={title} subtitle={subtitle} />

// ============================================
// Timeline segment (legacy)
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

export const ClipSegment = ({ start, end, selected, onSelect, score }: ClipSegmentProps) => (
  <button
    onClick={onSelect}
    className={cx(
      "absolute top-2 bottom-2 rounded-sm border border-white/40 hover:border-white cursor-pointer transition-all bg-purple-500",
      selected ? "ring-2 ring-purple-400" : "opacity-80 hover:opacity-100",
    )}
    style={{ left: start * 100 + "%", width: Math.max(end - start, 5) + "%" }}
    title={start + "s - " + end + "s" + (score ? " (Score: " + score + ")" : "")}
  />
)

// ============================================
// Toggle
// ============================================
export interface ToggleProps {
  label?: string
  description?: string
  checked: boolean
  onChange: (checked: boolean) => void
  disabled?: boolean
  className?: string
}

export const Toggle = ({ label, description, checked, onChange, disabled, className = "" }: ToggleProps) => (
  <div className={cx("flex items-start gap-3.5 mb-3.5", disabled && "opacity-55", className)}>
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cx(
        "relative inline-flex shrink-0 mt-0.5 w-10 h-[22px] rounded-full transition-colors duration-200 border",
        checked ? "bg-purple-600 border-purple-400/40" : "bg-white/[0.08] border-white/[0.08]",
      )}
    >
      <span
        aria-hidden="true"
        className={cx(
          "pointer-events-none absolute top-[2px] left-[2px] block w-4 h-4 rounded-full bg-white shadow transition-transform duration-200",
          checked ? "translate-x-[18px]" : "translate-x-0",
        )}
      />
    </button>
    {(label || description) && (
      <div className="min-w-0">
        {label && (
          <button type="button" disabled={disabled} onClick={() => onChange(!checked)} className="text-sm font-medium text-slate-100 text-left">
            {label}
          </button>
        )}
        {description && <p className="text-xs text-slate-500 mt-0.5 leading-relaxed">{description}</p>}
      </div>
    )}
  </div>
)

// ============================================
// Tabs / Segmented control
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
  className?: string
  size?: "sm" | "md"
}

export const Tabs = ({ items, active, onChange, className = "", size = "md" }: TabsProps) => (
  <div className={cx("inline-flex p-1 gap-1 rounded-xl bg-white/[0.04] border border-white/[0.06]", className)} role="tablist">
    {items.map((item) => (
      <button
        key={item.id}
        type="button"
        role="tab"
        aria-selected={active === item.id}
        onClick={() => onChange(item.id)}
        className={cx(
          "inline-flex items-center gap-2 rounded-lg font-medium transition-all whitespace-nowrap",
          size === "sm" ? "px-2.5 py-1.5 text-xs" : "px-3.5 py-2 text-sm",
          active === item.id ? "bg-white/[0.1] text-white shadow-sm" : "text-slate-400 hover:text-slate-100 hover:bg-white/[0.04]",
        )}
      >
        {item.icon}
        {item.label}
      </button>
    ))}
  </div>
)

/** Generic segmented choice (e.g. aspect ratio, caption position). */
export function Segmented<T extends string | number>({
  value,
  options,
  onChange,
  disabled,
  className = "",
}: {
  value: T
  options: { value: T; label: React.ReactNode; title?: string }[]
  onChange: (v: T) => void
  disabled?: boolean
  className?: string
}) {
  return (
    <div className={cx("grid gap-1 p-1 rounded-xl bg-white/[0.04] border border-white/[0.06]", className)} style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))` }}>
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          title={o.title}
          disabled={disabled}
          onClick={() => onChange(o.value)}
          className={cx(
            "px-2 py-1.5 rounded-lg text-xs font-medium transition-all",
            value === o.value ? "bg-purple-600 text-white shadow" : "text-slate-400 hover:text-white hover:bg-white/[0.05]",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

// ============================================
// Score ring
// ============================================
export const ScoreRing = ({ score, size = 44 }: { score: number; size?: number }) => {
  const s = Math.max(0, Math.min(100, Math.round(score || 0)))
  const r = (size - 6) / 2
  const c = 2 * Math.PI * r
  const color = s >= 70 ? "#8168ff" : s >= 45 ? "#22d3ee" : "#646c7d"
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }} title={`Engagement score ${s}/100 (estimated)`}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} stroke="rgba(255,255,255,0.08)" strokeWidth="4" fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r} stroke={color} strokeWidth="4" fill="none" strokeLinecap="round" strokeDasharray={`${(s / 100) * c} ${c}`} />
      </svg>
      <span className="absolute inset-0 flex items-center justify-center text-[13px] font-semibold text-white tabular-nums">{s}</span>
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
  onPlayingChange?: (playing: boolean) => void
  className?: string
  controls?: boolean
  poster?: string
}

/** HTML5 player. Pass a ref to control playback. */
export const VideoPlayer = React.forwardRef<HTMLVideoElement, VideoPlayerProps>(
  ({ src, onTimeUpdate, onDurationChange, onPlayingChange, className = "aspect-video", controls = true, poster }, ref) => (
    <div className={cx("bg-black rounded-xl overflow-hidden relative ring-1 ring-white/[0.06]", className)}>
      <video
        ref={ref}
        className="w-full h-full object-contain"
        src={src}
        poster={poster}
        controls={controls}
        preload="metadata"
        onTimeUpdate={(e) => onTimeUpdate?.(e.currentTarget.currentTime)}
        onLoadedMetadata={(e) => onDurationChange?.(e.currentTarget.duration)}
        onPlay={() => onPlayingChange?.(true)}
        onPause={() => onPlayingChange?.(false)}
      />
    </div>
  ),
)
VideoPlayer.displayName = "VideoPlayer"

export function formatTime(seconds: number): string {
  const min = Math.floor(seconds / 60)
  const sec = Math.floor(seconds % 60)
  return min + ":" + (sec < 10 ? "0" : "") + sec
}

// ============================================
// StatusBadge
// ============================================
export interface StatusBadgeProps {
  status: string
}

const STATUS: Record<string, { cls: string; dot: string; label?: string; pulse?: boolean }> = {
  pending: { cls: "text-slate-300 bg-white/[0.05] border-white/[0.08]", dot: "bg-slate-400", label: "Suggested" },
  uploading: { cls: "text-sky-300 bg-sky-500/10 border-sky-400/20", dot: "bg-sky-400", pulse: true },
  transcribing: { cls: "text-sky-300 bg-sky-500/10 border-sky-400/20", dot: "bg-sky-400", pulse: true },
  analysing: { cls: "text-sky-300 bg-sky-500/10 border-sky-400/20", dot: "bg-sky-400", pulse: true },
  analyzing: { cls: "text-sky-300 bg-sky-500/10 border-sky-400/20", dot: "bg-sky-400", pulse: true },
  processing: { cls: "text-sky-300 bg-sky-500/10 border-sky-400/20", dot: "bg-sky-400", pulse: true },
  exporting: { cls: "text-sky-300 bg-sky-500/10 border-sky-400/20", dot: "bg-sky-400", pulse: true },
  queued: { cls: "text-slate-300 bg-white/[0.05] border-white/[0.08]", dot: "bg-slate-400", pulse: true },
  uploaded: { cls: "text-slate-300 bg-white/[0.05] border-white/[0.08]", dot: "bg-slate-400", label: "Not analysed" },
  completed: { cls: "text-emerald-300 bg-emerald-500/10 border-emerald-400/20", dot: "bg-emerald-400" },
  ready: { cls: "text-emerald-300 bg-emerald-500/10 border-emerald-400/20", dot: "bg-emerald-400" },
  approved: { cls: "text-emerald-300 bg-emerald-500/10 border-emerald-400/20", dot: "bg-emerald-400" },
  exported: { cls: "text-purple-200 bg-purple-500/12 border-purple-400/25", dot: "bg-purple-400" },
  failed: { cls: "text-red-300 bg-red-500/10 border-red-400/20", dot: "bg-red-400" },
  rejected: { cls: "text-red-300 bg-red-500/10 border-red-400/20", dot: "bg-red-400" },
  cancelled: { cls: "text-slate-400 bg-white/[0.04] border-white/[0.06]", dot: "bg-slate-500" },
  not_started: { cls: "text-slate-400 bg-white/[0.04] border-white/[0.06]", dot: "bg-slate-500", label: "Not started" },
}

export const StatusBadge = ({ status }: StatusBadgeProps) => {
  const s = STATUS[status] ?? STATUS.pending
  const label = s.label ?? (status.charAt(0).toUpperCase() + status.slice(1)).replace("_", " ")
  return (
    <span className={cx("inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[11px] font-medium border", s.cls)}>
      <span className={cx("w-1.5 h-1.5 rounded-full", s.dot, s.pulse && "animate-pulse")} />
      {label}
    </span>
  )
}

// ============================================
// Skeleton
// ============================================
export const Skeleton = ({ className = "h-4" }: { className?: string }) => <div className={cx("shimmer rounded-lg", className)} />

export const SkeletonText = ({ lines = 3 }: { lines?: number }) => (
  <div className="flex flex-col gap-3">
    {Array.from({ length: lines }).map((_, i) => (
      <div key={i} className={cx("h-4 shimmer rounded-md", i === lines - 1 ? "w-2/3" : "w-full")} />
    ))}
  </div>
)
