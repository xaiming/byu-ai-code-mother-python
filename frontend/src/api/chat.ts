import { api, request } from './client'

export interface Turn {
  id: number
  question: string
  answer: string
  model: string
  createdAt: string
}

export interface History {
  items: Turn[]
  nextBefore: number | null
  model: string
  configured: boolean
}

// POST + fetch keeps the JWT out of URLs. Network chunks can split UTF-8 and CRLF.
export async function readEvents(response: Response, onText: (text: string) => void): Promise<Turn> {
  if (!response.body || !response.headers.get('content-type')?.includes('text/event-stream')) {
    throw new Error('服务器未返回事件流')
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += value
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop()!
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/)
        const event = lines.find(line => line.startsWith('event:'))?.slice(6).trim()
        if (!event || event === 'start') continue
        const json = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5)).join('\n')
        const data = JSON.parse(json)
        if (event === 'error') throw new Error(data.message || '对话中断')
        if (event === 'token' && typeof data.text === 'string') onText(data.text)
        if (event === 'done' && data.id && typeof data.answer === 'string') return data
      }
    }
    throw new Error('连接中断，请刷新查看已保存的对话')
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export async function sendMessage(
  id: number, message: string, stream: boolean, signal: AbortSignal, onText: (text: string) => void,
): Promise<Turn> {
  const path = '/apps/' + id + '/chat'
  if (!stream) return api<Turn>(path, 'POST', { message }, signal)
  const response = await request(path + '/stream', 'POST', { message }, signal)
  return readEvents(response, onText)
}
