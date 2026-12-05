import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react'

import { Button } from '../ui/Button'
import { Icon } from '../ui/icons/Icon'
import { CONNECTION_NOTICE_CATEGORY } from './toast'
import './notices.css'

export const NOTICE_DURATION_MS = 8_000
export const NOTICE_LEAVE_MS = 150

export type NoticeKind = 'error' | 'ok' | ''

/** 普通提示 8 秒自动消失（退场时间包含在总时长内）。 */
export function noticeDuration(_kind: NoticeKind) {
  return NOTICE_DURATION_MS
}

export function noticeAutoDismissDelay(kind: NoticeKind, durationMs = noticeDuration(kind)) {
  return durationMs - NOTICE_LEAVE_MS
}

/** 错误与断连通知持久驻留直到手动关闭或恢复，其余提示自动消失。 */
export function autoDismisses(kind: NoticeKind, category?: string | null) {
  return kind !== 'error' && category !== CONNECTION_NOTICE_CATEGORY
}

export function startNoticeTimer(kind: NoticeKind, onDismiss: () => void, durationMs?: number) {
  const timer = setTimeout(onDismiss, noticeAutoDismissDelay(kind, durationMs))
  return () => clearTimeout(timer)
}

export function startLeaveTimer(onRemove: () => void) {
  const timer = setTimeout(onRemove, NOTICE_LEAVE_MS)
  return () => clearTimeout(timer)
}

export interface NoticeCardProps {
  title?: string
  message: string
  kind?: NoticeKind
  details?: boolean
  onDetails?: () => void
  onDismiss: () => void
  /** 由父级控制退场动画；不传时组件自己管理。 */
  leaving?: boolean
  /** 父级接管关闭请求（例如全局 toast 先标记 leaving 再移除）。 */
  requestDismiss?: () => void
  category?: string | null
  /** 指定总时长时启用消失计时，包括错误提示。 */
  durationMs?: number
}

/**
 * 通知卡共享实现：error/ok 左边框、4px 偏移阴影、普通提示 8 秒自动关闭、
 * 错误与断连提示持久驻留、leaving 淡出、详情 i 按钮和像素关闭按钮。
 */
export function NoticeCard({
  title, message, kind = '', details = false, onDetails, onDismiss, leaving: controlledLeaving, requestDismiss, category, durationMs,
}: NoticeCardProps) {
  const [internalLeaving, setInternalLeaving] = useState(false)
  const leaving = controlledLeaving ?? internalLeaving
  const leavingRef = useRef(leaving)
  leavingRef.current = leaving
  const onDismissRef = useRef(onDismiss)
  onDismissRef.current = onDismiss
  const requestDismissRef = useRef(requestDismiss)
  requestDismissRef.current = requestDismiss
  const transient = durationMs !== undefined || autoDismisses(kind, category)

  const request = useCallback(() => {
    if (leavingRef.current) return
    if (requestDismissRef.current) requestDismissRef.current()
    else setInternalLeaving(true)
  }, [])

  useEffect(() => {
    if (!transient) return
    return startNoticeTimer(kind, request, durationMs)
  }, [kind, request, transient, durationMs])

  // 退场动画结束后再让父级移除，避免卡片瞬间消失。
  useEffect(() => {
    if (!leaving) return
    return startLeaveTimer(() => onDismissRef.current())
  }, [leaving])

  return (
    <div
      className={['notice-card', kind, leaving && 'leaving'].filter(Boolean).join(' ')}
      role={kind === 'error' ? 'alert' : 'status'}
      style={transient ? { '--notice-duration': `${durationMs ?? noticeDuration(kind)}ms` } as CSSProperties : undefined}
      data-message={JSON.stringify([title ?? '', message, kind])}
      data-notice-category={category ?? undefined}
    >
      <div className="notice-copy">
        {title && <strong>{title}</strong>}
        <span>{message}</span>
      </div>
      <div className="notice-actions">
        {details && (
          <Button iconOnly className="btn notice-info" aria-label="查看详情" onClick={onDetails}>
            <span className="notice-sr-only">查看详情</span>
          </Button>
        )}
        <Button iconOnly className="btn notice-close" aria-label="关闭提示" onClick={request}>
          <Icon name="close" />
        </Button>
      </div>
      {transient && <span className="notice-progress" aria-hidden="true" />}
    </div>
  )
}
