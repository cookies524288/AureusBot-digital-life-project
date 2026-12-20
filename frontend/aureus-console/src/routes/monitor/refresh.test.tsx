import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import MonitorPage, { LogsPanel, StatusPanel } from './index'
import { monitorKeys } from './monitor-data'
import { MONITOR_STATUS_PATH } from './paths'

vi.mock('@tanstack/react-router', async importOriginal => ({
  ...await importOriginal<typeof import('@tanstack/react-router')>(),
  Outlet: () => null,
  useRouter: () => ({}), useLocation: () => MONITOR_STATUS_PATH,
}))

test.each([monitorKeys.status, monitorKeys.pseudoCli])('刷新期间禁用状态按钮 %s', async (...queryKey) => {
  const client = new QueryClient()
  const button = () => renderToStaticMarkup(<QueryClientProvider client={client}>
    <MonitorPage />
  </QueryClientProvider>).match(/<button[^>]*aria-label="刷新状态"[^>]*>/)?.[0]
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  const pending = client.fetchQuery({ queryKey, queryFn: async () => { await gate; return null } })
  try {
    expect(button()).toContain('disabled')
  } finally {
    release()
    await pending
  }
  expect(button()).toBeDefined()
  expect(button()).not.toContain('disabled')
})

test('观察页签使用共享滑动指示器且子页带切换动效类', () => {
  const client = new QueryClient()
  const page = renderToStaticMarkup(<QueryClientProvider client={client}>
    <MonitorPage />
  </QueryClientProvider>)
  expect(page).toContain('class="monitor-tabs ui-tab-list"')
  expect(page).toContain('class="ui-tab-indicator"')
  const status = renderToStaticMarkup(<QueryClientProvider client={client}>
    <StatusPanel />
  </QueryClientProvider>)
  expect(status).toContain('id="monitor-status-panel" class="ui-anim-tab-switch"')
  const logs = renderToStaticMarkup(<QueryClientProvider client={client}>
    <LogsPanel />
  </QueryClientProvider>)
  expect(logs).toContain('id="monitor-logs-panel" class="ui-anim-tab-switch"')
})
