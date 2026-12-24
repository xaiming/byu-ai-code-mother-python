import { request, types } from './client'
import { streamEvents } from './events'
import { toolLabels } from './code'

export const steps = {
  image_collector: '收集图片素材', prompt_enhancer: '增强提示词', router: '选择生成方案',
  code_generator: '生成网站代码', code_quality_check: '检查代码质量', project_builder: '构建 Vue 工程',
}
export type NodeId = keyof typeof steps
type Mode = keyof typeof types
export interface WorkflowInput { originalPrompt: string, codeGenType: Mode | 'auto', enhance: boolean }
export interface Review { is_valid: boolean, errors: string[], suggestions: string[], source: string, retry_count: number }
export interface Run {
  state: 'idle' | 'running' | 'completed' | 'failed' | 'stopped'
  current?: NodeId
  mode?: Mode
  completed: Partial<Record<NodeId,string>>
  images: { description: string, url: string }[]
  enhanced: string
  messages: string[]
  warnings: string[]
  reviews: Review[]
  files: Record<string,string>
  selected: string
  note: string
  error: string
  retry: number
  maxRetries: number
  calls?: number
}
export function emptyRun(): Run {
  return {
    state: 'idle', completed: {}, images: [], enhanced: '', messages: [], warnings: [],
    reviews: [], files: {}, selected: '', note: '', error: '', retry: 0, maxRetries: 0,
  }
}

export async function executeWorkflow(run: Run, body: WorkflowInput, signal: AbortSignal) {
  run.state = 'running'
  let current = ''
  try {
    const response = await request('/workflow/execute-sse', 'POST', body, signal)
    for await (const { event, data } of streamEvents(response)) {
      signal.throwIfAborted()
      const node: NodeId = data.node
      switch (event) {
        case 'workflow_started':
          run.maxRetries = data.max_retries
          break
        case 'node_started':
          run.current = node
          break
        case 'node_completed': {
          let detail = '已完成'
          if (node === 'image_collector') {
            run.images = data.image_list
            detail = run.images.length + ' 张'
          } else if (node === 'prompt_enhancer') {
            run.enhanced = data.enhanced_prompt
            if (!body.enhance) detail = '使用原文'
          } else if (node === 'router') {
            const mode: Mode = data.generation_type
            run.mode = mode
            detail = types[mode]
          } else if (node === 'code_generator') {
            detail = data.file_count ? data.file_count + ' 个文件' : '待检查'
          } else if (node === 'code_quality_check') {
            detail = run.reviews.at(-1)?.is_valid ? '已通过' : '未通过'
          } else if (node === 'project_builder') {
            detail = data.build_status === 'built' ? '已构建' : data.build_status === 'failed' ? '失败' : '待接入'
          }
          run.completed[node] = detail
          run.warnings.push(...data.warnings)
          break
        }
        case 'token':
          if (node === 'prompt_enhancer') run.enhanced += data.text
          else run.note += data.text
          break
        case 'tool_start':
          run.messages.push('正在' + (toolLabels[data.name] || '调用工具'))
          break
        case 'tool_end':
          run.messages.push(data.ok ? [toolLabels[data.name], data.path].join(' ').trim() : data.message)
          break
        case 'file_start':
          current = data.path
          run.selected = current
          run.files[current] = ''
          break
        case 'file_delta':
          if (!current || current !== data.path) throw new Error('源码流文件不匹配')
          run.files[current] += data.text
          break
        case 'file_end':
          if (!current || current !== data.path) throw new Error('源码流文件未完成')
          run.messages.push('已更新 ' + current)
          current = ''
          break
        case 'file_delete':
          delete run.files[data.path]
          if (run.selected === data.path) run.selected = Object.keys(run.files)[0] || ''
          break
        case 'quality_check':
          run.reviews.push(data)
          break
        case 'retry':
          run.retry = data.retry_count
          run.note = current = ''
          delete run.completed.code_generator
          delete run.completed.code_quality_check
          run.messages.push('开始第 ' + run.retry + ' 次修复')
          break
        case 'build_completed':
          if (data.build_status === 'not_configured') run.messages.push('构建服务待接入，使用浏览器沙箱预览')
          break
        case 'workflow_error':
          run.calls = data.model_calls
          throw new Error(data.message)
        case 'workflow_completed':
          if (!data.files?.['index.html'] || !Object.hasOwn(types, data.generation_type)) {
            throw new Error('未收到完整的工程文件')
          }
          run.files = data.files
          run.mode = data.generation_type
          run.selected = 'index.html'
          run.calls = data.model_calls
          if (data.build_status === 'skipped') run.completed.project_builder = '无需构建'
          run.state = 'completed'
          run.current = undefined
          return
      }
    }
    throw new Error('工作流提前结束')
  } catch (error) {
    run.state = signal.aborted ? 'stopped' : 'failed'
    run.error = signal.aborted ? '已停止本次运行' : (error as Error).message
  }
}
