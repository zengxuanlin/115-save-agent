<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import {
  CheckCircle2,
  AlertTriangle,
  XCircle,
  FolderOpen,
  Folder,
  FileVideo,
  Film,
  Loader2,
  Search,
  X,
  ArrowRightLeft,
} from 'lucide-vue-next'
import FolderPickerModal from './FolderPickerModal.vue'
import { executeOrganize, searchTmdb } from '../services/api'
import { useSettings } from '../composables/useSettings'
import type {
  ExecuteOrganizeResultItem,
  FolderItem,
  OrganizeAction,
  OrganizeProposal,
  TmdbSearchCandidate,
} from '../types'

const props = defineProps<{
  items: OrganizeProposal[]
  organizeResults?: Record<string, ExecuteOrganizeResultItem>
}>()

const emit = defineEmits<{
  (e: 'executed', results: Record<string, ExecuteOrganizeResultItem>): void
  (e: 'open-settings'): void
}>()

const { hasCookie, hasTmdb } = useSettings()

const selectedIds = reactive<Record<string, boolean>>({})
const executing = ref(false)
const globalError = ref('')

// Preselect actionable items (skip items unchecked by default)
for (const item of props.items) {
  if (selectedIds[item.id] === undefined) {
    selectedIds[item.id] = item.action !== 'skip'
  }
}

const resultsMap = computed<Record<string, ExecuteOrganizeResultItem>>(
  () => props.organizeResults ?? {},
)

const selectedItems = computed(() => props.items.filter((i) => selectedIds[i.id]))
const allSelected = computed(
  () => props.items.length > 0 && props.items.every((i) => selectedIds[i.id]),
)

function toggleAll() {
  const next = !allSelected.value
  for (const i of props.items) {
    selectedIds[i.id] = next
  }
}

function actionLabel(action: OrganizeAction): string {
  switch (action) {
    case 'rename_and_move':
      return '重命名并移动'
    case 'wrap_and_move':
      return '建目录并移入'
    case 'move_only':
      return '仅移动'
    default:
      return '暂不处理'
  }
}

// Folder picker state
const pickerOpen = ref(false)
const pickerTargetId = ref<string | null>(null)
const pickerInitialCid = ref('0')

function openFolderPickerForItem(item: OrganizeProposal) {
  pickerTargetId.value = item.id
  pickerInitialCid.value = item.target_cid || '0'
  pickerOpen.value = true
}

function openBatchFolderPicker() {
  pickerTargetId.value = null
  pickerInitialCid.value = props.items[0]?.target_cid || '0'
  pickerOpen.value = true
}

function handleFolderSelected(folder: FolderItem) {
  const apply = (item: OrganizeProposal) => {
    item.target_cid = folder.cid
    item.target_folder_name = folder.name
    if (item.action === 'skip' && folder.cid !== item.source_parent_cid) {
      item.action = item.is_dir
        ? item.new_folder_name.trim()
          ? 'rename_and_move'
          : 'move_only'
        : 'wrap_and_move'
    }
  }
  if (pickerTargetId.value === null) {
    for (const i of props.items) {
      if (selectedIds[i.id]) apply(i)
    }
  } else {
    const target = props.items.find((i) => i.id === pickerTargetId.value)
    if (target) apply(target)
  }
}

// TMDB quick re-search
const tmdbOpenId = ref<string | null>(null)
const tmdbQuery = ref('')
const tmdbYear = ref('')
const tmdbLoading = ref(false)
const tmdbError = ref('')
const tmdbCandidates = ref<TmdbSearchCandidate[]>([])

function openTmdbSearch(item: OrganizeProposal) {
  if (tmdbOpenId.value === item.id) {
    tmdbOpenId.value = null
    return
  }
  tmdbOpenId.value = item.id
  const base =
    item.new_folder_name.replace(/\(\d{4}\).*$/, '').replace(/\{tmdbid-\d+\}/i, '').trim() ||
    item.original_name.replace(/\.[a-z0-9]{2,4}$/i, '').trim()
  tmdbQuery.value = base
  const ym = (item.new_folder_name || item.original_name || item.sample_files[0] || '').match(
    /\b(19|20)\d{2}\b/,
  )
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

function applyTmdbCandidate(item: OrganizeProposal, candidate: TmdbSearchCandidate) {
  item.new_folder_name = candidate.formatted_folder_name
  item.tmdb_id = candidate.tmdb_id
  item.tmdb_media_type = candidate.media_type
  item.action = item.is_dir ? 'rename_and_move' : 'wrap_and_move'
  selectedIds[item.id] = true
  tmdbOpenId.value = null
}

async function handleExecute() {
  if (!hasCookie.value || selectedItems.value.length === 0 || executing.value) return
  executing.value = true
  globalError.value = ''
  try {
    const res = await executeOrganize(
      selectedItems.value.map((i) => ({
        id: i.id,
        file_id: i.file_id,
        is_dir: i.is_dir,
        original_name: i.original_name,
        source_parent_cid: i.source_parent_cid,
        action: i.action,
        new_folder_name: i.new_folder_name.trim(),
        target_cid: i.target_cid,
        target_folder_name: i.target_folder_name,
      })),
    )
    const nextResults: Record<string, ExecuteOrganizeResultItem> = { ...resultsMap.value }
    for (const r of res.results) {
      nextResults[r.id] = r
      if (r.status === 'success' || r.status === 'warning') {
        selectedIds[r.id] = false
      }
    }
    emit('executed', nextResults)
  } catch (err) {
    globalError.value = err instanceof Error ? err.message : String(err)
  } finally {
    executing.value = false
  }
}
</script>

<template>
  <div class="preview-card organize-card">
    <div class="preview-header">
      <div class="preview-header-left">
        <label class="checkbox-label">
          <input type="checkbox" :checked="allSelected" @change="toggleAll" />
          <span class="preview-title">
            整理预览（{{ selectedItems.length }}/{{ items.length }}）
          </span>
        </label>
      </div>
      <div class="preview-header-actions">
        <button class="btn btn-ghost btn-sm" :disabled="!hasCookie" @click="openBatchFolderPicker">
          <FolderOpen :size="14" />
          批量改目标目录
        </button>
      </div>
    </div>

    <div class="task-list">
      <div
        v-for="item in items"
        :key="item.id"
        class="task-item"
        :class="{
          'task-done': resultsMap[item.id]?.status === 'success',
          'task-warn': resultsMap[item.id]?.status === 'warning',
          'task-error': resultsMap[item.id]?.status === 'error',
        }"
      >
        <div class="task-top">
          <input v-model="selectedIds[item.id]" type="checkbox" class="task-checkbox" />
          <span class="type-pill" :class="item.is_dir ? 'pill-dir' : 'pill-file'">
            <Folder v-if="item.is_dir" :size="12" />
            <FileVideo v-else :size="12" />
            {{ item.is_dir ? '文件夹' : '文件' }}
          </span>
          <span class="task-title" :title="item.original_name">{{ item.original_name }}</span>
          <span class="meta-badge" :class="`act-${item.action}`">{{ actionLabel(item.action) }}</span>
          <span v-if="item.tmdb_id" class="meta-badge meta-tmdb">
            <Film :size="11" />
            TMDB #{{ item.tmdb_id }}
          </span>
        </div>

        <div v-if="item.sample_files.length > 0" class="sample-row">
          内含样本：<code>{{ item.sample_files.join(' / ') }}</code>
        </div>

        <div class="task-controls">
          <select v-model="item.action" class="input input-xs action-select">
            <option value="rename_and_move">重命名并移动</option>
            <option value="wrap_and_move">建目录并移入</option>
            <option value="move_only">仅移动</option>
            <option value="skip">暂不处理</option>
          </select>

          <button
            class="folder-chip"
            :disabled="!hasCookie"
            @click="openFolderPickerForItem(item)"
          >
            <FolderOpen :size="14" />
            <span>{{ item.target_folder_name || '根目录' }}</span>
          </button>

          <label v-if="item.action !== 'move_only' && item.action !== 'skip'" class="inline-field inline-field-subfolder">
            <ArrowRightLeft :size="13" class="inline-icon" />
            <input
              v-model="item.new_folder_name"
              type="text"
              class="input input-xs input-subfolder"
              placeholder="规范文件夹名（如 蜘蛛侠(2002){tmdbid-557}）"
            />
          </label>

          <button
            v-if="hasTmdb"
            class="btn btn-ghost btn-sm tmdb-search-btn"
            title="搜索或切换 TMDB 匹配结果"
            @click="openTmdbSearch(item)"
          >
            <Search :size="13" />
            搜 TMDB
          </button>
        </div>

        <div v-if="tmdbOpenId === item.id" class="tmdb-panel">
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
            <button class="icon-btn icon-btn-sm" title="关闭" @click="tmdbOpenId = null">
              <X :size="14" />
            </button>
          </div>
          <div v-if="tmdbError" class="tmdb-panel-msg">{{ tmdbError }}</div>
          <div v-if="tmdbCandidates.length > 0" class="tmdb-candidates">
            <button
              v-for="cand in tmdbCandidates"
              :key="`${cand.media_type}-${cand.tmdb_id}`"
              class="tmdb-cand-row"
              @click="applyTmdbCandidate(item, cand)"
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

        <div v-if="item.reason" class="task-reason">判断依据：{{ item.reason }}</div>

        <div v-if="resultsMap[item.id]" class="task-result" :class="`res-${resultsMap[item.id].status}`">
          <CheckCircle2 v-if="resultsMap[item.id].status === 'success'" :size="15" />
          <AlertTriangle v-else-if="resultsMap[item.id].status === 'warning'" :size="15" />
          <XCircle v-else :size="15" />
          <span>{{ resultsMap[item.id].message }}</span>
          <span v-if="resultsMap[item.id].final_path" class="res-folder">
            → {{ resultsMap[item.id].final_path }}
          </span>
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
        配置 115 Cookie 后才能执行整理
      </div>
      <div v-else class="preview-hint">确认无误后再执行重命名与移动操作</div>
      <button
        class="btn btn-primary"
        :disabled="!hasCookie || selectedItems.length === 0 || executing"
        @click="handleExecute"
      >
        <Loader2 v-if="executing" :size="16" class="spin" />
        <span>{{ executing ? '正在执行整理...' : `确认执行整理 (${selectedItems.length})` }}</span>
      </button>
    </div>

    <FolderPickerModal
      :open="pickerOpen"
      :title="pickerTargetId === null ? '批量修改目标目录' : '选择目标目录'"
      :initial-cid="pickerInitialCid"
      @close="pickerOpen = false"
      @select="handleFolderSelected"
    />
  </div>
</template>
