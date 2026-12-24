import { afterEach, expect, it, vi } from 'vitest'
import {
  downloadProject, fileTree, filenameFromDisposition, generateCode, saveCodeFile,
  visualEditMessage,
} from '../src/api/code'

afterEach(() => vi.unstubAllGlobals())

function mockStream(...events: [string, object][]) {
  vi.stubGlobal('sessionStorage', { getItem: () => 'test-token' })
  const response = new Response(
    events.map(([name, data]) => 'event: ' + name + '\ndata: ' + JSON.stringify(data) + '\n\n').join(''),
    { headers: { 'Content-Type': 'text/event-stream' } },
  )
  const fetch = vi.fn().mockResolvedValue(response)
  vi.stubGlobal('fetch', fetch)
  return fetch
}

const signal = new AbortController().signal

it('keeps deltas in the right file and sends the version that was edited', async () => {
  const a = { path: 'index.html' }
  const b = { path: 'src/App.vue' }
  const fetch = mockStream(
    ['start', {}], ['file_start', a], ['file_delta', { ...a, text: '<html>' }],
    ['file_delta', { ...a, text: '\n' }], ['file_end', a], ['file_start', b],
    ['file_delta', { ...b, text: '书架' }], ['file_end', b], ['done', { version: { id: 8 } }],
  )
  const files: Record<string,string> = {}
  const result = await generateCode(4, '新增书架', 7, signal,
    path => { files[path] = '' }, (path, text) => { files[path] += text })
  expect(result.version?.id).toBe(8)
  expect(files).toEqual({ 'index.html': '<html>\n', 'src/App.vue': '书架' })
  expect(fetch.mock.calls[0][0]).toBe('/api/apps/4/code/generate')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ message: '新增书架', baseVersion: 7 })
})

it('rejects mismatches, unfinished files and service errors', async () => {
  const run = () => generateCode(1, '创建', null, signal, vi.fn(), vi.fn())
  mockStream(['file_start', { path: 'a' }], ['file_delta', { path: 'b', text: 'x' }])
  await expect(run()).rejects.toThrow('格式异常')
  mockStream(['file_start', { path: 'a' }], ['done', { version: { id: 2 } }])
  await expect(run()).rejects.toThrow('格式异常')
  mockStream(['start', {}])
  await expect(run()).rejects.toThrow('连接中断')
  mockStream(['error', { message: '缺少文件' }])
  await expect(run()).rejects.toThrow('缺少文件')
})

it('preserves text answers and creates no files', async () => {
  mockStream(['answer_delta', { text: '这是' }], ['answer_delta', { text: '首页' }],
    ['done', { version: null, answer: '这是首页' }])
  const callback = vi.fn()
  const answer: string[] = []
  const result = await generateCode(1, '解释', 1, signal, callback, callback, text => answer.push(text))
  expect(answer.join('')).toBe(result.answer)
  expect(result.version).toBeNull()
  expect(result.answer).toBe('这是首页')
  expect(callback).not.toHaveBeenCalled()
})

it('handles tool retries, replacement and deletion in the draft', async () => {
  const file = { path: 'src/App.vue' }
  mockStream(
    ['tool_start', { name: 'modifyFile' }],
    ['tool_end', { name: 'modifyFile', ok: false, message: '请重新读取' }],
    ['file_start', file], ['file_delta', { ...file, text: '修改后' }], ['file_end', file],
    ['tool_end', { name: 'modifyFile', ok: true, ...file }],
    ['file_delete', { path: 'src/old.css' }],
    ['tool_end', { name: 'deleteFile', ok: true, path: 'src/old.css' }],
    ['tool_end', { name: 'exit', ok: true }],
    ['done', { version: { id: 2 } }],
  )
  const files: Record<string, string> = { 'src/App.vue': '旧内容', 'src/old.css': '旧样式' }
  const progress: string[] = []
  await generateCode(1, '修改', 1, signal,
    path => { files[path] = '' }, (path, text) => { files[path] += text },
    undefined, status => progress.push(status), path => { delete files[path] })
  expect(files).toEqual({ 'src/App.vue': '修改后' })
  expect(progress[0]).toContain('正在修改文件')
  expect(progress[1]).toContain('请重新读取')
  expect(progress.at(-1)).toBe('已完成 3 步 · 校验工程')
})

it('groups files under unique full directory paths', () => {
  const tree = fileTree(['src/pages/B.vue', 'index.html', 'src/pages/A.vue', 'src/main.js'])
  expect(tree.map(row => row.path)).toEqual([
    'index.html', 'src', 'src/main.js', 'src/pages', 'src/pages/A.vue', 'src/pages/B.vue',
  ])
  expect(tree.filter(row => row.folder).map(row => row.depth)).toEqual([0, 1])
})

it('accepts build progress events before the saved Vue version', async () => {
  mockStream(
    ['start', {}],
    ['build_log', { phase: 'build', text: 'vite build' }],
    ['build_completed', { build_status: 'built', result: { status: 'built' } }],
    ['done', { version: { id: 9 } }],
  )
  const builds: [string, Record<string, unknown>][] = []
  const result = await generateCode(2, '创建', null, signal, vi.fn(), vi.fn(),
    undefined, undefined, undefined, (event, data) => { builds.push([event, data]) })
  expect(result.version?.id).toBe(9)
  expect(builds.map(([event]) => event)).toEqual(['build_log', 'build_completed'])
  expect(builds[0][1].text).toBe('vite build')
})

it('parses download file names and saves a single edited file', async () => {
  expect(filenameFromDisposition(
    'attachment; filename="app-1-v2.zip"; filename*=UTF-8\'\'%E7%A4%BA%E4%BE%8B-v2.zip',
  )).toBe('示例-v2.zip')
  expect(filenameFromDisposition('attachment; filename="plain.zip"', 'fallback.zip')).toBe('plain.zip')
  expect(filenameFromDisposition(null, 'fallback.zip')).toBe('fallback.zip')

  vi.stubGlobal('sessionStorage', { getItem: () => 'test-token' })
  const fetch = vi.fn().mockResolvedValue(Response.json({
    code: 0, data: { id: 9, codeGenType: 'html', instruction: '手动编辑 index.html', model: 'manual', createdAt: '2026-12-24T00:00:00' },
  }))
  vi.stubGlobal('fetch', fetch)
  const version = await saveCodeFile(4, 8, 'index.html', '<html>改</html>')
  expect(version.id).toBe(9)
  expect(fetch.mock.calls[0][0]).toBe('/api/apps/4/code/file')
  expect(fetch.mock.calls[0][1].method).toBe('PUT')
  expect(fetch.mock.calls[0][1].headers.get('Authorization')).toBe('Bearer test-token')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
    baseVersion: 8, path: 'index.html', content: '<html>改</html>',
  })
})

it('downloads a version zip through the authenticated API', async () => {
  vi.useFakeTimers()
  try {
    vi.stubGlobal('sessionStorage', { getItem: () => 'test-token' })
    const fetch = vi.fn().mockResolvedValue(new Response(new Blob(['zip-bytes']), {
      status: 200,
      headers: {
        'Content-Type': 'application/zip',
        'Content-Disposition': 'attachment; filename="app-4-v2.zip"; filename*=UTF-8\'\'%E7%A4%BA%E4%BE%8B-v2.zip',
      },
    }))
    vi.stubGlobal('fetch', fetch)
    const link = { click: vi.fn(), remove: vi.fn(), style: {} as Record<string, string>, href: '', download: '' }
    const append = vi.fn()
    vi.stubGlobal('document', { createElement: vi.fn(() => link), body: { append } })
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:preview')
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const name = await downloadProject(4, 2)
    expect(name).toBe('示例-v2.zip')
    expect(fetch.mock.calls[0][0]).toBe('/api/apps/4/code/download?version=2')
    expect(append).toHaveBeenCalledWith(link)
    expect(link.download).toBe('示例-v2.zip')
    expect(link.click).toHaveBeenCalledTimes(1)
    expect(link.remove).toHaveBeenCalledTimes(1)
    vi.runAllTimers()
    expect(revoke).toHaveBeenCalledWith('blob:preview')
    create.mockRestore()
    revoke.mockRestore()
  } finally {
    vi.useRealTimers()
  }
})

it('builds a bounded visual edit target that follows the prompt marker', () => {
  const message = visualEditMessage({
    tag: 'h1', id: '', classes: 'hero-title', selector: 'main > section > h1',
    text: '潮汐之间', html: '<h1 class="hero-title">' + 'x'.repeat(5000) + '</h1>',
    attrs: { class: 'hero-title', 'data-scroll': '1' },
  }, '把标题改成蓝色', 'vue_project')
  expect(message.startsWith('【可视化编辑目标】')).toBe(true)
  expect(message).toContain('标签: h1')
  expect(message).toContain('CSS 选择器: main > section > h1')
  expect(message).toContain('元素文本: 潮汐之间')
  expect(message).toContain('修改要求: 把标题改成蓝色')
  expect(message).toContain('Vue 工程')
  expect(message.length).toBeLessThan(8000)
})
