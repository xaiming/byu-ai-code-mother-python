import { expect, it } from 'vitest'
import { editFields, listing, newFilters, type ManagedApp } from '../src/api/management'

const item: ManagedApp = {
  id: 1, appName: '晴日书架', priority: 99, codeGenType: 'html',
  createdAt: '', updatedAt: '', cover: 'https://example.com/cover.jpg',
}

it('limits ownership and deletion filters to the admin endpoint', () => {
  const filters = { ...newFilters(), userId: '123', deleted: 'true', q: '  晴日&书架  ', priority: '0' }
  const url = new URL(listing('all', filters, 2, 10), 'https://example.org')
  expect(url.pathname).toBe('/admin/apps')
  expect(url.searchParams.get('userId')).toBe('123')
  expect(url.searchParams.get('priority')).toBe('0')
  expect(url.searchParams.get('q')).toBe('晴日&书架')
  expect(url.searchParams.get('page')).toBe('2')
  for (const scope of ['mine', 'featured'] as const) {
    const path = listing(scope, filters, 1, 20)
    expect(path).not.toMatch(/userId|priority|deleted/)
    expect(path.split('?')[0]).toBe(scope === 'mine' ? '/apps' : '/apps/featured')
  }
})

it('submits only changed fields and supports clearing a cover', () => {
  expect(editFields(item, 'mine', ' 书店 ', '', 0)).toEqual({ appName: '书店' })
  expect(editFields(item, 'all', item.appName, '', 0)).toEqual({ cover: null, priority: 0 })
  expect(editFields(item, 'all', item.appName, item.cover!, 99)).toEqual({})
})
