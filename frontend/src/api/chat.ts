import { streamEvents } from './events'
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

export async function readEvents(response: Response, onText: (text: string) => void): Promise<Turn> {
  for await (const {event, data} of streamEvents(response)) {
    if (event === 'token' && typeof data.text === 'string') onText(data.text)
    if (event === 'done' && data.id && typeof data.answer === 'string') return data
  }
  throw new Error('缺少完整的对话结果')
}

export async function sendMessage(
  id: number, message: string, stream: boolean, signal: AbortSignal, onText: (text: string) => void,
): Promise<Turn> {
  const path = '/apps/' + id + '/chat'
  if (!stream) return api<Turn>(path, 'POST', { message }, signal)
  const response = await request(path + '/stream', 'POST', { message }, signal)
  return readEvents(response, onText)
}
