<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import {
  X,
  RefreshCw,
  Loader2,
  FolderSync,
  CheckCircle2,
  XCircle,
  Download,
  Clock,
  Search,
} from 'lucide-vue-next'
import { listOfflineTasks } from '../services/api'
import type { OfflineTaskItem } from '../types'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'organize-default'): void
}>()

const tasks = ref<OfflineTaskItem[]>([])
const totalCount = ref(0)
const loading = ref(false)
const error = ref('')
const lastUpdated = ref('')

let pollTimer: number | null = null

const hasActiveTasks = computed(() =>
  tasks.value.some((t) => t.status === 'downloading' || t.status === 'searching' || t.status === 'queued'),
)

function clearTimer() {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer)
    pollTimer = null
  }
}

function scheduleNextPoll() {
  clearTimer()
  if (props.open && hasActiveTasks.value) {
    pollTimer = window.setTimeout(() => {
      load(true)
    }, 5000)
  }
}

async function load(silent = false) {
  if (!silent) loading.value = true
  error.value = ''
  try {
    const res = await listOfflineTasks(1)
    tasks.value = res.tasks
    totalCount.value = res.count
    lastUpdated.value = new Date().toLocaleTimeString()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    if (!silent) loading.value = false
    scheduleNextPoll()
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      load(false)
    } else {
      clearTimer()
    }
  },
)

onUnmounted(() => {
  clearTimer()
})

function formatTime(ts: number): string {
  if (!ts) return ''
  try {
    return new Date(ts * 1000).toLocaleString()
  } catch {
    return ''
  }
}

function handleGoOrganize() {
  emit('close')
  emit('organize-default')
}
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="modal-backdrop" @click.self="emit('close')">
      <div class="modal-panel offline-modal-panel" role="dialog" aria-modal="true">
        <div class="modal-header">
          <div>
            <h3>115 离线下载进度</h3>
            <p class="modal-subtitle">
              共 {{ totalCount }} 条任务
              <span v-if="lastUpdated"> · 更新于 {{ lastUpdated }}</span>
              <span v-if="hasActiveTasks" class="offline-live-tag"> · 自动刷新中</span>
            </p>
          </div>
          <div class="offline-header-actions">
            <button class="btn btn-ghost btn-sm" :disabled="loading" @click="load(false)">
              <RefreshCw :size="14" :class="{ spin: loading }" />
              刷新
            </button>
            <button class="icon-btn" title="关闭" @click="emit('close')">
              <X :size="18" />
            </button>
          </div>
        </div>

        <div v-if="error" class="alert alert-error modal-alert">
          {{ error }}
        </div>

        <div class="offline-task-list">
          <div v-if="loading && tasks.length === 0" class="folder-empty">
            <Loader2 :size="20" class="spin" />
            <span>正在读取 115 离线任务列表...</span>
          </div>
          <div v-else-if="tasks.length === 0" class="folder-empty">
            <span>当前没有离线下载任务</span>
          </div>
          <div v-else v-for="(task, idx) in tasks" :key="`${task.info_hash}-${idx}`" class="offline-task-row">
            <div class="offline-row-top">
              <span class="offline-status-pill" :class="`ost-${task.status}`">
                <CheckCircle2 v-if="task.status === 'completed'" :size="12" />
                <XCircle v-else-if="task.status === 'failed'" :size="12" />
                <Download v-else-if="task.status === 'downloading'" :size="12" />
                <Search v-else-if="task.status === 'searching'" :size="12" />
                <Clock v-else :size="12" />
                {{ task.status_text }}
              </span>
              <span class="offline-task-name" :title="task.name || task.url">
                {{ task.name || task.info_hash || '未命名任务' }}
              </span>
              <span v-if="task.size_text" class="meta-badge">{{ task.size_text }}</span>
            </div>

            <div class="progress-bar-row">
              <div class="progress-track">
                <div
                  class="progress-fill"
                  :class="`pf-${task.status}`"
                  :style="{ width: `${task.percent}%` }"
                ></div>
              </div>
              <span class="progress-pct">{{ task.percent.toFixed(task.percent % 1 === 0 ? 0 : 1) }}%</span>
            </div>

            <div v-if="task.add_time" class="offline-row-meta">
              添加于 {{ formatTime(task.add_time) }}
            </div>
          </div>
        </div>

        <div class="modal-footer">
          <span class="preview-hint">下载完成后可点击右侧按钮去整理默认目录</span>
          <div class="modal-actions">
            <button class="btn btn-ghost" @click="emit('close')">关闭</button>
            <button class="btn btn-primary" @click="handleGoOrganize">
              <FolderSync :size="15" />
              去整理默认目录
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
