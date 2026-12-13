// Typed client for the ClipPilot AI backend (proxied by Vite: /api -> :8000)

export type AspectRatio = "9:16" | "1:1" | "16:9"
export type Quality = "low" | "medium" | "high"
export type ClipStatus = "pending" | "approved" | "rejected" | "exported"

export interface JobStatus {
  job_id: number
  project_id: number
  status: "pending" | "transcribing" | "analysing" | "completed" | "failed" | "cancelled"
  progress: number
  message: string | null
}

export interface VideoInfo {
  id: number
  filename: string
  duration: number
  file_size: number
  mime_type: string | null
}

export interface Project {
  id: number
  name: string
  description: string | null
  status: string
  created_at: string
  updated_at: string
  video_count: number
  clip_count: number
  total_duration: number
  latest_job: Pick<JobStatus, "job_id" | "status" | "progress" | "message"> | null
  source: ProjectSource | null
  /** first video's id, for thumbnails */
  cover_video_id?: number | null
  videos?: VideoInfo[]
  video?: VideoInfo | null
}

export interface ProjectSource {
  type: string
  url: string
  video_id: string | null
  title: string | null
}

export interface Clip {
  id: number
  project_id: number
  video_id: number
  start_time: number
  end_time: number
  duration: number
  title: string | null
  score: number
  status: ClipStatus
  export_path: string | null
  user_edited: boolean
  created_at: string
  text: string
  breakdown?: Record<string, number> | null
  /** Plain-language reasons the clip was suggested (detection v2) */
  reasons?: string[]
  /** speakers in the clip (only when speaker detection ran) */
  speakers?: number | null
  /** keyword-based categories: funny, educational, emotional, storytelling */
  categories?: string[]
  warning?: string
}

export interface ExportStatus {
  export_id: number
  clip_id: number
  status: "pending" | "processing" | "completed" | "failed" | "cancelled" | "not_started"
  progress: number
  export_path: string | null
  message: string | null
  completed_at?: string | null
}

export interface ExportFile extends ExportStatus {
  aspect_ratio: AspectRatio | null
  file_name: string
  file_exists: boolean
  file_size: number | null
  clip_title: string | null
  project_id: number | null
}

export interface YouTubeVideoInfo {
  video_id: string | null
  title: string | null
  channel: string | null
  channel_url: string | null
  duration: number
  thumbnail: string | null
  licence: string
  reuse_licence: boolean
  availability: string | null
  estimated_bytes: number | null
  max_height: number
  retrievable: boolean
  blockers: string[]
}

export interface YouTubeValidation {
  valid: boolean
  error?: string | null
  video_id?: string
  canonical_url?: string
  is_short?: boolean
  playlist_ignored?: boolean
  metadata?: { title?: string | null; author_name?: string | null; thumbnail_url?: string | null } | null
  /** Public details read by yt-dlp (no media downloaded). */
  video?: YouTubeVideoInfo | null
  /** True when the video can be retrieved (public/unlisted, no DRM/login/live). */
  retrievable?: boolean
  /** Always false here: only an import that passed FFprobe means retrieved. */
  content_retrieved?: boolean
  message?: string | null
}

export interface ClipSource {
  mode: "full" | "audio_first"
  url: string
  offset: number
  start: number
  end: number
}

export type ImportStatus = "pending" | "downloading" | "checking" | "completed" | "failed" | "cancelled"

export interface UrlImportJob {
  import_id: number
  url: string
  provider: string | null
  status: ImportStatus
  progress: number
  bytes_done: number
  bytes_total: number | null
  file_name: string | null
  message: string | null
  project_id: number | null
  auto_analyze: boolean
  length_preset: string | null
  created_at: string
  completed_at: string | null
}

export interface AnalysisPreviewVideo {
  id: number
  filename: string
  duration: number
  file_size: number
  width: number | null
  height: number | null
  video_codec: string | null
  audio_codec: string | null
  has_audio: boolean
  file_ok: boolean
  browser_playable_likely: boolean
  stream_url: string
  thumbnail_url: string
}

export interface AnalysisEstimate {
  seconds: number
  low: number
  high: number
  basis: "history" | "measured_default" | "rough_default" | "transcript_reused"
  history_samples: number
  rate_per_video_second: number
  transcript_reusable: boolean
  model: string
  model_downloaded: boolean
  model_download_mb: number | null
}

export type LengthPreset = "short" | "medium" | "long"

export interface AnalysisPreview {
  project_id: number
  title: string
  project_name: string
  source: { url: string; title: string | null } | null
  total_duration: number
  videos: AnalysisPreviewVideo[]
  can_analyse: boolean
  already_running_job: number | null
  estimate: AnalysisEstimate
  queue_ahead: { analyses: number; exports: number }
  existing_clips: { total: number; replaceable: number; kept: number }
  length_presets: Record<LengthPreset, string>
  settings: { min_clip_duration: number; max_clip_duration: number; max_clips: number }
  speakers: { available: boolean; default_on: boolean; done: boolean; found: number[]; extra_seconds: number }
}

export interface ClipSpeakers {
  available: boolean
  detected: boolean
  count: number
  video_speakers: number | null
  shares: Record<string, number>
  /** times relative to the clip start */
  turns: { start: number; end: number; speaker: number }[]
}

/** Speaker 1 uses the caption text colour; these match the backend's SPEAKER_COLORS. */
export const SPEAKER_COLORS = ["#E2E8F0", "#5CE1E6", "#FF9AD5", "#A3E36B", "#FFB25C", "#B9A6FF"]
export const speakerColor = (s: number) => (s === 0 ? SPEAKER_COLORS[0] : SPEAKER_COLORS[1 + ((s - 1) % 5)])

export interface HistoryItem {
  kind: "analysis" | "export"
  id: number
  project_id: number | null
  project_name: string
  status: string
  message: string | null
  created_at: string
  completed_at: string | null
  took_seconds: number | null
  // analysis
  whisper_model?: string | null
  transcript_reused?: boolean
  video_seconds?: number | null
  // export
  clip_id?: number
  clip_title?: string | null
  aspect_ratio?: string | null
  file_exists?: boolean
}

export interface StorageInfo {
  folders: Record<string, { path: string; bytes: number; files: number }>
  drive: { path: string; free_bytes: number; total_bytes: number }
}

export type CaptionStyle = "clean" | "highlight" | "pop" | "boxed" | "bold" | "minimal" | "karaoke" | "podcast"

export interface CaptionOptions {
  style: CaptionStyle
  position: "bottom" | "middle" | "top"
  size: "small" | "medium" | "large"
  uppercase: boolean
  highlight_keywords: boolean
  words_per_line: number | null
  text_color: string
  accent_color: string
  speaker_colors?: boolean
  /** a font shipped with Windows; null = the style's own font */
  font?: string | null
  /** semi-transparent box behind the text (any style) */
  box_background?: boolean
  /** outline thickness; auto = the style's own */
  outline?: "auto" | "none" | "thin" | "thick"
}

export interface CaptionWord {
  word: string
  start: number
  end: number
}

export interface ClipMetadata {
  titles: string[]
  description: string
  hashtags: string[]
  keywords?: string[]
  method: "offline" | "ai"
  generated_at?: string
  edited?: boolean
  ai_status?: "queued" | "running" | "done" | "failed"
  ai_error?: string
  ai_timing?: { load_seconds: number; total_seconds: number }
}

export interface ClipMetadataResponse {
  clip_id: number
  title: string | null
  metadata: ClipMetadata | null
  ai_available: boolean
}

export interface ClipCaptions {
  clip_id: number
  edited: boolean
  words: CaptionWord[]
  options: CaptionOptions
  styles: Record<CaptionStyle, string>
}

export interface TightenOptions {
  remove_pauses: boolean
  max_pause: number
  remove_fillers: boolean
}

export interface TightenStats {
  original_seconds: number
  final_seconds: number
  removed_seconds: number
  removed_pauses: number
  removed_fillers: number
  kept_noisy_gaps: number
  audio_checked: boolean
}

export type ReframeMode = "auto" | "center" | "follow" | "split" | "manual"

export interface ReframeInfo {
  requested: ReframeMode
  used: "center" | "follow" | "split"
  aspect: AspectRatio
  note?: string
  frames_analysed?: number
  face_share?: number
  two_person_share?: number
  scene_cuts?: number[]
  analysis_seconds: number
  sheet_url: string
}

export interface Settings {
  whisper_model: "tiny" | "base" | "small"
  min_clip_duration: number
  target_clip_duration: number
  max_clip_duration: number
  max_clips: number
  aspect_ratio: AspectRatio
  burn_subtitles: boolean
  video_quality: Quality
  caption_style: CaptionStyle
  caption_position: CaptionOptions["position"]
  caption_size: CaptionOptions["size"]
  caption_uppercase: boolean
  caption_keywords: boolean
  reframe_mode: ReframeMode
  remove_pauses: boolean
  max_pause: number
  remove_fillers: boolean
  normalize_audio: boolean
  export_resolution: Resolution
  export_fps: 30 | 60
  brand_kit_id: string | null
  detect_speakers: boolean
  caption_styles?: Record<CaptionStyle, string>
  caption_fonts?: string[]
  info?: Record<string, string>
  read_only?: boolean      // server mode, not an administrator
  personal?: boolean       // server mode: these are your own settings
  server_fields?: string[]  // ...except these, which apply to the whole server
  can_edit_server?: boolean
}

export type Resolution = "1080" | "720"
export type LogoPosition = "top-left" | "top-right" | "bottom-left" | "bottom-right"

export interface BrandBumper {
  file: string
  duration: number
  has_audio: boolean
  width: number
  height: number
}

export interface BrandKit {
  id: string
  name: string
  logo: { file: string; width: number; height: number } | null
  logo_position: LogoPosition
  logo_size: number
  logo_opacity: number
  logo_margin: number
  use_caption_colors: boolean
  text_color: string
  accent_color: string
  intro: BrandBumper | null
  outro: BrandBumper | null
}

export interface BrandKits {
  kits: BrandKit[]
  default_kit_id: string | null
  max_bumper_seconds: number
}

/** Options shared by single and batch exports. */
export interface ExportOptions {
  aspect_ratio?: AspectRatio
  burn_subtitles?: boolean
  video_quality?: Quality
  captions?: Partial<CaptionOptions>
  reframe?: ReframeMode
  tighten?: TightenOptions
  normalize_audio?: boolean
  resolution?: Resolution
  fps?: 30 | 60
  /** "" = no branding for this export; omitted = the default kit */
  brand_kit_id?: string
}

export interface BatchExportItem extends ExportStatus {
  clip_title: string | null
}

export interface UrlCheck {
  ok: boolean
  valid: boolean
  error?: string | null
  message?: string | null
  url?: string
  host?: string
  provider?: string
  provider_name?: string
  method?: string
  retrievable?: boolean
  youtube?: { valid: boolean; video_id?: string; canonical_url?: string; video?: YouTubeVideoInfo }
}

export interface UploadResult {
  id: number
  filename: string
  file_size: number
  duration: number
  project_id: number
  project_name: string
  has_audio: boolean
  source_url: string | null
}

// ---------------------------------------------------------------- where the API is
// Same server by default ("/api/..."). When the pages are hosted somewhere
// else (e.g. Cloudflare Pages), build with VITE_API_BASE=https://api.example.com
export const API_BASE = ((import.meta.env.VITE_API_BASE as string | undefined) || "").replace(/\/+$/, "")
/** Full address of an API path (also used for <video>, <img> and download links). */
export const apiUrl = (path: string): string => (API_BASE && path.startsWith("/api/") ? API_BASE + path : path)
const CREDENTIALS: RequestCredentials = API_BASE ? "include" : "same-origin"

/** Links the server sends back ("/api/exports/3/download") point at the API too. */
function withApiBase<T>(data: T): T {
  if (!API_BASE || data == null) return data
  if (typeof data === "string") return apiUrl(data) as unknown as T
  if (Array.isArray(data)) return data.map(withApiBase) as unknown as T
  if (typeof data === "object") {
    const out: any = {}
    for (const [k, v] of Object.entries(data as any)) out[k] = withApiBase(v)
    return out
  }
  return data
}

// ---------------------------------------------------------------- accounts
export interface AuthUser { id: number; username: string; role: "admin" | "user" }
export interface AuthStatus { auth_enabled: boolean; user: AuthUser | null; min_password: number }
export interface AccountRow {
  id: number; username: string; role: "admin" | "user"; disabled: boolean; has_password: boolean
  active_sessions: number; created_at: string | null; last_login_at: string | null
}
export interface InviteRow {
  id: number; hint: string; note: string | null; status: "open" | "used" | "revoked" | "expired"
  created_at: string | null; expires_at: string | null; used_by: string | null; used_at: string | null
}

// ---------------------------------------------------------------- usage & queue (server mode)
export interface QueueJob { kind: string; item_id: number; state: "running" | "waiting"; position: number; eta_seconds: number }
export interface Usage {
  limits_enabled: boolean
  storage_used: number; storage_quota: number | null
  processing_minutes_today: number; processing_minutes_limit: number | null; resets_at: string
  jobs: QueueJob[]; jobs_active: number; max_queued_jobs: number | null
  max_upload_bytes: number; max_video_minutes: number | null; whisper_models: string[] | null; heavy_workers: number
}
export interface ZipSpec { clip_ids?: number[]; project_id?: number; completed?: boolean; videos_only?: boolean; package_id?: number }
export interface ZipJobInfo {
  id: number; label: string; status: "pending" | "processing" | "completed" | "failed" | "cancelled" | "expired"
  progress: number; message: string | null; size: number | null; download_url: string | null
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(apiUrl(path), { credentials: CREDENTIALS, ...init })
  } catch {
    window.dispatchEvent(new Event("clippilot:offline"))
    throw new ApiError(0, "Cannot reach the ClipPilot backend. Is it running on port 8000?")
  }
  const text = await res.text()
  let data: any = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    /* non-JSON body */
  }
  if (!res.ok) {
    // The server is down or restarting: show the "can't reach the server" banner
    if (res.status === 502 || res.status === 503 || res.status === 504) window.dispatchEvent(new Event("clippilot:offline"))
    // Server mode: the session ended (signed out elsewhere, expired, disabled)
    if (res.status === 401 && !path.startsWith("/api/auth/")) window.dispatchEvent(new Event("clippilot:signed-out"))
    const detail = data?.detail
    const msg = typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map((d: any) => d.msg).join("; ") : `Request failed (${res.status})`
    throw new ApiError(res.status, res.status === 502 || res.status === 504 ? "Cannot reach the ClipPilot backend. Is it running on port 8000?" : msg)
  }
  return withApiBase(data) as T
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
})

// ---------------------------------------------------------------- Creator Studio

export type ThumbStyle = "bold" | "clean" | "educational" | "podcast" | "entertainment" | "reaction"
export type PackagePreset = "shorts" | "standard" | "square"

export interface StudioOptions {
  thumbnail_styles: Record<ThumbStyle, string>
  thumbnail_fonts: string[]
  thumbnail_size: [number, number]
  presets: Record<PackagePreset, { label: string; aspect: AspectRatio; size: [number, number] }>
  caption_styles: Record<string, string>
  framing_modes: ReframeMode[]
  publishing: { available: boolean; note: string }
}

export interface StudioAnalysis {
  analysis: {
    main_topic: string
    key_message: string
    best_hook: string
    keywords: string[]
    categories: string[]
    suggested_audience: string[]
    note: string
  }
  titles_shorts: string[]
  titles_long: string[]
  thumbnail_texts: string[]
  description: string
  tags: string[]
  hashtags: string[]
  search_phrases: string[]
  generated_at: string
}

export interface StudioSelection {
  title_shorts?: string
  title_long?: string
  description?: string
  tags?: string[]
  hashtags?: string[]
  thumbnail_text?: string
  edited_at?: string
}

export interface YouTubePackage {
  id: number
  clip_id: number
  status: "pending" | "processing" | "completed" | "failed" | "cancelled"
  progress: number
  message: string | null
  preset: PackagePreset
  folder: string | null
  files: Record<string, number>
  folder_exists: boolean
  created_at: string | null
  completed_at: string | null
}

export interface StudioState {
  clip: { id: number; project_id: number; title: string | null; start: number; end: number; duration: number; score: number }
  studio: { generated?: StudioAnalysis; selected?: StudioSelection }
  thumbnail_spec: ThumbSpec | null
  reframe_x: number | null
  source: { url?: string; title?: string | null; type?: string | null }
  latest_package: YouTubePackage | null
}

export interface ThumbLayer {
  type: "text" | "rect" | "ellipse" | "arrow" | "image"
  [key: string]: any
}

export interface ThumbSpec {
  version: number
  style: ThumbStyle
  format: "jpg" | "png"
  background: {
    type: "frame" | "upload"
    frame: string | null
    time: number | null
    upload: string | null
    zoom: number
    focus_x: number
    focus_y: number
    brightness: number
    contrast: number
    saturation: number
  }
  overlay: { type: string; strength: number; color: string }
  border: { width: number; color: string }
  layers: ThumbLayer[]
}

export interface StudioFrame {
  time: number
  rel_time: number
  file: string
  url: string
  score: number
  sharpness: number
  brightness: number
  faces: { x: number; y: number; w: number; h: number }[]
  best?: boolean
}

export interface FramingInfo {
  src: [number, number]
  reframe_x: number | null
  crop_fraction: Record<PackagePreset, number>
  frame_url: string
}

export interface PackageOptions {
  preset: PackagePreset
  burn_captions?: boolean
  captions?: Partial<CaptionOptions>
  reframe?: ReframeMode
  normalize_audio?: boolean
  quality?: Quality
  thumbnail_style?: ThumbStyle
}

/** Render a thumbnail spec; returns an object URL + readability warnings. */
async function thumbRequest(path: string, body: unknown): Promise<{ blob: Blob; warnings: string[]; savedTo: string | null }> {
  let res: Response
  try {
    res = await fetch(apiUrl(path), { credentials: CREDENTIALS, ...json("POST", body) })
  } catch {
    throw new ApiError(0, "Cannot reach the ClipPilot backend. Is it running on port 8000?")
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      const d = await res.json()
      if (typeof d.detail === "string") msg = d.detail
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg)
  }
  let warnings: string[] = []
  try {
    warnings = JSON.parse(res.headers.get("X-Thumbnail-Warnings") || "[]")
  } catch {
    /* ignore */
  }
  return { blob: await res.blob(), warnings, savedTo: res.headers.get("X-Saved-To") }
}

// ---------------------------------------------------------------- AI Editing Assistant

export type ProcessingMode = "fast" | "balanced" | "high"

export interface AssistantAction {
  action: string
  status: "done" | "queued" | "failed" | "info" | "needs_input"
  summary: string
  clips: number[]
  refs: { exports?: number[]; tasks?: number[]; jobs?: number[]; packages?: number[]; imports?: number[]; group?: string }
}

export interface AssistantMessage {
  id: number
  role: "user" | "assistant"
  text: string
  actions: AssistantAction[]
  created_at: string | null
}

export interface AssistantSession {
  id: number
  project_id: number | null
  project_title: string | null
  mode: ProcessingMode
  active_clip_id: number | null
  pending: { type: string; title?: string } | null
  music: { upload: string; name: string; duration: number | null } | null
  import_id: number | null
  messages?: AssistantMessage[]
}

export interface AssistantClipExport {
  export_id: number
  status: string
  progress: number
  message: string | null
  file_ok: boolean
  file_name: string | null
  size: number | null
  render_seconds: number | null
  url: string | null
}

export interface AssistantClip {
  id: number
  rank: number
  title: string | null
  start: number
  end: number
  duration: number
  score: number
  status: string
  video_id: number
  plan: Record<string, any>
  plan_text: string
  captions: Partial<CaptionOptions>
  reframe_x: number | null
  export: AssistantClipExport | null
  thumbnail_url: string | null
  preview_thumb: string
}

export interface ProcessingTimings {
  stages?: Record<string, number>
  total_seconds?: number
  peak_memory_mb?: number | null
  start_memory_mb?: number | null
  peak_temp_mb?: number
  memory_note?: string
  processing_mode?: string
  beam_size?: number
  whisper_model?: string
  requested_clips?: number
  found_clips?: number
  transcript_reused?: boolean
  selection_notes?: string[]
}

export interface AssistantActivity {
  project_id: number | null
  project_title?: string | null
  mode: ProcessingMode
  videos?: { id: number; duration: number; stream_url: string }[]
  clips: AssistantClip[]
  jobs: { id: number; status: string; progress: number; message: string | null; timings: ProcessingTimings | null; options: Record<string, any> | null }[]
  tasks: { id: number; kind: string; status: string; progress: number; message: string | null; result: any }[]
  packages: { id: number; clip_id: number; status: string; progress: number; message: string | null }[]
  import: { id: number; status: string; progress: number; message: string | null; project_id: number | null } | null
}

export interface AssistantHistoryItem {
  group_id: string
  label: string
  clips: number[]
  undone: boolean
  created_at: string | null
}

export interface AssistantCapabilities {
  interpreter: string
  modes: Record<ProcessingMode, { label: string; note: string }>
  presets: Record<string, string>
  help: string
  examples: string[]
  not_available: string[]
}

// ---------------------------------------------------------------- Export gallery

export type GalleryStatus = "all" | "completed" | "processing" | "failed" | "ready"

export interface GalleryClip {
  id: number
  project_id: number
  status: Exclude<GalleryStatus, "all">
  review_status: string
  start: number
  end: number
  duration: number
  score: number
  created_at: string | null
  title: string
  description: string
  hashtags: string[]
  hashtag_source: "creator_studio" | "clip_metadata" | null
  youtube_title: string | null
  thumbnail_url: string | null
  frame_url: string
  files: { export_id: number; file_name: string; file_exists: boolean; size: number | null; url: string | null; created_at: string | null }[]
  latest_export: { export_id: number; status: string; progress: number; message: string | null } | null
  package: { id: number; zip_url: string } | null
  package_active: boolean
}

export interface GalleryProject {
  id: number
  name: string
  title: string
  status: string
  source_url: string | null
  created_at: string | null
  video_thumbnail_url: string | null
  analysis: { status: string; progress: number; message: string | null } | null
  clip_total: number
  clips: GalleryClip[]
}

export interface GalleryResponse {
  total_projects: number
  all_projects: number
  counts: Record<GalleryStatus, number>
  projects: GalleryProject[]
}

export const errorMessage = (err: unknown) => (err instanceof Error ? err.message : String(err))

export const api = {
  health: () => request<{ status: string }>("/api/health"),
  authStatus: () => request<AuthStatus>("/api/auth/status"),
  usage: () => request<Usage>("/api/auth/usage"),
  createZipJob: (spec: ZipSpec) => request<ZipJobInfo>("/api/gallery/zip-jobs", json("POST", spec)),
  zipJob: (id: number) => request<ZipJobInfo>(`/api/gallery/zip-jobs/${id}`),
  login: (username: string, password: string) =>
    request<{ user: AuthUser }>("/api/auth/login", json("POST", { username, password })),
  register: (invite_code: string, username: string, password: string) =>
    request<{ user: AuthUser }>("/api/auth/register", json("POST", { invite_code, username, password })),
  logout: () => request<{ signed_out: boolean }>("/api/auth/logout", { method: "POST" }),
  changePassword: (current_password: string, new_password: string) =>
    request<{ changed: boolean }>("/api/auth/password", json("POST", { current_password, new_password })),
  listUsers: () => request<AccountRow[]>("/api/auth/users"),
  setUserDisabled: (id: number, disabled: boolean) =>
    request<AccountRow>(`/api/auth/users/${id}`, json("PATCH", { disabled })),
  listInvites: () => request<InviteRow[]>("/api/auth/invites"),
  createInvite: (note: string, days: number) =>
    request<{ code: string; invite: InviteRow }>("/api/auth/invites", json("POST", { note, days })),
  revokeInvite: (id: number) => request<{ revoked: boolean }>(`/api/auth/invites/${id}`, { method: "DELETE" }),

  listProjects: () => request<Project[]>("/api/projects"),
  getProject: (id: number) => request<Project>(`/api/projects/${id}`),
  updateProject: (id: number, changes: { name?: string; source_url?: string | null; source_title?: string | null }) =>
    request<Project>(`/api/projects/${id}`, json("PATCH", changes)),
  deleteProject: (id: number) => request<{ message: string }>(`/api/projects/${id}`, { method: "DELETE" }),

  /** Upload with progress (fetch can't report upload progress). */
  upload: (
    file: File,
    projectId: number | null,
    onProgress?: (pct: number) => void,
    source?: { url: string; title?: string | null },
    ownerConfirmed = false,
  ) =>
    new Promise<UploadResult>((resolve, reject) => {
      const form = new FormData()
      if (source?.url) form.append("source_url", source.url)
      if (source?.title) form.append("source_title", source.title)
      if (source?.url) form.append("owner_confirmed", ownerConfirmed ? "true" : "false")
      if (projectId) form.append("project_id", String(projectId))
      form.append("file", file)
      const xhr = new XMLHttpRequest()
      xhr.open("POST", apiUrl("/api/upload"))
      xhr.withCredentials = !!API_BASE
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(Math.round((e.loaded / e.total) * 100))
      xhr.onload = () => {
        let data: any = null
        try {
          data = JSON.parse(xhr.responseText)
        } catch {
          /* ignore */
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data)
        else reject(new ApiError(xhr.status, data?.detail || `Upload failed (${xhr.status})`))
      }
      xhr.onerror = () => reject(new ApiError(0, "Upload failed: cannot reach the backend"))
      xhr.send(form)
    }),

  /** What the "Ready to analyse" screen shows. Starts nothing. */
  analysisPreview: (projectId: number, retranscribe = false) =>
    request<AnalysisPreview>(`/api/process/preview/${projectId}${retranscribe ? "?retranscribe=true" : ""}`),
  /** Only called when the user presses "Start AI Analysis". */
  startProcessing: (
    projectId: number,
    opts: {
      retranscribe?: boolean; length_preset?: LengthPreset | null; detect_speakers?: boolean; num_speakers?: number | null
      clip_count?: number | null; keep_existing?: boolean; processing_mode?: ProcessingMode | null
    } = {},
  ) =>
    request<JobStatus>(
      `/api/process/${projectId}`,
      json("POST", {
        retranscribe: !!opts.retranscribe,
        length_preset: opts.length_preset ?? null,
        detect_speakers: opts.detect_speakers ?? null,
        num_speakers: opts.num_speakers ?? null,
        clip_count: opts.clip_count ?? null,
        keep_existing: !!opts.keep_existing,
        processing_mode: opts.processing_mode ?? null,
      }),
    ),
  jobStatus: (jobId: number) => request<JobStatus>(`/api/process/${jobId}/status`),
  cancelJob: (jobId: number) => request<{ message: string }>(`/api/process/${jobId}/cancel`, { method: "POST" }),

  listClips: (params: { project_id?: number; status?: ClipStatus } = {}) => {
    const q = new URLSearchParams()
    if (params.project_id != null) q.set("project_id", String(params.project_id))
    if (params.status) q.set("status", params.status)
    return request<Clip[]>(`/api/clips${q.toString() ? "?" + q : ""}`)
  },
  getClip: (id: number) => request<Clip>(`/api/clips/${id}`),
  /** Playable media for a clip: the whole video, or (audio-first videos) the
   *  clip's fetched section. Player time + offset = source time. */
  clipSource: (id: number) => request<ClipSource>(`/api/clips/${id}/source`),
  updateClip: (id: number, changes: Partial<Pick<Clip, "title" | "start_time" | "end_time" | "status">>) =>
    request<Clip>(`/api/clips/${id}`, json("PUT", changes)),
  deleteClip: (id: number) => request<{ message: string }>(`/api/clips/${id}`, { method: "DELETE" }),

  getClipMetadata: (clipId: number) => request<ClipMetadataResponse>(`/api/clips/${clipId}/metadata`),
  generateClipMetadata: (clipId: number, method: "offline" | "ai") =>
    request<ClipMetadataResponse | { clip_id: number; queued: true; job: unknown }>(`/api/clips/${clipId}/metadata`, json("POST", { method })),
  saveClipMetadata: (clipId: number, changes: { description?: string; hashtags?: string[] }) =>
    request<ClipMetadataResponse>(`/api/clips/${clipId}/metadata`, json("PUT", changes)),

  getCaptions: (clipId: number) => request<ClipCaptions>(`/api/clips/${clipId}/captions`),
  saveCaptionWords: (clipId: number, words: CaptionWord[]) => request<ClipCaptions>(`/api/clips/${clipId}/captions`, json("PUT", { words })),
  resetCaptionWords: (clipId: number) => request<ClipCaptions>(`/api/clips/${clipId}/captions`, { method: "DELETE" }),
  saveCaptionSettings: (clipId: number, options: Partial<CaptionOptions>) =>
    request<{ options: CaptionOptions }>(`/api/clips/${clipId}/caption-settings`, json("PUT", options)),
  /** Renders a real short preview (a few seconds) with these caption options. */
  captionPreview: (clipId: number, options: Partial<CaptionOptions>, aspect_ratio: AspectRatio, reframe?: ReframeMode) =>
    request<{ url: string; render_seconds: number; has_captions: boolean }>(
      `/api/clips/${clipId}/caption-preview`,
      json("POST", { options, aspect_ratio, reframe }),
    ),
  /** How much pause/filler removal would shorten the clip (nothing is rendered). */
  tightenPreview: (clipId: number, o: TightenOptions) =>
    request<TightenStats>(
      `/api/clips/${clipId}/tighten-preview?remove_pauses=${o.remove_pauses}&max_pause=${o.max_pause}&remove_fillers=${o.remove_fillers}`,
    ),
  /** Analyses faces/scenes (cached per clip) and returns the planned framing. */
  reframeInfo: (clipId: number, aspect: AspectRatio, mode: ReframeMode) =>
    request<ReframeInfo>(`/api/clips/${clipId}/reframe?aspect=${encodeURIComponent(aspect)}&mode=${mode}`),
  clipSpeakers: (clipId: number) => request<ClipSpeakers>(`/api/clips/${clipId}/speakers`),
  captionFileUrl: (clipId: number, fmt: "srt" | "vtt") => apiUrl(`/api/clips/${clipId}/captions.${fmt}`),

  startExport: (clipId: number, opts: ExportOptions = {}) =>
    request<ExportStatus>(`/api/exports/${clipId}/export`, json("POST", opts)),
  /** Queue every approved clip of a project (or the given clips) with one set of options. */
  batchExport: (projectId: number, opts: ExportOptions, clipIds?: number[]) =>
    request<{ queued: BatchExportItem[]; skipped: { clip_id: number; clip_title: string | null; reason: string }[] }>(
      "/api/exports/batch",
      json("POST", { ...opts, project_id: projectId, clip_ids: clipIds }),
    ),
  batchStatus: (ids: number[]) => request<BatchExportItem[]>(`/api/exports/batch-status?ids=${ids.join(",")}`),
  batchCancel: (ids: number[]) => request<{ cancelled: number[] }>("/api/exports/batch-cancel", json("POST", { ids })),

  // Brand kits (stored on D: in ClipPilotData/brand)
  brandKits: () => request<BrandKits>("/api/brand"),
  createBrandKit: (name: string) => request<BrandKit>("/api/brand", json("POST", { name })),
  updateBrandKit: (id: string, changes: Partial<BrandKit>) => request<BrandKit>(`/api/brand/${id}`, json("PUT", changes)),
  deleteBrandKit: (id: string) => request<{ deleted: string }>(`/api/brand/${id}`, { method: "DELETE" }),
  uploadBrandFile: (id: string, slot: "logo" | "intro" | "outro", file: File) => {
    const form = new FormData()
    form.append("file", file)
    return request<BrandKit>(`/api/brand/${id}/${slot}`, { method: "POST", body: form })
  },
  removeBrandFile: (id: string, slot: "logo" | "intro" | "outro") =>
    request<BrandKit>(`/api/brand/${id}/${slot}`, { method: "DELETE" }),
  brandLogoUrl: (kit: BrandKit) => apiUrl(`/api/brand/${kit.id}/logo.png?v=${encodeURIComponent(kit.logo?.file ?? "")}`),
  exportStatus: (exportId: number) => request<ExportStatus>(`/api/exports/${exportId}/status`),
  latestExport: (clipId: number) => request<ExportStatus>(`/api/exports/${clipId}`),
  /** Every finished export file (all formats), newest first. */
  listExports: (clipId?: number) => request<ExportFile[]>(`/api/exports${clipId != null ? `?clip_id=${clipId}` : ""}`),
  downloadUrl: (exportId: number) => apiUrl(`/api/exports/${exportId}/download`),

  videoUrl: (videoId: number) => apiUrl(`/api/media/videos/${videoId}`),
  videoThumbUrl: (videoId: number) => apiUrl(`/api/media/videos/${videoId}/thumbnail.jpg`),
  clipThumbUrl: (clip: { id: number; start_time: number }) => apiUrl(`/api/media/clips/${clip.id}/thumbnail.jpg?t=${Math.round(clip.start_time * 10)}`),

  /** Validates a YouTube link against ClipPilot's rules. Downloads nothing. */
  urlImportPolicy: () =>
    request<{ url_import?: { allowed: boolean; message: string | null } }>("/api/sources/providers").then((r) => r.url_import ?? { allowed: true, message: null }),
  checkUrl: (url: string) => request<UrlCheck>("/api/sources/url/check", json("POST", { url })),

  /** Validates a YouTube link and reads its public details with yt-dlp. Never downloads media. */
  validateYoutube: (url: string, lookup = true) =>
    request<YouTubeValidation>("/api/sources/youtube/validate", json("POST", { url, lookup })),

  /** Queue retrieval of a permitted YouTube video; with autoAnalyze the AI analysis starts once it passes FFprobe. */
  startYoutubeImport: (url: string, opts: { autoAnalyze: boolean; lengthPreset: LengthPreset | null }) =>
    request<UrlImportJob>("/api/sources/url/import", json("POST", {
      url, permission_confirmed: true, auto_analyze: opts.autoAnalyze, length_preset: opts.lengthPreset,
    })),
  getUrlImport: (id: number) => request<UrlImportJob>(`/api/sources/url/imports/${id}`),
  cancelUrlImport: (id: number) => request<UrlImportJob>(`/api/sources/url/imports/${id}/cancel`, json("POST", {})),

  history: (limit = 100) => request<HistoryItem[]>(`/api/history?limit=${limit}`),
  storage: () => request<StorageInfo>("/api/storage"),

  getSettings: () => request<Settings>("/api/settings"),
  saveSettings: (changes: Partial<Settings>) => request<Settings>("/api/settings", json("PUT", changes)),

  // Creator Studio (all local; nothing is published)
  studioOptions: () => request<StudioOptions>("/api/studio/options"),
  studioState: (clipId: number) => request<StudioState>(`/api/studio/clips/${clipId}`),
  studioAnalyse: (clipId: number) => request<StudioState>(`/api/studio/clips/${clipId}/analyse`, { method: "POST" }),
  studioSaveSeo: (clipId: number, sel: StudioSelection & { apply_title?: boolean }) =>
    request<StudioState>(`/api/studio/clips/${clipId}/seo`, json("PUT", sel)),
  studioFrames: (clipId: number) => request<{ frames: StudioFrame[] }>(`/api/studio/clips/${clipId}/frames`),
  studioFrameAt: (clipId: number, t: number) => request<StudioFrame>(`/api/studio/clips/${clipId}/frames?t=${t.toFixed(2)}`, { method: "POST" }),
  studioAutoThumb: (clipId: number, style: ThumbStyle, opts: { text?: string; frame?: string } = {}) =>
    request<{ spec: ThumbSpec }>(`/api/studio/clips/${clipId}/thumbnail/auto`, json("POST", { style, ...opts })),
  studioThumbPreview: (clipId: number, spec: ThumbSpec) => thumbRequest(`/api/studio/clips/${clipId}/thumbnail/preview`, { spec }),
  studioThumbExport: (clipId: number, spec: ThumbSpec, format: "jpg" | "png") =>
    thumbRequest(`/api/studio/clips/${clipId}/thumbnail/export`, { spec, format }),
  studioSaveThumb: (clipId: number, spec: ThumbSpec) =>
    request<{ saved: boolean }>(`/api/studio/clips/${clipId}/thumbnail`, json("PUT", { spec, format: spec.format })),
  studioUpload: (file: File) => {
    const fd = new FormData()
    fd.append("file", file)
    return request<{ id: string; url: string }>("/api/studio/uploads", { method: "POST", body: fd })
  },
  studioUploadUrl: (id: string) => apiUrl(`/api/studio/uploads/${id}`),
  studioFraming: (clipId: number) => request<FramingInfo>(`/api/studio/clips/${clipId}/framing`),
  studioSaveFraming: (clipId: number, reframe_x: number | null) =>
    request<{ reframe_x: number | null }>(`/api/studio/clips/${clipId}/framing`, json("PUT", { reframe_x })),
  studioPackage: (clipId: number, opts: PackageOptions) =>
    request<YouTubePackage>(`/api/studio/clips/${clipId}/package`, json("POST", opts)),
  studioPackages: (clipId: number) => request<{ packages: YouTubePackage[] }>(`/api/studio/clips/${clipId}/packages`),
  studioPackageStatus: (id: number) => request<YouTubePackage>(`/api/studio/packages/${id}`),
  studioCancelPackage: (id: number) => request<{ cancelling: boolean }>(`/api/studio/packages/${id}/cancel`, { method: "POST" }),
  studioOpenPackage: (id: number) => request<{ opened: boolean }>(`/api/studio/packages/${id}/open`, { method: "POST" }),
  studioPackageZipUrl: (id: number) => apiUrl(`/api/studio/packages/${id}/zip`),
  studioPackageFileUrl: (id: number, name: string, download = false) =>
    apiUrl(`/api/studio/packages/${id}/files/${encodeURIComponent(name)}${download ? "?download=true" : ""}`),

  // ---- AI Editing Assistant
  assistantCapabilities: () => request<AssistantCapabilities>("/api/assistant/capabilities"),
  assistantFind: (projectId: number) => request<AssistantSession | null>(`/api/assistant/sessions?project_id=${projectId}`),
  assistantCreate: (projectId: number | null) => request<AssistantSession>("/api/assistant/sessions", json("POST", { project_id: projectId })),
  assistantSession: (id: number) => request<AssistantSession>(`/api/assistant/sessions/${id}`),
  assistantUpdate: (id: number, body: { project_id?: number; active_clip_id?: number; mode?: ProcessingMode }) =>
    request<AssistantSession>(`/api/assistant/sessions/${id}`, json("PUT", body)),
  assistantSend: (id: number, text: string, active_clip_id: number | null) =>
    request<{ message: AssistantMessage; session: AssistantSession }>(`/api/assistant/sessions/${id}/messages`, json("POST", { text, active_clip_id })),
  assistantActivity: (id: number) => request<AssistantActivity>(`/api/assistant/sessions/${id}/activity`),
  assistantHistory: (id: number) => request<AssistantHistoryItem[]>(`/api/assistant/sessions/${id}/history`),
  assistantUndo: (id: number) => request<{ message: AssistantMessage }>(`/api/assistant/sessions/${id}/undo`, { method: "POST" }),
  assistantRestore: (id: number, n: number) => request<{ message: AssistantMessage }>(`/api/assistant/sessions/${id}/restore/${n}`, { method: "POST" }),
  assistantUploadMusic: (id: number, file: File) => {
    const fd = new FormData()
    fd.append("file", file)
    return request<{ upload: string; name: string; duration: number | null }>(`/api/assistant/sessions/${id}/music`, { method: "POST", body: fd })
  },
  assistantRemoveMusic: (id: number) => request<{ ok: boolean }>(`/api/assistant/sessions/${id}/music`, { method: "DELETE" }),
  retryExport: (exportId: number) => request<ExportStatus>(`/api/exports/${exportId}/retry`, { method: "POST" }),

  // ---- Export gallery
  gallery: (p: { q?: string; status?: GalleryStatus; sort?: "newest" | "oldest" } = {}) => {
    const q = new URLSearchParams()
    if (p.q) q.set("q", p.q)
    if (p.status) q.set("status", p.status)
    if (p.sort) q.set("sort", p.sort)
    return request<GalleryResponse>(`/api/gallery${q.toString() ? "?" + q : ""}`)
  },
  gallerySaveHashtags: (clipId: number, hashtags: string[]) =>
    request<{ clip_id: number; hashtags: string[] }>(`/api/gallery/clips/${clipId}/hashtags`, json("PUT", { hashtags })),
  galleryExport: (clipIds: number[]) =>
    request<{ queued: BatchExportItem[]; skipped: { clip_id: number; reason: string }[] }>("/api/gallery/export", json("POST", { clip_ids: clipIds })),
  galleryThumbnails: (clipIds: number[], style = "bold") =>
    request<{ task_id: number; status: string }>("/api/gallery/thumbnails", json("POST", { clip_ids: clipIds, style })),
  galleryTask: (id: number) => request<{ task_id: number; status: string; progress: number; message: string | null; result: any }>(`/api/gallery/tasks/${id}`),
  galleryZipUrl: (p: { clipIds?: number[]; projectId?: number; completed?: boolean; videosOnly?: boolean }) => {
    const q = new URLSearchParams()
    if (p.clipIds) q.set("clip_ids", p.clipIds.join(","))
    if (p.projectId != null) q.set("project_id", String(p.projectId))
    if (p.completed) q.set("completed", "true")
    if (p.videosOnly) q.set("videos_only", "true")
    return apiUrl(`/api/gallery/zip?${q}`)
  },
}

/** Poll `fn` every `ms` until `done` returns true. Returns a stop function. */
/** Calls ``fn`` every ``ms`` until ``done``.  ``maxErrors`` consecutive
 * failures stop it and report the last one (1 = stop on the first error);
 * a 404 always stops at once. */
export function poll<T>(fn: () => Promise<T>, onValue: (v: T) => void, done: (v: T) => boolean, onError: (e: unknown) => void, ms = 2000, maxErrors = 1) {
  let stopped = false
  let failures = 0
  let timer: ReturnType<typeof setTimeout>
  const tick = async () => {
    if (stopped) return
    try {
      const v = await fn()
      if (stopped) return
      failures = 0
      onValue(v)
      if (done(v)) return
    } catch (e) {
      if (stopped) return
      failures++
      if (failures >= maxErrors || (e instanceof ApiError && e.status === 404)) {
        onError(e)
        return
      }
      timer = setTimeout(tick, ms * Math.min(failures + 1, 4))
      return
    }
    timer = setTimeout(tick, ms)
  }
  tick()
  return () => {
    stopped = true
    clearTimeout(timer)
  }
}

/** "9:16", "9:16 · 720p", "16:9 · 60 fps" … from the export's file name. */
export const exportLabel = (f: ExportFile) => {
  const parts = [f.aspect_ratio ?? "MP4"]
  if (/_720p(_60fps)?\.mp4$/i.test(f.file_name)) parts.push("720p")
  if (/_60fps\.mp4$/i.test(f.file_name)) parts.push("60 fps")
  return parts.join(" · ")
}

export const formatTime = (seconds: number | null | undefined) => {
  if (!seconds || seconds < 0) return "0:00"
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return `${m}:${s < 10 ? "0" : ""}${s}`
}

export const formatBytes = (bytes: number) => {
  if (!bytes) return "0 B"
  const k = 1024
  const sizes = ["B", "KB", "MB", "GB"]
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(k)), sizes.length - 1)
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`
}

// ---------------------------------------------------------------- YouTube Publishing Studio
export type YtPrivacy = "public" | "unlisted" | "private"
export type YtPubStatus = "pending" | "uploading" | "completed" | "failed" | "cancelled"
export type YtThumbStatus = "none" | "pending" | "uploaded" | "failed"

export interface YtConnection {
  id: number; channel_id: string; channel_title: string | null; channel_thumbnail: string | null
  status: "active" | "needs_reconnect" | "disconnected"; privacy_locked: boolean; message: string | null
  connected_at: string | null; channel_url: string
}
export interface YtQuota {
  day: string; uploads_used: number; uploads_limit: number; uploads_left: number
  units_used: number; units_limit: number; units_left: number; resets_at: string; note: string
}
export interface YtStatus {
  configured: boolean; redirect_uri: string; scopes: string[]; connection: YtConnection | null; quota: YtQuota
  max_parallel_uploads: number; categories: Record<string, string>; default_category: string
  thumbnail_max_bytes: number; server_mode: boolean; setup_help: string | null
}
export interface YtPublication {
  id: number; clip_id: number | null; project_id: number | null; project_name: string | null; batch_id: string | null
  title: string; privacy: YtPrivacy; privacy_result: string | null; category_id: string; made_for_kids: boolean
  status: YtPubStatus; progress: number; message: string | null; error_code: string | null
  bytes_sent: number; bytes_total: number | null; resumable: boolean
  video_id: string | null; video_url: string | null; studio_url: string | null; upload_status: string | null
  thumbnail_status: YtThumbStatus; thumbnail_message: string | null; thumbnail_url: string | null; frame_url: string | null
  channel_id: string; channel_title: string | null
  created_at: string | null; started_at: string | null; completed_at: string | null
  can_retry: boolean; can_retry_thumbnail: boolean; can_cancel: boolean
}
export interface YtLibraryClip {
  id: number; project_id: number; project_name: string | null; title: string | null; publish_title: string | null
  duration: number; created_at: string | null; score: number; frame_url: string
  processing: { status: "rendered" | "rendering" | "failed" | "not_rendered" | "file_missing"; progress: number | null
    files: { export_id: number; label: string; size: number; completed_at: string | null }[] }
  thumbnail: { status: "chosen" | "design" | "none"; source: string | null; url: string | null; warnings: string[] }
  draft_saved: boolean; privacy: YtPrivacy; youtube: YtPublication | null
}
export interface YtLibrary {
  projects: { id: number; name: string; created_at: string | null }[]
  clips: YtLibraryClip[]
  connection: YtConnection | null
}
export interface YtThumb {
  file: string; source: string; label: string; mime: string; width: number; height: number; size: number
  warnings: string[]; url: string
}
export interface YtDraft {
  title: string; description: string; hashtags: string[]; tags: string[]; category_id: string
  privacy: YtPrivacy; made_for_kids: boolean; thumbnail: YtThumb | null; export_id: number | null
  saved: boolean; updated_at: string | null
  exports: { export_id: number; label: string; size: number; completed_at: string | null }[]
  chosen_export_id: number | null
  clip: { id: number; project_id: number; title: string | null; duration: number; has_design: boolean; frame_url: string }
  local_ai_available: boolean; ai_status: string | null
}
export interface YtSuggestion {
  source: "transcript"; titles: string[]; description: string; hashtags: string[]; tags: string[]
  ai?: { titles: string[]; description: string; hashtags: string[] }; ai_status?: string | null; ai_note?: string
}
export interface YtPublishResult {
  batch_id: string; queued: YtPublication[]
  skipped: { clip_id: number; reason: string; publication_id?: number; video_id?: string }[]
  quota_warning: string | null
}

export const youtubeApi = {
  status: () => request<YtStatus>("/api/youtube/status"),
  connect: () => request<{ url: string; redirect_uri: string }>("/api/youtube/connect", json("POST", { origin: window.location.origin })),
  disconnect: () => request<{ disconnected: boolean; revoked_at_google: boolean }>("/api/youtube/disconnect", { method: "POST" }),
  library: () => request<YtLibrary>("/api/youtube/library"),
  draft: (clipId: number) => request<YtDraft>(`/api/youtube/clips/${clipId}/draft`),
  saveDraft: (clipId: number, d: Partial<Pick<YtDraft, "title" | "description" | "hashtags" | "tags" | "category_id" | "privacy" | "made_for_kids" | "export_id">>) =>
    request<YtDraft>(`/api/youtube/clips/${clipId}/draft`, json("PUT", d)),
  suggest: (clipId: number, ai = false) => request<YtSuggestion>(`/api/youtube/clips/${clipId}/suggest`, json("POST", { ai })),
  thumbCurrent: (clipId: number) => request<YtThumb>(`/api/youtube/clips/${clipId}/thumbnail/current`, { method: "POST" }),
  thumbGenerate: (clipId: number, style: ThumbStyle) => request<YtThumb>(`/api/youtube/clips/${clipId}/thumbnail/generate`, json("POST", { style })),
  thumbFrame: (clipId: number, frame: string) => request<YtThumb>(`/api/youtube/clips/${clipId}/thumbnail/frame`, json("POST", { frame })),
  thumbUpload: (clipId: number, file: File) => {
    const fd = new FormData()
    fd.append("file", file)
    return request<YtThumb>(`/api/youtube/clips/${clipId}/thumbnail/upload`, { method: "POST", body: fd })
  },
  thumbClear: (clipId: number) => request<{ cleared: boolean }>(`/api/youtube/clips/${clipId}/thumbnail`, { method: "DELETE" }),
  frames: (clipId: number) => request<{ frames: StudioFrame[] }>(`/api/studio/clips/${clipId}/frames?count=8`),
  publish: (clipIds: number[]) => request<YtPublishResult>("/api/youtube/publish", json("POST", { clip_ids: clipIds, confirm: true })),
  publications: (batchId?: string) => request<YtPublication[]>(`/api/youtube/publications${batchId ? `?batch_id=${encodeURIComponent(batchId)}` : ""}`),
  retry: (id: number) => request<YtPublication>(`/api/youtube/publications/${id}/retry`, { method: "POST" }),
  retryThumbnail: (id: number) => request<YtPublication>(`/api/youtube/publications/${id}/retry-thumbnail`, { method: "POST" }),
  cancel: (id: number) => request<{ cancelling: boolean }>(`/api/youtube/publications/${id}/cancel`, { method: "POST" }),
}
