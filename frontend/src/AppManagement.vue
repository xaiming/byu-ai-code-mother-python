<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  Boxes, ChevronDown, ChevronLeft, ChevronRight, CodeXml, Files, FolderOpen, Plus,
  RefreshCw, Search, SlidersHorizontal, Star,
} from '@lucide/vue'
import Modal from './Modal.vue'
import { taskLabel } from './api/runs'
import { api, types, type Page } from './api/client'
import {
  editFields, featuredPriority, listing, newFilters, paths, type ManagedApp, type Scope,
} from './api/management'

const props = defineProps<{ admin: boolean }>()
const scopes: Record<Scope, string> = { all: '全部应用', mine: '我的应用', featured: '精选应用' }
const tabs: Scope[] = props.admin ? ['all', 'mine', 'featured'] : ['mine', 'featured']
const scope = ref<Scope>(tabs[0])
const icons = { html: CodeXml, multi_file: Files, vue_project: Boxes }
const titles = { detail: '应用详情', edit: '编辑应用', remove: '删除应用' }
const modal = ref<keyof typeof titles>()
const target = ref<ManagedApp>()
const name = ref('')
const cover = ref('')
const priority = ref(0)
const advanced = ref(false)
const filters = ref(newFilters())
const applied = ref(newFilters())
const page = ref(1)
const size = ref(10)
const result = ref<Page<ManagedApp>>({ total: 0, items: [] })
const pages = computed(() => Math.max(1, Math.ceil(result.value.total / size.value)))
const busy = ref(false)
const error = ref('')
const notice = ref('')
const failedCovers = ref(new Set<string>())
const patch = computed(() => target.value
  ? editFields(target.value, scope.value, name.value, cover.value, priority.value) : {})
const format = (date: string) => new Date(date).toLocaleString('zh-CN', { hour12: false })

async function load(next = 1, query = applied.value, message = '') {
  busy.value = true
  notice.value = error.value = ''
  try {
    const data = await api<Page<ManagedApp>>(listing(scope.value, query, next, size.value))
    const last = Math.max(1, Math.ceil(data.total / size.value))
    if (next > last) return await load(last, query, message)
    result.value = data
    applied.value = { ...query }
    page.value = next
    notice.value = message
  } catch (e) {
    result.value = { total: 0, items: [] }
    page.value = 1
    error.value = (e as Error).message
  } finally { busy.value = false }
}

function reset(tab: Scope) {
  scope.value = tab
  advanced.value = false
  filters.value = newFilters()
  applied.value = newFilters()
  result.value = { total: 0, items: [] }
  load()
}

async function open(action: keyof typeof titles, item: ManagedApp) {
  if (busy.value) return
  error.value = notice.value = ''
  busy.value = true
  try {
    const row = scope.value === 'featured' || item.deletedAt
      ? item : await api<ManagedApp>(paths[scope.value] + '/' + item.id)
    target.value = row
    name.value = row.appName
    cover.value = row.cover || ''
    priority.value = row.priority
    modal.value = action
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

function close() {
  modal.value = undefined
  target.value = undefined
  error.value = ''
}

async function change(item: ManagedApp, fields?: ReturnType<typeof editFields>) {
  if (busy.value || item.deletedAt || scope.value === 'featured') return
  busy.value = true
  error.value = notice.value = ''
  try {
    await api(paths[scope.value] + '/' + item.id, fields ? 'PATCH' : 'DELETE', fields)
    close()
    const status = !fields ? '应用已删除，代码目录已归档。'
      : fields.priority === featuredPriority ? '已设为精选应用。' : '应用已更新。'
    await load(page.value, applied.value, status)
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}

onMounted(() => load())
</script>

<template>
  <main class="management">
    <div class="heading">
      <h1>应用管理</h1>
      <button class="text-button" title="刷新列表" aria-label="刷新列表" :disabled="busy" @click="load(page)">
        <RefreshCw :size="17" :class="{ spin: busy }" />
      </button>
      <a class="primary" href="#"><Plus :size="17" />新建应用</a>
    </div>
    <section class="catalog">
      <div class="scope">
        <button v-for="tab in tabs" :key="tab" :aria-pressed="scope === tab" :disabled="busy"
          @click="scope !== tab && reset(tab)">
          <Star v-if="tab === 'featured'" :size="16" />{{ scopes[tab] }}
        </button>
      </div>
      <form class="filters" @submit.prevent="load(1, { ...filters })">
        <fieldset :disabled="busy">
          <span class="with-icon">
            <Search :size="16" />
            <input v-model="filters.q" aria-label="应用名称" type="search" placeholder="搜索应用名称" maxlength="128" />
          </span>
          <input v-if="scope === 'all'" v-model="filters.userId" inputmode="numeric" pattern="[1-9][0-9]*"
            maxlength="19" placeholder="创建者 ID" aria-label="创建者 ID" />
          <select v-model="filters.codeGenType" aria-label="生成类型">
            <option value="">全部类型</option>
            <option v-for="(label, key) in types" :key="key" :value="key">{{ label }}</option>
          </select>
          <select v-if="scope === 'all'" v-model="filters.deleted" aria-label="删除状态">
            <option value="">正常应用</option><option value="true">已删除</option>
          </select>
          <button type="button" class="secondary" :aria-expanded="advanced" @click="advanced = !advanced">
            <SlidersHorizontal :size="15" />筛选<ChevronDown :size="14" />
          </button>
          <button class="primary">查询</button>
          <button type="button" class="text-button" @click="reset(scope)">重置</button>
        </fieldset>
        <fieldset v-show="advanced" :disabled="busy" class="extras">
          <template v-if="scope === 'all'">
            <input v-model="filters.id" inputmode="numeric" maxlength="19" pattern="[1-9][0-9]*" aria-label="应用 ID" placeholder="应用 ID" />
            <input v-model="filters.initPrompt" maxlength="256" aria-label="初始需求" placeholder="初始需求" />
            <input v-model="filters.cover" maxlength="256" aria-label="封面地址筛选" placeholder="封面地址" />
            <input v-model="filters.priority" inputmode="numeric" pattern="[0-9]+" maxlength="10" aria-label="优先级筛选" placeholder="优先级" />
          </template>
          <select v-model="filters.sort" aria-label="排序字段">
            <option value="id">按应用 ID</option><option value="updatedAt">按更新时间</option>
            <option value="appName">按应用名称</option><option value="priority">按优先级</option>
          </select>
          <select v-model="filters.order" aria-label="排序方式">
            <option value="desc">降序</option><option value="asc">升序</option>
          </select>
        </fieldset>
      </form>
      <p v-if="error && !modal" role="alert" class="error banner">{{ error }}</p>
      <p v-if="notice" role="status" class="success banner">{{ notice }}</p>
      <table v-if="result.items.length" :aria-label="scopes[scope]">
        <thead>
          <tr>
            <th>应用信息</th><th v-if="scope === 'all'">创建者 ID</th><th>生成类型</th>
            <th v-if="scope !== 'featured'">优先级</th><th>更新时间</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in result.items" :key="item.id">
            <td>
              <button class="summary-link" :disabled="busy" @click="open('detail', item)">
                <img v-if="item.cover && !failedCovers.has(item.cover)" :src="item.cover" referrerpolicy="no-referrer" alt=""
                  @error="failedCovers.add(item.cover)" />
                <span v-else :class="['symbol', item.codeGenType]"><component :is="icons[item.codeGenType]" :size="20" /></span>
                <span class="label">
                  <strong :title="item.appName">{{ item.appName }}</strong>
                    <small>ID {{ item.id }} <span v-if="item.taskStatus">· {{ taskLabel(item.taskStatus, item.taskStep ?? '') }}</span><b v-if="item.deletedAt">已删除</b></small>
                </span>
              </button>
            </td>
            <td v-if="scope === 'all'"><span class="mobile">创建者 </span>#{{ item.userId }}</td>
            <td><span :class="['app-type', item.codeGenType]">{{ types[item.codeGenType] }}</span></td>
            <td v-if="scope !== 'featured'">
              <span v-if="item.priority === featuredPriority" class="featured"><Star :size="14" fill="currentColor" />精选</span>
              <span v-else><span class="mobile">优先级 </span>{{ item.priority }}</span>
            </td>
            <td><time :datetime="item.updatedAt">{{ format(item.updatedAt) }}</time></td>
            <td>
              <div class="operations">
                <button :disabled="busy" @click="open('detail', item)">详情</button>
                <template v-if="!item.deletedAt && scope !== 'featured'">
                  <a v-if="scope === 'mine'" :href="'#chat/' + item.id">继续对话</a>
                  <button :disabled="busy" @click="open('edit', item)">编辑</button>
                  <button v-if="scope === 'all'" :disabled="busy"
                    @click="change(item, { priority: item.priority === featuredPriority ? 0 : featuredPriority })">
                    {{ item.priority === featuredPriority ? '取消精选' : '设为精选' }}
                  </button>
                  <button class="remove" :disabled="busy" @click="open('remove', item)">删除</button>
                </template>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-else-if="!error" class="nothing">
        <FolderOpen :size="35" />
        <p>{{ busy ? '正在加载…' : scope === 'featured' && !applied.q && !applied.codeGenType ? '暂无精选应用' : '暂无匹配的应用' }}</p>
      </div>
      <div class="pager">
        <span>共 {{ result.total }} 个应用</span>
        <select v-model.number="size" aria-label="每页数量" :disabled="busy" @change="load()">
          <option v-for="n in [10, 20, 50]" :key="n" :value="n">{{ n }} 条 / 页</option>
        </select>
        <button aria-label="上一页" :disabled="busy || page <= 1" @click="load(page - 1)"><ChevronLeft :size="17" /></button>
        {{ page }} / {{ pages }}
        <button aria-label="下一页" :disabled="busy || page >= pages" @click="load(page + 1)"><ChevronRight :size="17" /></button>
      </div>
    </section>
  </main>

  <Modal v-if="target && modal" :title="titles[modal]" :busy="busy" @close="close">
    <template v-if="modal === 'detail'">
      <img v-if="target.cover && !failedCovers.has(target.cover)" :src="target.cover"
        referrerpolicy="no-referrer" class="detail-cover" alt="应用封面" />
      <h3>{{ target.appName }}</h3>
      <dl>
        <dt>应用 ID</dt><dd>{{ target.id }}</dd>
        <template v-if="target.userId"><dt>创建者 ID</dt><dd>{{ target.userId }}</dd></template>
        <dt>生成类型</dt><dd>{{ types[target.codeGenType] }}</dd>
        <dt>优先级</dt><dd>{{ target.priority }}{{ target.priority === featuredPriority ? ' · 精选' : '' }}</dd>
        <dt>创建时间</dt><dd>{{ format(target.createdAt) }}</dd>
        <dt>更新时间</dt><dd>{{ format(target.updatedAt) }}</dd>
        <template v-if="target.deletedAt"><dt>删除时间</dt><dd>{{ format(target.deletedAt) }}</dd></template>
      </dl>
      <template v-if="target.initPrompt"><h4>初始需求</h4><p class="prompt">{{ target.initPrompt }}</p></template>
      <a v-if="scope === 'mine'" class="primary continue" :href="'#chat/' + target.id">继续对话</a>
    </template>
    <form v-else class="fields" @submit.prevent="change(target, modal === 'remove' ? undefined : patch)">
      <p v-if="modal === 'remove'">确定删除「{{ target.appName }}」（ID {{ target.id }}）？应用将从列表移除，代码目录会在服务器归档。</p>
      <template v-else>
        <label>应用名称<input v-model="name" maxlength="128" required autofocus /></label>
        <template v-if="scope === 'all'">
          <label>封面地址<input v-model="cover" type="url" pattern="https?://.+" maxlength="2048" placeholder="https://，留空可移除封面" /></label>
          <div>
            <label>优先级<input v-model.number="priority" type="number" min="0" max="2147483647" step="1" required aria-describedby="priority-help" /></label>
            <small id="priority-help">设为 99 后，所有登录用户可在精选列表看到应用名称和封面。</small>
          </div>
        </template>
      </template>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" class="secondary" :disabled="busy" @click="close">取消</button>
        <button :class="['primary', { destructive: modal === 'remove' }]"
          :disabled="busy || (modal === 'edit' && (!name.trim() || !Object.keys(patch).length))">
          {{ modal === 'remove' ? '确认删除' : '保存修改' }}
        </button>
      </div>
    </form>
  </Modal>
</template>

<style scoped>
@import './management.css';
</style>
