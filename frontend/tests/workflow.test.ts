import { afterEach, expect, it, vi } from 'vitest'
import { emptyRun, executeWorkflow, stepState, type WorkflowInput } from '../src/api/workflow'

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

it('records Vue build logs, the built dist and tool errors', async () => {
  const result = {
    status: 'built', phase: 'validate', durationMs: 35,
    log: 'npm install\nvite build', fileCount: 2, size: 100,
  }
  const dist = { 'index.html': '<html><script src="./assets/a.js"></script></html>', 'assets/a.js': 'x' }
  feed(
    ['tool_end', { ok: false, message: '片段不唯一' }],
    ['build_log', { phase: 'install', text: 'npm install' }],
    ['build_log', { phase: 'build', text: 'vite build' }],
    ['build_completed', { build_status: 'built', result }],
    ['node_completed', { node: 'project_builder', build_status: 'built', warnings: [] }],
    ['workflow_completed', { generation_type: 'vue_project', files: { 'index.html': '<html></html>' }, build_status: 'built', dist }],
  )
  const run = emptyRun()
  await executeWorkflow(run, input, new AbortController().signal)
  expect(run.completed.project_builder).toBe('已构建')
  expect(run.messages).toContain('片段不唯一')
  expect(run.messages).toContain('构建成功 · 2 个文件')
  expect(run.buildLog).toBe('npm install\nvite build')
  expect(run.buildResult).toEqual(result)
  expect(run.dist).toEqual(dist)
})

it('reports a failed Vue build instead of marking it built', async () => {
  const result = { status: 'failed', phase: 'build', durationMs: 8, log: 'src/App.vue', message: 'Vue 编译失败' }
  feed(
    ['node_started', { node: 'project_builder' }],
    ['build_log', { phase: 'build', text: 'vite build' }],
    ['build_completed', { build_status: 'failed', result }],
    ['workflow_error', { message: 'Vue 编译失败', status_code: 422, node: 'project_builder' }],
  )
  const run = emptyRun()
  await executeWorkflow(run, input, new AbortController().signal)
  expect(run.state).toBe('failed')
  expect(run.error).toBe('Vue 编译失败')
  expect(run.current).toBe('project_builder')
  expect(run.completed.project_builder).toBe('失败')
  expect(stepState(run, 'project_builder')).toBe('failed')
  expect(run.buildResult).toEqual(result)
  expect(run.buildLog).toBe('vite build')
  expect(run.messages).toContain('构建失败：Vue 编译失败')
})

it('never marks a failed or skipped step as done', () => {
  const run = emptyRun()
  run.completed.code_quality_check = '已通过'
  run.completed.project_builder = '失败'
  expect(stepState(run, 'code_quality_check')).toBe('done')
  expect(stepState(run, 'project_builder')).toBe('failed')
  run.state = 'completed'
  expect(stepState(run, 'project_builder')).toBe('failed')
  run.completed.project_builder = '无需构建'
  expect(stepState(run, 'project_builder')).toBe('skip')
  run.state = 'failed'
  run.current = 'code_generator'
  expect(stepState(run, 'code_generator')).toBe('failed')
})

it('records the image plan, four branches and the aggregated image list', async () => {
  const image = { description: '咖啡', url: 'https://images.example/coffee.jpg' }
  const plan = {
    content_image_tasks: [{ query: '咖啡' }], illustration_tasks: [],
    diagram_tasks: [], logo_tasks: [{ name: '晴日', description: '咖啡店标志' }],
  }
  feed(
    ['node_started', { node: 'image_plan' }],
    ['node_completed', { node: 'image_plan', image_plan: plan, warnings: [] }],
    ['node_started', { node: 'content_image_subgraph' }],
    ['node_completed', { node: 'content_image_subgraph', content_images: [image], warnings: [] }],
    ['node_completed', {
      node: 'image_aggregator', image_list: [image],
      warnings: ['插画收集超时，已跳过'],
    }],
    ['workflow_completed', {
      generation_type: 'html', files: { 'index.html': '<html></html>' },
      build_status: 'skipped', image_list: [image], model_calls: 5,
    }],
  )
  const run = emptyRun()
  await executeWorkflow(run, input, new AbortController().signal)
  expect(run.completed.image_plan).toBe('已规划 2 个任务')
  expect(run.completed.content_image_subgraph).toBe('1 张')
  expect(run.completed.image_aggregator).toBe('1 张')
  expect(run.images).toEqual([image])
  expect(run.warnings).toContain('插画收集超时，已跳过')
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
