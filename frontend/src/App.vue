<script setup lang="ts">
import { ref } from 'vue'
import { Bot, Settings, Sparkles, Regex, Film } from 'lucide-vue-next'
import AgentWorkspace from './components/AgentWorkspace.vue'
import SettingsView from './components/SettingsView.vue'
import { useSettings } from './composables/useSettings'

const activeTab = ref<'agent' | 'settings'>('agent')
const { settings, hasCookie, hasLlm, hasTmdb } = useSettings()
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand">
        <div class="brand-logo" aria-label="Z">
          <svg viewBox="0 0 64 64" width="22" height="22" aria-hidden="true">
            <path
              d="M17 18h30L23 46h24"
              fill="none"
              stroke="currentColor"
              stroke-width="8"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </div>
        <div>
          <div class="brand-name">115 Save Agent</div>
          <div class="brand-sub">智能解析 · 预览确认 · 无状态透传</div>
        </div>
      </div>

      <nav class="nav-tabs" role="tablist">
        <button
          class="nav-tab"
          :class="{ active: activeTab === 'agent' }"
          role="tab"
          @click="activeTab = 'agent'"
        >
          <Bot :size="16" />
          Agent 工作台
        </button>
        <button
          class="nav-tab"
          :class="{ active: activeTab === 'settings' }"
          role="tab"
          @click="activeTab = 'settings'"
        >
          <Settings :size="16" />
          设置
        </button>
      </nav>

      <div class="status-pills">
        <button class="status-pill" :class="hasCookie ? 'pill-ok' : 'pill-warn'" @click="activeTab = 'settings'">
          <span class="dot"></span>
          <template v-if="settings.cookieVerifiedInfo">
            115: {{ settings.cookieVerifiedInfo.user_name || settings.cookieVerifiedInfo.user_id }}
          </template>
          <template v-else-if="hasCookie">115: 待验证</template>
          <template v-else>115: 未配置</template>
        </button>
        <button class="status-pill" :class="hasLlm ? 'pill-llm' : 'pill-muted'" @click="activeTab = 'settings'">
          <Sparkles v-if="hasLlm" :size="12" />
          <Regex v-else :size="12" />
          {{ hasLlm ? 'LLM 模式' : '规则模式' }}
        </button>
        <button class="status-pill" :class="hasTmdb ? 'pill-tmdb' : 'pill-muted'" @click="activeTab = 'settings'">
          <Film :size="12" />
          {{ hasTmdb ? 'TMDB 已启用' : 'TMDB 未配置' }}
        </button>
      </div>
    </header>

    <main class="main-area">
      <AgentWorkspace v-show="activeTab === 'agent'" @open-settings="activeTab = 'settings'" />
      <SettingsView v-show="activeTab === 'settings'" />
    </main>
  </div>
</template>
