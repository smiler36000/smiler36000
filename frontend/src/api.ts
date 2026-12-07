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

export type CaptionStyle = "clean" | "highlight" | "pop" | "boxed" | "bold" | "minimal"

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

export type ReframeMode = "auto" | "center" | "follow" | "split"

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
    res = await fetch(path, init)
  } catch {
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
    const detail = data?.detail
    const msg = typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map((d: any) => d.msg).join("; ") : `Request failed (${res.status})`
    throw new ApiError(res.status, res.status === 502 || res.status === 504 ? "Cannot reach the ClipPilot backend. Is it running on port 8000?" : msg)
  }
  return data as T
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
})

export const errorMessage = (err: unknown) => (err instanceof Error ? err.message : String(err))

export const api = {
  health: () => request<{ status: string }>("/api/health"),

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
      xhr.open("POST", "/api/upload")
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
    opts: { retranscribe?: boolean; length_preset?: LengthPreset | null; detect_speakers?: boolean; num_speakers?: number | null } = {},
  ) =>
    request<JobStatus>(
      `/api/process/${projectId}`,
      json("POST", { retranscribe: !!opts.retranscribe, length_preset: opts.length_preset ?? null }),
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
  captionFileUrl: (clipId: number, fmt: "srt" | "vtt") => `/api/clips/${clipId}/captions.${fmt}`,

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
  brandLogoUrl: (kit: BrandKit) => `/api/brand/${kit.id}/logo.png?v=${encodeURIComponent(kit.logo?.file ?? "")}`,
  exportStatus: (exportId: number) => request<ExportStatus>(`/api/exports/${exportId}/status`),
  latestExport: (clipId: number) => request<ExportStatus>(`/api/exports/${clipId}`),
  /** Every finished export file (all formats), newest first. */
  listExports: (clipId?: number) => request<ExportFile[]>(`/api/exports${clipId != null ? `?clip_id=${clipId}` : ""}`),
  downloadUrl: (exportId: number) => `/api/exports/${exportId}/download`,

  videoUrl: (videoId: number) => `/api/media/videos/${videoId}`,
  videoThumbUrl: (videoId: number) => `/api/media/videos/${videoId}/thumbnail.jpg`,
  clipThumbUrl: (clip: { id: number; start_time: number }) => `/api/media/clips/${clip.id}/thumbnail.jpg?t=${Math.round(clip.start_time * 10)}`,

  /** Validates a YouTube link against ClipPilot's rules. Downloads nothing. */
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
}

/** Poll `fn` every `ms` until `done` returns true. Returns a stop function. */
export function poll<T>(fn: () => Promise<T>, onValue: (v: T) => void, done: (v: T) => boolean, onError: (e: unknown) => void, ms = 2000) {
  let stopped = false
  let timer: ReturnType<typeof setTimeout>
  const tick = async () => {
    if (stopped) return
    try {
      const v = await fn()
      if (stopped) return
      onValue(v)
      if (done(v)) return
    } catch (e) {
      if (stopped) return
      onError(e)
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
