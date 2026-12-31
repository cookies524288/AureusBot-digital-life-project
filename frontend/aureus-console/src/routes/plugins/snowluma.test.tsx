import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ApiError } from '../../lib/api'
import { createConsoleQueryClient, queryKeys } from '../../lib/query'
import type { EndpointResponse } from '../../lib/typed-api'
import { SnowLumaSettings, useSnowLuma } from './snowluma'

const key = [...queryKeys.plugins, 'snowluma']
const running: EndpointResponse<'GET /api/snowluma'> = {
  enabled: true, running: true, console_url: 'http://127.0.0.1:5099/', message: '请在控制台登录 QQ。', restart_required: false,
}

function Settings({ hostname, enabled }: { hostname: string; enabled: boolean }) {
  return <SnowLumaSettings control={useSnowLuma(enabled, hostname)} />
}

function fixture() {
  const client = createConsoleQueryClient()
  client.setQueryDefaults(key, { retryOnMount: false, refetchOnMount: false })
  const render = (hostname = '127.0.0.1', enabled = true) => renderToStaticMarkup(
    <QueryClientProvider client={client}><Settings hostname={hostname} enabled={enabled} /></QueryClientProvider>,
  )
  return { client, render }
}

test('SnowLuma 只在本机展示运行中的控制台入口，登录留给控制台', () => {
  const { client, render } = fixture()
  expect(render()).toContain('正在读取 SnowLuma 状态')
  client.setQueryData(key, running)
  for (const host of ['localhost', '127.0.0.1', '[::1]']) {
    const html = render(host)
    expect(html).toContain(running.message)
    expect(html).toMatch(/<input[^>]*role="switch"[^>]*checked/)
    expect(html).toMatch(/<a href="http:\/\/127\.0\.0\.1:5099\/" target="_blank" rel="noopener noreferrer"/)
    expect(html).toContain('打开 SnowLuma 控制台')
    expect(html).not.toContain('二维码')
  }
  const remote = render('console.example.org')
  expect(remote).toContain('请在运行 Aureus 的电脑上')
  expect(remote).toMatch(/<input[^>]*disabled/)
  expect(remote).toMatch(/<input[^>]*checked/)
  expect(remote).not.toContain('href=')
  const disabled = render('localhost', false)
  expect(disabled).not.toContain(running.message)
  expect(disabled).toMatch(/<input[^>]*disabled/)
  expect(disabled).not.toMatch(/<input[^>]*checked|href=/)
  for (const url of [null, 'http://127.0.0.1:5099/?secret=x', 'http://127.0.0.1:65536/',
    'http://127.0.0.1:5099@example.org/', 'javascript:alert(1)']) {
    client.setQueryData(key, { ...running, console_url: url })
    expect(render()).not.toContain('href=')
  }
  client.clear()
})

test('SnowLuma 停止、未安装和需重启状态由后端说明，设置与运行状态独立', () => {
  const { client, render } = fixture()
  for (const message of ['未找到 SnowLuma。', '已关闭。']) {
    client.setQueryData(key, { ...running, running: false, enabled: false, message })
    const html = render()
    expect(html).toContain(message)
    expect(html).not.toMatch(/<input[^>]*checked|href=/)
  }
  client.setQueryData(key, { ...running, running: false, restart_required: true, message: '请重启 Aureus。' })
  const pending = render()
  expect(pending).toContain('请重启 Aureus。')
  expect(pending).toMatch(/<input[^>]*checked/)
  expect(pending).not.toContain('href=')
  client.clear()
})

test('SnowLuma 刷新失败时保留状态并限制操作，授权撤销时移除旧状态', async () => {
  const { client, render } = fixture()
  client.setQueryData(key, running)
  for (const [status, retained] of [[503, true], [403, false], [503, false]] as const) {
    const error = new ApiError(status, '无法读取本机设置')
    await expect(client.fetchQuery({ queryKey: key, staleTime: 0, queryFn: async () => { throw error } })).rejects.toBe(error)
    const html = render()
    expect(html).toContain(error.message)
    expect(html).toMatch(/<input[^>]*disabled/)
    expect(html).toContain('重新读取')
    expect(html).not.toContain('href=')
    expect(html.includes(running.message)).toBe(retained)
    expect(html.includes('显示上次状态')).toBe(retained)
  }
  client.clear()
})
