import { afterEach, expect, it, vi } from 'vitest'
import { builtSite, site } from '../src/preview/site'

afterEach(() => vi.unstubAllGlobals())

it('places the preview policy before any generated scripts', async () => {
  const source = '<html><head><script>window.hello = 1</script></head></html>'
  const html = await site({ 'index.html': '<!doctype html>' + source }, 'html')
  expect(html.indexOf('Content-Security-Policy')).toBeLessThan(html.indexOf('window.hello'))
  expect(html).toContain("default-src 'none'")
  expect(html.endsWith(source)).toBe(true)
})

it('embeds styles and scripts in place without executing markup in the application', async () => {
  const source = '<html><link href="./style.css" rel="stylesheet"><script defer src=script.js></script></html>'
  const html = await site({
    'index.html': source,
    'style.css': 'body{color:#f00}',
    'script.js': 'console.log("</script>中文")',
  }, 'multi_file')
  expect(html).toContain('data:text/css;charset=utf-8,body%7Bcolor%3A%23f00%7D')
  expect(html).toContain('defer src="data:text/javascript;charset=utf-8,')
  expect(html).toContain('%3C%2Fscript%3E')
  expect(html).not.toContain('src=script.js')
})

it('loads compiler text on demand, retries failures and escapes sandbox inputs', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(new Response('unavailable', { status: 503 }))
    .mockResolvedValueOnce(new Response('<html></html>', { headers: { 'Content-Type': 'text/html' } }))
    .mockResolvedValueOnce(new Response('export const compilerTest = true'))
  vi.stubGlobal('fetch', fetch)
  const files = {
    'index.html': '<html><div id="app"></div><script type="module" src="/src/main.js"></script></html>',
    'src/App.vue': '<template>hello</template><script>export default {}</script>',
    'src/main.js': 'console.log("</script><div>escape</div>")',
  }
  await site(files, 'html')
  expect(fetch).not.toHaveBeenCalled()
  await expect(site(files, 'vue_project')).rejects.toThrow('编译器加载失败')
  await expect(site(files, 'vue_project')).rejects.toThrow('编译器加载失败')
  const [html, again] = await Promise.all([site(files, 'vue_project'), site(files, 'vue_project')])
  expect(fetch).toHaveBeenCalledWith('/assets/vue-preview-compiler.txt')
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(again).toBe(html)
  expect(html).toContain('export const compilerTest = true')
  expect(html).not.toContain('src="/src/main.js"')
  expect(html).not.toContain('<div>escape</div>')
  expect(html).toContain('\\u003ctemplate>hello')
})

it('embeds hashed Vite assets as data URLs under the sandbox policy', () => {
  const html = builtSite({
    'index.html': '<!doctype html><html><head>'
      + '<link rel="stylesheet" crossorigin href="./assets/index-a.css"></head>'
      + '<body><div id="app"></div>'
      + '<script type="module" crossorigin src="./assets/index-b.js"></script></body></html>',
    'assets/index-a.css': 'body{color:red}',
    'assets/index-b.js': 'console.log("<script>")',
  })
  expect(html.indexOf('Content-Security-Policy')).toBeLessThan(html.indexOf('data:text/javascript'))
  expect(html).toContain('href="data:text/css;charset=utf-8,body%7Bcolor%3Ared%7D"')
  expect(html).toContain('src="data:text/javascript;charset=utf-8,')
  expect(html).not.toContain('./assets/index-b.js')
  expect(html).not.toContain('crossorigin')
  expect(html).toContain('%3Cscript%3E')
})

it('rejects a dist with missing entry or missing assets', () => {
  expect(() => builtSite({})).toThrow('index.html')
  expect(() => builtSite({
    'index.html': '<html><script type="module" src="./assets/a.js"></script></html>',
  })).toThrow('缺少资源')
})

it('keeps Vue Router history state inside the opaque sandbox', () => {
  const html = builtSite({
    'index.html': '<html><body><div id="app"></div></body></html>',
  })
  const script = html.slice(html.indexOf('<script>') + 8, html.indexOf('</script>'))
  const history = {
    state: null as unknown,
    replaceState: undefined as undefined | ((state: unknown, title: string, url: string) => void),
    pushState: undefined as undefined | ((state: unknown, title: string, url: string) => void),
  }
  const window = {} as Record<string, unknown>
  new Function('window', 'history', script)(window, history)
  history.replaceState?.({ back: null, current: '/' }, '', '#/')
  expect(history.state).toEqual({ back: null, current: '/' })
  history.pushState?.({ back: '/', current: '/about' }, '', '#/about')
  expect(history.state).toEqual({ back: '/', current: '/about' })
})

it('injects the element picker into every preview document', async () => {
  const html = await site({ 'index.html': '<html><body><h1>Hi</h1></body></html>' }, 'html')
  expect(html).toContain('byu-preview-host')
  expect(html).toContain('__byu-picking')
  expect(html).toContain("type: 'picked'")
  const dist = builtSite({
    'index.html': '<html><body><h1>Hi</h1></body></html>',
  })
  expect(dist).toContain("type: 'pick_cancelled'")
})
