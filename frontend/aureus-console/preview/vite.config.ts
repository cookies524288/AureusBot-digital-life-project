import react from '@vitejs/plugin-react'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

// 只提供画廊用到的两项资源，不向开发服务器开放后端目录。
const assets = [
  ['ark-pixel.woff2', 'font/woff2'],
  ['organ-tile.png', 'image/png'],
] as const

export default defineConfig({
  appType: 'mpa',
  envDir: false,
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    open: true,
    fs: { allow: [fileURLToPath(new URL('../', import.meta.url))] },
  },
  plugins: [react(), {
    name: 'aureus-gallery-assets',
    configureServer(server) {
      for (const [name, type] of assets) {
        const data = readFileSync(new URL(`../../../aureus/web/static/${name}`, import.meta.url))
        server.middlewares.use(`/assets/${name}`, (_request, response) => {
          response.setHeader('Content-Type', type)
          response.end(data)
        })
      }
    },
  }],
})
