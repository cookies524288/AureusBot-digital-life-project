import type { IncomingMessage } from 'node:http'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import production from './vite.config'

const host = '127.0.0.1'
const port = 5174
const authority = `${host}:${port}`
const backend = process.env.AUREUS_LIVE_PORT
if (!backend || !/^[1-9]\d{0,4}$/.test(backend) || Number(backend) > 65535 || Number(backend) === port) {
  throw new Error('请从预览实页.cmd 启动，AUREUS_LIVE_PORT 必须为有效的本机后端端口。')
}
const target = `http://${host}:${backend}`

function localRequest({ headers, method }: IncomingMessage): boolean {
  if (headers.host !== authority) return false
  const site = headers['sec-fetch-site']
  if (site && site !== 'same-origin' && site !== 'none') return false
  if (headers.origin !== undefined) return headers.origin === `http://${authority}`
  return !headers.upgrade && (method === 'GET' || method === 'HEAD')
}

export default defineConfig({
  base: '/',
  envDir: false,
  plugins: [production.plugins, {
    name: 'aureus-live-origin',
    configureServer(server) {
      if (server.config.server.host !== host || server.config.server.port !== port || server.config.server.cors) {
        throw new Error(`实页预览仅允许本机同源访问 http://${authority}`)
      }
      server.middlewares.use((request, response, next) => {
        if (localRequest(request)) return next()
        response.writeHead(403).end()
      })
      // 升级握手不经过 HTTP 中间件。拒绝时同时取消后续 HMR 和聊天代理的路由匹配。
      server.httpServer?.prependListener('upgrade', (request, socket) => {
        if (localRequest(request)) return
        request.url = ''
        delete request.headers['sec-websocket-protocol']
        socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n')
      })
    },
  }],
  server: {
    host, port, strictPort: true, open: true, cors: false,
    fs: { allow: [fileURLToPath(new URL('.', import.meta.url))] },
    proxy: {
      // 保留浏览器的 Host 和 Origin，后端沿用正式控制台的同源检查。
      '^/(api|themes)/': { target },
      '^/(assets/(ark-pixel\\.woff2|organ-tile\\.png)|favicon\\.ico|console/(source\\.zip|notices\\.txt))(\\?|$)': { target },
      '^/ws(\\?|$)': { target, ws: true },
    },
  },
})
