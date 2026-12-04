import { useEffect, useId, useRef, type ReactNode } from 'react'

export interface ConfirmDialogProps {
  open: boolean
  title: string
  message?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  danger?: boolean
  pending?: boolean
  onConfirm: () => void | Promise<void>
  onCancel: () => void
}

/** 通用原生模态确认框，替代 window.confirm 与页底假弹窗。 */
export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = '确认',
  cancelLabel = '取消',
  danger = false,
  pending = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const descId = useId()

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (open) {
      if (!dialog.open && typeof dialog.showModal === 'function') dialog.showModal()
    } else if (dialog.open && typeof dialog.close === 'function') {
      dialog.close()
    }
  }, [open])

  return (
    <dialog
      ref={dialogRef}
      className="ui-dialog ui-confirm-dialog"
      aria-labelledby={titleId}
      aria-describedby={message ? descId : undefined}
      onCancel={event => {
        event.preventDefault()
        if (!pending) onCancel()
      }}
      onClick={event => {
        if (event.target === dialogRef.current && !pending) onCancel()
      }}
    >
      <div className="ui-dialog-head">
        <h2 id={titleId}>{title}</h2>
      </div>
      {message && <div className="ui-dialog-body" id={descId}>{message}</div>}
      <div className="ui-dialog-actions">
        <button type="button" className="ui-btn" disabled={pending} onClick={onCancel}>
          {cancelLabel}
        </button>
        <button
          type="button"
          className={danger ? 'ui-btn ui-btn-danger' : 'ui-btn ui-btn-primary'}
          disabled={pending}
          onClick={() => void onConfirm()}
        >
          {confirmLabel}
        </button>
      </div>
    </dialog>
  )
}
