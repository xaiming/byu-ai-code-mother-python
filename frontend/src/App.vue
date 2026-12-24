<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Activity, ArrowUpRight, House, LayoutGrid, LogOut, Users, Workflow } from '@lucide/vue'
import { api, clearSession, notice, restoreSession, syncSession, user, type User } from './api/client'
import Status from './Status.vue'
import Login from './Login.vue'
import Workspace from './Workspace.vue'
import Members from './Members.vue'
import AppManagement from './AppManagement.vue'
import Modal from './Modal.vue'
import Project from './Project.vue'
import WorkflowLab from './WorkflowLab.vue'

const route = ref(location.hash)
const chatId = computed(() => Number(route.value.match(/^#(?:chat|code)\/(\d+)$/)?.[1]))
const newAppId = ref<number>()
function start(id: number) {
  newAppId.value = id
  location.hash = 'chat/' + id
}
const initializing = ref(true)
const editing = ref(false)
const nickname = ref('')
const error = ref('')
const busy = ref(false)
watch(() => user.value?.id, () => {
  newAppId.value = undefined
  editing.value = false
  nickname.value = error.value = ''
})
function navigate() { route.value = location.hash }
onMounted(async () => {
  window.addEventListener('hashchange', navigate)
  window.addEventListener('storage', syncSession)
  try { await restoreSession() }
  catch (e) { if (!notice.value) notice.value = (e as Error).message }
  finally { initializing.value = false }
})
onUnmounted(() => {
  window.removeEventListener('hashchange', navigate)
  window.removeEventListener('storage', syncSession)
})

async function logout() {
  busy.value = true
  try {
    await api('/user/logout', 'POST')
    clearSession()
  } catch {
    clearSession('已退出当前页面，未能确认其他会话已注销。')
  } finally {
    location.hash = ''
    busy.value = false
  }
}

async function saveProfile() {
  busy.value = true
  try {
    user.value = await api<User>('/user/profile', 'PATCH', { userName: nickname.value })
    editing.value = false
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
</script>

<template>
  <header>
    <div class="topbar">
      <a class="brand" href="#"><img src="/mark.svg" width="34" alt="" />BYU Code Mother</a>
      <nav>
        <a href="#" :class="{ active: !route || chatId }"><House :size="16" />首页</a>
        <a v-if="user" href="#apps" :class="{ active: route === '#apps' }"><LayoutGrid :size="16" />应用管理</a>
        <a v-if="user" href="#workflow" :class="{ active: route === '#workflow' }"><Workflow :size="16" />工作流实验室</a>
        <a v-if="user?.userRole === 'admin'" href="#users" :class="{ active: route === '#users' }">
          <Users :size="16" />用户管理
        </a>
        <a href="#status" :class="{ active: route === '#status' }"><Activity :size="16" />服务状态</a>
        <a href="/api/docs" target="_blank" rel="noopener">API 文档 <ArrowUpRight :size="15" /></a>
      </nav>
      <div v-if="user" class="identity">
        <button title="编辑昵称" @click="nickname = user.userName; error = ''; editing = true">
          <span>{{ user.userName.slice(0, 1).toUpperCase() }}</span>
          <b>{{ user.userName }}</b>
        </button>
        <button title="退出所有登录会话" aria-label="退出登录" :disabled="busy" @click="logout"><LogOut :size="17" /></button>
      </div>
    </div>
  </header>

  <Status v-if="route === '#status'" />
  <main v-else-if="initializing" class="muted">正在恢复登录状态…</main>
  <Login v-else-if="!user" />
  <WorkflowLab v-else-if="route === '#workflow'" :key="user.id" />
  <AppManagement v-else-if="route === '#apps'" :key="user.id" :admin="user.userRole === 'admin'" />
  <Members v-else-if="route === '#users' && user.userRole === 'admin'" />
  <Project v-else-if="chatId" :key="user.id + '/' + chatId" :app-id="chatId"
    :auto-start="newAppId === chatId" @started="newAppId = undefined" />
  <Workspace v-else :key="user.id" @created="start" />

  <Modal v-if="editing && user" title="个人资料" :busy="busy" @close="editing = false">
    <form class="fields" @submit.prevent="saveProfile">
      <p class="muted">账号 {{ user.userAccount }} · {{ user.userRole === 'admin' ? '管理员' : '普通用户' }}</p>
      <label>昵称<input v-model.trim="nickname" required maxlength="64" autofocus /></label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button class="primary" :disabled="busy || !nickname">保存昵称</button>
    </form>
  </Modal>
</template>
