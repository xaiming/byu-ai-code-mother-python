<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, user, type Page, type User } from './api/client'
import Modal from './Modal.vue'

const members = ref<Page<User>>({ items: [], total: 0 })
const target = ref<User>()
const busy = ref(false)
const error = ref('')
const page = ref(1)
async function load(next: number) {
  busy.value = true
  error.value = ''
  try {
    members.value = await api<Page<User>>('/admin/users?page=' + next)
    page.value = next
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
onMounted(() => load(1))

async function save() {
  if (!target.value || busy.value) return
  busy.value = true
  try {
    const { id, userRole, isActive } = target.value
    await api('/admin/users/' + id, 'PATCH', { userRole, isActive })
    target.value = undefined
    await load(page.value)
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
</script>

<template>
  <main>
    <h1>用户管理</h1>
    <p v-if="error && !target" role="alert" class="error">{{ error }}</p>
    <section class="panel">
      <div class="member" v-for="member in members.items" :key="member.id">
        <div><strong>{{ member.userName }}</strong><small>@{{ member.userAccount }}</small></div>
        <span>{{ member.userRole === 'admin' ? '管理员' : '用户' }}</span>
        <span :class="['badge', member.isActive ? 'ok' : 'failed']">{{ member.isActive ? '启用' : '停用' }}</span>
        <button class="secondary" :disabled="busy || member.id === user?.id"
          @click="target = { ...member }; error = ''">权限</button>
      </div>
    </section>
    <div v-if="members.total > 20" class="pagination">
      <button :disabled="busy || page === 1" @click="load(page - 1)">上一页</button>
      {{ page }} / {{ Math.ceil(members.total / 20) }}
      <button :disabled="busy || page * 20 >= members.total" @click="load(page + 1)">下一页</button>
    </div>
  </main>
  <Modal v-if="target" title="设置权限" :busy="busy" @close="target = undefined; error = ''">
    <form class="fields" @submit.prevent="save">
      <p>{{ target.userAccount }} 的权限更改后，需要重新登录。</p>
      <label>角色<select v-model="target.userRole"><option value="user">普通用户</option><option value="admin">管理员</option></select></label>
      <label>状态<select v-model="target.isActive"><option :value="true">启用</option><option :value="false">停用</option></select></label>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <button class="primary" :disabled="busy">保存权限</button>
    </form>
  </Modal>
</template>
