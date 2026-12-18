import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import MonitorPage from './index'
import { monitorKeys } from './monitor-data'
import { MONITOR_STATUS_PATH } from './paths'

vi.mock('@tanstack/react-router', async importOriginal => ({
  ...await importOriginal<typeof import('@tanstack/react-router')>(),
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
