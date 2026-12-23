// Executed inside the sandbox. No project config, npm scripts or server filesystem access.
const { files } = inputs
function moduleURL(text) {
  return URL.createObjectURL(new Blob([text], { type: 'text/javascript' }))
}

function resolve(name, specifier) {
  if (specifier === 'vue' || specifier === 'vue-router') return specifier
  const absolute = new URL(specifier.replace(/^@\//, '/src/'), 'https://preview.invalid/' + name)
  const path = decodeURIComponent(absolute.pathname.slice(1))
  for (const suffix of ['', '.js', '.json', '/index.js', '/index.json']) {
    if (Object.hasOwn(files, path + suffix)) return 'project/' + path + suffix
  }
  throw new Error(name + ' 引用了未支持的模块 ' + specifier)
}

function addStyle(text) {
  const style = document.createElement('style')
  style.textContent = text
  document.head.append(style)
}

async function run() {
  const compiler = await import(moduleURL(inputs.compiler))
  const { parse } = await import(moduleURL(inputs.lexer))
  const imports = {
    vue: moduleURL(inputs.vue),
    'preview-router': moduleURL(inputs.router),
    // An opaque srcdoc cannot update the application's URL or History API.
    'vue-router': moduleURL("export * from 'preview-router'; export {createMemoryHistory as createWebHashHistory, createMemoryHistory as createWebHistory} from 'preview-router'"),
  }

  let sequence = 0
  for (const [name, text] of Object.entries(files)) {
    if (!name.startsWith('src/') && !name.startsWith('public/')) continue
    let code = text
    if (name.endsWith('.vue')) {
      const { descriptor, errors } = compiler.parse(text, { filename: name })
      if (errors.length) throw errors[0]
      const id = 'data-v-preview' + sequence++
      const scoped = descriptor.styles.some(style => style.scoped)
      const script = descriptor.script || descriptor.scriptSetup
        ? compiler.compileScript(descriptor, { id, genDefaultAs: '__component' })
        : null
      code = script?.content ?? 'const __component = {}'
      if (descriptor.template) {
        const template = compiler.compileTemplate({
          source: descriptor.template.content, filename: name, id, scoped,
          compilerOptions: { bindingMetadata: script?.bindings },
        })
        if (template.errors.length) throw template.errors[0]
        code += '\n' + template.code + '\n__component.render = render'
      }
      for (const style of descriptor.styles) {
        const css = compiler.compileStyle({ source: style.content, filename: name, id, scoped: style.scoped })
        if (css.errors.length) throw css.errors[0]
        addStyle(css.code)
      }
      if (scoped) code += '\n__component.__scopeId = ' + JSON.stringify(id)
      code += '\nexport default __component'
    } else if (name.endsWith('.css')) {
      code = '(' + addStyle.toString() + ')(' + JSON.stringify(text) + ')'
    } else if (name.endsWith('.svg')) {
      code = 'export default ' + JSON.stringify('data:image/svg+xml,' + encodeURIComponent(text))
    } else if (name.endsWith('.json')) {
      code = 'export default ' + JSON.stringify(JSON.parse(text))
    }
    const [references] = parse(code, name)
    for (const { n, s, e, d } of references.reverse()) {
      if (!n) continue
      const specifier = resolve(name, n)
      const replacement = d === -1 ? specifier : JSON.stringify(specifier)
      code = code.slice(0, s) + replacement + code.slice(e)
    }
    imports['project/' + name] = moduleURL(code)
  }

  const map = document.createElement('script')
  map.type = 'importmap'
  map.textContent = JSON.stringify({ imports })
  document.head.append(map)
  await import('project/src/main.js')
}

run().catch(error => {
  const message = document.createElement('pre')
  message.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere;padding:22px;color:#a53131'
  message.textContent = 'Vue 预览失败，请在对话中要求修复以下问题。\n' + error
  document.body.replaceChildren(message)
})
