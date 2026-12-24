export interface Check {
  ok: boolean
  latency_ms: number
}

export interface Services {
  api: Check
  mysql: Check | null
  redis: Check | null
  workflow: Check | null
}

function isCheck(value: unknown): value is Check {
  if (!value || typeof value !== 'object') return false
  return 'ok' in value && typeof value.ok === 'boolean'
    && 'latency_ms' in value && typeof value.latency_ms === 'number'
    && Number.isFinite(value.latency_ms) && value.latency_ms >= 0
}

export async function checkServices(): Promise<Services> {
  // 进程存活和依赖探测独立请求，避免数据库超时影响 API 耗时。
  const start = performance.now()
  const live = fetch('/api/health/', { signal: AbortSignal.timeout(5000), cache: 'no-store' })
    .then(async response => {
      const ok = response.ok && await response.text() === 'healthy'
      return { ok, latency_ms: performance.now() - start }
    })
    .catch(() => ({ ok: false, latency_ms: performance.now() - start }))

  const ready = fetch('/api/health/ready', { signal: AbortSignal.timeout(32000), cache: 'no-store' })
    .then(async response => {
      if (![200, 503].includes(response.status)) return null
      const { data } = await response.json()
      if (isCheck(data?.mysql) && isCheck(data?.redis)) return data
      return null
    })
    .catch(() => null)

  const [api, data] = await Promise.all([live, ready])
  return { api, mysql: data?.mysql ?? null, redis: data?.redis ?? null, workflow: isCheck(data?.workflow) ? data.workflow : null }
}
