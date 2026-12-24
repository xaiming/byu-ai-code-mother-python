import type { Application } from '../api/client'
import selection from './selection.js?raw'

// Only used as the srcdoc of an opaque-origin sandbox. Keep policy before model HTML.
export const policy = `<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' data: blob:; style-src 'unsafe-inline' data: https:; img-src https: data: blob:; font-src https: data:; base-uri 'none'; form-action 'none'">
<script>
for (const name of ['localStorage','sessionStorage']) {
  const data = new Map()
  Object.defineProperty(window, name, {value: {
    get length(){ return data.size },
    key: index => Array.from(data.keys())[index] ?? null,
    getItem: key => data.get(String(key)) ?? null,
    setItem: (key, value) => { data.set(String(key), String(value)) },
    removeItem: key => { data.delete(String(key)) },
    clear: () => data.clear()
  }})
}
// An opaque srcdoc cannot update its URL. Vue Router calls history.replaceState
// during setup and would otherwise abort navigation; keep state in this frame.
{
  let state = null
  try {
    Object.defineProperty(history, 'state', {get: () => state, configurable: true})
    history.replaceState = next => { state = next }
    history.pushState = next => { state = next }
  } catch {}
}
</script>
<script>${selection}</script>`

function assetName(ref: string) {
  const name = ref.split(/[?#]/)[0].replace(/^\.?\//, '')
  try { return decodeURIComponent(name) } catch { return name }
}

function assetUrl(dist: Record<string, string>, ref: string, type: string) {
  const name = assetName(ref)
  const text = dist[name]
  if (text === undefined) throw new Error('构建产物缺少资源 ' + name)
  return 'data:' + type + ';charset=utf-8,' + encodeURIComponent(text).replaceAll("'", '%27')
}

function withoutCrossorigin(attrs: string) {
  return attrs.replace(/\s+crossorigin\b(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?/gi, '')
}

// A Vite dist references hashed files through relative paths. An opaque srcdoc
// cannot request those paths, so embed them as data URLs under the same policy.
export function builtSite(dist: Record<string, string>) {
  const html = dist['index.html']
  if (typeof html !== 'string') throw new Error('构建产物缺少 index.html')
  let page = html.replace(/^\s*<!doctype\s+html\s*>/i, '')
  page = page.replace(/<link\b[^>]*>/gi, tag => {
    if (!/\brel\s*=\s*(?:"[^"]*\bstylesheet\b[^"]*"|'[^']*\bstylesheet\b[^']*'|stylesheet\b)/i.test(tag)) return tag
    const href = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(tag)
    if (!href) return tag
    const ref = href[1] ?? href[2] ?? href[3] ?? ''
    if (ref.startsWith('data:')) return tag
    return withoutCrossorigin(tag.replace(href[0], 'href="' + assetUrl(dist, ref, 'text/css') + '"'))
  })
  page = page.replace(
    /<script\b([^>]*?)\ssrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))([^>]*)>\s*<\/script\s*>/gi,
    (tag, before: string, dq: string | undefined, sq: string | undefined, bare: string | undefined, after: string) => {
      const ref = dq ?? sq ?? bare ?? ''
      if (ref.startsWith('data:')) return tag
      const attrs = withoutCrossorigin(before + after)
      return '<script' + attrs + ' src="' + assetUrl(dist, ref, 'text/javascript') + '"></script>'
    },
  )
  return policy + page
}

export async function site(files: Record<string, string>, mode: Application['codeGenType']) {
  let html = files['index.html'].replace(/^\s*<!doctype\s+html\s*>/i, '')
  if (mode === 'multi_file') {
    const css = encodeURIComponent(files['style.css']).replaceAll("'", '%27')
    const js = encodeURIComponent(files['script.js']).replaceAll("'", '%27')
    html = html
      .replace(/(<link\b[^>]*?\shref\s*=\s*)(["']?)(?:\.\/)?style\.css\2(?=[\s/>])/gi,
        (_, prefix) => prefix + '"data:text/css;charset=utf-8,' + css + '"')
      .replace(/(<script\b[^>]*?\ssrc\s*=\s*)(["']?)(?:\.\/)?script\.js\2(?=[\s/>])/gi,
        (_, prefix) => prefix + '"data:text/javascript;charset=utf-8,' + js + '"')
  } else if (mode === 'vue_project') {
    const { boot } = await import('./vue')
    html = html.replace(/<script\b[^>]*?\ssrc\s*=\s*["']?\.?\/?src\/main\.js["']?[^>]*>\s*<\/script\s*>/gi, '')
    html += await boot(files)
  }
  return policy + html
}
