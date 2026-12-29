export interface FolderItem {
  cid: string
  name: string
}

export interface BreadcrumbItem {
  cid: string
  name: string
}

export interface CategoryMapping {
  id: string
  name: string
  cid: string
  folder_name: string
  keywords: string[]
}

export interface SpaceInfo {
  total_text: string
  used_text: string
  remain_text: string
}

export interface CookieVerifiedInfo {
  user_id: string
  user_name: string
  vip: number | string | boolean | null
  face: string
  space_info: SpaceInfo | null
  verified_at: string
}

export interface LlmConfig {
  baseUrl: string
  apiKey: string
  model: string
}

export interface TmdbConfig {
  baseUrl: string
  apiKey: string
  proxy: string
}

export interface TmdbSearchCandidate {
  tmdb_id: number
  media_type: string
  title: string
  original_title: string
  year: string
  overview: string
  formatted_folder_name: string
}

export interface AppSettings {
  cookie: string
  cookieVerifiedInfo: CookieVerifiedInfo | null
  llm: LlmConfig
  tmdb: TmdbConfig
  defaultFolder: FolderItem
  categories: CategoryMapping[]
}

export interface SaveTaskProposal {
  id: string
  type: 'offline' | 'share'
  title: string
  url: string
  share_code: string
  receive_code: string
  need_password: boolean
  file_count: number | null
  target_cid: string
  target_folder_name: string
  create_subfolder: string
  category: string
  reason: string
  tmdb_id?: number | null
  tmdb_media_type?: string
}

export interface ToolTrace {
  tool: string
  summary: string
}

export interface AnalyzeResponse {
  reply: string
  mode: 'llm' | 'regex'
  tasks: SaveTaskProposal[]
  warnings: string[]
  tool_traces: ToolTrace[]
}

export interface ExecuteTaskItem {
  id: string
  type: 'offline' | 'share'
  url: string
  share_code: string
  receive_code: string
  target_cid: string
  target_folder_name: string
  create_subfolder: string
}

export interface ExecuteResultItem {
  id: string
  status: 'success' | 'warning' | 'error'
  message: string
  resolved_cid: string
  resolved_folder_name: string
  info_hash?: string
}

export type OfflineTaskStatus =
  | 'completed'
  | 'downloading'
  | 'searching'
  | 'queued'
  | 'failed'
  | 'unknown'

export interface OfflineTaskItem {
  info_hash: string
  name: string
  size: number
  size_text: string
  percent: number
  raw_status: number | string | null
  status: OfflineTaskStatus
  status_text: string
  file_id: string
  wp_path_id: string
  add_time: number
  url: string
}

export interface OfflineTasksResponse {
  page: number
  page_count: number
  count: number
  tasks: OfflineTaskItem[]
}

export interface ExecuteResponse {
  results: ExecuteResultItem[]
}

export interface ChatTurn {
  role: 'user' | 'assistant'
  content: string
}

export type OrganizeAction = 'rename_and_move' | 'wrap_and_move' | 'move_only' | 'skip'

export interface OrganizeProposal {
  id: string
  file_id: string
  is_dir: boolean
  original_name: string
  source_parent_cid: string
  sample_files: string[]
  action: OrganizeAction
  new_folder_name: string
  target_cid: string
  target_folder_name: string
  tmdb_id: number | null
  tmdb_media_type: string
  reason: string
}

export interface OrganizePlanResponse {
  reply: string
  mode: 'llm' | 'regex'
  items: OrganizeProposal[]
  warnings: string[]
  tool_traces: ToolTrace[]
}

export interface ExecuteOrganizeItem {
  id: string
  file_id: string
  is_dir: boolean
  original_name: string
  source_parent_cid: string
  action: OrganizeAction
  new_folder_name: string
  target_cid: string
  target_folder_name: string
}

export interface ExecuteOrganizeResultItem {
  id: string
  status: 'success' | 'warning' | 'error'
  message: string
  final_path: string
}

export interface ExecuteOrganizeResponse {
  results: ExecuteOrganizeResultItem[]
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  mode?: 'llm' | 'regex'
  tasks?: SaveTaskProposal[]
  warnings?: string[]
  toolTraces?: ToolTrace[]
  executionResults?: Record<string, ExecuteResultItem>
  organizeItems?: OrganizeProposal[]
  organizeResults?: Record<string, ExecuteOrganizeResultItem>
  createdAt: number
}
