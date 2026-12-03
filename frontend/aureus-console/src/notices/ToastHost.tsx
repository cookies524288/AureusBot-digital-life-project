import { useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { NoticeCard } from './NoticeCard'
import { getToasts, markToastLeaving, removeToast, subscribeToasts, type Toast } from './toast'

function ToastEntry({ toast }: { toast: Toast }) {
  return <NoticeCard message={toast.message} kind={toast.kind} category={toast.category}
    leaving={toast.leaving}
    requestDismiss={() => markToastLeaving(toast.id)}
    onDismiss={() => removeToast(toast.id)} />
}

/** 右下角全局提示区，尺寸和位置沿用旧壳 #toasts。 */
export function ToastHost() {
  const toasts = useSyncExternalStore(subscribeToasts, getToasts, getToasts)
  const host = useRef<HTMLDivElement>(null)
  // 旧壳用 manual popover 让提示浮在原生编辑对话框之上；不支持时退回普通 fixed 容器。
  const [usesPopover] = useState(() => typeof HTMLElement !== 'undefined' && 'showPopover' in HTMLElement.prototype)

  useEffect(() => {
    const element = host.current
    if (!element || !usesPopover || toasts.length === 0) return
    if (element.matches(':popover-open')) element.hidePopover()
    element.showPopover()
  }, [toasts, usesPopover])

  return <div className="toast-host" ref={host} aria-live="polite" {...(usesPopover ? { popover: 'manual' as const } : {})}>
    {toasts.map(toast => <ToastEntry key={toast.id} toast={toast} />)}
  </div>
}
