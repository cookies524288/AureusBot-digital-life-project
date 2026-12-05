import { Link } from '@tanstack/react-router'
import { useEffect, useRef, useState } from 'react'

import { Button } from '../../ui'
import { apiData } from '../../lib/api'
import { CorpusMaintenance } from './corpus'
import { MemoryPageHeader } from './memory-page'
import { PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH } from './paths'
import { RecallTuning } from './recall-tuning'
import './audit.css'

interface InspectionReport {
  coverage: string
  checked: number
  checks: { key: string; label: string; count: number; detail: string }[]
}

type Inspection = { state: 'idle' | 'running' }
  | { state: 'done'; report: InspectionReport }
  | { state: 'failed'; error: string }

export default function MemoryInspectionView() {
  const [result, setResult] = useState<Inspection>({ state: 'idle' })
  const [tuning, setTuning] = useState(false)
  const tuningButton = useRef<HTMLButtonElement>(null)
  const returning = useRef(false)
  const pending = useRef<AbortController>(null)
  useEffect(() => () => pending.current?.abort(), [])
  useEffect(() => {
    if (!tuning && returning.current) { returning.current = false; tuningButton.current?.focus() }
  }, [tuning])

  async function inspect() {
    if (pending.current) return
    const request = new AbortController()
    pending.current = request
    setResult({ state: 'running' })
    try {
      const report = await apiData<InspectionReport>('/api/resources/memory/inspection', { signal: request.signal })
      if (!request.signal.aborted) setResult({ state: 'done', report })
    } catch (error) {
      if (!request.signal.aborted) setResult({ state: 'failed', error: (error as Error).message })
    } finally {
      pending.current = null
    }
  }

  if (tuning) return <RecallTuning back={() => { returning.current = true; setTuning(false) }} />

  return <section className="console-memory-home console-memory-subpage" aria-label="记忆检修">
    <MemoryPageHeader current="inspection" subtitle="记忆检修" />
    <section className="console-memory-panel console-inspection-panel">
      <p>核对本地文字索引；内容、召回状态和人物别名在对应记录上维护。</p>
      <div className="console-audit-actions console-inspection-actions" role="group" aria-label="检修操作">
        <Button type="button" disabled={result.state === 'running'} onClick={() => { void inspect() }}>只读检修</Button>
        <Button type="button" ref={tuningButton} onClick={() => setTuning(true)}>检索调优</Button>
        <Link className="ui-btn" to={TEXT_MEMORY_PATH}>维护文字记忆</Link>
        <Link className="ui-btn" to={PROFILE_MAINTENANCE_PATH}>维护人物画像</Link>
      </div>
      <p>如需查看原始聊天，请前往 <Link className="ui-btn" to="/inbox">平台会话</Link>。</p>
      {result.state !== 'idle' && <div role="status">
        {result.state === 'running' && <p>正在核对本地文字索引…</p>}
        {result.state === 'done' && <>
          <p>{result.report.coverage}</p>
          <p>{result.report.checked ? `已检查 ${result.report.checked} 条。各项原因可能重叠。` : '没有符合范围的条目，未检查任何原件。'}</p>
          <ul>{result.report.checks.map(check => <li key={check.key}>{check.label}：{check.count} 条。{check.detail}</li>)}</ul>
        </>}
      </div>}
      {result.state === 'failed' && <p role="alert">{result.error}</p>}
      <CorpusMaintenance />
    </section>
  </section>
}
