import { afterEach, expect, it, vi } from 'vitest'
import { checkServices } from '../src/api/health'

afterEach(() => { vi.unstubAllGlobals() })

it.each([true, false])('preserves probe results when Redis health is %s', async ok => {
  const data = { mysql: { ok: true, latency_ms: 8 }, redis: { ok, latency_ms: 3 } }
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response('healthy'))
    .mockResolvedValueOnce(Response.json({ data }, { status: ok ? 200 : 503 })))
  expect(await checkServices()).toMatchObject({ api: { ok: true }, ...data })
})

it('distinguishes unknown dependencies from a failed API', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('unreachable')))
  expect(await checkServices()).toMatchObject({ api: { ok: false }, mysql: null, redis: null })
})

it('treats a proxy HTML fallback as unknown', async () => {
  vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => new Response('<html/>')))
  expect(await checkServices()).toMatchObject({ api: { ok: false }, mysql: null, redis: null })
})
