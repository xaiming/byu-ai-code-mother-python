import { afterEach, expect, it, vi } from 'vitest'
import { readEvents, sendMessage } from '../src/api/chat'

afterEach(() => vi.unstubAllGlobals())

function stream(text: string) {
  const bytes = new TextEncoder().encode(text)
  return new Response(new ReadableStream({
    start(controller) {
      // Split every code point, CRLF pair, and frame header across reads.
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]))
      controller.close()
    },
  }), { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } })
}

it('decodes fragmented UTF-8, ignores heartbeat comments and preserves newlines', async () => {
  const chunks: string[] = []
  const data = [
    ': ping', 'event: start\ndata: {}',
    'event: token\ndata: {"text":"你好🌏"}',
    'event: token\ndata: {"text":"\\n继续"}',
    'event: done\ndata: {"id":5,"answer":"你好🌏\\n继续"}', '',
  ].join('\n\n').replaceAll('\n', '\r\n')
  const turn = await readEvents(stream(data), s => chunks.push(s))
  expect(chunks).toEqual(['你好🌏', '\n继续'])
  expect(turn.answer).toBe(chunks.join(''))
})

it('rejects a partial stream and propagates server errors', async () => {
  await expect(readEvents(stream('event: token\ndata: {"text":"A"}\n\n'), vi.fn())).rejects.toThrow('连接中断')
  await expect(readEvents(stream('event: error\ndata: {"message":"模型失败"}\n\n'), vi.fn())).rejects.toThrow('模型失败')
  await expect(readEvents(new Response('html'), vi.fn())).rejects.toThrow('事件流')
})

it('uses protected POST requests in both modes and propagates the abort signal', async () => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'test-token' })
  const fetch = vi.fn()
    .mockResolvedValueOnce(stream('event: done\ndata: {"id":2,"answer":"ok"}\n\n'))
    .mockResolvedValueOnce(Response.json({ code: 0, data: { id: 3, answer: 'ok' } }))
  vi.stubGlobal('fetch', fetch)
  const controller = new AbortController()
  for (const mode of [true, false]) {
    const result = await sendMessage(10, '私密问题', mode, controller.signal, vi.fn())
    expect(result.id).toBe(mode ? 2 : 3)
    const [url, options] = fetch.mock.calls.at(-1)!
    expect(url).toBe('/api/apps/10/chat' + (mode ? '/stream' : ''))
    expect(options.headers.get('Authorization')).toBe('Bearer test-token')
    expect(options.method).toBe('POST')
    expect(options.signal).toBe(controller.signal)
    expect(JSON.parse(options.body)).toEqual({ message: '私密问题' })
  }
})
