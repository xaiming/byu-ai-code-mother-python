import { request, type Application } from './client'
import { streamEvents } from './events'

export interface Version {
  id: number
  codeGenType: Application['codeGenType']
  instruction: string
  model: string
  createdAt: string
}

export interface Project {
  version: Version | null
  files: Record<string, string>
  configured: boolean
}

interface Result { version: Version | null, answer?: string }

export async function generateCode(
  id: number, message: string, baseVersion: number | null, signal: AbortSignal,
  onFile: (path: string) => void, onText: (path: string, text: string) => void,
  onAnswer?: (text: string) => void,
): Promise<Result> {
  const response = await request('/apps/' + id + '/code/generate', 'POST', { message, baseVersion }, signal)
  let current = ''
  for await (const { event, data } of streamEvents(response)) {
    if (event === 'answer_delta' && !current && typeof data.text === 'string') {
      onAnswer?.(data.text)
    } else if (event === 'file_start' && !current && typeof data.path === 'string') {
      current = data.path
      onFile(current)
    } else if (event === 'file_delta' && current && data.path === current && typeof data.text === 'string') {
      onText(current, data.text)
    } else if (event === 'file_end' && current && data.path === current) {
      current = ''
    } else if (event === 'done' && !current && (data.version?.id || data.answer)) {
      return data
    } else if (event !== 'start') {
      throw new Error('文件流格式异常，请重新加载已保存版本')
    }
  }
  throw new Error('没有收到生成结果')
}

// Only a display hierarchy. No browser-supplied paths are sent to the server.
export function fileTree(names: string[]) {
  const seen = new Set<string>()
  const rows: { name: string, path: string, depth: number, folder: boolean }[] = []
  for (const name of names.slice().sort()) {
    const parts = name.split('/')
    parts.forEach((part, depth) => {
      const path = parts.slice(0, depth + 1).join('/')
      if (!seen.has(path)) {
        seen.add(path)
        rows.push({ name: part, path, depth, folder: depth < parts.length - 1 })
      }
    })
  }
  return rows
}
