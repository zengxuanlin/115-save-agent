<script setup lang="ts">
import { ref, watch } from 'vue'
import { Folder, FolderPlus, ChevronRight, X, Loader2, Check } from 'lucide-vue-next'
import { createFolder, listFolders } from '../services/api'
import type { BreadcrumbItem, FolderItem } from '../types'

const props = defineProps<{
  open: boolean
  title?: string
  initialCid?: string
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'select', folder: FolderItem): void
}>()

const currentCid = ref('0')
const currentName = ref('根目录')
const folders = ref<FolderItem[]>([])
const breadcrumbs = ref<BreadcrumbItem[]>([{ cid: '0', name: '根目录' }])
const loading = ref(false)
const error = ref('')

const showNewFolder = ref(false)
const newFolderName = ref('')
const creating = ref(false)

const manualCid = ref('')

async function load(cid: string) {
  loading.value = true
  error.value = ''
  try {
    const res = await listFolders(cid)
    currentCid.value = res.cid
    folders.value = res.folders
    breadcrumbs.value = res.breadcrumbs
    const last = res.breadcrumbs[res.breadcrumbs.length - 1]
    currentName.value = last ? last.name : cid === '0' ? '根目录' : cid
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      showNewFolder.value = false
      newFolderName.value = ''
      manualCid.value = ''
      load(props.initialCid || '0')
    }
  },
)

async function handleCreateFolder() {
  const name = newFolderName.value.trim()
  if (!name) return
  creating.value = true
  error.value = ''
  try {
    await createFolder(currentCid.value, name)
    newFolderName.value = ''
    showNewFolder.value = false
    await load(currentCid.value)
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    creating.value = false
  }
}

function selectCurrent() {
  emit('select', { cid: currentCid.value, name: currentName.value })
  emit('close')
}

function applyManualCid() {
  const cid = manualCid.value.trim()
  if (!cid) return
  emit('select', { cid, name: cid === '0' ? '根目录' : `目录 (${cid})` })
  emit('close')
}
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="modal-backdrop" @click.self="emit('close')">
      <div class="modal-panel" role="dialog" aria-modal="true">
        <div class="modal-header">
          <div>
            <h3>{{ title || '选择 115 目标目录' }}</h3>
            <p class="modal-subtitle">当前路径：{{ currentName }}（CID: {{ currentCid }}）</p>
          </div>
          <button class="icon-btn" title="关闭" @click="emit('close')">
            <X :size="18" />
          </button>
        </div>

        <div class="breadcrumb-bar">
          <template v-for="(crumb, idx) in breadcrumbs" :key="crumb.cid">
            <ChevronRight v-if="idx > 0" :size="14" class="crumb-sep" />
            <button
              class="crumb-btn"
              :class="{ active: crumb.cid === currentCid }"
              @click="load(crumb.cid)"
            >
              {{ crumb.name }}
            </button>
          </template>
          <button
            class="btn btn-ghost btn-sm ml-auto"
            @click="showNewFolder = !showNewFolder"
          >
            <FolderPlus :size="14" />
            新建文件夹
          </button>
        </div>

        <div v-if="showNewFolder" class="new-folder-row">
          <input
            v-model="newFolderName"
            type="text"
            class="input"
            placeholder="输入新文件夹名称"
            @keyup.enter="handleCreateFolder"
          />
          <button class="btn btn-primary btn-sm" :disabled="creating || !newFolderName.trim()" @click="handleCreateFolder">
            <Loader2 v-if="creating" :size="14" class="spin" />
            创建
          </button>
        </div>

        <div v-if="error" class="alert alert-error modal-alert">
          {{ error }}
        </div>

        <div class="folder-list">
          <div v-if="loading" class="folder-empty">
            <Loader2 :size="20" class="spin" />
            <span>正在读取 115 目录...</span>
          </div>
          <div v-else-if="folders.length === 0" class="folder-empty">
            <span>当前目录下没有子文件夹，可直接选择此目录</span>
          </div>
          <button
            v-else
            v-for="folder in folders"
            :key="folder.cid"
            class="folder-row"
            @click="load(folder.cid)"
          >
            <Folder :size="18" class="folder-icon" />
            <span class="folder-name">{{ folder.name }}</span>
            <ChevronRight :size="15" class="folder-arrow" />
          </button>
        </div>

        <div class="modal-footer">
          <div class="manual-cid-group">
            <input
              v-model="manualCid"
              type="text"
              class="input input-sm"
              placeholder="或手动输入 CID"
              @keyup.enter="applyManualCid"
            />
            <button v-if="manualCid.trim()" class="btn btn-ghost btn-sm" @click="applyManualCid">
              使用 CID
            </button>
          </div>
          <div class="modal-actions">
            <button class="btn btn-ghost" @click="emit('close')">取消</button>
            <button class="btn btn-primary" @click="selectCurrent">
              <Check :size="16" />
              选择当前目录
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
