import { useId, type ReactNode } from 'react'

import { DecisionButton } from './Button'
import { Dialog } from './Dialog'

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
  const descId = useId()

  return (
    <Dialog
      open={open}
      title={title}
      className="ui-confirm-dialog"
      dismissible={!pending}
      aria-busy={pending}
      onOpenChange={onCancel}
      aria-describedby={message ? descId : undefined}
      actions={<>
        <DecisionButton choice="cancel" label={cancelLabel} disabled={pending} onClick={onCancel} />
        <DecisionButton choice="confirm" label={confirmLabel} variant={danger ? 'danger' : 'primary'}
          loading={pending} onClick={() => void onConfirm()} />
      </>}
    >
      {message ? <div id={descId}>{message}</div> : null}
    </Dialog>
  )
}
