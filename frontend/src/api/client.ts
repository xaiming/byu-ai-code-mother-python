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
  taskStatus?: string | null
  taskStep?: string | null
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
const rememberKey = 'byu.remember'
const expired = '登录已失效，请重新登录'
export const user = ref<User>()
export const notice = ref('')
interface Login { accessToken: string, user: User }

// Persistent tabs share an opaque change marker, never the credentials.
let marker: string | null = null
let accessToken: string | null = null
let refreshing: Promise<void> | undefined

function resetTab(message = '') {
  sessionStorage.removeItem(sessionKey)
  marker = accessToken = null
  refreshing = undefined
  user.value = undefined
  notice.value = message
}

export function clearSession(message = '') {
  if (marker && localStorage.getItem(rememberKey) === marker) localStorage.removeItem(rememberKey)
  resetTab(message)
}

async function send(path: string, method: string, body: unknown, signal: AbortSignal, token?: string | null) {
  const headers = new Headers()
  if (token) headers.set('Authorization', 'Bearer ' + token)
  if (path === '/user/login' || path === '/user/refresh') headers.set('X-BYU-Session', '1')
  if (body) headers.set('Content-Type', 'application/json')
  return fetch('/api' + path, {
    method, headers, body: body ? JSON.stringify(body) : undefined, credentials: 'same-origin',
    signal, cache: 'no-store',
  }).catch(() => { throw new Error('无法连接服务器，请稍后再试') })
}

async function checked(response: Response) {
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(error?.message || '请求失败，请检查服务状态')
  }
  return response
}

async function data<T>(response: Response): Promise<T> {
  const result = await response.json().catch(() => null)
  if (result?.code !== 0) throw new Error(result?.message || '请求失败，请检查服务状态')
  return result.data
}

function stillCurrent(key: string) {
  return marker === key && localStorage.getItem(rememberKey) === key
}

async function renew(key: string) {
  const response = await send('/user/refresh', 'POST', undefined, AbortSignal.timeout(10000))
  if (response.status === 401 && stillCurrent(key)) clearSession(expired)
  const login = await data<Login>(await checked(response))
  if (!stillCurrent(key) || (user.value && user.value.id !== login.user.id)) {
    throw new Error('登录账号已更换，请刷新页面')
  }
  accessToken = login.accessToken
  user.value = login.user
  notice.value = ''
}

function refresh(key: string) {
  if (!refreshing) {
    const pending = renew(key).finally(() => {
      if (refreshing === pending) refreshing = undefined
    })
    refreshing = pending
  }
  return refreshing
}

export async function request(path: string, method: string, body?: unknown, signal = AbortSignal.timeout(15000)) {
  const isLogin = path === '/user/login' || path === '/user/register'
  const key = marker
  const token = isLogin ? null : accessToken || sessionStorage.getItem(sessionKey)
  let response = await send(path, method, body, signal, token)
  // Retry once only after an authentication rejection, never on network or stream errors.
  if (response.status === 401 && token && key && stillCurrent(key)) {
    if (accessToken === token) await refresh(key)
    if (!stillCurrent(key) || !accessToken) throw new Error(expired)
    response = await send(path, method, body, signal, accessToken)
  }
  if (response.status === 401 && token && (key ? stillCurrent(key) : sessionStorage.getItem(sessionKey) === token)) {
    clearSession(expired)
  }
  return checked(response)
}

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  return data<T>(await request(path, method, body, signal))
}

export async function restoreSession() {
  marker = localStorage.getItem(rememberKey)
  if (marker) {
    sessionStorage.removeItem(sessionKey)
    await refresh(marker)
  } else if (sessionStorage.getItem(sessionKey)) {
    user.value = await api<User>('/user/me')
  }
}

export function syncSession(event: StorageEvent) {
  if (event.key !== rememberKey && event.key !== null) return
  if (localStorage.getItem(rememberKey) === marker) return
  resetTab()
  location.hash = ''
  if (localStorage.getItem(rememberKey)) {
    restoreSession().catch(e => { if (!notice.value) notice.value = e.message })
  }
}

export async function authenticate(userAccount: string, userPassword: string, register: boolean, rememberMe = false) {
  const body = { userAccount, userPassword }
  if (register) await api('/user/register', 'POST', { ...body, checkPassword: userPassword })
  const login = await api<Login>('/user/login', 'POST', { ...body, rememberMe })
  resetTab()
  if (rememberMe) {
    marker = crypto.randomUUID()
    localStorage.setItem(rememberKey, marker)
    accessToken = login.accessToken
  } else {
    localStorage.removeItem(rememberKey)
    sessionStorage.setItem(sessionKey, login.accessToken)
  }
  user.value = login.user
}
