import { Pager } from '../../ui/Pager'
import { auditPageSize } from './audit-data'

export function AuditPager({ label, page, total, move, disabled }: {
  label: string; disabled?: boolean; page: number; total: number | undefined; move(page: number): void
}) {
  const pages = total === undefined ? undefined : Math.ceil(total / auditPageSize)
  if (pages === 0) return null
  return <Pager unknownPages={pages === undefined} disabled={disabled} jumpLabel={label} page={page + 1} totalPages={pages}
    hasPrev={page > 0} hasNext={pages !== undefined && page + 1 < pages} onPageChange={target => move(target - 1)} />
}
