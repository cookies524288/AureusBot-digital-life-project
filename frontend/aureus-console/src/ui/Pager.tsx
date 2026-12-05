import { useState } from 'react'

import { Input } from './Input'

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
  jumpLabel?: string
}

export function pagerTarget(value: string, totalPages: number): number | undefined {
  const page = Number(value)
  return /^\d+$/.test(value.trim()) && page >= 1 && page <= totalPages ? page : undefined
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
  jumpLabel,
}: PagerProps) {
  const [jump, setJump] = useState('')
  const canPrev = !disabled && (hasPrev ?? page > 1)
  const canNext = !disabled && (hasNext ?? (totalPages !== undefined ? page < totalPages : false))
  const text = label ?? (totalPages !== undefined ? `第 ${page} / ${totalPages} 页` : `第 ${page} 页`)

  const classes = className ? `ui-pager ${className}` : 'ui-pager'
  function move(target: number) {
    setJump('')
    onPageChange(target)
  }
  const arrows = [
      <button key="prev" type="button" className="ui-btn" disabled={!canPrev} onClick={() => move(page - 1)}>
        {prevLabel}
      </button>,
      <button key="next" type="button" className="ui-btn" disabled={!canNext} onClick={() => move(page + 1)}>
        {nextLabel}
      </button>,
  ]
  const status = <span className="ui-pager-info" role="status" aria-live="polite">{text}</span>
  if (jumpLabel && totalPages !== undefined) {
    return <form className={classes} aria-label={jumpLabel} onSubmit={event => {
      event.preventDefault()
      const target = pagerTarget(jump, totalPages)
      if (!disabled && target !== undefined) move(target)
    }}>
      {arrows[0]}{status}
      <Input key={totalPages} className="ui-pager-jump" type="text" inputMode="numeric" enterKeyHint="go"
        pattern="[0-9]+" aria-label="跳转页码（输入后按回车）" placeholder="跳页"
        disabled={disabled || totalPages <= 1} value={jump} onChange={event => {
          const field = event.currentTarget
          field.setCustomValidity(field.value && pagerTarget(field.value, totalPages) === undefined
            ? `请输入 1 到 ${totalPages} 之间的页码。` : '')
          setJump(field.value)
        }} />
      <button type="submit" hidden aria-hidden="true" tabIndex={-1}>跳页</button>
      {arrows[1]}
    </form>
  }
  return <nav className={classes} aria-label="分页导航">{arrows[0]}{status}{arrows[1]}</nav>
}
