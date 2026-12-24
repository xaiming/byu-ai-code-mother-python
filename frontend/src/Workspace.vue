<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { taskLabel } from './api/runs'
import { ArrowUp, Boxes, ChartNoAxesCombined, CodeXml, Files, FolderPlus, LoaderCircle, MessageSquare, Pencil, PenLine, Search, Sparkles, Store, Trash2 } from '@lucide/vue'
import { api, types, type Application, type Page } from './api/client'
import Modal from './Modal.vue'

const icons = { html: CodeXml, multi_file: Files, vue_project: Boxes }
const emit = defineEmits<{ created: [id: number] }>()
const titles = { rename: '重命名应用', remove: '删除应用' }
const modal = ref<keyof typeof titles>()
const selected = ref<Application>()
const name = ref('')
const prompt = ref('')
const mode = ref<Application['codeGenType'] | 'auto'>('auto')
const composer = ref<HTMLTextAreaElement>()
const creating = ref(false)
const createError = ref('')
const ideas = [
  { icon: PenLine, title: '个人博客', text: '设计一个樱花风格的个人博客，包含文章列表、标签筛选和关于我。' },
  { icon: Store, title: '品牌官网', text: '帮我做一家独立咖啡店的品牌官网，展示招牌咖啡、门店照片和营业信息。' },
  { icon: ChartNoAxesCombined, title: '数据看板', text: '创建一个销售数据看板，包含趋势图、订单管理和日期筛选，使用模拟数据。' },
]

async function create() {
  if (!prompt.value.trim() || creating.value) return
  creating.value = true
  createError.value = ''
  try {
    const app = await api<Application>('/apps', 'POST',
      { initPrompt: prompt.value.trim(), codeGenType: mode.value, autoStart: true }, AbortSignal.timeout(30000))
    emit('created', app.id)
  } catch (e) { createError.value = (e as Error).message }
  finally { creating.value = false }
}

function enter(event: KeyboardEvent) {
  if (event.isComposing || event.shiftKey) return
  event.preventDefault()
  create()
}
const result = ref<Page<Application>>({ total: 0, items: [] })
const busy = ref(false)
const page = ref(1)
const size = 12
const search = ref('')
const query = ref('')
const error = ref('')

async function load(next = 1, filter = query.value) {
  error.value = ''
  busy.value = true
  try {
    const params = new URLSearchParams({ page: String(next), size: String(size), q: filter })
    result.value = await api<Page<Application>>('/apps?' + params)
    query.value = filter
    page.value = next
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

onMounted(() => load())
const refresh = window.setInterval(() => {
  if (!document.hidden && !busy.value && !modal.value && result.value.items.some(item =>
    ['RUNNING','PENDING','PAUSING','RECOVERING','PAUSED'].includes(item.taskStatus ?? ''))) load(page.value)
}, 5000)
onUnmounted(() => clearInterval(refresh))

function open(action: keyof typeof titles, item?: Application) {
  error.value = ''
  selected.value = item
  name.value = item?.appName ?? ''
  modal.value = action
}

async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const url = '/apps/' + selected.value?.id
    let next = page.value
    if (modal.value === 'rename') {
      await api(url, 'PATCH', { appName: name.value })
      if (query.value) next = 1
    } else if (modal.value === 'remove') {
      await api(url, 'DELETE')
      if (result.value.items.length === 1 && next > 1) next--
    }
    modal.value = undefined
    await load(next)
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
</script>

<template>
  <main class="workspace">
    <section class="welcome">
      <h1>今天想搭建<span>什么网站？</span></h1>
      <p>描述你的想法，AI 会生成网站，你可以边聊边修改。</p>
      <form class="idea" @submit.prevent="create">
        <textarea ref="composer" v-model="prompt" aria-label="应用需求" rows="4" maxlength="8000" required
          :disabled="creating" placeholder="例如，帮我做一个樱花风格的个人博客…" @keydown.enter="enter"></textarea>
        <div class="idea-tools">
          <label><Sparkles :size="16" />
            <select v-model="mode" aria-label="项目类型" :disabled="creating">
              <option value="auto">自动选择</option>
              <option v-for="(label, key) in types" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <span v-if="creating">正在创建应用…</span>
          <span v-else>Shift + Enter 换行</span>
          <button aria-label="发送需求" class="primary" :disabled="creating || !prompt.trim()">
            <LoaderCircle v-if="creating" class="spin" :size="21" /><ArrowUp v-else :size="23" />
          </button>
        </div>
      </form>
      <p v-if="createError" class="error" role="alert">{{ createError }}</p>
      <div class="ideas">
        <button v-for="idea in ideas" :key="idea.title" :disabled="creating" @click="prompt = idea.text; composer?.focus()">
          <component :is="idea.icon" :size="15" />{{ idea.title }}
        </button>
      </div>
    </section>
    <div class="library">
      <h2>我的应用</h2>
      <span class="count">{{ result.total }}</span>
      <form class="search" @submit.prevent="load(1, search)">
        <span class="with-icon">
          <Search :size="16" />
          <input v-model.trim="search" type="search" placeholder="搜索应用" aria-label="应用名称搜索" maxlength="128"
            @input="!search && query && load(1, '')" />
        </span>
        <button class="secondary" :disabled="busy">搜索</button>
        <button v-if="query" class="text-button" type="button" :disabled="busy" @click="search = ''; load(1, '')">重置</button>
      </form>
    </div>
    <p v-if="error && !modal" role="alert" class="error">{{ error }}</p>
    <div v-if="result.items.length" class="cards">
      <article v-for="item in result.items" :key="item.id" class="app-card">
        <a class="card-main" :href="'#chat/' + item.id">
          <span class="card-meta">
            <span :class="['app-type', item.codeGenType]">
              <component :is="icons[item.codeGenType]" :size="18" />{{ types[item.codeGenType] }}
            </span>
            <time v-if="item.taskStatus" :title="item.updatedAt">{{ taskLabel(item.taskStatus, item.taskStep ?? '') }}</time>
            <time v-else :datetime="item.updatedAt">{{ new Date(item.updatedAt).toLocaleDateString('zh-CN') }} 更新</time>
          </span>
          <strong>{{ item.appName }}</strong>
          <span class="excerpt">{{ item.initPrompt }}</span>
        </a>
        <div class="card-actions">
          <a class="chat-entry" :href="'#chat/' + item.id"><MessageSquare :size="16" />继续对话</a>
          <button class="text-button" title="重命名" :aria-label="'重命名 ' + item.appName" :disabled="busy" @click="open('rename', item)">
            <Pencil :size="16" />
          </button>
          <button class="text-button danger" title="删除" :aria-label="'删除 ' + item.appName" :disabled="busy" @click="open('remove', item)">
            <Trash2 :size="16" />
          </button>
        </div>
      </article>
    </div>
    <div v-else-if="!busy && !error" class="empty">
      <Search v-if="query" :size="38" />
      <FolderPlus v-else :size="42" />
      <h2>{{ query ? '没有匹配的应用' : '创建你的第一个应用' }}</h2>
      <p>{{ query ? '换个关键词，或重置搜索条件。' : '在上方输入你想搭建的网站，创建后会显示在这里。' }}</p>
    </div>
    <div v-if="result.total > size" class="pagination">
      <button :disabled="busy || page === 1" @click="load(page - 1)">上一页</button>
      {{ page }} / {{ Math.ceil(result.total / size) }}
      <button :disabled="busy || page * size >= result.total" @click="load(page + 1)">下一页</button>
    </div>
  </main>

  <Modal v-if="modal" :title="titles[modal]" :busy="busy" @close="modal = undefined; error = ''">
    <form class="fields" @submit.prevent="save">
      <p v-if="modal === 'remove'">确定删除「{{ selected?.appName }}」？应用将从列表移除，代码目录会在服务器归档。</p>
      <label v-else>应用名称
        <input v-model.trim="name" maxlength="128" :required="modal === 'rename'"
          placeholder="应用名称" autofocus />
      </label>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <button :class="['primary', { destructive: modal === 'remove' }]"
        :disabled="busy || (modal === 'rename' && !name)">
        {{ modal === 'remove' ? '确认删除' : '保存修改' }}
      </button>
    </form>
  </Modal>
</template>

<style scoped>
@import './home.css';
</style>
