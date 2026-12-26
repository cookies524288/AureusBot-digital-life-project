import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import MonitorPage, { LogsPanel, StatusPanel } from './index'
import { memoConflict, monitorKeys, updateMemo } from './monitor-data'
import { MONITOR_STATUS_PATH } from './paths'

vi.mock('@tanstack/react-router', async importOriginal => ({
  ...await importOriginal<typeof import('@tanstack/react-router')>(),
  Outlet: () => null,
  useRouter: () => ({}), useLocation: () => MONITOR_STATUS_PATH,
}))

test('列表刷新后依旧提交打开时的版本，冲突仅返回可核对的最新内容', async () => {
  const client = new QueryClient()
  const original = { id: 6, revision: 1, content: '原文' }
  const latest = { ...original, revision: 2, content: '新版' }
  client.setQueryData(monitorKeys.status, { memos: [original] })
  const selected = client.getQueryData<{ memos: typeof original[] }>(monitorKeys.status)!.memos[0]
  client.setQueryData(monitorKeys.status, { memos: [{ ...latest, id: 7 }, latest] })
  const detail = { code: 'memo_revision_conflict', message: '内容已更新', current: latest }
  const fetch = vi.fn().mockResolvedValue(Response.json({ detail }, { status: 409 }))
  vi.stubGlobal('fetch', fetch)
  try {
    const error = await updateMemo(selected, '我的草稿').catch(error => error)
    expect(error).toMatchObject({ message: detail.message })
    expect(memoConflict(error, selected)).toEqual(latest)
    expect(selected).toEqual(original)
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch.mock.calls[0][0]).toBe('/api/memos/6')
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ content: '我的草稿', revision: 1 })
  } finally {
    vi.unstubAllGlobals()
    client.clear()
  }
})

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
