import { api, request } from './client'
import { streamEvents } from './events'
import { steps } from './workflow'

export const statusLabels = {
  PENDING: '排队中', RUNNING: '执行中', PAUSING: '正在暂停', PAUSED: '已暂停',
  RECOVERING: '恢复中', FAILED: '失败', CANCELLED: '已取消', COMPLETED: '已完成',
}
export const nodeLabels: Record<string,string> = { ...steps, intent_router: '识别需求', chat: '回答问题', start: '准备任务' }
export interface BuildResult {
  status: 'built' | 'failed'
  phase: string
  durationMs: number
  log: string
  message?: string
  fileCount?: number
  size?: number
}
export interface Task {
  runId: string
  appId: number
  userMessage: string
  intent: 'CHAT'|'MODIFY'|'CREATE'|null
  status: keyof typeof statusLabels
  currentStep: string
  modelCalls: number
  retryCount: number
  retryable: boolean
  resultVersionId: number|null
  resultTurnId: number|null
  errorMessage: string|null
  qualityResult?: { is_valid: boolean, errors:string[], suggestions:string[] }
  buildResult?: BuildResult | null
}
export type Action = 'pause'|'resume'|'retry'|'cancel'
export function taskLabel(status?: string, step?: string) {
  if (status === 'RUNNING' && step && nodeLabels[step]) return nodeLabels[step]
  return statusLabels[status as Task['status']] ?? ''
}
export function active(task: Task) {
  return !['CANCELLED','COMPLETED','FAILED'].includes(task.status)
}

// Closing a view only disconnects the reader. Only the control API changes a job.
export async function subscribeTask(task: Task, signal: AbortSignal,
  receive: (event:string, data:Record<string,any>)=>void): Promise<Task> {
  const base = '/apps/' + task.appId + '/runs/' + task.runId
  let cursor = '0-0'
  let failures = 0
  while (!signal.aborted) {
    try {
      const response = await request(base + '/events?after=' + cursor, 'GET', undefined, signal)
      for await (const { event, data, id } of streamEvents(response)) {
        signal.throwIfAborted()
        if (event === 'run_finished') return data
        if (id) cursor = id
        failures = 0
        receive(event, data)
      }
    } catch (error) {
      if (signal.aborted) throw error
      failures++
      receive('reconnecting', {})
      await new Promise(resolve => setTimeout(resolve, Math.min(4000, 500 * failures)))
      signal.throwIfAborted()
      try {
        const latest = await api<Task>(base,'GET',undefined,signal)
        if (!active(latest) || latest.status === 'PAUSED') return latest
      } catch (e) {
        if (failures >= 12) throw e
      }
    }
  }
  throw new Error('已断开订阅')
}
