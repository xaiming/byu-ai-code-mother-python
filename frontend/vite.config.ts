import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// Serve the browser compiler as data. Transforming its 1.7 MB source as a JS
// module makes esbuild depend on writable system temp files on Windows.
const compilerPath = createRequire(import.meta.url).resolve(
  '@vue/compiler-sfc/dist/compiler-sfc.esm-browser.js',
)
const compilerAsset = 'assets/vue-preview-compiler.txt'

export default defineConfig({
  plugins: [
    vue(),
    {
      name: 'vue-preview-compiler',
      configureServer(server) {
        const source = readFileSync(compilerPath)
        server.middlewares.use('/' + compilerAsset, (_req, res) => {
          res.setHeader('Content-Type', 'text/plain; charset=utf-8')
          res.setHeader('Cache-Control', 'no-cache')
          res.end(source)
        })
      },
      generateBundle() {
        this.emitFile({ type: 'asset', fileName: compilerAsset, source: readFileSync(compilerPath) })
      },
    },
  ],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: { '/api': process.env.API_TARGET || 'http://127.0.0.1:8000' },
  },
})
