import type { AppSummary, Application } from './client'

export type Scope = 'all' | 'mine' | 'featured'
export type ManagedApp = AppSummary & Partial<Pick<Application, 'userId' | 'initPrompt'>> & {
  deletedAt?: string | null
}

export const paths = { all: '/admin/apps', mine: '/apps', featured: '/apps/featured' }
export const featuredPriority = 99
export function newFilters() {
  return {
    q: '', codeGenType: '', userId: '', id: '', priority: '', deleted: '',
    initPrompt: '', cover: '', sort: 'id', order: 'desc',
  }
}
export type Filters = ReturnType<typeof newFilters>

export function listing(scope: Scope, filters: Filters, page: number, size: number) {
  const params = new URLSearchParams({ page: String(page), size: String(size) })
  for (const [key, value] of Object.entries(filters)) {
    if (scope !== 'all' && !['q', 'codeGenType', 'sort', 'order'].includes(key)) continue
    if (value.trim()) params.set(key, value.trim())
  }
  return paths[scope] + '?' + params
}

export function editFields(item: ManagedApp, scope: Scope, name: string, cover: string, priority: number) {
  const patch: {appName?: string, cover?: string | null, priority?: number} = {}
  if (name.trim() !== item.appName) patch.appName = name.trim()
  if (scope === 'all') {
    if ((cover.trim() || null) !== item.cover) patch.cover = cover.trim() || null
    if (priority !== item.priority) patch.priority = priority
  }
  return patch
}
