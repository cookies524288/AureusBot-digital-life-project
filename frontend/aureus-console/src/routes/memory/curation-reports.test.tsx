import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'

import { queryKeys } from '../../lib/query'
import type { AuditPage, CurationReport } from './audit-data'
import { CurationReports } from './curation-reports'

it('在维护页报告中显示三个类别、两种模式、计数、时间和结果摘要', () => {
  const client = new QueryClient()
  const base = {
    mode: 'report', recorded_at: '2026-12-05T12:00:00+08:00',
    scanned: 5, merged: 1, disabled: 2, enriched: 0, reverified: 0,
  } as const
  client.setQueryData<AuditPage<CurationReport>>([...queryKeys.memoryOperations, 'curation-reports', 0], {
    enabled: true, total: 14, next_offset: 12,
    items: [
      { ...base, run_id: 'a', kind: 'expression', items: [{ outcome: 'persona' }, { outcome: 'stale_review' }] },
      { ...base, run_id: 'b', kind: 'jargon', mode: 'apply', reverified: 4, items: [{ outcome: 'passed', evidence_count: 2 }] },
      { ...base, run_id: 'c', kind: 'emoji', enriched: 3, items: [{ outcome: 'enriched' }] },
    ],
  })
  const page = renderToStaticMarkup(<QueryClientProvider client={client}><CurationReports /></QueryClientProvider>)
  for (const text of ['表达 · 仅生成报告', '黑话 · 应用变更', '表情 · 仅生成报告', '扫描 5', '合并 1', '停用 2', '补强 3', '复核 4', '人设不符', '条件已变，未采用建议', '复核通过（证据人数 2）', '补全描述', base.recorded_at, '策展报告分页']) {
    expect(page).toContain(text)
  }
  expect(page.match(/<details>/g)).toHaveLength(3)
})
