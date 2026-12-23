import compiler from '@vue/compiler-sfc/dist/compiler-sfc.esm-browser.js?raw'
import vue from 'vue/dist/vue.esm-browser.prod.js?raw'
import router from 'vue-router/dist/vue-router.esm-browser.prod.js?raw'
import lexer from 'es-module-lexer/js?raw'
import runtime from './runtime.js?raw'

export function boot(files: Record<string, string>) {
  const inputs = JSON.stringify({ files, compiler, vue, router, lexer }).replaceAll('<', '\\u003c')
  return '<script type="module">const inputs = ' + inputs + ';\n' + runtime + '</script>'
}
