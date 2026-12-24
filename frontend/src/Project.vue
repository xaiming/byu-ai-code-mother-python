<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import {
  ArrowLeft, Check, CodeXml, Copy, Download, FileCode2, FolderOpen, LoaderCircle,
  Maximize2, Minimize2, Monitor, MousePointerClick, Pencil, RefreshCw, RotateCw, Save, X,
} from '@lucide/vue'
import { api, types, type Application, type Page } from './api/client'
import {
  downloadProject, fileTree, saveCodeFile, toolLabels,
  visualEditMessage, type PickedElement, type Project, type Version,
} from './api/code'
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
const editing = ref(false)
const editPath = ref('')
const editText = ref('')
const editError = ref('')
const saving = ref(false)
const downloading = ref(false)
const picking = ref(false)
const picked = ref<PickedElement>()
const visualInstruction = ref('')
const visualError = ref('')
const canPick = computed(() => !!project.value?.version && !past.value && !running.value
  && !busy.value && !editing.value && !saving.value && !project.value?.buildError)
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
  if (editing.value && path !== editPath.value) {
    editError.value = '请先保存或取消当前编辑，再切换文件。'
    return
  }
  selected.value = path
  follow = auto || path === current
  copied.value = false
  if (panel.value) panel.value.scrollTop = panel.value.scrollLeft = 0
}

function resetEdit() {
  editing.value = false
  editPath.value = ''
  editText.value = ''
  editError.value = ''
}

function startEdit() {
  if (running.value || busy.value || saving.value || past.value || !selected.value) return
  picking.value = false
  editPath.value = selected.value
  editText.value = content.value
  editError.value = ''
  editing.value = true
}

function cancelEdit() {
  if (!saving.value) resetEdit()
}

async function saveEdit() {
  if (!editing.value || saving.value || !project.value?.version) return
  if (editText.value === content.value) { resetEdit(); return }
  saving.value = true
  editError.value = ''
  const path = editPath.value
  try {
    await saveCodeFile(props.appId, project.value.version.id, path, editText.value)
    resetEdit()
    await load()
    tab.value = 'code'
    select(path)
  } catch (e) {
    editError.value = (e as Error).message
  } finally { saving.value = false }
}

async function download() {
  if (downloading.value || !project.value?.version) return
  downloading.value = true
  error.value = ''
  try { await downloadProject(props.appId, project.value.version.id) }
  catch (e) { error.value = (e as Error).message }
  finally { downloading.value = false }
}

function clearPick() {
  picking.value = false
  picked.value = undefined
  visualInstruction.value = ''
  visualError.value = ''
}

function togglePicking() {
  if (!canPick.value) return
  if (!picking.value) {
    picked.value = undefined
    visualInstruction.value = ''
    visualError.value = ''
    tab.value = 'preview'
  }
  picking.value = !picking.value
}

function pickElement(element: PickedElement) {
  picking.value = false
  picked.value = element
  visualInstruction.value = ''
  visualError.value = ''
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
    resetEdit()
    clearPick()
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
  if (editing.value) { picker.value = String(viewedId.value); return }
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
  resetEdit()
  clearPick()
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

async function submitRun(message: string): Promise<string | null> {
  busy.value = true
  const baseVersion = project.value?.version?.id ?? null
  if (!pending || pending.message !== message || pending.baseVersion !== baseVersion) {
    pending = { message, baseVersion, requestId: crypto.randomUUID() }
  }
  try {
    const created = await api<Task>(base + '/runs', 'POST', pending)
    pending = undefined
    void followTask(created)
    return null
  } catch (e) {
    const text = (e as Error).message
    error.value = text
    const currentTask = await api<Task|null>(base + '/runs/current').catch(() => null)
    if (currentTask) { pending = undefined; void followTask(currentTask) }
    return text
  } finally { busy.value = false }
}

async function generate() {
  if (editing.value) { error.value = '请先保存或取消代码编辑，再发送消息。'; return }
  if (busy.value || running.value || past.value || !project.value?.configured || !instruction.value.trim()) return
  const message = instruction.value.trim()
  const failure = await submitRun(message)
  if (failure === null) instruction.value = ''
}

async function sendVisualEdit() {
  const element = picked.value
  const instruction = visualInstruction.value.trim()
  if (!element || !instruction || busy.value || running.value || past.value
    || editing.value || !project.value?.configured) return
  visualError.value = ''
  const failure = await submitRun(
    visualEditMessage(element, instruction, app.value?.codeGenType),
  )
  if (failure === null) {
    picked.value = undefined
    picking.value = false
    visualInstruction.value = ''
  } else {
    visualError.value = failure
  }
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
      <button class="text-button reload" :disabled="busy || running || editing || saving" @click="refresh()">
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
            :disabled="busy || running || editing || saving" @change="changeVersion">
            <option v-for="(version, index) in versions" :key="version.id" :value="version.id">
              {{ index === 0 ? '最新' : '历史' }} #{{ version.id }} · {{ new Date(version.createdAt).toLocaleString('zh-CN') }}
            </option>
            <option v-if="more" value="more">加载更多版本…</option>
          </select>
          <div class="tools">
            <button class="text-button visual-toggle" :class="{ active: picking }" :disabled="!canPick"
              :aria-pressed="picking" aria-label="可视化编辑：在预览中选择元素"
              title="在预览中选择元素并告诉 AI 如何修改" @click="togglePicking">
              <MousePointerClick :size="16" /><span class="label">{{ picking ? '选择中…' : '可视化编辑' }}</span>
            </button>
            <button class="text-button download" :disabled="!project?.version || busy || downloading"
              aria-label="下载当前版本 ZIP" title="下载当前版本 ZIP" @click="download">
              <component :is="downloading ? LoaderCircle : Download" :size="16" :class="{ spin: downloading }" /><span class="label">{{ downloading ? '下载中' : '下载' }}</span>
            </button>
            <button class="text-button" :disabled="!project?.version || running" aria-label="重新加载预览" title="重新加载预览" @click="revision++; tab = 'preview'">
              <RotateCw :size="16" />
            </button>
            <button class="text-button" :aria-label="expanded ? '退出放大' : '放大预览'" @click="expanded = !expanded">
              <component :is="expanded ? Minimize2 : Maximize2" :size="16" />
            </button>
          </div>
        </div>
        <div v-show="tab === 'preview'" class="preview">
          <div v-if="picking || picked" class="visual-edit">
            <p v-if="picking" class="visual-hint">
              <MousePointerClick :size="16" />请在预览中点击要修改的元素（按 Esc 取消）
            </p>
            <template v-else-if="picked">
              <div class="visual-head">
                <MousePointerClick :size="16" />
                <strong>已选中 &lt;{{ picked.tag }}&gt;</strong>
                <code :title="picked.selector">{{ picked.selector }}</code>
                <button class="text-button" type="button" aria-label="取消可视化编辑" title="取消"
                  @click="clearPick()"><X :size="16" /></button>
              </div>
              <p v-if="picked.text" class="visual-text">“{{ picked.text }}”</p>
              <details v-if="picked.html" class="visual-source">
                <summary>查看元素 HTML</summary><pre>{{ picked.html }}</pre>
              </details>
              <form class="visual-form" @submit.prevent="sendVisualEdit">
                <textarea v-model="visualInstruction" rows="2" maxlength="2000" :disabled="busy || running"
                  placeholder="说明要怎样修改这个元素，例如：把标题改成青蓝色并加大字号"
                  aria-label="可视化编辑要求"
                  @keydown.ctrl.enter.prevent="sendVisualEdit" @keydown.meta.enter.prevent="sendVisualEdit" />
                <div class="visual-actions">
                  <button type="button" class="text-button" :disabled="!canPick || busy || running"
                    @click="togglePicking()">重新选择</button>
                  <span v-if="visualError" class="visual-error" role="alert">{{ visualError }}</span>
                  <button type="submit" class="primary"
                    :disabled="busy || running || !visualInstruction.trim() || !project?.configured">发送给 AI 修改</button>
                </div>
              </form>
              <p v-if="!project?.configured" class="visual-error">请配置后端模型密钥后再使用可视化编辑。</p>
            </template>
          </div>
          <Preview v-if="project?.version" :key="project.version.id + '/' + revision" :version="project.version"
            :files="project.files" :dist="project.dist" :build-error="project.buildError"
            :picking="picking" @pick="pickElement" @cancel-pick="picking = false" />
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
              <strong>{{ names.length ? (editing ? editPath : selected) : '源代码' }}</strong>
              <span v-if="running" class="progress"><LoaderCircle class="spin" :size="14" />生成中</span>
              <span v-else-if="editing" class="progress">编辑中</span>
              <div v-if="!running && editing" class="head-actions">
                <button :disabled="saving" @click="saveEdit">
                  <component :is="saving ? LoaderCircle : Save" :size="15" :class="{ spin: saving }" />{{ saving ? '保存中…' : '保存' }}
                </button>
                <button :disabled="saving" @click="cancelEdit"><X :size="15" />取消</button>
              </div>
              <div v-else-if="!running" class="head-actions">
                <button v-if="content" :disabled="busy || past" :title="past ? '旧版本只读，请返回最新版本' : '编辑当前文件'" @click="startEdit">
                  <Pencil :size="15" />编辑
                </button>
                <button v-if="content" @click="copy">
                  <component :is="copied ? Check : Copy" :size="15" />{{ copied ? '已复制' : '复制' }}
                </button>
              </div>
            </div>
            <p v-if="editing && editError" class="edit-error" role="alert">{{ editError }}</p>
            <div v-if="editing" class="edit-panel">
              <textarea v-model="editText" aria-label="编辑代码" spellcheck="false" autocomplete="off"
                autocapitalize="off" @keydown.ctrl.s.prevent="saveEdit" @keydown.meta.s.prevent="saveEdit" />
            </div>
            <div v-else-if="!names.length" class="placeholder">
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
