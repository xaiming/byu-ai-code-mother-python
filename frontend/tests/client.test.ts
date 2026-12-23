import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, authenticate, clearSession, notice, restoreSession, user } from '../src/api/client'

const fetchMock = vi.fn()
const account = { id: 7, userAccount: 'alice', userRole: 'user', userName: 'Alice', isActive: true }
const login = () => Response.json({ code: 0, data: { user: account, accessToken: 'sample-token' } })

beforeEach(() => {
  const store = new Map<string, string>()
  vi.stubGlobal('sessionStorage', {
    setItem: (k: string, v: string) => store.set(k, v),
    getItem: (k: string) => store.get(k),
    removeItem: (k: string) => store.delete(k),
  })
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
