import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import { defineConfig } from 'vite'
import { LAUNCHER_MARKER } from './src/lib/launcher'

export default defineConfig({
  base: '/console/',
  plugins: [react(), {
    name: 'aureus-startup-html',
    transformIndexHtml: { order: 'post', handler(html) {
      const shell = readFileSync(new URL('../../aureus/web/static/startup-shell.html', import.meta.url), 'utf8')
      return html.replace('<!-- startup-shell -->', () => shell)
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
