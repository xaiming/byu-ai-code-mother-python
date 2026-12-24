<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import {
  ArrowLeft, Check, CodeXml, Copy, FileCode2, FolderOpen, LoaderCircle, Monitor,
  RefreshCw, Maximize2, Minimize2, RotateCw,
} from '@lucide/vue'
import { api, types, type Application, type Page } from './api/client'
import { fileTree, generateCode, type Project, type Version } from './api/code'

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

async function generate() {
  if (busy.value || running.value || past.value || !project.value?.configured || !instruction.value.trim()) return
  const original = selected.value
  const previousTab = tab.value
  let answer = ''
  draft.value = { ...project.value.files }
  follow = true
  copied.value = false
  current = error.value = ''
  question.value = instruction.value.trim()
  instruction.value = ''
  progress.value = '正在思考…'
  running.value = true
  controller = new AbortController()
  try {
    const result = await generateCode(
      props.appId, question.value, project.value.version?.id ?? null, controller.signal,
      path => {
        if (!current) tab.value = 'code'
        current = path
        progress.value = '正在编写 ' + path
        draft.value[path] = ''
        if (follow) select(path, true)
      },
      (path, chunk) => {
        draft.value[path] += chunk
        const el = panel.value
        if (path === selected.value && el && el.scrollHeight - el.clientHeight - el.scrollTop < 70) {
          nextTick(() => { el.scrollTop = el.scrollHeight })
        }
      },
      text => { answer += text; progress.value = answer },
      status => {
        answer = ''
        progress.value = status
      },
      path => {
        delete draft.value[path]
        if (selected.value === path) select(Object.keys(draft.value)[0] ?? '', true)
      },
    )
    if (result.version) {
      progress.value = '正在准备网站预览…'
      await load()
    } else {
      history.value = await api<History>(base + '/chat/history')
      select(original)
    }
  } catch (e) {
    instruction.value = question.value
    tab.value = previousTab
    error.value = controller.signal.aborted ? '已停止接收，刷新可确认最新版本。' : (e as Error).message
    select(original)
  } finally {
    running.value = false
    draft.value = {}
    controller = undefined
  }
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
  await load()
  if (start && !disposed && !project.value?.version && !history.value?.items.length) await generate()
})
onUnmounted(() => {
  disposed = true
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
      <button class="text-button reload" :disabled="busy || running" @click="load()">
        <RefreshCw :size="15" :class="{ spin: busy }" />刷新
      </button>
    </div>
    <div class="studio-grid">
      <Chat v-show="!expanded" v-model="instruction" :history="history" :busy="busy" :running="running"
        :enabled="!!project?.configured" :past="past" :question="question" :progress="progress" :error="error"
        @send="generate" @stop="controller?.abort()" @older="older" @latest="load()" />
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
          <Preview v-if="project?.version" :key="project.version.id + '/' + revision" :version="project.version" :files="project.files" />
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
