import { useSettings } from '../composables/useSettings'
import type {
  AnalyzeResponse,
  BreadcrumbItem,
  ChatTurn,
  CookieVerifiedInfo,
  ExecuteOrganizeItem,
  ExecuteOrganizeResponse,
  ExecuteResponse,
  ExecuteTaskItem,
  FolderItem,
  OfflineTasksResponse,
  OrganizePlanResponse,
  TmdbSearchCandidate,
} from '../types'

function buildHeaders(extra?: Record<string, string>): Record<string, string> {
  const { settings } = useSettings()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...extra,
  }
  const cookie = settings.cookie.trim().replace(/[\r\n]+/g, ' ')
  if (cookie) {
    headers['X-115-Cookie'] = cookie
  }
  if (settings.llm.baseUrl.trim()) {
    headers['X-LLM-Base-Url'] = settings.llm.baseUrl.trim()
  }
  if (settings.llm.apiKey.trim()) {
    headers['X-LLM-Api-Key'] = settings.llm.apiKey.trim()
  }
  if (settings.llm.model.trim()) {
    headers['X-LLM-Model'] = settings.llm.model.trim()
  }
  if (settings.tmdb.baseUrl.trim()) {
    headers['X-TMDB-Base-Url'] = settings.tmdb.baseUrl.trim()
  }
  if (settings.tmdb.apiKey.trim()) {
    headers['X-TMDB-Api-Key'] = settings.tmdb.apiKey.trim()
  }
  if (settings.tmdb.proxy.trim()) {
    headers['X-TMDB-Proxy'] = settings.tmdb.proxy.trim()
  }
  return headers
}

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    ...init,
    headers: buildHeaders(init?.headers as Record<string, string> | undefined),
  })
  let data: unknown = null
  try {
    data = await resp.json()
  } catch {
    data = null
  }
  if (!resp.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data
        ? String((data as { detail: unknown }).detail)
        : `请求失败 (HTTP ${resp.status})`
    throw new Error(detail)
  }
  return data as T
}

export async function verifyCookie(): Promise<Omit<CookieVerifiedInfo, 'verified_at'>> {
  return apiFetch('/api/115/verify', { method: 'POST' })
}

export async function listFolders(cid = '0'): Promise<{
  cid: string
  folders: FolderItem[]
  breadcrumbs: BreadcrumbItem[]
}> {
  return apiFetch(`/api/115/folders?cid=${encodeURIComponent(cid)}`, { method: 'GET' })
}

export async function createFolder(
  pid: string,
  cname: string,
): Promise<{ cid: string; name: string; already_existed: boolean }> {
  return apiFetch('/api/115/folders/create', {
    method: 'POST',
    body: JSON.stringify({ pid, cname }),
  })
}

export async function analyzeMessage(payload: {
  message: string
  history: ChatTurn[]
}): Promise<AnalyzeResponse> {
  const { settings } = useSettings()
  return apiFetch<AnalyzeResponse>('/api/agent/analyze', {
    method: 'POST',
    body: JSON.stringify({
      message: payload.message,
      history: payload.history,
      default_folder: settings.defaultFolder,
      categories: settings.categories.map((c) => ({
        name: c.name,
        cid: c.cid,
        folder_name: c.folder_name,
        keywords: c.keywords,
      })),
    }),
  })
}

export async function executeTasks(tasks: ExecuteTaskItem[]): Promise<ExecuteResponse> {
  return apiFetch<ExecuteResponse>('/api/115/execute', {
    method: 'POST',
    body: JSON.stringify({ tasks }),
  })
}

export async function testLlm(): Promise<{ ok: boolean; model: string; message: string }> {
  return apiFetch('/api/agent/test-llm', { method: 'POST' })
}

export async function testTmdb(): Promise<{ ok: boolean; message: string }> {
  return apiFetch('/api/agent/test-tmdb', { method: 'POST' })
}

export async function searchTmdb(
  query: string,
  year?: number | null,
  mediaType: 'multi' | 'movie' | 'tv' = 'multi',
): Promise<{ results: TmdbSearchCandidate[] }> {
  return apiFetch('/api/agent/tmdb/search', {
    method: 'POST',
    body: JSON.stringify({
      query,
      year: year ?? null,
      media_type: mediaType,
    }),
  })
}

export async function planOrganize(instruction = ''): Promise<OrganizePlanResponse> {
  const { settings } = useSettings()
  return apiFetch<OrganizePlanResponse>('/api/agent/organize/plan', {
    method: 'POST',
    body: JSON.stringify({
      default_folder: settings.defaultFolder,
      categories: settings.categories.map((c) => ({
        name: c.name,
        cid: c.cid,
        folder_name: c.folder_name,
        keywords: c.keywords,
      })),
      instruction,
    }),
  })
}

export async function executeOrganize(
  items: ExecuteOrganizeItem[],
): Promise<ExecuteOrganizeResponse> {
  return apiFetch<ExecuteOrganizeResponse>('/api/115/organize/execute', {
    method: 'POST',
    body: JSON.stringify({ items }),
  })
}

export async function listOfflineTasks(page = 1): Promise<OfflineTasksResponse> {
  return apiFetch<OfflineTasksResponse>(`/api/115/offline/tasks?page=${page}`, {
    method: 'GET',
  })
}
