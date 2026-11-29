<template>
  <main class="agent-workspace">
    <div class="workspace-glow"></div>
    <header class="workspace-header">
      <button class="back-button" @click="goBack">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m15 18-6-6 6-6"/></svg>
        <span>对话列表</span>
      </button>
      <div class="workspace-title">
        <span class="workspace-mark" :style="{ background: engine.accent }">Z</span>
        <span><b>{{ engine.label }}</b><small>{{ engine.actionLanguage }} · 规划 · 执行</small></span>
      </div>
      <div class="header-tools">
        <label class="engine-picker">
          <span>引擎</span>
          <select :value="engine.key" @change="switchEngine($event.target.value)">
            <option v-for="item in engines" :key="item.key" :value="item.key">{{ item.shortLabel }}</option>
          </select>
        </label>
        <div class="session-label" v-if="sessionId"><i></i>{{ sessionId.slice(0,6).toUpperCase() }}</div>
      </div>
    </header>

    <section class="workspace-content">
      <div class="workspace-intro">
        <span>{{ engine.eyebrow }}</span>
        <p>{{ engine.bestFor }}</p>
      </div>
      <div v-if="runStats" class="run-stats">
        <span><i></i>{{ runStats.engine_label }}</span>
        <span>步数 <b>{{ runStats.steps }}</b></span>
        <span>工具调用 <b>{{ runStats.tool_calls }}</b></span>
        <span v-if="runStats.tool_errors">工具错误 <b>{{ runStats.tool_errors }}</b></span>
        <span>Token <b>{{ runStats.prompt_tokens + runStats.completion_tokens }}</b></span>
        <span>耗时 <b>{{ (runStats.duration_ms / 1000).toFixed(1) }}s</b></span>
      </div>
      <ChatRoom :messages="messages" :connection-status="connectionStatus" ai-type="super" :engine-label="engine.shortLabel" :loading="loadingMessages" @send-message="sendMessage" />
    </section>
  </main>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useHead } from '@vueuse/head'
import ChatRoom from '../components/ChatRoom.vue'
import { chatWithManus, getSessionMessages } from '../api'
import { ENGINE_LIST as engines, ENGINES, resolveEngine } from '../config/engines'

useHead({
  title: 'AI超级智能体 - ZZX AI Agent',
  meta: [{ name: 'description', content: '能够进行任务规划、深度推理与 MCP 工具调用的 AI 超级智能体。' }]
})

const router = useRouter()
const route = useRoute()
const messages = ref([])
const sessionId = ref(route.params.sessionId || '')
const connectionStatus = ref('disconnected')
const runStats = ref(null)
const loadingMessages = ref(false)
const engine = computed(() => resolveEngine(route.params.engine))
let eventSource = null

function welcomeText() {
  return {
    react: '你好，我是 AI 超级智能体（LangChain ReAct）。告诉我你的目标，我会分析问题、规划步骤，并在需要时调用工具完成任务。',
    toolcalling: '你好，我是 ToolCallingAgent。我会用结构化的工具调用一步步推进任务，并把同一套工具的执行轨迹完整呈现给你。',
    code: '你好，我是 CodeAgent。我会把 Python 当作动作语言，用代码编排工具、处理结果并推进任务。'
  }[engine.value.key]
}

function addWelcomeMessage() {
  addMessage(welcomeText(), false, '')
}

async function loadSessionMessages(sid) {
  sessionId.value = sid
  messages.value = []
  runStats.value = null
  loadingMessages.value = true
  try {
    if (sid) {
      const res = await getSessionMessages(sid)
      if (res.code === 0 && res.data) {
        for (const m of res.data) {
          messages.value.push({
            content: m.content,
            isUser: m.role === 'user',
            time: new Date(m.created_at || Date.now()).getTime(),
            type: m.role === 'user' ? '' : 'ai-final',
          })
        }
      }
    }
  } catch (e) { /* keep chat usable even if history fetch fails */ }
  finally {
    loadingMessages.value = false
  }
  // A freshly created session has no persisted messages yet. Show the engine
  // greeting instead of leaving the chat area in an empty loading state.
  if (messages.value.length === 0) addWelcomeMessage()
}

const addMessage = (content, isUser, type) => messages.value.push({ content, isUser, type: type || '', time: Date.now() })
const sendMessage = (message) => {
  addMessage(message, true, 'user-question')
  runStats.value = null
  if (eventSource) eventSource.close()
  connectionStatus.value = 'connecting'
  eventSource = chatWithManus(message, sessionId.value, engine.value.key)
  eventSource.onmessage = (event) => {
    const data = event.data
    if (data === '[THINKING]') return
    if (data === '[DONE]') {
      connectionStatus.value = 'disconnected'
      eventSource.close()
      return
    }
    if (!data) return
    if (data.startsWith('[THINK]')) addMessage(data.slice(7).trim(), false, 'ai-think')
    else if (data.startsWith('[CODE]')) addMessage('```python\n' + data.slice(6).trim() + '\n```', false, 'ai-code')
    else if (data.startsWith('[STEP]')) addMessage(data.slice(6).trim(), false, 'ai-step')
    else if (data.startsWith('[OBSERVE]')) addMessage(data.slice(9).trim(), false, 'ai-observe')
    else if (data.startsWith('[META]')) {
      try { runStats.value = JSON.parse(data.slice(6).trim()) } catch { /* ignore malformed metadata */ }
    }
    else if (data.startsWith('[FINAL]')) addMessage(data.slice(7).trim(), false, 'ai-final')
  }
  eventSource.onerror = (error) => {
    const requestHint = error.requestId ? `（请求编号：${error.requestId}）` : ''
    addMessage(`${error.message || '生成失败，请稍后重试'}${requestHint}`, false, 'ai-final')
    connectionStatus.value = 'error'
    eventSource.close()
  }
}
const switchEngine = (key) => router.push(ENGINES[key]?.path || '/super-agent')
const goBack = () => router.push(engine.value.path)
watch(() => route.params.sessionId, (newSid) => {
  if (newSid && newSid !== sessionId.value) loadSessionMessages(newSid)
})
watch(() => route.params.engine, (newEngine, oldEngine) => {
  // A session belongs to one engine; switching engine mid-session is invalid.
  // Route back to the session list instead of sending a request the backend
  // will reject with 409.
  if (oldEngine && newEngine !== oldEngine) {
    router.replace(ENGINES[newEngine]?.path || '/super-agent')
  }
})
onMounted(() => {
  if (!ENGINES[route.params.engine]) {
    router.replace('/super-agent')
    return
  }
  if (route.params.sessionId) loadSessionMessages(route.params.sessionId)
  else addWelcomeMessage()
})
onBeforeUnmount(() => { if (eventSource) eventSource.close() })
</script>

<style scoped>
.agent-workspace { position: relative; min-height: 100vh; overflow: hidden; background: linear-gradient(rgba(103,232,249,.02) 1px, transparent 1px), linear-gradient(90deg, rgba(103,232,249,.02) 1px, transparent 1px), #070b16; background-size: 52px 52px; }
.workspace-glow { position: absolute; width: 720px; height: 420px; top: -280px; left: 50%; transform: translateX(-50%); border-radius: 50%; background: #22d3ee; opacity: .09; filter: blur(120px); }
.workspace-header { position: relative; z-index: 2; height: 78px; display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; padding: 0 28px; background: rgba(7,11,22,.78); border-bottom: 1px solid var(--line); backdrop-filter: blur(16px); }
.back-button { justify-self: start; display: flex; align-items: center; gap: 8px; padding: 9px 11px; color: var(--muted); background: transparent; border: 0; border-radius: 10px; transition: .2s; }
.back-button svg { width: 18px; }.back-button:hover { color: var(--text); background: rgba(255,255,255,.04); }
.workspace-title { display: flex; align-items: center; gap: 11px; }
.workspace-title > span:last-child { display: flex; flex-direction: column; gap: 2px; }
.workspace-title b { font: 700 14px 'Manrope', sans-serif; }.workspace-title small { color: #617089; font-size: 10px; }
.workspace-mark { width: 34px; height: 34px; display: grid; place-items: center; color: #07101b; background: linear-gradient(135deg, var(--primary), var(--violet)); border-radius: 10px; font-weight: 800; }
.header-tools { justify-self: end; display: flex; align-items: center; gap: 14px; }
.engine-picker { display: flex; align-items: center; gap: 7px; padding: 5px 6px 5px 10px; background: rgba(255,255,255,.025); border: 1px solid var(--line); border-radius: 9px; }
.engine-picker span { color: #5f6c84; font-size: 8px; font-weight: 800; letter-spacing: .12em; }
.engine-picker select { padding: 4px 6px; color: #d5dfef; background: #0c1424; border: 1px solid var(--line); border-radius: 6px; font-size: 11px; outline: none; }
.session-label { justify-self: end; display: flex; align-items: center; gap: 7px; color: #64718a; font-size: 9px; font-weight: 700; letter-spacing: .12em; }
.session-label i { width: 5px; height: 5px; border-radius: 50%; background: var(--success); box-shadow: 0 0 8px var(--success); }
.workspace-content { position: relative; z-index: 1; width: min(1100px, calc(100% - 40px)); margin: 0 auto; padding: 26px 0 34px; }
.workspace-intro { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; color: #56637a; font-size: 10px; letter-spacing: .13em; }
.workspace-intro p { color: #68758c; font-size: 12px; letter-spacing: 0; }
.run-stats { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.run-stats span { display: flex; align-items: center; gap: 6px; padding: 6px 9px; color: #66738b; background: rgba(255,255,255,.025); border: 1px solid var(--line); border-radius: 8px; font-size: 9px; font-weight: 700; letter-spacing: .06em; }
.run-stats i { width: 5px; height: 5px; border-radius: 50%; background: var(--primary); box-shadow: 0 0 7px var(--primary); }
.run-stats b { color: #c5d0e2; font-size: 10px; }
@media (max-width: 700px) {
  .workspace-header { height: 64px; grid-template-columns: 1fr auto; padding: 0 14px; }.workspace-title { display: none; }
  .session-label { display: none; }.engine-picker { padding-left: 8px; }
  .back-button { padding-left: 0; }.workspace-content { width: calc(100% - 20px); padding: 14px 0 10px; }
  .workspace-intro { display: none; }
}
</style>
