import { useState } from 'react'

import { auditPageSize } from './audit-data'
import './audit.css'

export function AuditPager({ label, page, total, move }: {
  label: string; page: number; total: number; move(page: number): void
}) {
  const [jump, setJump] = useState('')
  const pages = Math.ceil(total / auditPageSize)
  function go(target: number) { setJump(''); move(target) }
  if (!pages) return null
  return <form className="console-audit-actions" aria-label={label} onSubmit={event => {
    event.preventDefault()
    const target = Number(jump)
    if (/^\d+$/.test(jump) && target >= 1 && target <= pages) go(target - 1)
  }}>
    <button type="button" disabled={page === 0} onClick={() => go(page - 1)}>上一页</button>
    <span role="status">第 {page + 1} / {pages} 页</span>
    <label>跳页<input type="number" min={1} max={pages} step={1} value={jump} disabled={pages <= 1}
      inputMode="numeric" enterKeyHint="go" onChange={event => setJump(event.currentTarget.value)} /></label>
    <button type="button" disabled={page + 1 >= pages} onClick={() => go(page + 1)}>下一页</button>
  </form>
}
