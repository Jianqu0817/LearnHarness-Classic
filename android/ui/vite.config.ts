import {defineConfig} from 'vite'
import tailwindcss from '@tailwindcss/vite'
import {previewPage} from './dev/pages.ts'

export default defineConfig({
  plugins: [tailwindcss(), {
    name: 'offline-handout',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use('/media', (req, res, next) => {
        const parts = req.url?.match(/^\/([a-f0-9-]+)\/(\d+)$/)
        const page = parts && previewPage(parts[1], Number(parts[2]))
        if (!page) return next()
        res.setHeader('Content-Type', 'image/svg+xml; charset=utf-8')
        res.end(page)
      })
    },
  }],
  base: './',
  publicDir: 'build/public',
  esbuild: {
    jsx: 'automatic',
    // pack-ui includes the shared renderer sources but not web/tsconfig.json.
    // Keep ES2022 field initialization identical in both builds.
    tsconfigRaw: {compilerOptions: {useDefineForClassFields: true}},
    // The fallback and the update notice must be parseable before feature detection runs.
    supported: {
      'optional-chain': false, 'nullish-coalescing': false, 'logical-assignment': false,
      'class-private-method': false, 'class-private-accessor': false, 'class-static-blocks': false,
      'class-private-brand-check': false, 'class-private-static-method': false,
      'class-private-static-accessor': false,
    },
  },
  build: {target: 'chrome111'},
})
