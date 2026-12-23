import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, authenticate, clearSession, notice, restoreSession, user } from '../src/api/client'

const fetchMock = vi.fn()
const account = { id: 7, userAccount: 'alice', userRole: 'user', userName: 'Alice', isActive: true }
const login = () => Response.json({ code: 0, data: { user: account, accessToken: 'sample-token' } })

beforeEach(() => {
  for (const key of ['localStorage', 'sessionStorage']) {
    const store = new Map<string, string>()
    vi.stubGlobal(key, {
      setItem: (k: string, v: string) => store.set(k, v),
      getItem: (k: string) => store.get(k),
      removeItem: (k: string) => store.delete(k),
    })
  }
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => {
  clearSession()
  vi.unstubAllGlobals()
  fetchMock.mockReset()
})

it('registers and sends the access token on authenticated requests', async () => {
  fetchMock.mockResolvedValueOnce(Response.json({ code: 0, data: account }))
    .mockResolvedValueOnce(login())
    .mockResolvedValueOnce(Response.json({ code: 0, data: account }))
  await authenticate('alice', 'test-password', true)
  expect(fetchMock.mock.calls[0][0]).toBe('/api/user/register')
  expect(fetchMock.mock.calls[1][0]).toBe('/api/user/login')
  user.value = undefined
  await restoreSession()
  expect(fetchMock.mock.calls[2][1].headers.get('Authorization')).toBe('Bearer sample-token')
  expect(user.value).toEqual(account)
})

it('drops an invalid session and keeps forbidden responses distinct', async () => {
  fetchMock.mockResolvedValueOnce(login())
    .mockResolvedValueOnce(Response.json({ code: 40300, message: '禁止访问' }, { status: 403 }))
    .mockResolvedValueOnce(Response.json({ code: 40100, message: '重新登录' }, { status: 401 }))
  await authenticate('alice', 'test-password', false)
  await expect(api('/admin/users')).rejects.toThrow('禁止访问')
  expect(user.value).toEqual(account)
  await expect(api('/apps')).rejects.toThrow('重新登录')
  expect(user.value).toBeUndefined()
  expect(notice.value).toContain('登录已失效')
  await restoreSession()
  expect(fetchMock).toHaveBeenCalledTimes(3)
})

it('does not continue to login when registration is rejected', async () => {
  fetchMock.mockResolvedValueOnce(Response.json({ code: 40900, message: '账号已注册' }, { status: 409 }))
  await expect(authenticate('alice', 'test-password', true)).rejects.toThrow('账号已注册')
  expect(fetchMock).toHaveBeenCalledTimes(1)
  expect(user.value).toBeUndefined()
})

const unauthorized = () => Response.json({ code: 40100, message: '请重新登录' }, { status: 401 })
const refreshed = () => Response.json({ code: 0, data: { user: account, accessToken: 'renewed' } })

it('keeps only a change marker across browser sessions and restores with a cookie', async () => {
  fetchMock.mockResolvedValueOnce(login()).mockResolvedValueOnce(refreshed())
  await authenticate('alice', 'test-password', false, true)
  expect(JSON.parse(fetchMock.mock.calls[0][1].body).rememberMe).toBe(true)
  expect(sessionStorage.getItem('byu.session')).toBeFalsy()
  expect(localStorage.getItem('byu.remember')).toBeTruthy()
  expect(localStorage.getItem('byu.remember')).not.toContain('sample-token')
  user.value = undefined
  await restoreSession()
  expect(fetchMock.mock.calls[1][0]).toBe('/api/user/refresh')
  expect(fetchMock.mock.calls[1][1].headers.get('Authorization')).toBeNull()
  expect(fetchMock.mock.calls[1][1].headers.get('X-BYU-Session')).toBe('1')
  expect(user.value).toEqual(account)
})

it('shares one refresh across concurrent requests and retries with the new access token', async () => {
  fetchMock.mockResolvedValueOnce(login())
    .mockResolvedValueOnce(unauthorized()).mockResolvedValueOnce(unauthorized())
    .mockResolvedValueOnce(refreshed())
    .mockResolvedValueOnce(Response.json({ code: 0, data: 1 }))
    .mockResolvedValueOnce(Response.json({ code: 0, data: 2 }))
  await authenticate('alice', 'test-password', false, true)
  expect(await Promise.all([api('/apps'), api('/apps/featured')])).toEqual([1, 2])
  expect(fetchMock.mock.calls.filter(([url]) => url === '/api/user/refresh')).toHaveLength(1)
  for (const [, options] of fetchMock.mock.calls.slice(-2)) {
    expect(options.headers.get('Authorization')).toBe('Bearer renewed')
  }
})

it('ends a revoked login and does not retry a write when refresh fails', async () => {
  fetchMock.mockResolvedValueOnce(login()).mockResolvedValueOnce(unauthorized()).mockResolvedValueOnce(unauthorized())
  await authenticate('alice', 'test-password', false, true)
  await expect(api('/apps', 'POST', {})).rejects.toThrow('请重新登录')
  expect(user.value).toBeUndefined()
  expect(localStorage.getItem('byu.remember')).toBeFalsy()
  await restoreSession()
  expect(fetchMock).toHaveBeenCalledTimes(3)
})

it('does not revive a login if logout occurs while a refresh is pending', async () => {
  fetchMock.mockResolvedValueOnce(login()).mockResolvedValueOnce(refreshed())
  await authenticate('alice', 'test-password', false, true)
  const pending = restoreSession()
  clearSession()
  await expect(pending).rejects.toThrow()
  expect(user.value).toBeUndefined()
  expect(localStorage.getItem('byu.remember')).toBeFalsy()
})

it('keeps a persistent session after a temporary failure without repeating the operation', async () => {
  fetchMock.mockResolvedValueOnce(login()).mockRejectedValueOnce(new Error('offline'))
  await authenticate('alice', 'test-password', false, true)
  await expect(api('/apps', 'POST', {})).rejects.toThrow('无法连接')
  expect(fetchMock).toHaveBeenCalledTimes(2)
  expect(user.value).toEqual(account)
  expect(localStorage.getItem('byu.remember')).toBeTruthy()
})
