import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  base: '/console/',
  plugins: [react(), {
    name: 'aureus-html-line-endings',
    transformIndexHtml: { order: 'post', handler: html => html.replace(/\r+\n/g, '\n') },
  }],
  build: {
    outDir: '../../aureus/web/static/console',
    emptyOutDir: true,
    target: 'es2022',
  },
})
