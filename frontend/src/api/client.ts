import { ref } from 'vue'

export interface User {
  id: number
  userAccount: string
  userName: string
  userRole: 'admin' | 'user'
  isActive: boolean
}

export const types = { html: '单文件 HTML', multi_file: '多文件', vue_project: 'Vue 工程' }
export interface AppSummary {
  id: number
  appName: string
  priority: number
  cover: string | null
  codeGenType: keyof typeof types
  createdAt: string
  updatedAt: string
}
export interface Application extends AppSummary {
  userId: number
  initPrompt: string
}
export interface Page<T> { items: T[], total: number }

const sessionKey = 'byu.session'
export const user = ref<User>()
export const notice = ref('')

export function clearSession(message = '') {
  sessionStorage.removeItem(sessionKey)
  user.value = undefined
  notice.value = message
}

export async function request(path: string, method: string, body?: unknown, signal = AbortSignal.timeout(15000)) {
  const token = sessionStorage.getItem(sessionKey)
  const headers = new Headers()
  if (token) headers.set('Authorization', 'Bearer ' + token)
  if (body) headers.set('Content-Type', 'application/json')
  const response = await fetch('/api' + path, {
    method, headers, body: body ? JSON.stringify(body) : undefined,
    signal, cache: 'no-store',
  }).catch(() => { throw new Error('无法连接服务器，请稍后再试') })

  if (response.status === 401 && token && sessionStorage.getItem(sessionKey) === token) {
    clearSession('登录已失效，请重新登录')
  }
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(error?.message || '请求失败，请检查服务状态')
  }
  return response
}

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await request(path, method, body, signal)
  const result = await response.json().catch(() => null)
  if (result?.code !== 0) {
    throw new Error(result?.message || '请求失败，请检查服务状态')
  }
  return result.data
}

export async function restoreSession() {
  if (sessionStorage.getItem(sessionKey)) user.value = await api<User>('/user/me')
}

export async function authenticate(userAccount: string, userPassword: string, register: boolean) {
  const body = { userAccount, userPassword }
  if (register) await api('/user/register', 'POST', { ...body, checkPassword: userPassword })
  const data = await api<{ accessToken: string, user: User }>('/user/login', 'POST', body)
  sessionStorage.setItem(sessionKey, data.accessToken)
  user.value = data.user
  notice.value = ''
}
