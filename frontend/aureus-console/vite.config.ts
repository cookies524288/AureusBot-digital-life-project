import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import { defineConfig } from 'vite'
import { LAUNCHER_MARKER } from './src/lib/launcher'

export default defineConfig({
  base: '/console/',
  plugins: [react(), {
    name: 'aureus-startup-html',
    config({ build }) {
      // Alternate HTML entries are standalone fixtures and must not import the console.
      const input = build?.rollupOptions?.input ?? 'index.html'
      if (input !== 'index.html') return
      // Claim shell dependencies first so the remaining shared controls load with lazy routes.
      const manualChunks = { index: ['./index.html'], controls: ['./src/ui/index.ts'] }
      return { build: { rollupOptions: { output: { manualChunks } } } }
    },
    transformIndexHtml: { order: 'post', handler(html) {
      const theme = readFileSync(new URL('../../aureus/web/static/startup-theme.html', import.meta.url), 'utf8')
      const shell = readFileSync(new URL('../../aureus/web/static/startup-shell.html', import.meta.url), 'utf8')
      return html.replace('<!-- startup-theme -->', () => theme)
        .replace('<!-- startup-shell -->', () => shell)
        .replace('/* launcher-marker */ null', () => LAUNCHER_MARKER.toString())
        .replace(/\r+\n/g, '\n')
    } },
  }],
  build: {
    outDir: '../../aureus/web/static/console',
    emptyOutDir: true,
    target: 'es2022',
  },
})
