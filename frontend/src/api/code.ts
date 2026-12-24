import { api, request, type Application } from './client'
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
  dist: Record<string, string> | null
  buildError: string | null
  configured: boolean
}

export interface PickedElement {
  tag: string
  id: string
  classes: string
  selector: string
  text: string
  html: string
  attrs: Record<string, string>
}

function clipText(value: string, limit: number) {
  return value.length > limit ? value.slice(0, limit) + '…' : value
}

// The generation prompts look for exactly this marker to know the user picked
// an element in the preview and that the request should stay scoped to it.
export function visualEditMessage(
  element: PickedElement, instruction: string, mode?: Application['codeGenType'],
) {
  const lines = ['【可视化编辑目标】', '标签: ' + element.tag]
  if (element.id) lines.push('id: ' + clipText(element.id, 80))
  if (element.classes) lines.push('class: ' + clipText(element.classes, 200))
  lines.push('CSS 选择器: ' + clipText(element.selector, 300))
  if (element.text) lines.push('元素文本: ' + clipText(element.text, 300))
  lines.push('', '修改要求: ' + instruction.trim())
  if (mode === 'vue_project') {
    lines.push('提示: 这是 Vue 工程，请在 src 下定位包含对应文本、class 或标签的组件或样式文件。')
  }
  return lines.join('\n')
}

interface Result { version: Version | null, answer?: string }
export const toolLabels: Record<string, string> = {
  readDir: '查看目录', readFile: '读取文件', writeFile: '写入文件',
  modifyFile: '修改文件', deleteFile: '删除文件', exit: '校验工程',
}

export async function saveCodeFile(
  id: number, baseVersion: number, path: string, content: string,
): Promise<Version> {
  return api<Version>('/apps/' + id + '/code/file', 'PUT',
    { baseVersion, path, content }, AbortSignal.timeout(360000))
}

export function filenameFromDisposition(header: string | null, fallback = 'project.zip') {
  if (!header) return fallback
  const star = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(header)
  if (star) {
    try { return decodeURIComponent(star[1].trim().replace(/^"|"$/g, '')) } catch { /* use plain name */ }
  }
  const plain = /filename\s*=\s*(?:"([^"]*)"|([^;]+))/i.exec(header)
  return (plain?.[1] ?? plain?.[2] ?? fallback).trim() || fallback
}

export async function downloadProject(id: number, version?: number): Promise<string> {
  const query = version ? '?version=' + version : ''
  const response = await request('/apps/' + id + '/code/download' + query, 'GET',
    undefined, AbortSignal.timeout(120000))
  const blob = await response.blob()
  const name = filenameFromDisposition(
    response.headers.get('Content-Disposition'), 'app-' + id + (version ? '-v' + version : '') + '.zip')
  const href = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = href
  link.download = name
  link.style.display = 'none'
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(href), 2000)
  return name
}

export async function generateCode(
  id: number, message: string, baseVersion: number | null, signal: AbortSignal,
  onFile: (path: string) => void, onText: (path: string, text: string) => void,
  onAnswer?: (text: string) => void,
  onTool?: (status: string) => void, onDelete?: (path: string) => void,
  onBuild?: (event: 'build_log' | 'build_completed', data: Record<string, any>) => void,
): Promise<Result> {
  const response = await request('/apps/' + id + '/code/generate', 'POST', { message, baseVersion }, signal)
  let current = ''
  let finished = 0
  for await (const { event, data } of streamEvents(response)) {
    if (event === 'answer_delta' && !current && typeof data.text === 'string') {
      onAnswer?.(data.text)
    } else if (event === 'tool_start' && !current && typeof data.name === 'string') {
      onTool?.('正在' + (toolLabels[data.name] ?? '处理文件') + '…')
    } else if (event === 'tool_end' && !current && typeof data.ok === 'boolean' && typeof data.name === 'string') {
      const label = toolLabels[data.name] ?? '工具调用'
      onTool?.(data.ok
        ? `已完成 ${++finished} 步 · ${label} ${data.path || ''}`.trim()
        : `${label}失败，正在尝试修正。\n${data.message || ''}`)
    } else if (event === 'file_delete' && !current && typeof data.path === 'string') {
      onDelete?.(data.path)
    } else if (event === 'file_start' && !current && typeof data.path === 'string') {
      current = data.path
      onFile(current)
    } else if (event === 'file_delta' && current && data.path === current && typeof data.text === 'string') {
      onText(current, data.text)
    } else if (event === 'file_end' && current && data.path === current) {
      current = ''
    } else if ((event === 'build_log' || event === 'build_completed') && !current) {
      onBuild?.(event, data)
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
