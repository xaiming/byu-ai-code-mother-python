<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  Check, ChevronDown, CircleAlert, Clock3,
  Database, Layers3, LoaderCircle, Monitor, RefreshCw, Zap,
} from '@lucide/vue'
import { checkServices, type Services } from './api/health'

const services = [
  { key: 'api', name: 'FastAPI', icon: Zap, role: '后端接口', method: 'GET /api/health/',
    detail: '从浏览器发起请求，收到 healthy 即表示接口可用。', hint: '请检查后端进程和 Vite 代理地址。' },
  { key: 'mysql', name: 'MySQL', icon: Database, role: '关系型数据库', method: 'SELECT 1',
    detail: '后端通过 SQLAlchemy 连接业务数据库并执行查询。', hint: '请检查 MySQL 容器、数据库名称和连接凭据。' },
  { key: 'redis', name: 'Redis', icon: Layers3, role: '缓存服务', method: 'PING',
    detail: '后端向 Redis 发送 PING，等待服务器响应。', hint: '请检查 Redis 容器及 REDIS_URL 配置。' },
  { key: 'workflow', name: 'Redis 8', icon: Layers3, role: '工作流存储', method: 'PING',
    detail: '检查工作流检查点服务和事件流连接。', hint: '请检查 workflow-redis、模型密钥及工作流配置。' },
] as const

const results = ref<Services>()
const loading = ref(false)
const auto = ref(true)
const expanded = ref<string>()
const updated = ref('')
const online = computed(() => services.filter(s => results.value?.[s.key]?.ok).length)
const disabled = computed(() => !!results.value?.mysql && !results.value.workflow)
const enabledCount = computed(() => services.length - Number(disabled.value))
const allReady = computed(() => online.value === enabledCount.value)
const summary = computed(() => {
  if (!results.value) return '正在检测服务'
  if (allReady.value) return '所有服务运行正常'
  if (!results.value.api.ok) return '后端接口不可用'
  if (!results.value.mysql) return '无法获取依赖状态'
  return '部分服务不可用'
})

let timer: number
async function refresh() {
  if (loading.value) return
  loading.value = true
  try {
    results.value = await checkServices()
    updated.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  refresh()
  timer = window.setInterval(() => {
    if (auto.value && !document.hidden) refresh()
  }, 30000)
})
onUnmounted(() => window.clearInterval(timer))
</script>

<template>
  <main>
    <div class="toolbar">
      <h1>服务状态</h1>
      <span class="environment"><Monitor :size="14" />本地开发</span>
      <button class="refresh" :disabled="loading" @click="refresh">
        <RefreshCw :size="16" :class="{ spin: loading }" />{{ loading ? '检测中' : '立即检测' }}
      </button>
    </div>

    <section class="overview" aria-live="polite">
      <img src="/stack.svg" alt="" />
      <div class="summary">
        <span class="indicator" :class="{ issue: results && !allReady }">
          <LoaderCircle v-if="!results" class="spin" />
          <Check v-else-if="allReady" :stroke-width="3" />
          <CircleAlert v-else />
        </span>
        <h2>{{ summary }}</h2>
      </div>
      <p>{{ results ? online : '–' }} / {{ enabledCount }} 项服务可用</p>
    </section>

    <section class="panel" aria-label="服务详情">
      <div class="panel-heading">
        <h2>服务详情</h2>
        <button role="switch" :aria-checked="auto" class="switch" @click="auto = !auto">
          每 30 秒自动检测 <span></span>
        </button>
      </div>
      <div class="grid labels">
        <span>服务名称</span><span class="method">检测方式</span><span>响应时间</span><span>状态</span>
      </div>
      <div v-for="s in services" :key="s.key" class="service">
        <button class="grid row" :aria-expanded="expanded === s.key"
          @click="expanded = expanded === s.key ? undefined : s.key">
          <span class="name">
            <span :class="['icon', s.key]"><component :is="s.icon" :size="22" /></span>
            <span><strong>{{ s.name }}</strong><small>{{ s.role }}</small></span>
          </span>
          <code class="method">{{ s.method }}</code>
          <span class="latency">{{ results?.[s.key]?.ok ? results[s.key]!.latency_ms.toFixed(1) + ' ms' : '—' }}</span>
          <span class="badge" :class="!results?.[s.key] ? '' : results[s.key]?.ok ? 'ok' : 'failed'">
            {{ !results ? '检测中' : s.key === 'workflow' && disabled ? '未启用' : !results[s.key] ? '未知' : results[s.key]?.ok ? '正常' : '异常' }}
          </span>
          <ChevronDown class="caret" :size="17" />
        </button>
        <div v-if="expanded === s.key" class="details">
          <code>{{ s.method }}</code> {{ s.detail }}
          <strong v-if="s.key === 'workflow' && disabled">配置模型密钥并启用工作流执行器后可检测。</strong>
          <strong v-else-if="results && !results[s.key]">请先确认就绪接口可用。</strong>
          <strong v-else-if="results && !results[s.key]?.ok">{{ s.hint }}</strong>
        </div>
      </div>
    </section>
    <footer><Clock3 :size="14" /> 上次检测 {{ updated || '—' }}</footer>
  </main>
</template>
