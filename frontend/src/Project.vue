<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import {
  ArrowLeft, Check, CodeXml, Copy, FileCode2, FolderOpen, LoaderCircle, MessageSquare,
  RefreshCw, Sparkles, Square,
} from '@lucide/vue'
import { api, types, type Application, type Page } from './api/client'
import { fileTree, generateCode, type Project, type Version } from './api/code'

const props = defineProps<{ appId: number }>()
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
const note = ref('')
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

async function load(version?: number) {
  busy.value = true
  error.value = note.value = ''
  try {
    if (!app.value) app.value = await api<Application>(base)
    // Keep history accessible even if the selected snapshot fails integrity checks.
    if (!version) await list()
    viewedId.value = version ?? versions.value[0]?.id
    const result = await api<Project>(base + '/code' + (viewedId.value ? '?version=' + viewedId.value : ''))
    if (!result.version && !project.value && !instruction.value) instruction.value = app.value.initPrompt
    project.value = result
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
  draft.value = { ...project.value.files }
  follow = true
  copied.value = false
  current = error.value = note.value = ''
  running.value = true
  controller = new AbortController()
  try {
    const result = await generateCode(
      props.appId, instruction.value.trim(), project.value.version?.id ?? null, controller.signal,
      path => {
        current = path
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
    )
    if (result.version) {
      instruction.value = ''
      await load()
      if (!error.value) note.value = '已保存版本 #' + result.version.id
    } else {
      note.value = result.answer ?? ''
      select(original)
    }
  } catch (e) {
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

onMounted(() => load())
onUnmounted(() => {
  controller?.abort()
  clearTimeout(copyTimer)
})
</script>

<template>
  <main class="studio">
    <div class="project-head">
      <a href="#" aria-label="返回我的应用"><ArrowLeft :size="19" /></a>
      <h1>{{ app?.appName || '生成代码' }}</h1>
      <span v-if="app" class="count">{{ types[app.codeGenType] }}</span>
      <a class="to-chat" :href="'#chat/' + appId"><MessageSquare :size="16" />进入对话</a>
    </div>
    <div class="studio-grid">
      <section class="settings">
        <form class="request" @submit.prevent="generate">
          <h2><Sparkles :size="18" />{{ project?.version ? '修改代码' : '生成代码' }}</h2>
          <textarea v-model="instruction" aria-label="生成要求" rows="5" maxlength="8000" required
            placeholder="描述这次要修改的内容，未改动的部分会保留。" :disabled="busy || running || past || !project"></textarea>
          <button v-if="past" type="button" class="secondary" @click="load()">返回最新版本</button>
          <button v-else-if="running" type="button" class="secondary" @click="controller?.abort()">
            <Square :size="14" />停止生成
          </button>
          <button v-else class="primary" :disabled="busy || !instruction.trim() || !project?.configured">
            <CodeXml :size="18" />{{ project?.version ? '生成新版本' : '开始生成' }}
          </button>
          <p v-if="project && !project.configured" class="error">请在后端配置 DEEPSEEK_API_KEY 后重启。</p>
          <p v-if="error" role="alert" class="error">{{ error }}</p>
          <p v-else-if="note" class="feedback" role="status">{{ note }}</p>
        </form>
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
      </section>

      <section class="viewer">
        <div class="versions">
          <select v-if="versions.length" aria-label="历史版本" :value="viewedId"
            :disabled="busy || running" @change="changeVersion">
            <option v-for="(version, index) in versions" :key="version.id" :value="version.id">
              {{ index === 0 ? '最新' : '历史' }} #{{ version.id }} · {{ new Date(version.createdAt).toLocaleString('zh-CN') }}
            </option>
            <option v-if="more" value="more">加载更多版本…</option>
          </select>
          <span v-else>代码工作区</span>
          <button class="text-button" :disabled="busy || running" aria-label="刷新最新版本" title="刷新最新版本" @click="load()">
            <RefreshCw :size="16" :class="{ spin: busy }" />
          </button>
        </div>
        <p v-if="project?.version && !running" class="instruction" :title="project.version.instruction">
          {{ project.version.instruction }}
        </p>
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
      </section>
    </div>
  </main>
</template>

<style scoped src="./project.css"></style>
