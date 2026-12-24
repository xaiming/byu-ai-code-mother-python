// Runs only inside the network-disabled, unprivileged build container.
const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')
const root = '/tmp/project'
fs.mkdirSync(root)
process.chdir(root)
for (const [name, text] of Object.entries(JSON.parse(fs.readFileSync(0, 'utf8')))) {
  const target = path.resolve(name)
  if (!target.startsWith(root + '/')) throw Error('Invalid project path')
  fs.mkdirSync(path.dirname(target), { recursive: true })
  fs.writeFileSync(target, text, { flag: 'wx' })
}
fs.symlinkSync('/deps/node_modules', 'node_modules', 'dir')
// Keep generated plugins, alias and transforms. Bundle lazy imports for srcdoc.
fs.writeFileSync('preview.config.mjs', `
import config from './vite.config.js'
export default async (env) => {
  const original = await (typeof config === 'function' ? config(env) : config)
  const build = original?.build || {}
  return {
    ...original,
    build: {
      ...build, outDir: 'dist', cssCodeSplit: false, modulePreload: false,
      assetsInlineLimit: 524288, sourcemap: false,
      rollupOptions: { ...build.rollupOptions, output: { inlineDynamicImports: true } }
    }
  }
}
`, { flag: 'wx' })
const build = spawnSync('npm', ['run', 'build', '--', '--base=./', '--config', 'preview.config.mjs'],
  { stdio: ['ignore', 2, 2] })
if (build.status !== 0) process.exit(1)
const output = Object.create(null)
let remaining = 4 * 1024 * 1024, entries = 128
function collect(name) {
  const file = path.join(root, 'dist', name)
  const stat = fs.lstatSync(file)
  if (--entries < 0 || name.length > 180 || stat.isSymbolicLink()) throw Error('Unsafe dist entry')
  if (stat.isDirectory()) {
    for (const child of fs.readdirSync(file)) collect(path.join(name, child))
  } else {
    if (!stat.isFile() || (remaining -= stat.size) < 0) throw Error('Invalid dist file')
    output[name] = new TextDecoder('utf-8', { fatal: true }).decode(fs.readFileSync(file))
  }
}
collect('')
process.stdout.write(JSON.stringify(output))
