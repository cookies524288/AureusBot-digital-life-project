import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { LoadingDots, IconButton, ScrollEdge } from '../../ui'
import { queryKeys } from '../../lib/query'
import { readCurationReports } from './audit-data'
import type { CurationReport } from './audit-data'
import { AuditPager } from './audit-pager'
import { profileTime } from './profile-data'

const kinds = { expression: '表达', jargon: '黑话', emoji: '表情' }
const outcomes = {
  exact: '完全重复', unused: '无释义且从未引用',
  duplicate: '相似重复', persona: '人设不符', stale_review: '条件已变，未采用建议', enriched: '补全描述', passed: '复核通过', failed: '复核未通过',
}

export function CurationReports() {
  const [page, setPage] = useState(0)
  const result = useQuery({
    queryKey: [...queryKeys.memoryOperations, 'curation-reports', page],
    queryFn: ({ signal }) => readCurationReports(page, signal),
    gcTime: 0,
  })
  const data = result.error ? undefined : result.data

  return <section className="console-audit" aria-labelledby="curation-reports-title">
    <h2 id="curation-reports-title">语料策展报告</h2>
    {result.isPending && <LoadingDots label="正在读取策展报告…" />}
    {result.error && <div role="alert">{result.error.message} <IconButton icon="refresh" label="重新读取" type="button" onClick={() => { void result.refetch() }} /></div>}
    {data && !data.enabled && <p>策展报告库当前不可用。</p>}
    {data?.enabled && <>
      {data.items.length ? <ScrollEdge><div className="console-audit-list" role="region" aria-label="策展运行记录" aria-busy={result.isFetching}>
        {data.items.map(report => <CurationReportRecord key={report.run_id} report={report} />)}
      </div></ScrollEdge> : <p>没有策展报告。</p>}
      <AuditPager label="策展报告分页" page={page} total={data.total} move={setPage} />
    </>}
  </section>
}

function CurationReportRecord({ report }: { report: CurationReport }) {
  return <details>
    <summary className="console-audit-record">
      <strong>{kinds[report.kind]} · {report.mode === 'report' ? '仅生成报告' : '应用变更'}</strong>
      <time dateTime={report.recorded_at}>{profileTime(report.recorded_at)}</time>
      <span>扫描 {report.scanned} · 复核 {report.reverified} · {report.mode === 'report' ? '建议' : '已执行'}：合并 {report.merged} · 停用 {report.disabled} · 补强 {report.enriched}</span>
      <span>摘要 {report.items.length} 条</span>
    </summary>
    {report.items.length ? <ol aria-label="策展结果摘要">
      {report.items.map((item, index) => <li key={index}>
        {outcomes[item.outcome]}{'evidence_count' in item && `（证据人数 ${item.evidence_count}）`}
      </li>)}
    </ol> : <p>没有可展示的结果摘要。</p>}
  </details>
}
