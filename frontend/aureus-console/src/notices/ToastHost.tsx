import { useSyncExternalStore } from 'react'

import { NoticeCard } from './NoticeCard'
import { getToasts, markToastLeaving, removeToast, subscribeToasts, type Toast } from './toast'

function ToastEntry({ toast }: { toast: Toast }) {
  return (
    <NoticeCard
      message={toast.message}
      kind={toast.kind}
      category={toast.category}
      leaving={toast.leaving}
      requestDismiss={() => markToastLeaving(toast.id)}
      onDismiss={() => removeToast(toast.id)}
    />
  )
}

/** 右下角的全局提示区：使用普通 fixed 定位，确保不会压盖原生模态框（top-layer）。 */
export function ToastHost() {
  const toasts = useSyncExternalStore(subscribeToasts, getToasts, getToasts)

  return (
    <div className="toast-host" aria-live="polite">
      {toasts.map(toast => <ToastEntry key={toast.id} toast={toast} />)}
    </div>
  )
}
