import { useLayoutEffect, useRef, useState } from 'react'

import { IconButton } from './Button'
import { Input } from './Input'

export interface PagerProps {
  page: number
  totalPages?: number
  unknownPages?: boolean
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
  disabled: locked = false,
  unknownPages = false,
  prevLabel = '上一页',
  nextLabel = '下一页',
  label,
  onPageChange,
  className,
  jumpLabel,
}: PagerProps) {
  const [jump, setJump] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const disabled = unknownPages || locked
  const numbered = unknownPages || totalPages !== undefined
  const canPrev = hasPrev ?? page > 1
  const canNext = hasNext ?? (totalPages !== undefined ? page < totalPages : false)
  useLayoutEffect(() => {
    if (totalPages === undefined) return
    input.current?.setCustomValidity(jump && pagerTarget(jump, totalPages) === undefined
      ? `请输入 1 到 ${totalPages} 之间的页码。` : '')
  }, [jump, totalPages, jumpLabel])
  const text = label ?? (numbered ? `第 ${page} / ${unknownPages ? '—' : totalPages} 页` : `第 ${page} 页`)

  const classes = className ? `ui-pager ${className}` : 'ui-pager'
  function move(target: number) {
    if (disabled) return
    setJump('')
    onPageChange(target)
  }
  const arrows = [
    <IconButton key="prev" icon="chevronLeft" label={prevLabel} disabled={!canPrev}
      aria-disabled={disabled || undefined} onClick={() => move(page - 1)} />,
    <IconButton key="next" icon="chevronRight" label={nextLabel} disabled={!canNext}
      aria-disabled={disabled || undefined} onClick={() => move(page + 1)} />,
  ]
  const status = <span className="ui-pager-info" data-compact={label !== undefined || !numbered || undefined}
    role="status" aria-live="polite">{text}</span>
  if (jumpLabel && numbered) {
    return <form className={classes} aria-label={jumpLabel} onSubmit={event => {
      event.preventDefault()
      if (disabled || totalPages === undefined) return
      const target = pagerTarget(jump, totalPages)
      if (target !== undefined && totalPages > 1) move(target)
    }}>
      {arrows[0]}{status}
      <Input ref={input} className="ui-pager-jump" type="text" inputMode="numeric" enterKeyHint="go"
        pattern="[0-9]+" aria-label="跳转页码（输入后按回车）" placeholder="跳页"
        disabled={totalPages === undefined || totalPages <= 1} readOnly={disabled} aria-disabled={disabled || undefined}
        value={jump} onChange={event => setJump(event.currentTarget.value)} />
      <button type="submit" hidden aria-hidden="true" tabIndex={-1}>跳页</button>
      {arrows[1]}
    </form>
  }
  return <nav className={classes} aria-label="分页导航">{arrows[0]}{status}{arrows[1]}</nav>
}
