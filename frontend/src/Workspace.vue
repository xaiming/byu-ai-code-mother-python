<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Boxes, CodeXml, Files, FolderPlus, MessageSquare, Pencil, Plus, Search, Trash2 } from '@lucide/vue'
import { api, types, type Application, type Page } from './api/client'
import Modal from './Modal.vue'

const icons = { html: CodeXml, multi_file: Files, vue_project: Boxes }
const titles = { create: '新建应用', view: '应用详情', rename: '重命名应用', remove: '删除应用' }
const modal = ref<keyof typeof titles>()
const selected = ref<Application>()
const name = ref('')
const prompt = ref('')
const mode = ref<Application['codeGenType']>('html')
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

function open(action: keyof typeof titles, item?: Application) {
  error.value = ''
  selected.value = item
  name.value = item?.appName ?? ''
  mode.value = item?.codeGenType ?? 'html'
  prompt.value = item?.initPrompt ?? ''
  modal.value = action
}

async function view(id: number) {
  busy.value = true
  try { open('view', await api<Application>('/apps/' + id)) }
  catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const url = '/apps/' + selected.value?.id
    let next = page.value
    if (modal.value === 'create') {
      await api('/apps', 'POST', { appName: name.value || undefined, initPrompt: prompt.value, codeGenType: mode.value })
      search.value = query.value = ''
      next = 1
    } else if (modal.value === 'rename') {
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
    <div class="toolbar">
      <h1>我的应用</h1>
      <span class="count">{{ result.total }}</span>
      <button class="primary" :disabled="busy" @click="open('create')"><Plus :size="18" />新建应用</button>
    </div>
    <form class="search" @submit.prevent="load(1, search)">
      <span class="with-icon">
        <Search :size="17" />
        <input v-model.trim="search" type="search" placeholder="按应用名称搜索" aria-label="应用名称搜索" maxlength="128" />
      </span>
      <button class="secondary" :disabled="busy">搜索</button>
      <button v-if="query" class="text-button" type="button" :disabled="busy" @click="search = ''; load(1, '')">重置</button>
    </form>
    <p v-if="error && !modal" role="alert" class="error">{{ error }}</p>
    <div v-if="result.items.length" class="cards">
      <article v-for="item in result.items" :key="item.id" class="app-card">
        <button class="card-main" :disabled="busy" @click="view(item.id)">
          <span class="card-meta">
            <span :class="['app-type', item.codeGenType]">
              <component :is="icons[item.codeGenType]" :size="18" />{{ types[item.codeGenType] }}
            </span>
            <time :datetime="item.updatedAt">{{ new Date(item.updatedAt).toLocaleDateString('zh-CN') }} 更新</time>
          </span>
          <strong>{{ item.appName }}</strong>
          <span class="excerpt">{{ item.initPrompt }}</span>
        </button>
        <div class="card-actions">
          <a class="code-entry" :href="'#code/' + item.id"><CodeXml :size="17" />生成代码</a>
          <a class="chat-entry" :href="'#chat/' + item.id"><MessageSquare :size="16" />进入对话</a>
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
      <p>{{ query ? '换个关键词，或重置搜索条件。' : '写下应用需求，选择项目类型，即可创建独立的代码目录。' }}</p>
      <button v-if="!query" class="primary" @click="open('create')">开始创建</button>
    </div>
    <div v-if="result.total > size" class="pagination">
      <button :disabled="busy || page === 1" @click="load(page - 1)">上一页</button>
      {{ page }} / {{ Math.ceil(result.total / size) }}
      <button :disabled="busy || page * size >= result.total" @click="load(page + 1)">下一页</button>
    </div>
  </main>

  <Modal v-if="modal" :title="titles[modal]" :busy="busy" @close="modal = undefined; error = ''">
    <div v-if="modal === 'view' && selected" class="fields">
      <h3>{{ selected.appName }}</h3>
      <p class="muted">#{{ selected.id }} · {{ types[selected.codeGenType] }} · {{ new Date(selected.createdAt).toLocaleString('zh-CN') }} 创建</p>
      <p class="prompt">{{ selected.initPrompt }}</p>
      <a class="primary" :href="'#code/' + selected.id">生成代码</a>
      <a class="secondary" :href="'#chat/' + selected.id">进入对话</a>
      <button class="secondary" @click="open('rename', selected)">重命名</button>
    </div>
    <form v-else class="fields" @submit.prevent="save">
      <p v-if="modal === 'remove'">确定删除「{{ selected?.appName }}」？应用将从列表移除，代码目录会在服务器归档。</p>
      <label v-else>应用名称
        <input v-model.trim="name" maxlength="128" :required="modal === 'rename'"
          placeholder="可选，默认使用需求的前 12 个字" autofocus />
      </label>
      <template v-if="modal === 'create'">
        <label>应用需求
          <textarea v-model.trim="prompt" rows="4" maxlength="8000" required placeholder="例如，展示旅行照片和路线的个人博客"></textarea>
        </label>
        <label>项目类型
          <select v-model="mode">
            <option v-for="(label, key) in types" :key="key" :value="key">{{ label }}</option>
          </select>
        </label>
      </template>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <button :class="['primary', { destructive: modal === 'remove' }]"
        :disabled="busy || (modal === 'rename' && !name) || (modal === 'create' && !prompt)">
        {{ modal === 'remove' ? '确认删除' : modal === 'create' ? '创建应用' : '保存修改' }}
      </button>
    </form>
  </Modal>
</template>
