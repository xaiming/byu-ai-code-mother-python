import vue from 'vue/dist/vue.esm-browser.prod.js?raw'
import router from 'vue-router/dist/vue-router.esm-browser.prod.js?raw'
import lexer from 'es-module-lexer/js?raw'
import runtime from './runtime.js?raw'

let compilerSource: Promise<string> | undefined

async function loadCompiler() {
  const response = await fetch(import.meta.env.BASE_URL + 'assets/vue-preview-compiler.txt')
  if (!response.ok || response.headers.get('content-type')?.includes('text/html')) {
    throw new Error('Vue 预览编译器加载失败，请重新加载预览。')
  }
  return response.text()
}

export async function boot(files: Record<string, string>) {
  compilerSource ??= loadCompiler().catch(error => {
    compilerSource = undefined
    throw error
  })
  const compiler = await compilerSource
  const inputs = JSON.stringify({ files, compiler, vue, router, lexer }).replaceAll('<', '\\u003c')
  return '<script type="module">const inputs = ' + inputs + ';\n' + runtime + '</script>'
}
