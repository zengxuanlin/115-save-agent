<script setup lang="ts">
import { ref } from 'vue'
import {
  ShieldCheck,
  Eye,
  EyeOff,
  CheckCircle2,
  XCircle,
  Loader2,
  FolderOpen,
  Plus,
  Trash2,
  Sparkles,
  ChevronDown,
  ChevronUp,
  Film,
} from 'lucide-vue-next'
import FolderPickerModal from './FolderPickerModal.vue'
import { useSettings } from '../composables/useSettings'
import { testLlm, testTmdb, verifyCookie } from '../services/api'
import type { FolderItem } from '../types'

const { settings, hasCookie, hasLlm, hasTmdb, clearSensitiveData, addCategory, removeCategory } =
  useSettings()

const showCookie = ref(false)
const showApiKey = ref(false)
const showTmdbKey = ref(false)
const showCookieHelp = ref(false)

const verifying = ref(false)
const verifyError = ref('')

const testingLlm = ref(false)
const llmTestMsg = ref('')
const llmTestOk = ref<boolean | null>(null)

const testingTmdb = ref(false)
const tmdbTestMsg = ref('')
const tmdbTestOk = ref<boolean | null>(null)

const clearDone = ref(false)

// Folder picker state
const pickerOpen = ref(false)
const pickerMode = ref<'default' | string>('default') // 'default' or category id
const pickerInitialCid = ref('0')

function openDefaultFolderPicker() {
  pickerMode.value = 'default'
  pickerInitialCid.value = settings.defaultFolder.cid || '0'
  pickerOpen.value = true
}

function openCategoryFolderPicker(catId: string, currentCid: string) {
  pickerMode.value = catId
  pickerInitialCid.value = currentCid || '0'
  pickerOpen.value = true
}

function handleFolderSelected(folder: FolderItem) {
  if (pickerMode.value === 'default') {
    settings.defaultFolder = { cid: folder.cid, name: folder.name }
  } else {
    const cat = settings.categories.find((c) => c.id === pickerMode.value)
    if (cat) {
      cat.cid = folder.cid
      cat.folder_name = folder.name
    }
  }
}

async function handleVerifyCookie() {
  if (!hasCookie.value || verifying.value) return
  verifying.value = true
  verifyError.value = ''
  try {
    const info = await verifyCookie()
    settings.cookieVerifiedInfo = {
      ...info,
      verified_at: new Date().toLocaleString(),
    }
  } catch (err) {
    settings.cookieVerifiedInfo = null
    verifyError.value = err instanceof Error ? err.message : String(err)
  } finally {
    verifying.value = false
  }
}

async function handleTestLlm() {
  if (!hasLlm.value || testingLlm.value) return
  testingLlm.value = true
  llmTestMsg.value = ''
  llmTestOk.value = null
  try {
    const res = await testLlm()
    llmTestOk.value = res.ok
    llmTestMsg.value = res.message
  } catch (err) {
    llmTestOk.value = false
    llmTestMsg.value = err instanceof Error ? err.message : String(err)
  } finally {
    testingLlm.value = false
  }
}

async function handleTestTmdb() {
  if (!hasTmdb.value || testingTmdb.value) return
  testingTmdb.value = true
  tmdbTestMsg.value = ''
  tmdbTestOk.value = null
  try {
    const res = await testTmdb()
    tmdbTestOk.value = res.ok
    tmdbTestMsg.value = res.message
  } catch (err) {
    tmdbTestOk.value = false
    tmdbTestMsg.value = err instanceof Error ? err.message : String(err)
  } finally {
    testingTmdb.value = false
  }
}

function applyTmdbPreset(preset: 'official' | 'mirror') {
  if (preset === 'official') {
    settings.tmdb.baseUrl = 'https://api.themoviedb.org/3'
  } else {
    settings.tmdb.baseUrl = 'https://api.tmdb.org/3'
  }
}

const zhipuModels = ['glm-4-flash', 'glm-4.5-flash', 'glm-4-plus', 'glm-4.5']

function applyPreset(preset: 'zhipu' | 'deepseek' | 'openai' | 'ollama') {
  if (preset === 'zhipu') {
    settings.llm.baseUrl = 'https://open.bigmodel.cn/api/paas/v4'
    settings.llm.model = 'glm-4-flash'
  } else if (preset === 'deepseek') {
    settings.llm.baseUrl = 'https://api.deepseek.com/v1'
    settings.llm.model = 'deepseek-chat'
  } else if (preset === 'openai') {
    settings.llm.baseUrl = 'https://api.openai.com/v1'
    settings.llm.model = 'gpt-4o-mini'
  } else {
    settings.llm.baseUrl = 'http://127.0.0.1:11434/v1'
    settings.llm.model = 'qwen2.5:7b'
    if (!settings.llm.apiKey) settings.llm.apiKey = 'ollama'
  }
}

function updateKeywords(catId: string, raw: string) {
  const cat = settings.categories.find((c) => c.id === catId)
  if (!cat) return
  cat.keywords = raw
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter(Boolean)
}

function handleClearSensitive() {
  clearSensitiveData()
  verifyError.value = ''
  llmTestMsg.value = ''
  llmTestOk.value = null
  tmdbTestMsg.value = ''
  tmdbTestOk.value = null
  clearDone.value = true
  setTimeout(() => {
    clearDone.value = false
  }, 2000)
}
</script>

<template>
  <div class="settings-page">
    <div class="privacy-banner">
      <ShieldCheck :size="20" class="privacy-icon" />
      <div>
        <strong>隐私与安全说明</strong>
        <p>
          你的 115 Cookie、LLM API Key、TMDB API Key 与目录配置<strong>仅保存在当前浏览器的 localStorage</strong> 中，
          不会写入本地代码、配置文件或后端数据库。每次请求时仅通过 HTTP 请求头临时透传给 FastAPI 转发。
        </p>
      </div>
    </div>

    <!-- Section 1: 115 Cookie -->
    <section class="settings-card">
      <div class="card-head">
        <div>
          <h3>115 网盘 Cookie</h3>
          <p class="card-desc">用于验证登录态、浏览目录、创建文件夹、预检与转存分享及提交离线下载。</p>
        </div>
        <button class="btn btn-primary btn-sm" :disabled="!hasCookie || verifying" @click="handleVerifyCookie">
          <Loader2 v-if="verifying" :size="14" class="spin" />
          <span>{{ verifying ? '验证中...' : '验证登录状态' }}</span>
        </button>
      </div>

      <div class="field-group">
        <div class="field-label-row">
          <label class="field-label">Cookie 字符串</label>
          <button class="link-btn btn-inline" @click="showCookie = !showCookie">
            <EyeOff v-if="showCookie" :size="14" />
            <Eye v-else :size="14" />
            {{ showCookie ? '隐藏' : '显示明文' }}
          </button>
        </div>
        <input
          v-if="!showCookie"
          v-model="settings.cookie"
          type="password"
          class="input"
          autocomplete="off"
          placeholder="粘贴从 115.com 复制的完整 Cookie（如 UID=...; CID=...; SEID=...）"
        />
        <textarea
          v-else
          v-model="settings.cookie"
          class="input textarea"
          rows="3"
          autocomplete="off"
          placeholder="粘贴从 115.com 复制的完整 Cookie（如 UID=...; CID=...; SEID=...）"
        ></textarea>
      </div>

      <div v-if="settings.cookieVerifiedInfo" class="verify-box verify-ok">
        <CheckCircle2 :size="18" />
        <div class="verify-details">
          <strong>
            已登录：{{ settings.cookieVerifiedInfo.user_name || settings.cookieVerifiedInfo.user_id }}
            <span v-if="settings.cookieVerifiedInfo.vip" class="vip-tag">VIP</span>
          </strong>
          <div class="verify-sub">
            <span>UID: {{ settings.cookieVerifiedInfo.user_id }}</span>
            <span v-if="settings.cookieVerifiedInfo.space_info?.remain_text">
              · 可用空间 {{ settings.cookieVerifiedInfo.space_info.remain_text }}
              / 总 {{ settings.cookieVerifiedInfo.space_info.total_text }}
            </span>
            <span>· 验证于 {{ settings.cookieVerifiedInfo.verified_at }}</span>
          </div>
        </div>
      </div>

      <div v-if="verifyError" class="alert alert-error">
        <XCircle :size="16" />
        <span>{{ verifyError }}</span>
      </div>

      <div class="help-collapse">
        <button class="traces-toggle" @click="showCookieHelp = !showCookieHelp">
          <span>如何获取 115 Cookie？</span>
          <ChevronUp v-if="showCookieHelp" :size="14" />
          <ChevronDown v-else :size="14" />
        </button>
        <ol v-if="showCookieHelp" class="help-steps">
          <li>在浏览器登录 <code>https://115.com</code>。</li>
          <li>按 <code>F12</code> 打开开发者工具，切换到 <strong>Network（网络）</strong> 标签页。</li>
          <li>刷新页面，任选一条 <code>115.com</code> 或 <code>webapi.115.com</code> 的请求。</li>
          <li>在 Request Headers 中找到 <code>Cookie</code>，复制完整内容粘贴到上方输入框即可（包含 <code>UID</code>、<code>CID</code>、<code>SEID</code> 等字段）。</li>
        </ol>
      </div>
    </section>

    <!-- Section 2: Folder & Category Mappings -->
    <section class="settings-card">
      <div class="card-head">
        <div>
          <h3>默认保存目录与分类映射</h3>
          <p class="card-desc">第 1 阶段：资源先统一保存到默认目录；第 2 阶段：点击「扫描并整理默认目录」，Agent 会读取真实文件名、调用 TMDB 规范命名并移动到对应分类目录（如 movie、tv）。</p>
        </div>
      </div>

      <div class="default-folder-row">
        <div>
          <div class="field-label">默认目录</div>
          <div class="folder-current">
            <FolderOpen :size="16" />
            <span>{{ settings.defaultFolder.name }}</span>
            <code>CID: {{ settings.defaultFolder.cid }}</code>
          </div>
        </div>
        <button
          class="btn btn-ghost btn-sm"
          :disabled="!hasCookie"
          @click="openDefaultFolderPicker"
        >
          <FolderOpen :size="14" />
          浏览选择
        </button>
      </div>

      <div class="cat-section">
        <div class="cat-head">
          <span class="field-label">分类目录映射（可选）</span>
          <button class="btn btn-ghost btn-sm" @click="addCategory()">
            <Plus :size="14" />
            添加分类
          </button>
        </div>

        <div v-if="settings.categories.length === 0" class="cat-empty">
          暂未配置分类映射。例如可添加「电影 → /影视/电影，关键词：1080p, 4K, BluRay, 电影」。
        </div>

        <div v-else class="cat-list">
          <div v-for="cat in settings.categories" :key="cat.id" class="cat-row">
            <input v-model="cat.name" type="text" class="input input-sm" placeholder="分类名（如 电影）" />
            <input
              :value="cat.keywords.join(', ')"
              type="text"
              class="input input-sm"
              placeholder="关键词，逗号分隔（如 4K, BluRay）"
              @input="updateKeywords(cat.id, ($event.target as HTMLInputElement).value)"
            />
            <button
              class="folder-chip"
              :disabled="!hasCookie"
              @click="openCategoryFolderPicker(cat.id, cat.cid)"
            >
              <FolderOpen :size="13" />
              <span>{{ cat.folder_name || '根目录' }}</span>
            </button>
            <button class="icon-btn icon-btn-sm text-danger" title="删除分类" @click="removeCategory(cat.id)">
              <Trash2 :size="15" />
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- Section 3: TMDB Media Naming -->
    <section class="settings-card">
      <div class="card-head">
        <div>
          <h3>
            <Film :size="16" class="inline-tmdb" />
            TMDB 媒体命名设置（可选）
          </h3>
          <p class="card-desc">
            当影视资源名称不含 <code>{tmdbid-xxxx}</code> 时，Agent 会自动调用 TMDB 工具匹配并统一命名子目录为
            <code>片名(年份){tmdbid-xxxx}</code>（例如：<code>蜘蛛侠(2002){tmdbid-557}</code>）。
          </p>
        </div>
        <button class="btn btn-primary btn-sm" :disabled="!hasTmdb || testingTmdb" @click="handleTestTmdb">
          <Loader2 v-if="testingTmdb" :size="14" class="spin" />
          <span>{{ testingTmdb ? '测试中...' : '测试连接' }}</span>
        </button>
      </div>

      <div class="preset-row">
        <span class="preset-label">快速填充：</span>
        <button class="btn btn-ghost btn-sm" @click="applyTmdbPreset('official')">TMDB 官方</button>
        <button class="btn btn-ghost btn-sm" @click="applyTmdbPreset('mirror')">TMDB 镜像 (api.tmdb.org)</button>
      </div>

      <div class="field-group">
        <label class="field-label">TMDB 接口地址 (Base URL)</label>
        <input
          v-model="settings.tmdb.baseUrl"
          type="text"
          class="input"
          placeholder="例如：https://api.themoviedb.org/3"
        />
      </div>

      <div class="field-group">
        <div class="field-label-row">
          <label class="field-label">TMDB API Key（自动兼容 v3 Key 与 v4 Read Access Token）</label>
          <button class="link-btn btn-inline" @click="showTmdbKey = !showTmdbKey">
            <EyeOff v-if="showTmdbKey" :size="14" />
            <Eye v-else :size="14" />
            {{ showTmdbKey ? '隐藏' : '显示明文' }}
          </button>
        </div>
        <input
          v-model="settings.tmdb.apiKey"
          :type="showTmdbKey ? 'text' : 'password'"
          class="input"
          autocomplete="off"
          placeholder="填入 TMDB v3 API Key 或 v4 Read Access Token (eyJ...)"
        />
      </div>

      <div class="field-group">
        <label class="field-label">TMDB 代理地址（可选，HTTP/HTTPS）</label>
        <input
          v-model="settings.tmdb.proxy"
          type="text"
          class="input"
          autocomplete="off"
          placeholder="留空则自动跟随系统代理或直连，例如：http://127.0.0.1:7897"
        />
        <span class="card-desc">仅作用于 TMDB 接口请求，填写后会覆盖系统代理设置（支持 http:// 与 https://）。</span>
      </div>

      <div
        v-if="tmdbTestMsg"
        class="alert"
        :class="tmdbTestOk ? 'alert-success' : 'alert-error'"
      >
        <CheckCircle2 v-if="tmdbTestOk" :size="16" />
        <XCircle v-else :size="16" />
        <span>{{ tmdbTestMsg }}</span>
      </div>
    </section>

    <!-- Section 4: LLM Settings -->
    <section class="settings-card">
      <div class="card-head">
        <div>
          <h3>
            <Sparkles :size="16" class="inline-sparkle" />
            LLM 大模型设置（可选，OpenAI 兼容接口）
          </h3>
          <p class="card-desc">不配置也可使用内置正则快速解析；配置后可理解复杂自然语言、智能归类与调用目录工具。</p>
        </div>
        <button class="btn btn-primary btn-sm" :disabled="!hasLlm || testingLlm" @click="handleTestLlm">
          <Loader2 v-if="testingLlm" :size="14" class="spin" />
          <span>{{ testingLlm ? '测试中...' : '测试连接' }}</span>
        </button>
      </div>

      <div class="preset-row">
        <span class="preset-label">快速填充：</span>
        <button class="btn btn-ghost btn-sm" @click="applyPreset('zhipu')">智谱 AI (GLM)</button>
        <button class="btn btn-ghost btn-sm" @click="applyPreset('deepseek')">DeepSeek</button>
        <button class="btn btn-ghost btn-sm" @click="applyPreset('openai')">OpenAI</button>
        <button class="btn btn-ghost btn-sm" @click="applyPreset('ollama')">Ollama 本地</button>
      </div>

      <div v-if="settings.llm.baseUrl.includes('bigmodel.cn')" class="preset-row">
        <span class="preset-label">智谱常用模型：</span>
        <button
          v-for="m in zhipuModels"
          :key="m"
          class="btn btn-sm"
          :class="settings.llm.model === m ? 'btn-primary' : 'btn-ghost'"
          @click="settings.llm.model = m"
        >
          {{ m }}
        </button>
      </div>

      <div class="llm-grid">
        <div class="field-group">
          <label class="field-label">Base URL</label>
          <input
            v-model="settings.llm.baseUrl"
            type="text"
            class="input"
            placeholder="例如：https://open.bigmodel.cn/api/paas/v4 或 https://api.deepseek.com/v1"
          />
        </div>
        <div class="field-group">
          <label class="field-label">Model 名称</label>
          <input
            v-model="settings.llm.model"
            type="text"
            class="input"
            placeholder="例如：glm-4-flash / deepseek-chat / gpt-4o-mini"
          />
        </div>
      </div>

      <div class="field-group">
        <div class="field-label-row">
          <label class="field-label">API Key</label>
          <button class="link-btn btn-inline" @click="showApiKey = !showApiKey">
            <EyeOff v-if="showApiKey" :size="14" />
            <Eye v-else :size="14" />
            {{ showApiKey ? '隐藏' : '显示明文' }}
          </button>
        </div>
        <input
          v-model="settings.llm.apiKey"
          :type="showApiKey ? 'text' : 'password'"
          class="input"
          autocomplete="off"
          placeholder="sk-..."
        />
      </div>

      <div
        v-if="llmTestMsg"
        class="alert"
        :class="llmTestOk ? 'alert-success' : 'alert-error'"
      >
        <CheckCircle2 v-if="llmTestOk" :size="16" />
        <XCircle v-else :size="16" />
        <span>{{ llmTestMsg }}</span>
      </div>
    </section>

    <!-- Danger / Reset -->
    <section class="settings-card danger-card">
      <div>
        <h3>清除敏感数据</h3>
        <p class="card-desc">一键清除浏览器 localStorage 中保存的 115 Cookie、LLM API Key 与 TMDB API Key（保留目录与分类设置）。</p>
      </div>
      <div class="danger-actions">
        <span v-if="clearDone" class="text-success small-note">已清除</span>
        <button class="btn btn-danger btn-sm" @click="handleClearSensitive">
          <Trash2 :size="14" />
          清除 Cookie 与 API Keys
        </button>
      </div>
    </section>

    <FolderPickerModal
      :open="pickerOpen"
      :title="pickerMode === 'default' ? '选择默认保存目录' : '选择分类目标目录'"
      :initial-cid="pickerInitialCid"
      @close="pickerOpen = false"
      @select="handleFolderSelected"
    />
  </div>
</template>
