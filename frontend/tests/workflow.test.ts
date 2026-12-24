import { afterEach, expect, it, vi } from 'vitest'
import { emptyRun, executeWorkflow, type WorkflowInput } from '../src/api/workflow'

const input: WorkflowInput = { originalPrompt: '个人博客', codeGenType: 'auto', enhance: true }
afterEach(() => vi.unstubAllGlobals())
function feed(...items: [string, object][]) {
  vi.stubGlobal('sessionStorage', { getItem: () => 'token' })
  const data = items.map(([event, payload]) => 'event: ' + event + '\r\ndata: ' + JSON.stringify(payload) + '\r\n\r\n').join('')
  const response = new Response(data, { headers: { 'Content-Type': 'text/event-stream' } })
  const fetch = vi.fn().mockResolvedValue(response)
  vi.stubGlobal('fetch', fetch)
  return fetch
}

it('keeps quality history and finishes with the reviewed version only', async () => {
  const file = { path: 'index.html' }
  const files = { 'index.html': '<html>已修复</html>' }
  const fetch = feed(
    ['workflow_started', { max_retries: 3 }],
    ['node_started', { node: 'prompt_enhancer' }],
    ['token', { node: 'prompt_enhancer', text: '简洁' }],
    ['node_completed', { node: 'router', generation_type: 'html', warnings: [] }],
    ['file_start', file], ['file_delta', { ...file, text: '草稿' }], ['file_end', file],
    ['quality_check', { is_valid: false, errors: ['缺少功能'] }],
    ['retry', { retry_count: 1 }], ['file_delete', file],
    ['node_started', { node: 'code_generator' }], ['token', { text: '补齐功能' }],
    ['quality_check', { is_valid: true, errors: [] }],
    ['workflow_completed', { generation_type: 'html', files, build_status: 'skipped', model_calls: 7 }],
  )
  const run = emptyRun()
  await executeWorkflow(run, input, new AbortController().signal)
  expect(run.files).toEqual(files)
  expect(run.state).toBe('completed')
  expect(run.completed.project_builder).toBe('无需构建')
  expect(run.note).toBe('补齐功能')
  expect(run.enhanced).toBe('简洁')
  expect(run.retry).toBe(1)
  expect(run.reviews.map(r => r.is_valid)).toEqual([false, true])
  expect(fetch.mock.calls[0][0]).toBe('/api/workflow/execute-sse')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual(input)
})

it('shows pending Vue build honestly and records tool errors', async () => {
  feed(
    ['tool_end', { ok: false, message: '片段不唯一' }],
    ['build_completed', { build_status: 'not_configured' }],
    ['node_completed', { node: 'project_builder', build_status: 'not_configured', warnings: [] }],
    ['workflow_completed', { generation_type: 'vue_project', files: { 'index.html': '<html></html>' } }],
  )
  const run = emptyRun()
  await executeWorkflow(run, input, new AbortController().signal)
  expect(run.completed.project_builder).toBe('待接入')
  expect(run.messages).toContain('片段不唯一')
})

it('stops on cancellation, workflow errors, missing output or interrupted streams', async () => {
  for (const method of ['cancel', 'error', 'invalid', 'disconnect']) {
    const run = emptyRun()
    const controller = new AbortController()
    if (method === 'cancel') controller.abort()
    if (method === 'invalid') feed(['workflow_completed', {}])
    else if (method === 'disconnect') feed(['workflow_started', {}])
    else feed(['workflow_error', { message: '未通过' }])
    await executeWorkflow(run, input, controller.signal)
    expect(run.state).toBe(method === 'cancel' ? 'stopped' : 'failed')
    if (method === 'error') expect(run.error).toBe('未通过')
  }
})
