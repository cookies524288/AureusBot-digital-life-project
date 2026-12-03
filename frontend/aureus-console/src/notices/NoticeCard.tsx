import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react'

import { ShellIcon } from '../shell-icons'
import './notices.css'

// 沿用旧壳的提示条行为（aureus/web/static/index.html 的 notificationCard）。
export const NOTICE_DURATION_MS = 5_000
export const ERROR_NOTICE_DURATION_MS = 8_000
// 与旧壳 .notice-card.leaving 的 toast-out 动画时长一致。
export const NOTICE_LEAVE_MS = 150

export type NoticeKind = 'error' | 'ok' | ''

/** 普通提示 5 秒，错误提示 8 秒（退场时间也包含在总时长内）。 */
export function noticeDuration(kind: NoticeKind) {
  return kind === 'error' ? ERROR_NOTICE_DURATION_MS : NOTICE_DURATION_MS
}

export function noticeAutoDismissDelay(kind: NoticeKind) {
  return noticeDuration(kind) - NOTICE_LEAVE_MS
}

/** 所有提示都自动关闭，包括错误提示。 */
export function autoDismisses(_kind: NoticeKind) {
  return true
}

export function startNoticeTimer(kind: NoticeKind, onDismiss: () => void) {
  const timer = setTimeout(onDismiss, noticeAutoDismissDelay(kind))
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
}

/**
 * 旧壳通知卡的共享实现：error/ok 左边框、4px 偏移阴影、5 秒自动关闭、
 * leaving 淡出、详情 i 按钮和像素关闭按钮。
 */
export function NoticeCard({
  title, message, kind = '', details = false, onDetails, onDismiss, leaving: controlledLeaving, requestDismiss, category,
}: NoticeCardProps) {
  const [internalLeaving, setInternalLeaving] = useState(false)
  const leaving = controlledLeaving ?? internalLeaving
  const leavingRef = useRef(leaving)
  leavingRef.current = leaving
  const onDismissRef = useRef(onDismiss)
  onDismissRef.current = onDismiss
  const requestDismissRef = useRef(requestDismiss)
  requestDismissRef.current = requestDismiss

  const request = useCallback(() => {
    if (leavingRef.current) return
    if (requestDismissRef.current) requestDismissRef.current()
    else setInternalLeaving(true)
  }, [])

  useEffect(() => {
    if (!autoDismisses(kind)) return
    return startNoticeTimer(kind, request)
  }, [kind, request])

  // 退场动画结束后再让父级移除，避免卡片瞬间消失。
  useEffect(() => {
    if (!leaving) return
    return startLeaveTimer(() => onDismissRef.current())
  }, [leaving])

  return <div className={['notice-card', kind].filter(Boolean).join(' ')}
    role={kind === 'error' ? 'alert' : 'status'}
    style={{ '--notice-duration': `${noticeDuration(kind)}ms` } as CSSProperties}
    data-message={JSON.stringify([title ?? '', message, kind])}
    data-notice-category={category ?? undefined}>
    <div className="notice-copy">
      {title && <strong>{title}</strong>}
      <span>{message}</span>
    </div>
    <div className="notice-actions">
      {details && <button type="button" className="btn notice-info" aria-label="查看详情" onClick={onDetails}>
        <span className="notice-sr-only">查看详情</span>
      </button>}
      <button type="button" className="btn notice-close" aria-label="关闭提示" onClick={request}><ShellIcon name="close" /></button>
    </div>
    <span className="notice-progress" aria-hidden="true" />
  </div>
}
