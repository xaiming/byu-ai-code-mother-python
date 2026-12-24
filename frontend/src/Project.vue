<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import {
  ArrowLeft, Check, CodeXml, Copy, FileCode2, FolderOpen, LoaderCircle, Monitor,
  RefreshCw, Maximize2, Minimize2, RotateCw,
} from '@lucide/vue'
import { api, types, type Application, type Page } from './api/client'
import { fileTree, toolLabels, type Project, type Version } from './api/code'
import { nodeImageCount, planTaskCount } from './api/workflow'

import { active, subscribeTask, nodeLabels, taskLabel, type Task, type Action } from './api/runs'
import Chat from './Chat.vue'
import Preview from './Preview.vue'
import type { History } from './api/chat'

const props = defineProps<{ appId: number, autoStart: boolean }>()
const emit = defineEmits(['started'])
const history = ref<History>()
const tab = ref<'preview' | 'code'>('preview')
const expanded = ref(false)
const revision = ref(0)
let disposed = false
const base = '/apps/' + props.appId
const app = ref<Application>()
const project = ref<Project>()
const viewedId = ref<number>()
const versions = ref<Version[]>([])
const more = ref(false)
const busy = ref(false)
const running = ref(false)
const draft = ref<Record<string, string>>({})
const files = computed(() => running.value ? draft.value : project.value?.files ?? {})
const names = computed(() => Object.keys(files.value))
const tree = computed(() => fileTree(names.value))
const selected = ref('')
const content = computed(() => files.value[selected.value] ?? '')
const lineCount = computed(() => content.value.split('\n').length)
const panel = ref<HTMLElement>()
const instruction = ref('')
const copied = ref(false)
const error = ref('')
const question = ref('')
const progress = ref('')
const past = computed(() => !!project.value?.version && project.value.version.id !== versions.value[0]?.id)
let controller: AbortController | undefined
let current = ''
let readingText = false
let follow = true
let copyTimer: number

async function list(append = false) {
  const page = append ? Math.floor(versions.value.length / 20) + 1 : 1
  const data = await api<Page<Version>>(base + '/code/versions?page=' + page)
  versions.value = append ? [...versions.value, ...data.items] : data.items
  more.value = data.total > versions.value.length
}

function select(path: string, auto = false) {
  selected.value = path
  follow = auto || path === current
  copied.value = false
  if (panel.value) panel.value.scrollTop = panel.value.scrollLeft = 0
}

async function older() {
  if (!history.value?.nextBefore || busy.value || running.value) return
  busy.value = true
  try {
    const page = await api<History>(base + '/chat/history?before=' + history.value.nextBefore)
    page.items.push(...history.value.items)
    history.value = page
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

async function load(version?: number) {
  busy.value = true
  error.value = ''
  try {
    if (!app.value) app.value = await api<Application>(base)
    // Keep history accessible even if the selected snapshot fails integrity checks.
    if (!version) {
      await list()
      history.value = await api<History>(base + '/chat/history')
    }
    viewedId.value = version ?? versions.value[0]?.id
    const result = await api<Project>(base + '/code' + (viewedId.value ? '?version=' + viewedId.value : ''))
    if (!result.version && !history.value?.items.length && !project.value && !instruction.value) instruction.value = app.value.initPrompt
    project.value = result
    tab.value = 'preview'
    select('index.html')
  } catch (e) {
    project.value = undefined
    error.value = (e as Error).message
  }
  finally { busy.value = false }
}

async function changeVersion(event: Event) {
  const picker = event.target as HTMLSelectElement
  if (picker.value !== 'more') return load(Number(picker.value))
  picker.value = String(viewedId.value)
  busy.value = true
  try { await list(true) }
  catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

const task = ref<Task>()
const recent = ref<Task[]>([])
const logs = ref<string[]>([])
const controlBusy = ref(false)
let pending: { requestId:string, message:string, baseVersion:number|null } | undefined
let pausedTimer: number | undefined

async function listTasks() {
  recent.value = (await api<Page<Task>>(base + '/runs?size=50')).items
}

function receive(event:string, data:Record<string,any>) {
  const path = data.path
  if (event !== 'token') readingText = false
  if (event === 'reconnecting') progress.value = '正在重新连接，后台仍会继续执行…'
  if (event === 'workflow_started') {
    if (task.value && !['PAUSED','PAUSING'].includes(task.value.status)) task.value.status = 'RUNNING'
    progress.value = data.recovered ? '正在恢复执行…' : '工作流已开始'
  }
  if (event === 'node_started') {
    if (task.value) task.value.currentStep = data.node
    progress.value = (nodeLabels[data.node] ?? '执行任务') + '…'
  }
  if (event === 'node_completed') {
    const label = nodeLabels[data.node] || data.node
    const images = nodeImageCount(data)
    const detail = data.file_count ? data.file_count + ' 个文件'
      : data.build_status === 'built' ? '已构建'
      : 'image_plan' in data ? (data.image_plan ? `已规划 ${planTaskCount(data.image_plan)} 个任务` : '未取得计划')
      : images !== undefined ? images + ' 张'
      : data.generation_type ? types[data.generation_type as Application['codeGenType']]
      : data.intent ? ({ CHAT:'对话', MODIFY:'修改', CREATE:'生成' } as Record<string,string>)[data.intent] : ''
    logs.value.push(label + (detail ? ' · ' + detail : ''))
    logs.value.push(...(data.warnings ?? []))
  }
  if (event === 'quality_check') logs.value.push(data.is_valid ? '质检通过' : '需修复 · ' + data.errors.join('、'))
  if (event === 'build_log') {
    progress.value = data.phase === 'install' ? '正在安装依赖…'
      : data.phase === 'build' ? '正在编译 Vue 工程…' : '正在校验构建产物…'
    logs.value.push(data.text)
  }
  if (event === 'build_completed') {
    const result = data.result
    logs.value.push(data.build_status === 'built'
      ? `构建成功 · ${result?.fileCount ?? 0} 个文件 · ${Math.max(1, Math.round((result?.durationMs ?? 0) / 1000))} 秒`
      : `构建失败：${result?.message ?? '请查看构建日志'}`)
  }
  if (event === 'model_retry') {
    progress.value = '模型连接异常，正在重试…'
    logs.value.push(progress.value)
  }
  if (event === 'retry') {
    progress.value = '正在修复 ' + data.retry_count + '/' + data.max_retries
    logs.value.push(progress.value)
  }
  if (event === 'token' && data.node !== 'prompt_enhancer') {
    if (!readingText) progress.value = ''
    readingText = true
    progress.value += data.text
  }
  if (event === 'tool_start') progress.value = '正在' + (toolLabels[data.name] || '调用工具') + '…'
  if (event === 'tool_end') logs.value.push(data.ok ? [toolLabels[data.name], path].join(' ') : data.message)
  if (event === 'file_start') {
    if (!current) tab.value = 'code'
    current = path
    progress.value = '正在编写 ' + path
    draft.value[path] = ''
    if (follow) select(path, true)
  }
  if (event === 'file_delta' && path === current) {
    draft.value[path] += data.text
    const el = panel.value
    if (path === selected.value && el && el.scrollHeight - el.clientHeight - el.scrollTop < 70) {
      nextTick(() => { el.scrollTop = el.scrollHeight })
    }
  }
  if (event === 'file_delete') {
    delete draft.value[path]
    if (selected.value === path) select(Object.keys(draft.value)[0] ?? '', true)
  }
}

async function followTask(row: Task) {
  if (disposed) return
  controller?.abort()
  clearTimeout(pausedTimer)
  task.value = row
  question.value = row.userMessage
  progress.value = taskLabel(row.status, row.currentStep)
  running.value = true
  if (instruction.value === question.value || !project.value?.version) instruction.value = ''
  error.value = current = ''
  readingText = false
  logs.value = []
  draft.value = { ...project.value?.files }
  follow = true
  copied.value = false
  const reader = new AbortController()
  controller = reader
  try {
    const result = await subscribeTask(row, reader.signal, receive)
    if (reader.signal.aborted) return
    task.value = result
    if (result.status === 'PAUSED') {
      progress.value = '任务已暂停，执行进度已保存'
      pausedTimer = window.setTimeout(checkPaused, 3000)
      return
    }
    running.value = false
    if (result.status === 'COMPLETED') {
      await load()
      await listTasks()
    } else {
      instruction.value = row.userMessage
      error.value = result.errorMessage || '任务已取消'
      tab.value = 'preview'
      select('index.html')
    }
  } catch (e) {
    if (reader.signal.aborted) return
    error.value = (e as Error).message
    running.value = false
  }
}

async function checkPaused() {
  const paused = task.value
  if (!paused || paused.status !== 'PAUSED' || disposed) return
  try {
    const next = await api<Task>(base + '/runs/' + paused.runId)
    if (task.value !== paused || disposed) return
    if (next.status !== 'PAUSED') return followTask(next)
  } catch { /* Retry on reconnect. */ }
  pausedTimer = window.setTimeout(checkPaused, 3000)
}

async function changeTask(action: Action) {
  if (!task.value || controlBusy.value) return
  controlBusy.value = true
  error.value = ''
  try {
    const next = await api<Task>(base + '/runs/' + task.value.runId + '/' + action, 'POST')
    if (next.status === 'PAUSING') {
      if (task.value.status !== 'PAUSED' && running.value) task.value.status = next.status
    } else void followTask(next)
  } catch (e) { error.value = (e as Error).message }
  finally { controlBusy.value = false }
}

async function generate() {
  if (busy.value || running.value || past.value || !project.value?.configured || !instruction.value.trim()) return
  busy.value = true
  const message = instruction.value.trim()
  const baseVersion = project.value.version?.id ?? null
  if (!pending || pending.message !== message || pending.baseVersion !== baseVersion) {
    pending = { message, baseVersion, requestId: crypto.randomUUID() }
  }
  try {
    const created = await api<Task>(base + '/runs', 'POST', pending)
    pending = undefined
    instruction.value = ''
    void followTask(created)
  } catch (e) {
    error.value = (e as Error).message
    const currentTask = await api<Task|null>(base + '/runs/current').catch(() => null)
    if (currentTask) { pending = undefined; void followTask(currentTask) }
  } finally { busy.value = false }
}

async function refresh() {
  await load()
  if (disposed || !project.value) return
  try {
    await listTasks()
    const latest = recent.value.find(active) ?? recent.value[0]
    if (latest && active(latest)) void followTask(latest)
    else if (latest && ['FAILED','CANCELLED'].includes(latest.status)) {
      task.value = latest
      error.value = latest.errorMessage || '任务已取消'
      instruction.value = latest.userMessage
    } else {
      task.value = undefined
      if (latest?.resultTurnId && latest.resultTurnId !== history.value?.items.at(-1)?.id) await load()
    }
  } catch (e) { error.value = (e as Error).message }
}

async function copy() {
  try {
    await navigator.clipboard.writeText(content.value)
    copied.value = true
    clearTimeout(copyTimer)
    copyTimer = window.setTimeout(() => { copied.value = false }, 1800)
  } catch { error.value = '无法访问剪贴板，请选中代码手动复制。' }
}

onMounted(async () => {
  const start = props.autoStart
  emit('started')
  await refresh()
  if (start && !disposed && !recent.value.length && !error.value && !project.value?.version && !history.value?.items.length) await generate()
})
onUnmounted(() => {
  disposed = true
  clearTimeout(pausedTimer)
  controller?.abort()
  clearTimeout(copyTimer)
})
</script>

<template>
  <main class="studio" :class="{ expanded }">
    <div class="project-head">
      <a href="#" aria-label="返回我的应用"><ArrowLeft :size="19" /></a>
      <h1>{{ app?.appName || '生成代码' }}</h1>
      <span v-if="app" class="count">{{ types[app.codeGenType] }}</span>
      <button class="text-button reload" :disabled="busy || running" @click="refresh()">
        <RefreshCw :size="15" :class="{ spin: busy }" />刷新
      </button>
    </div>
    <div class="studio-grid">
      <Chat v-show="!expanded" v-model="instruction" :history="history" :busy="busy" :running="running"
        :enabled="!!project?.configured" :past="past" :question="question" :progress="progress" :error="error"
        :task="task" :logs="logs" :recent="recent" :controlling="controlBusy"
        @send="generate" @control="changeTask" @older="older" @latest="load()" />
      <section class="viewer">
        <div class="versions">
          <div class="tabs">
            <button :class="{ active: tab === 'preview' }" @click="tab = 'preview'"><Monitor :size="16" />预览</button>
            <button :class="{ active: tab === 'code' }" @click="tab = 'code'"><CodeXml :size="16" />代码</button>
          </div>
          <select v-if="versions.length" aria-label="历史版本" :value="viewedId"
            :disabled="busy || running" @change="changeVersion">
            <option v-for="(version, index) in versions" :key="version.id" :value="version.id">
              {{ index === 0 ? '最新' : '历史' }} #{{ version.id }} · {{ new Date(version.createdAt).toLocaleString('zh-CN') }}
            </option>
            <option v-if="more" value="more">加载更多版本…</option>
          </select>
          <div class="tools">
            <button class="text-button" :disabled="!project?.version || running" aria-label="重新加载预览" title="重新加载预览" @click="revision++; tab = 'preview'">
              <RotateCw :size="16" />
            </button>
            <button class="text-button" :aria-label="expanded ? '退出放大' : '放大预览'" @click="expanded = !expanded">
              <component :is="expanded ? Minimize2 : Maximize2" :size="16" />
            </button>
          </div>
        </div>
        <div v-show="tab === 'preview'" class="preview">
          <Preview v-if="project?.version" :key="project.version.id + '/' + revision" :version="project.version"
            :files="project.files" :dist="project.dist" :build-error="project.buildError" />
          <div v-else class="placeholder blank">
            <LoaderCircle v-if="busy || running" class="spin" :size="32" /><Monitor v-else :size="40" />
            <strong>{{ running ? '正在生成网站' : busy ? '正在加载' : project ? '网站预览' : '版本无法读取' }}</strong>
            <span>{{ !project && versions.length > 1 ? '可以从上方选择其他版本。' : '网站生成完成后会自动显示在这里。' }}</span>
          </div>
        </div>
        <div v-if="tab === 'code'" class="editor">
          <div class="explorer">
            <h2>项目文件 <small>{{ names.length }}</small></h2>
            <div class="tree">
              <template v-for="row in tree" :key="row.path">
                <div v-if="row.folder" class="node folder" :style="{paddingLeft: 12 + row.depth * 15 + 'px'}">
                  <FolderOpen :size="16" />{{ row.name }}
                </div>
                <button v-else class="node" :class="{ chosen: selected === row.path }" :title="row.path"
                  :style="{paddingLeft: 12 + row.depth * 15 + 'px'}" @click="select(row.path)">
                  <FileCode2 :size="16" /><span>{{ row.name }}</span>
                </button>
              </template>
              <p v-if="!names.length" class="muted">{{ running ? '等待第一个文件…' : '尚无文件' }}</p>
            </div>
          </div>
          <div class="source">
            <div class="file-head">
              <FileCode2 :size="17" />
              <strong>{{ names.length ? selected : '源代码' }}</strong>
              <span v-if="running" class="progress"><LoaderCircle class="spin" :size="14" />生成中</span>
              <button v-else-if="content" @click="copy">
                <component :is="copied ? Check : Copy" :size="15" />{{ copied ? '已复制' : '复制' }}
              </button>
            </div>
            <div v-if="!names.length" class="placeholder">
              <LoaderCircle v-if="running || busy" class="spin" :size="35" />
              <CodeXml v-else :size="46" />
              <strong>{{ running ? '正在准备项目文件' : busy ? '正在加载' : !project ? '版本无法读取' : '等待生成代码' }}</strong>
              <span v-if="!running && !busy && project">确认生成要求后，代码将在这里逐段显示。</span>
              <span v-else-if="!running && !busy && versions.length > 1">可以从上方的版本列表中选择其他版本。</span>
            </div>
            <div v-else ref="panel" class="code-panel">
              <pre aria-hidden="true" class="numbers">{{ Array.from({length:lineCount}, (_, i) => i+1).join('\n') }}</pre>
              <pre class="code">{{ content }}</pre>
            </div>
          </div>
        </div>
      </section>
    </div>
  </main>
</template>

<style scoped src="./project.css"></style>
