import { reactive, watch, computed } from 'vue'
import type { AppSettings, CategoryMapping } from '../types'

const STORAGE_KEY = 'pan115_agent_settings_v1'

function createDefaultSettings(): AppSettings {
  return {
    cookie: '',
    cookieVerifiedInfo: null,
    llm: {
      baseUrl: '',
      apiKey: '',
      model: '',
    },
    tmdb: {
      baseUrl: 'https://api.themoviedb.org/3',
      apiKey: '',
      proxy: '',
    },
    defaultFolder: {
      cid: '0',
      name: '根目录',
    },
    categories: [],
  }
}

function loadSettings(): AppSettings {
  const defaults = createDefaultSettings()
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return defaults
    const parsed = JSON.parse(raw) as Partial<AppSettings>
    return {
      cookie: typeof parsed.cookie === 'string' ? parsed.cookie : '',
      cookieVerifiedInfo: parsed.cookieVerifiedInfo ?? null,
      llm: {
        baseUrl: typeof parsed.llm?.baseUrl === 'string' ? parsed.llm.baseUrl : '',
        apiKey: typeof parsed.llm?.apiKey === 'string' ? parsed.llm.apiKey : '',
        model: typeof parsed.llm?.model === 'string' ? parsed.llm.model : '',
      },
      tmdb: {
        baseUrl:
          typeof parsed.tmdb?.baseUrl === 'string' && parsed.tmdb.baseUrl.trim()
            ? parsed.tmdb.baseUrl
            : 'https://api.themoviedb.org/3',
        apiKey: typeof parsed.tmdb?.apiKey === 'string' ? parsed.tmdb.apiKey : '',
        proxy: typeof parsed.tmdb?.proxy === 'string' ? parsed.tmdb.proxy : '',
      },
      defaultFolder:
        parsed.defaultFolder && typeof parsed.defaultFolder.cid === 'string'
          ? {
              cid: parsed.defaultFolder.cid || '0',
              name: parsed.defaultFolder.name || '根目录',
            }
          : defaults.defaultFolder,
      categories: Array.isArray(parsed.categories)
        ? parsed.categories
            .filter((c): c is CategoryMapping => Boolean(c && typeof c.name === 'string'))
            .map((c) => ({
              id: c.id || Math.random().toString(36).slice(2, 10),
              name: c.name,
              cid: c.cid || '0',
              folder_name: c.folder_name || '根目录',
              keywords: Array.isArray(c.keywords) ? c.keywords : [],
            }))
        : [],
    }
  } catch {
    return defaults
  }
}

// Singleton reactive settings stored strictly in browser localStorage
const settings = reactive<AppSettings>(loadSettings())

watch(
  settings,
  (val) => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(val))
    } catch {
      // Ignore quota errors gracefully
    }
  },
  { deep: true },
)

const hasCookie = computed(() => settings.cookie.trim().length > 0)
const hasLlm = computed(
  () =>
    settings.llm.baseUrl.trim().length > 0 &&
    settings.llm.apiKey.trim().length > 0 &&
    settings.llm.model.trim().length > 0,
)
const hasTmdb = computed(
  () =>
    settings.tmdb.baseUrl.trim().length > 0 &&
    settings.tmdb.apiKey.trim().length > 0,
)

export function useSettings() {
  function clearSensitiveData() {
    settings.cookie = ''
    settings.cookieVerifiedInfo = null
    settings.llm.apiKey = ''
    settings.tmdb.apiKey = ''
  }

  function addCategory(partial?: Partial<CategoryMapping>) {
    settings.categories.push({
      id: Math.random().toString(36).slice(2, 10),
      name: partial?.name ?? '',
      cid: partial?.cid ?? settings.defaultFolder.cid,
      folder_name: partial?.folder_name ?? settings.defaultFolder.name,
      keywords: partial?.keywords ?? [],
    })
  }

  function removeCategory(id: string) {
    const idx = settings.categories.findIndex((c) => c.id === id)
    if (idx !== -1) settings.categories.splice(idx, 1)
  }

  return {
    settings,
    hasCookie,
    hasLlm,
    hasTmdb,
    clearSensitiveData,
    addCategory,
    removeCategory,
  }
}
