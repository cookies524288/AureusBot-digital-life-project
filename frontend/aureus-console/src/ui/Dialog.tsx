import { useEffectEvent, useId, useImperativeHandle, useLayoutEffect, useRef, type ComponentPropsWithRef, type ReactNode, type Ref } from 'react'

import { DecisionButton, IconButton } from './Button'
import { ReceiptAction } from './Feedback'
import { uiClassName } from './class-name'
import { observeOverlayExit } from './motion/overlay'

export interface DialogProps extends Omit<ComponentPropsWithRef<'dialog'>, 'title' | 'closedby'> {
  open: boolean
  title: ReactNode
  headerAction?: ReactNode
  actions?: ReactNode
  dismissible?: boolean
  size?: 'wide' | 'editor'
  bodyLabel?: string
  bodyRef?: Ref<HTMLDivElement>
  nested?: boolean
  onOpenChange: (open: boolean) => void
}

/** Keep native focus and dismissal independent of the surface's visual lifetime. */
export function ModalSurface({
  surface, open, title, headerAction, actions, dismissible = true, onOpenChange, className, children,
  ref, onCancel, onClose, onSubmitCapture, onKeyDown, size, bodyLabel, bodyRef, nested, ...props
}: DialogProps & { surface: 'dialog' | 'drawer' }) {
  const element = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const anchorActions = surface === 'dialog' && actions != null && children != null && className !== 'ui-confirm-dialog'
  useImperativeHandle(ref, () => element.current!, [])

  useLayoutEffect(() => {
    const dialog = element.current
    if (!dialog) return

    if (open) {
      if (!dialog.open) dialog.showModal()
      if (anchorActions) {
        // Measure at natural size once per opening. Results scroll inside the body.
        const measure = () => {
          dialog.style.removeProperty('--dialog-open-height')
          dialog.style.setProperty('--dialog-open-height', getComputedStyle(dialog).height)
        }
        measure()
        window.addEventListener('resize', measure)
        return () => window.removeEventListener('resize', measure)
      }
      dialog.style.removeProperty('--dialog-open-height')
      return
    }
    if (!dialog.open) return

    // Native close immediately releases focus. Only the inert visual layer fades.
    dialog.dataset.closing = 'true'
    dialog.close()
    const clear = () => { delete dialog.dataset.closing }
    const stop = observeOverlayExit(dialog, clear)
    return () => {
      stop?.()
      clear()
    }
  }, [open, anchorActions])

  useLayoutEffect(() => {
    const dialog = element.current
    return () => {
      if (dialog?.open) dialog.close()
    }
  }, [])

  return (
    <dialog
      aria-labelledby={titleId}
      {...props}
      ref={element}
      inert={!open || props.inert}
      className={uiClassName(`ui-${surface}`, className)}
      data-size={size}
      data-confirm={className === 'ui-confirm-dialog' || undefined}
      data-anchored={anchorActions || undefined}
      data-reading={bodyLabel ? '' : undefined}
      closedby={dismissible ? 'any' : 'none'}
      onKeyDown={event => {
        onKeyDown?.(event)
        // Two native modals can share one close request. Only dismiss the top layer.
        if (!nested || event.key !== 'Escape' || event.defaultPrevented || event.nativeEvent.isComposing) return
        event.stopPropagation()
        event.preventDefault()
        if (open && dismissible) onOpenChange(false)
      }}
      onSubmitCapture={event => {
        onSubmitCapture?.(event)
        if (dismissible) return
        const method = (event.nativeEvent as SubmitEvent).submitter?.getAttribute('formmethod')
          ?? (event.target as HTMLFormElement).method
        if (method?.toLowerCase() === 'dialog') event.preventDefault()
      }}
      onCancel={event => {
        onCancel?.(event)
        const shouldDismiss = open && dismissible && !event.defaultPrevented
        // Route both Escape and backdrop clicks through controlled state.
        event.preventDefault()
        if (shouldDismiss) onOpenChange(false)
      }}
      onClose={event => {
        onClose?.(event)
        // A queued close from the previous opening must not dismiss a reopened modal.
        if (open && !event.currentTarget.open) onOpenChange(false)
      }}
    >
      <div className="ui-dialog-head"><h2 id={titleId}>{title}</h2>{headerAction}</div>
      {children != null && <div className="ui-dialog-body" ref={bodyRef} aria-label={bodyLabel}
        role={bodyLabel ? 'region' : undefined} tabIndex={bodyLabel ? 0 : undefined}>{children}</div>}
      {actions != null && <div className="ui-dialog-actions">{actions}</div>}
    </dialog>
  )
}

/** 受控原生模态对话框。 */
export function Dialog(props: DialogProps) {
  return <ModalSurface {...props} surface="dialog" />
}

export interface FormDialogProps {
  open: boolean
  title: ReactNode
  size?: DialogProps['size']
  headerAction?: ReactNode
  fieldsetRef?: React.Ref<HTMLFieldSetElement>
  busy: boolean
  submitLabel: string
  submitDisabled?: boolean
  danger?: boolean
  cancelLabel?: string
  onClose: () => void
  onSubmit: (form: HTMLFormElement) => void
  onDispose?: (form: HTMLFormElement) => void
  children: ReactNode
  error?: ReactNode
  feedback?: ReactNode
}

/** The editor owns field disposal. Capture the form before React clears its ref. */
export function FormDialog({ open, title, size, headerAction, fieldsetRef, busy, submitLabel, danger, cancelLabel, onClose, onSubmit,
  onDispose, children, error, feedback, submitDisabled }: FormDialogProps) {
  const formId = useId()
  const form = useRef<HTMLFormElement>(null)
  const dispose = useEffectEvent((fields: HTMLFormElement) => onDispose?.(fields))
  useLayoutEffect(() => {
    const fields = form.current
    if (!fields || !open) return
    fields.querySelector<HTMLElement>('input:enabled:not([type="hidden"]), textarea:enabled, select:enabled')?.focus()
    return () => dispose(fields)
  }, [open])

  if (!open) return null
  return <Dialog open title={title} size={size} className="ui-form-dialog" dismissible={!busy} aria-busy={busy}
    onOpenChange={onClose}
    headerAction={<>{headerAction}<IconButton label="关闭编辑" icon="close" disabled={busy} onClick={onClose} /></>}
    actions={<>
      {feedback}
      {cancelLabel && <DecisionButton choice="cancel" label={cancelLabel} disabled={busy} onClick={onClose} />}
      {danger
        ? <DecisionButton choice="confirm" type="submit" form={formId} variant="danger" label={submitLabel}
            aria-busy={busy} aria-disabled={busy || undefined} aria-description={busy ? '处理中' : undefined}
            disabled={submitDisabled} onClick={event => { if (busy) event.preventDefault() }} />
        : <ReceiptAction type="submit" form={formId} variant="primary" phase={busy ? 'pending' : 'idle'}
            operation={submitLabel} label={submitLabel} disabled={submitDisabled} />}
    </>}>
    <form ref={form} id={formId} onSubmit={event => {
      event.preventDefault()
      event.stopPropagation()
      if (!busy && !submitDisabled) onSubmit(event.currentTarget)
    }}>
      <fieldset ref={fieldsetRef} disabled={busy}>{children}</fieldset>
      {error && <p role="alert">{error}</p>}
    </form>
  </Dialog>
}
