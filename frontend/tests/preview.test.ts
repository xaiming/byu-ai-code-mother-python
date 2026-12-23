import { expect, it } from 'vitest'
import { site } from '../src/preview/site'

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

it('does not leak Vue component text or project scripts into the outer HTML', async () => {
  const html = await site({
    'index.html': '<html><div id="app"></div><script type="module" src="/src/main.js"></script></html>',
    'src/App.vue': '<template>hello</template><script>export default {}</script>',
    'src/main.js': 'console.log("</script><div>escape</div>")',
  }, 'vue_project')
  expect(html).not.toContain('src="/src/main.js"')
  expect(html).not.toContain('<div>escape</div>')
  expect(html).toContain('\\u003ctemplate>hello')
})
