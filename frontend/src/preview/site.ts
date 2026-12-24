import type { Application } from '../api/client'

// Only used as the srcdoc of an opaque-origin sandbox. Keep policy before model HTML.
const policy = `<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer">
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
</script>`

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
