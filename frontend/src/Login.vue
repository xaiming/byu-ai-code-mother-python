<script setup lang="ts">
import { ref } from 'vue'
import { ArrowRight, LockKeyhole, UserRound } from '@lucide/vue'
import { authenticate, notice } from './api/client'

const register = ref(false)
const account = ref('')
const password = ref('')
const confirm = ref('')
const busy = ref(false)
const remember = ref(true)
function switchMode() {
  register.value = !register.value
  password.value = confirm.value = notice.value = ''
}
async function submit() {
  if (busy.value) return
  if (register.value && password.value !== confirm.value) {
    notice.value = '两次输入的密码不一致'
    return
  }
  if (!password.value.trim()) {
    notice.value = '密码不能全为空格'
    return
  }
  busy.value = true
  notice.value = ''
  try { await authenticate(account.value, password.value, register.value, remember.value) }
  catch (e) { notice.value = (e as Error).message }
  finally { busy.value = false }
}
</script>

<template>
  <main class="login">
    <aside>
      <div class="eyebrow">BYU CODE MOTHER</div>
      <h1>你的应用工作台</h1>
      <p>集中管理 HTML、多文件和 Vue 项目，<br />每个应用都有独立的代码目录。</p>
      <img src="/stack.svg" alt="" />
    </aside>
    <form class="fields" @submit.prevent="submit">
      <h2>{{ register ? '创建账号' : '登录工作台' }}</h2>
      <label>账号
        <span class="with-icon">
          <UserRound :size="17" />
          <input v-model.trim="account" required pattern="[a-zA-Z0-9_]{4,64}" maxlength="64"
            autocomplete="username" title="4 至 64 位字母、数字或下划线" placeholder="至少 4 位字母、数字或下划线" />
        </span>
      </label>
      <label>密码
        <span class="with-icon">
          <LockKeyhole :size="17" />
          <input v-model="password" required type="password" minlength="8" maxlength="128"
            :autocomplete="register ? 'new-password' : 'current-password'" placeholder="至少 8 位字符" />
        </span>
      </label>
      <label v-if="register">确认密码
        <input v-model="confirm" type="password" required autocomplete="new-password" maxlength="128" placeholder="再次输入密码" />
      </label>
      <label class="remember">
        <input type="checkbox" v-model="remember" :disabled="busy" />保持登录
        <span>公用设备请取消勾选</span>
      </label>
      <p v-if="notice" role="alert" class="error">{{ notice }}</p>
      <button class="primary" :disabled="busy">
        {{ busy ? '请稍候…' : register ? '注册并登录' : '登录' }} <ArrowRight :size="17" />
      </button>
      <p class="switch-page">{{ register ? '已有账号？' : '还没有账号？' }}
        <button type="button" :disabled="busy" @click="switchMode">{{ register ? '返回登录' : '立即注册' }}</button>
      </p>
    </form>
  </main>
</template>

<style scoped>
.fields .remember { display: flex; align-items: center; gap: 8px; cursor: pointer; }
.remember input { margin: 0; width: 16px; height: 16px; accent-color: #6552e4; }
.remember span { margin-left: auto; color: #696f85; font-size: 12px; font-weight: 400; }
</style>
