export interface PagerProps {
  page: number
  totalPages?: number
  hasPrev?: boolean
  hasNext?: boolean
  disabled?: boolean
  prevLabel?: string
  nextLabel?: string
  label?: string
  onPageChange: (page: number) => void
  className?: string
}

/** 共用分页条，支持已知总页数与游标翻页两种模式。 */
export function Pager({
  page,
  totalPages,
  hasPrev,
  hasNext,
  disabled = false,
  prevLabel = '上一页',
  nextLabel = '下一页',
  label,
  onPageChange,
  className,
}: PagerProps) {
  const canPrev = !disabled && (hasPrev ?? page > 1)
  const canNext = !disabled && (hasNext ?? (totalPages !== undefined ? page < totalPages : false))
  const text = label ?? (totalPages !== undefined ? `第 ${page} / ${totalPages} 页` : `第 ${page} 页`)

  return (
    <nav className={className ? `ui-pager ${className}` : 'ui-pager'} aria-label="分页导航">
      <button type="button" className="ui-btn" disabled={!canPrev} onClick={() => onPageChange(page - 1)}>
        {prevLabel}
      </button>
      <span className="ui-pager-info" aria-live="polite">{text}</span>
      <button type="button" className="ui-btn" disabled={!canNext} onClick={() => onPageChange(page + 1)}>
        {nextLabel}
      </button>
    </nav>
  )
}
