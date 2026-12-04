import { Pager } from '../../ui/Pager'
import { auditPageSize } from './audit-data'
import './audit.css'

export function AuditPager({ label, page, total, move }: {
  label: string; page: number; total: number; move(page: number): void
}) {
  const pages = Math.ceil(total / auditPageSize)
  if (pages <= 0) return null
  return <div className="console-audit-actions" role="region" aria-label={label}>
    <Pager page={page + 1} totalPages={pages} hasPrev={page > 0} hasNext={page + 1 < pages} onPageChange={target => move(target - 1)} />
  </div>
}
