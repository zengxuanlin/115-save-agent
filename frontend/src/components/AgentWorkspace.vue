<script setup lang="ts">
import { nextTick, ref } from 'vue'
import {
  Send,
  Trash2,
  Sparkles,
  Regex,
  AlertTriangle,
  Wrench,
  ChevronDown,
  ChevronUp,
  Loader2,
  Settings,
  Magnet,
  Share2,
  Globe,
  FolderSync,
  Activity,
} from 'lucide-vue-next'
import PreviewCard from './PreviewCard.vue'
import OrganizeCard from './OrganizeCard.vue'
import OfflineTasksModal from './OfflineTasksModal.vue'
import { analyzeMessage, planOrganize } from '../services/api'
import { useSettings } from '../composables/useSettings'
import type { ChatMessage, ExecuteOrganizeResultItem, ExecuteResultItem } from '../types'

const emit = defineEmits<{
  (e: 'open-settings'): void
}>()

const { settings, hasCookie, hasLlm } = useSettings()

const messages = ref<ChatMessage[]>([])
const draft = ref('')
const sending = ref(false)
const scrollArea = ref<HTMLElement | null>(null)
const openTraces = ref<Record<string, boolean>>({})
const offlineModalOpen = ref(false)

const examples = [
  {
    label: '磁力离线下载',
    icon: Magnet,
    text: '帮我离线下载这个磁力：\nmagnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=Ubuntu-24.04-Desktop-amd64.iso',
  },
  {
    label: '115 分享转存 + 提取码',
    icon: Share2,
    text: '转存这个 115 分享到我的网盘：\nhttps://115.com/s/sw3example 提取码：abcd',
  },
  {
    label: '杂乱文本 / 网页提取',
    icon: Globe,
    text: '从这个页面帮我提取里面的下载链接并整理好：\nhttps://example.com/resource-post',
  },
]

function scrollToBottom() {
  nextTick(() => {
    if (scrollArea.value) {
      scrollArea.value.scrollTop = scrollArea.value.scrollHeight
    }
  })
}

function isOrganizeCommand(text: string): boolean {
  const hasLink = /https?:\/\/|magnet:\?|ed2k:\/\//i.test(text)
  if (hasLink) return false
  return /整理|归类|重命名/.test(text)
}

async function triggerOrganize(instruction = '') {
  if (!hasCookie.value || sending.value) return
  const label = instruction.trim() || `扫描并整理默认目录「${settings.defaultFolder.name}」`
  messages.value.push({
    id: `u-${Date.now()}`,
    role: 'user',
    content: label,
    createdAt: Date.now(),
  })
  sending.value = true
  scrollToBottom()

  try {
    const res = await planOrganize(instruction)
    messages.value.push({
      id: `o-${Date.now()}`,
      role: 'assistant',
      content: res.reply,
      mode: res.mode,
      organizeItems: res.items,
      organizeResults: {},
      warnings: res.warnings,
      toolTraces: res.tool_traces,
      createdAt: Date.now(),
    })
  } catch (err) {
    messages.value.push({
      id: `e-${Date.now()}`,
      role: 'assistant',
      content: '扫描整理默认目录时出现错误。',
      warnings: [err instanceof Error ? err.message : String(err)],
      createdAt: Date.now(),
    })
  } finally {
    sending.value = false
    scrollToBottom()
  }
}

async function sendMessage(overrideText?: string) {
  const content = (overrideText ?? draft.value).trim()
  if (!content || sending.value) return

  if (hasCookie.value && isOrganizeCommand(content)) {
    if (overrideText === undefined) draft.value = ''
    await triggerOrganize(content)
    return
  }

  const history = messages.value.slice(-8).map((m) => ({
    role: m.role,
    content: m.content,
  }))

  messages.value.push({
    id: `u-${Date.now()}`,
    role: 'user',
    content,
    createdAt: Date.now(),
  })
  if (overrideText === undefined) {
    draft.value = ''
  }
  sending.value = true
  scrollToBottom()

  try {
    const res = await analyzeMessage({ message: content, history })
    messages.value.push({
      id: `a-${Date.now()}`,
      role: 'assistant',
      content: res.reply,
      mode: res.mode,
      tasks: res.tasks,
      warnings: res.warnings,
      toolTraces: res.tool_traces,
      executionResults: {},
      createdAt: Date.now(),
    })
  } catch (err) {
    messages.value.push({
      id: `e-${Date.now()}`,
      role: 'assistant',
      content: '解析过程中出现错误，请检查后端服务是否已启动。',
      warnings: [err instanceof Error ? err.message : String(err)],
      createdAt: Date.now(),
    })
  } finally {
    sending.value = false
    scrollToBottom()
  }
}

function handleKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    sendMessage()
  }
}

function handleExecuted(msgId: string, results: Record<string, ExecuteResultItem>) {
  const msg = messages.value.find((m) => m.id === msgId)
  if (msg) {
    msg.executionResults = results
  }
}

function handleOrganizeExecuted(
  msgId: string,
  results: Record<string, ExecuteOrganizeResultItem>,
) {
  const msg = messages.value.find((m) => m.id === msgId)
  if (msg) {
    msg.organizeResults = results
  }
}

function clearChat() {
  messages.value = []
}
</script>

<template>
  <div class="workspace">
    <div v-if="!hasCookie" class="setup-banner">
      <div class="setup-banner-text">
        <AlertTriangle :size="18" />
        <span>尚未配置 115 Cookie。你可以先体验链接解析预览，但转存或离线下载前请先前往设置页填写 Cookie。</span>
      </div>
      <button class="btn btn-primary btn-sm" @click="emit('open-settings')">
        <Settings :size="14" />
        去设置
      </button>
    </div>

    <div ref="scrollArea" class="chat-scroll">
      <div v-if="messages.length === 0" class="empty-state">
        <div class="empty-icon">
          <Sparkles :size="28" />
        </div>
        <h2>115 Save Agent 工作台</h2>
        <p class="empty-desc">
          两阶段智能入库：先粘贴磁力 / ed2k / 115 分享链接统一保存到<strong>默认目录</strong>；<br />
          文件入库后点击「扫描并整理默认目录」，Agent 会读取真实文件名、调用 TMDB 规范命名并移动到 <code>movie</code> / <code>tv</code> 等分类目录。
        </p>
        <div class="example-grid">
          <button
            v-for="ex in examples"
            :key="ex.label"
            class="example-card"
            @click="draft = ex.text"
          >
            <component :is="ex.icon" :size="18" class="example-icon" />
            <span class="example-label">{{ ex.label }}</span>
            <span class="example-preview">点击填入示例</span>
          </button>
        </div>
      </div>

      <div v-else class="message-list">
        <div
          v-for="msg in messages"
          :key="msg.id"
          class="message-row"
          :class="msg.role === 'user' ? 'msg-user' : 'msg-assistant'"
        >
          <div class="bubble">
            <div v-if="msg.role === 'assistant' && msg.mode" class="msg-meta">
              <span class="mode-badge" :class="msg.mode === 'llm' ? 'mode-llm' : 'mode-regex'">
                <Sparkles v-if="msg.mode === 'llm'" :size="12" />
                <Regex v-else :size="12" />
                {{ msg.mode === 'llm' ? 'LLM Agent' : '规则解析' }}
              </span>
            </div>

            <div class="msg-text">{{ msg.content }}</div>

            <div v-if="msg.warnings && msg.warnings.length > 0" class="msg-warnings">
              <div v-for="(w, i) in msg.warnings" :key="i" class="alert alert-warning">
                <AlertTriangle :size="14" />
                <span>{{ w }}</span>
              </div>
            </div>

            <div v-if="msg.toolTraces && msg.toolTraces.length > 0" class="traces-box">
              <button
                class="traces-toggle"
                @click="openTraces[msg.id] = !openTraces[msg.id]"
              >
                <Wrench :size="13" />
                <span>执行步骤（{{ msg.toolTraces.length }}）</span>
                <ChevronUp v-if="openTraces[msg.id]" :size="13" />
                <ChevronDown v-else :size="13" />
              </button>
              <ul v-if="openTraces[msg.id]" class="traces-list">
                <li v-for="(tr, i) in msg.toolTraces" :key="i">
                  <code>{{ tr.tool }}</code>
                  <span>{{ tr.summary }}</span>
                </li>
              </ul>
            </div>

            <PreviewCard
              v-if="msg.tasks && msg.tasks.length > 0"
              :tasks="msg.tasks"
              :execution-results="msg.executionResults"
              @executed="(res) => handleExecuted(msg.id, res)"
              @open-settings="emit('open-settings')"
              @organize-default="triggerOrganize()"
            />

            <OrganizeCard
              v-if="msg.organizeItems && msg.organizeItems.length > 0"
              :items="msg.organizeItems"
              :organize-results="msg.organizeResults"
              @executed="(res) => handleOrganizeExecuted(msg.id, res)"
              @open-settings="emit('open-settings')"
            />
          </div>
        </div>

        <div v-if="sending" class="message-row msg-assistant">
          <div class="bubble thinking-bubble">
            <Loader2 :size="16" class="spin" />
            <span>{{ hasLlm ? 'Agent 正在分析并匹配目录...' : '正在提取链接并预检资源...' }}</span>
          </div>
        </div>
      </div>
    </div>

    <div class="composer">
      <div class="composer-inner">
        <textarea
          v-model="draft"
          class="composer-input"
          rows="3"
          placeholder="粘贴磁力 / ed2k / 115分享链接+提取码 / 杂乱文本 / 公开网页 URL...（Enter 发送，Shift+Enter 换行）"
          @keydown="handleKeydown"
        ></textarea>
        <div class="composer-actions">
          <button
            v-if="messages.length > 0"
            class="btn btn-ghost btn-sm"
            title="清空对话"
            @click="clearChat"
          >
            <Trash2 :size="15" />
            清空
          </button>
          <button
            class="btn btn-ghost btn-sm"
            :disabled="!hasCookie"
            title="查看 115 离线下载任务列表与进度"
            @click="offlineModalOpen = true"
          >
            <Activity :size="15" />
            离线进度
          </button>
          <button
            class="btn btn-ghost btn-sm"
            :disabled="!hasCookie || sending"
            :title="`扫描「${settings.defaultFolder.name}」并生成 TMDB 命名与分类移动预览`"
            @click="triggerOrganize()"
          >
            <FolderSync :size="15" />
            扫描并整理默认目录
          </button>
          <span class="composer-mode-tip">
            当前模式：{{ hasLlm ? 'LLM 智能分析（失败自动回退规则）' : '正则规则解析（可在设置页接入 LLM）' }}
          </span>
          <button
            class="btn btn-primary"
            :disabled="!draft.trim() || sending"
            @click="sendMessage()"
          >
            <Loader2 v-if="sending" :size="16" class="spin" />
            <Send v-else :size="16" />
            解析
          </button>
        </div>
      </div>
    </div>

    <OfflineTasksModal
      :open="offlineModalOpen"
      @close="offlineModalOpen = false"
      @organize-default="triggerOrganize()"
    />
  </div>
</template>
