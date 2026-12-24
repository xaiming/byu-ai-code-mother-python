import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { active, subscribeTask, taskLabel, type Task } from '../src/api/runs'

const task = { appId: 7, runId: 'abc', status: 'RUNNING' } as Task
const url = '/api/apps/7/runs/abc'
const mock = vi.fn()

function stream(data: string) {
  return new Response(data, { headers: { 'Content-Type': 'text/event-stream' } })
}

beforeEach(() => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'test' })
  vi.stubGlobal('fetch', mock.mockReset())
})
afterEach(() => vi.unstubAllGlobals())

it('reconnects at the received stream id without submitting another task', async () => {
  const final = { ...task, status: 'COMPLETED' }
  mock.mockResolvedValueOnce(stream('id: 297-3\nevent: token\ndata: {"text":"首段"}\n\n'))
    .mockResolvedValueOnce(Response.json({ code: 0, data: task }))
    .mockResolvedValueOnce(stream('event: run_finished\ndata: ' + JSON.stringify(final) + '\n\n'))
  const receive = vi.fn()
  expect(await subscribeTask(task, new AbortController().signal, receive)).toEqual(final)
  expect(mock.mock.calls.map(([path]) => path)).toEqual([
    url + '/events?after=0-0', url, url + '/events?after=297-3',
  ])
  expect(mock.mock.calls.every(([, options]) => options.method === 'GET')).toBe(true)
  expect(receive.mock.calls).toEqual([['token', { text: '首段' }], ['reconnecting', {}]])
})

it('recovers a paused task from the database when the stream fails', async () => {
  const paused = { ...task, status: 'PAUSED' }
  mock.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(Response.json({ code: 0, data: paused }))
  const result = await subscribeTask(task, new AbortController().signal, vi.fn())
  expect(result).toEqual(paused)
  expect(active(result)).toBe(true)
  expect(taskLabel(result.status)).toBe('已暂停')
  expect(taskLabel('RUNNING', 'intent_router')).toBe('识别需求')
})

it('disconnects the reader without cancelling the job', async () => {
  const reader = new AbortController()
  mock.mockResolvedValueOnce(stream('id: 12-0\nevent: token\ndata: {}\n\n'))
  await expect(subscribeTask(task, reader.signal, () => reader.abort())).rejects.toThrow()
  expect(mock).toHaveBeenCalledTimes(1)
  expect(mock.mock.calls[0][1].method).toBe('GET')
})
