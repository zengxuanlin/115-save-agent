<script setup lang="ts">
import { computed, onUnmounted, reactive, ref } from 'vue'
import {
  CheckCircle2,
  AlertTriangle,
  XCircle,
  FolderOpen,
  Download,
  Share2,
  KeyRound,
  Loader2,
  FolderPlus,
  ChevronDown,
  ChevronUp,
  Copy,
  Check,
  Search,
  Film,
  X,
  FolderSync,
  RefreshCw,
} from 'lucide-vue-next'
import FolderPickerModal from './FolderPickerModal.vue'
import { executeTasks, listOfflineTasks, searchTmdb } from '../services/api'
import { useSettings } from '../composables/useSettings'
import type {
  ExecuteResultItem,
  FolderItem,
  OfflineTaskItem,
  SaveTaskProposal,
  TmdbSearchCandidate,
} from '../types'

const props = defineProps<{
  tasks: SaveTaskProposal[]
  executionResults?: Record<string, ExecuteResultItem>
}>()

const emit = defineEmits<{
  (e: 'executed', results: Record<string, ExecuteResultItem>): void
  (e: 'open-settings'): void
  (e: 'organize-default'): void
}>()

const { hasCookie, hasTmdb } = useSettings()

// Local editable selection state initialized from proposal
const selectedIds = reactive<Record<string, boolean>>({})
const expandedUrls = reactive<Record<string, boolean>>({})
const copiedId = ref<string | null>(null)
const executing = ref(false)
const globalError = ref('')

// Initialize all tasks selected by default
for (const t of props.tasks) {
  if (selectedIds[t.id] === undefined) {
    selectedIds[t.id] = true
  }
}

const resultsMap = computed<Record<string, ExecuteResultItem>>(() => props.executionResults ?? {})

const selectedTasks = computed(() => props.tasks.filter((t) => selectedIds[t.id]))

const hasSucceededItem = computed(() =>
  Object.values(resultsMap.value).some((r) => r.status === 'success' || r.status === 'warning'),
)

// Live offline download progress tracking
const offlineProgressMap = reactive<Record<string, OfflineTaskItem>>({})
const pollingProgress = ref(false)
let pollTimer: number | null = null
let pollCount = 0
const MAX_POLLS = 60

function extractBtih(url: string): string {
  const m = url.match(/urn:btih:([A-Za-z0-9]+)/i)
  return m ? m[1].toLowerCase() : ''
}

const hasExecutedOffline = computed(() =>
  props.tasks.some((t) => {
    if (t.type !== 'offline') return false
    const res = resultsMap.value[t.id]
    return Boolean(res && (res.status === 'success' || res.status === 'warning'))
  }),
)

const allMatchedOfflineCompleted = computed(() => {
  const executedOffline = props.tasks.filter((t) => {
    if (t.type !== 'offline') return false
    const res = resultsMap.value[t.id]
    return Boolean(res && (res.status === 'success' || res.status === 'warning'))
  })
  if (executedOffline.length === 0) return false
  return executedOffline.every((t) => offlineProgressMap[t.id]?.status === 'completed')
})

function clearPollTimer() {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer)
    pollTimer = null
  }
}

async function refreshOfflineProgress(autoSchedule = false) {
  if (!hasCookie.value || !hasExecutedOffline.value) return
  pollingProgress.value = true
  try {
    const res = await listOfflineTasks(1)
    let hasActive = false
    for (const task of props.tasks) {
      if (task.type !== 'offline') continue
      const execRes = resultsMap.value[task.id]
      if (!execRes || (execRes.status !== 'success' && execRes.status !== 'warning')) continue

      const targetHash = (execRes.info_hash || extractBtih(task.url)).toLowerCase()
      const matched = res.tasks.find((ot) => {
        if (targetHash && ot.info_hash && ot.info_hash.toLowerCase() === targetHash) return true
        if (ot.url && ot.url.trim().toLowerCase() === task.url.trim().toLowerCase()) return true
        return false
      })
      if (matched) {
        offlineProgressMap[task.id] = matched
        if (
          matched.status === 'downloading' ||
          matched.status === 'searching' ||
          matched.status === 'queued'
        ) {
          hasActive = true
        }
      }
    }

    if (autoSchedule && hasActive && pollCount < MAX_POLLS) {
      pollCount += 1
      clearPollTimer()
      pollTimer = window.setTimeout(() => {
        refreshOfflineProgress(true)
      }, 4000)
    } else {
      clearPollTimer()
    }
  } catch {
    // Keep silent on background poll error; user can retry manually
    clearPollTimer()
  } finally {
    pollingProgress.value = false
  }
}

onUnmounted(() => {
  clearPollTimer()
})

const allSelected = computed(
  () => props.tasks.length > 0 && props.tasks.every((t) => selectedIds[t.id]),
)

function toggleAll() {
  const next = !allSelected.value
  for (const t of props.tasks) {
    selectedIds[t.id] = next
  }
}

// Folder picker state
const pickerOpen = ref(false)
const pickerTargetTaskId = ref<string | null>(null) // null => batch update all tasks
const pickerInitialCid = ref('0')

function openFolderPickerForTask(task: SaveTaskProposal) {
  pickerTargetTaskId.value = task.id
  pickerInitialCid.value = task.target_cid || '0'
  pickerOpen.value = true
}

function openBatchFolderPicker() {
  pickerTargetTaskId.value = null
  pickerInitialCid.value = props.tasks[0]?.target_cid || '0'
  pickerOpen.value = true
}

function handleFolderSelected(folder: FolderItem) {
  if (pickerTargetTaskId.value === null) {
    for (const t of props.tasks) {
      t.target_cid = folder.cid
      t.target_folder_name = folder.name
    }
  } else {
    const task = props.tasks.find((t) => t.id === pickerTargetTaskId.value)
    if (task) {
      task.target_cid = folder.cid
      task.target_folder_name = folder.name
    }
  }
}

// TMDB quick re-search state per task
const tmdbOpenTaskId = ref<string | null>(null)
const tmdbQuery = ref('')
const tmdbYear = ref('')
const tmdbLoading = ref(false)
const tmdbError = ref('')
const tmdbCandidates = ref<TmdbSearchCandidate[]>([])

function openTmdbSearch(task: SaveTaskProposal) {
  if (tmdbOpenTaskId.value === task.id) {
    tmdbOpenTaskId.value = null
    return
  }
  tmdbOpenTaskId.value = task.id
  const folderBase = task.create_subfolder.replace(/\(\d{4}\).*$/, '').replace(/\{tmdbid-\d+\}/i, '').trim()
  tmdbQuery.value = folderBase || task.title.replace(/\.[a-z0-9]{2,4}$/i, '').trim()
  const ym = (task.create_subfolder || task.title).match(/\b(19|20)\d{2}\b/)
  tmdbYear.value = ym ? ym[0] : ''
  tmdbError.value = ''
  tmdbCandidates.value = []
}

async function runTmdbSearch() {
  const q = tmdbQuery.value.trim()
  if (!q || tmdbLoading.value) return
  tmdbLoading.value = true
  tmdbError.value = ''
  try {
    const yearNum = /^\d{4}$/.test(tmdbYear.value.trim()) ? Number(tmdbYear.value.trim()) : null
    const res = await searchTmdb(q, yearNum, 'multi')
    tmdbCandidates.value = res.results
    if (res.results.length === 0) {
      tmdbError.value = '未找到匹配的 TMDB 条目，请尝试更换片名关键词。'
    }
  } catch (err) {
    tmdbError.value = err instanceof Error ? err.message : String(err)
  } finally {
    tmdbLoading.value = false
  }
}

function applyTmdbCandidate(task: SaveTaskProposal, candidate: TmdbSearchCandidate) {
  task.create_subfolder = candidate.formatted_folder_name
  task.tmdb_id = candidate.tmdb_id
  task.tmdb_media_type = candidate.media_type
  tmdbOpenTaskId.value = null
}

async function copyUrl(task: SaveTaskProposal) {
  try {
    await navigator.clipboard.writeText(task.url)
    copiedId.value = task.id
    setTimeout(() => {
      if (copiedId.value === task.id) copiedId.value = null
    }, 1500)
  } catch {
    // ignore clipboard failures
  }
}

async function handleExecute() {
  if (!hasCookie.value || selectedTasks.value.length === 0 || executing.value) return
  executing.value = true
  globalError.value = ''
  try {
    const res = await executeTasks(
      selectedTasks.value.map((t) => ({
        id: t.id,
        type: t.type,
        url: t.url,
        share_code: t.share_code,
        receive_code: t.receive_code.trim(),
        target_cid: t.target_cid || '0',
        target_folder_name: t.target_folder_name || '根目录',
        create_subfolder: t.create_subfolder.trim(),
      })),
    )
    const nextResults: Record<string, ExecuteResultItem> = { ...resultsMap.value }
    for (const item of res.results) {
      nextResults[item.id] = item
      // Uncheck succeeded items so retries naturally target only failed items
      if (item.status === 'success' || item.status === 'warning') {
        selectedIds[item.id] = false
      }
    }
    emit('executed', nextResults)
    const addedAnyOffline = res.results.some((r) => {
      const t = props.tasks.find((x) => x.id === r.id)
      return t?.type === 'offline' && (r.status === 'success' || r.status === 'warning')
    })
    if (addedAnyOffline) {
      pollCount = 0
      window.setTimeout(() => {
        refreshOfflineProgress(true)
      }, 600)
    }
  } catch (err) {
    globalError.value = err instanceof Error ? err.message : String(err)
  } finally {
    executing.value = false
  }
}
</script>

<template>
  <div class="preview-card">
    <div class="preview-header">
      <div class="preview-header-left">
        <label class="checkbox-label">
          <input type="checkbox" :checked="allSelected" @change="toggleAll" />
          <span class="preview-title">待确认保存任务（{{ selectedTasks.length }}/{{ tasks.length }}）</span>
        </label>
      </div>
      <div class="preview-header-actions">
        <button
          class="btn btn-ghost btn-sm"
          :disabled="!hasCookie"
          @click="openBatchFolderPicker"
        >
          <FolderOpen :size="14" />
          批量修改目录
        </button>
      </div>
    </div>

    <div class="task-list">
      <div
        v-for="task in tasks"
        :key="task.id"
        class="task-item"
        :class="{
          'task-done': resultsMap[task.id]?.status === 'success',
          'task-warn': resultsMap[task.id]?.status === 'warning',
          'task-error': resultsMap[task.id]?.status === 'error',
        }"
      >
        <div class="task-top">
          <input v-model="selectedIds[task.id]" type="checkbox" class="task-checkbox" />
          <span class="type-pill" :class="task.type === 'share' ? 'pill-share' : 'pill-offline'">
            <Share2 v-if="task.type === 'share'" :size="12" />
            <Download v-else :size="12" />
            {{ task.type === 'share' ? '115 分享' : '离线下载' }}
          </span>
          <span class="task-title" :title="task.title">{{ task.title }}</span>
          <span v-if="task.file_count !== null" class="meta-badge">{{ task.file_count }} 项</span>
          <span v-if="task.category" class="meta-badge meta-cat">{{ task.category }}</span>
          <span v-if="task.tmdb_id" class="meta-badge meta-tmdb">
            <Film :size="11" />
            TMDB #{{ task.tmdb_id }}
          </span>
        </div>

        <div class="task-url-row">
          <code class="task-url" :class="{ expanded: expandedUrls[task.id] }">{{ task.url }}</code>
          <button
            class="icon-btn icon-btn-sm"
            :title="expandedUrls[task.id] ? '收起链接' : '展开链接'"
            @click="expandedUrls[task.id] = !expandedUrls[task.id]"
          >
            <ChevronUp v-if="expandedUrls[task.id]" :size="14" />
            <ChevronDown v-else :size="14" />
          </button>
          <button class="icon-btn icon-btn-sm" title="复制链接" @click="copyUrl(task)">
            <Check v-if="copiedId === task.id" :size="14" class="text-success" />
            <Copy v-else :size="14" />
          </button>
        </div>

        <div class="task-controls">
          <button
            class="folder-chip"
            :disabled="!hasCookie"
            :title="task.reason || '点击切换保存目录'"
            @click="openFolderPickerForTask(task)"
          >
            <FolderOpen :size="14" />
            <span>{{ task.target_folder_name || '根目录' }}</span>
          </button>

          <label class="inline-field inline-field-subfolder">
            <FolderPlus :size="13" class="inline-icon" />
            <input
              v-model="task.create_subfolder"
              type="text"
              class="input input-xs input-subfolder"
              placeholder="新建子目录（如 蜘蛛侠(2002){tmdbid-557}）"
            />
          </label>

          <button
            v-if="hasTmdb"
            class="btn btn-ghost btn-sm tmdb-search-btn"
            title="搜索或切换 TMDB 匹配结果"
            @click="openTmdbSearch(task)"
          >
            <Search :size="13" />
            搜 TMDB
          </button>

          <label
            v-if="task.type === 'share'"
            class="inline-field"
            :class="{ 'field-warning': task.need_password && !task.receive_code.trim() }"
          >
            <KeyRound :size="13" class="inline-icon" />
            <input
              v-model="task.receive_code"
              type="text"
              class="input input-xs input-code"
              placeholder="提取码"
              maxlength="12"
            />
          </label>
        </div>

        <div v-if="tmdbOpenTaskId === task.id" class="tmdb-panel">
          <div class="tmdb-panel-bar">
            <input
              v-model="tmdbQuery"
              type="text"
              class="input input-sm"
              placeholder="输入中文或英文片名"
              @keyup.enter="runTmdbSearch"
            />
            <input
              v-model="tmdbYear"
              type="text"
              class="input input-sm tmdb-year-input"
              placeholder="年份"
              maxlength="4"
              @keyup.enter="runTmdbSearch"
            />
            <button class="btn btn-primary btn-sm" :disabled="tmdbLoading || !tmdbQuery.trim()" @click="runTmdbSearch">
              <Loader2 v-if="tmdbLoading" :size="13" class="spin" />
              搜索
            </button>
            <button class="icon-btn icon-btn-sm" title="关闭" @click="tmdbOpenTaskId = null">
              <X :size="14" />
            </button>
          </div>
          <div v-if="tmdbError" class="tmdb-panel-msg">{{ tmdbError }}</div>
          <div v-if="tmdbCandidates.length > 0" class="tmdb-candidates">
            <button
              v-for="cand in tmdbCandidates"
              :key="`${cand.media_type}-${cand.tmdb_id}`"
              class="tmdb-cand-row"
              @click="applyTmdbCandidate(task, cand)"
            >
              <span class="tmdb-cand-name">{{ cand.formatted_folder_name }}</span>
              <span class="tmdb-cand-meta">
                {{ cand.media_type === 'tv' ? '剧集' : '电影' }}
                <template v-if="cand.original_title && cand.original_title !== cand.title">
                  · {{ cand.original_title }}
                </template>
              </span>
            </button>
          </div>
        </div>

        <div v-if="task.reason" class="task-reason">推荐理由：{{ task.reason }}</div>

        <div v-if="resultsMap[task.id]" class="task-result" :class="`res-${resultsMap[task.id].status}`">
          <CheckCircle2 v-if="resultsMap[task.id].status === 'success'" :size="15" />
          <AlertTriangle v-else-if="resultsMap[task.id].status === 'warning'" :size="15" />
          <XCircle v-else :size="15" />
          <span>{{ resultsMap[task.id].message }}</span>
          <span v-if="resultsMap[task.id].resolved_folder_name" class="res-folder">
            → {{ resultsMap[task.id].resolved_folder_name }}
          </span>
        </div>

        <div v-if="offlineProgressMap[task.id]" class="inline-progress-box">
          <div class="offline-row-top">
            <span class="offline-status-pill" :class="`ost-${offlineProgressMap[task.id].status}`">
              {{ offlineProgressMap[task.id].status_text }}
            </span>
            <span
              v-if="offlineProgressMap[task.id].name"
              class="offline-task-name"
              :title="offlineProgressMap[task.id].name"
            >
              {{ offlineProgressMap[task.id].name }}
            </span>
            <span v-if="offlineProgressMap[task.id].size_text" class="meta-badge">
              {{ offlineProgressMap[task.id].size_text }}
            </span>
          </div>
          <div class="progress-bar-row">
            <div class="progress-track">
              <div
                class="progress-fill"
                :class="`pf-${offlineProgressMap[task.id].status}`"
                :style="{ width: `${offlineProgressMap[task.id].percent}%` }"
              ></div>
            </div>
            <span class="progress-pct">
              {{
                offlineProgressMap[task.id].percent.toFixed(
                  offlineProgressMap[task.id].percent % 1 === 0 ? 0 : 1,
                )
              }}%
            </span>
          </div>
        </div>
      </div>
    </div>

    <div v-if="globalError" class="alert alert-error preview-alert">
      {{ globalError }}
    </div>

    <div class="preview-footer">
      <div v-if="!hasCookie" class="cookie-hint">
        请先在
        <button class="link-btn" @click="emit('open-settings')">设置页</button>
        配置 115 Cookie 后才能执行保存
      </div>
      <div v-else class="preview-hint">确认无误后再提交到 115，避免误存或重复添加</div>
      <div class="preview-footer-btns">
        <button
          v-if="hasCookie && hasExecutedOffline"
          class="btn btn-ghost"
          :disabled="pollingProgress"
          @click="refreshOfflineProgress(false)"
        >
          <RefreshCw :size="14" :class="{ spin: pollingProgress }" />
          刷新进度
        </button>
        <button
          v-if="hasCookie && hasSucceededItem"
          class="btn"
          :class="allMatchedOfflineCompleted ? 'btn-success' : 'btn-ghost'"
          @click="emit('organize-default')"
        >
          <FolderSync :size="15" />
          {{ allMatchedOfflineCompleted ? '已完成，扫描整理默认目录' : '扫描并整理默认目录' }}
        </button>
        <button
          class="btn btn-primary"
          :disabled="!hasCookie || selectedTasks.length === 0 || executing"
          @click="handleExecute"
        >
          <Loader2 v-if="executing" :size="16" class="spin" />
          <span>{{ executing ? '正在提交...' : `确认保存到 115 (${selectedTasks.length})` }}</span>
        </button>
      </div>
    </div>

    <FolderPickerModal
      :open="pickerOpen"
      :title="pickerTargetTaskId === null ? '批量修改目标目录' : '选择保存目录'"
      :initial-cid="pickerInitialCid"
      @close="pickerOpen = false"
      @select="handleFolderSelected"
    />
  </div>
</template>
