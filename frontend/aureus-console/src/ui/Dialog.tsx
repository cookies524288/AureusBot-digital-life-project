import { useId, useImperativeHandle, useLayoutEffect, useRef, type ComponentPropsWithRef, type ReactNode } from 'react'

import { uiClassName } from './class-name'

export interface DialogProps extends Omit<ComponentPropsWithRef<'dialog'>, 'title' | 'closedby'> {
  open: boolean
  title: ReactNode
  headerAction?: ReactNode
  actions?: ReactNode
  dismissible?: boolean
  onOpenChange: (open: boolean) => void
}

/** 共用弹层结构，原生模态对话框管理焦点范围、背景点击和关闭后焦点回归。 */
export function ModalSurface({
  surface, open, title, headerAction, actions, dismissible = true, onOpenChange, className, children,
  ref, onCancel, onClose, ...props
}: DialogProps & { surface: 'dialog' | 'drawer' }) {
  const element = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useImperativeHandle(ref, () => element.current!, [])

  useLayoutEffect(() => {
    const dialog = element.current
    if (!dialog) return

    let closeTimer: ReturnType<typeof setTimeout> | undefined
    const finishClose = () => {
      if (closeTimer !== undefined) {
        clearTimeout(closeTimer)
        closeTimer = undefined
      }
      dialog.removeEventListener('animationend', onAnimationEnd)
      if (dialog.dataset) delete dialog.dataset.closing
      if (dialog.open) dialog.close()
    }
    const onAnimationEnd = (event: AnimationEvent) => {
      if (event.target === dialog) finishClose()
    }

    if (open) {
      if (dialog.dataset) delete dialog.dataset.closing
      if (!dialog.open) dialog.showModal()
      // close() 保留浏览器原生的焦点回归，组件卸载时也走相同路径。
      return () => dialog.close()
    }

    if (dialog.open) {
      const reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
      if (reduced || typeof dialog.getAnimations !== 'function') {
        dialog.close()
        return
      }
      if (dialog.dataset) dialog.dataset.closing = 'true'
      if (dialog.getAnimations().length === 0) {
        if (dialog.dataset) delete dialog.dataset.closing
        dialog.close()
        return
      }
      dialog.addEventListener('animationend', onAnimationEnd)
      closeTimer = setTimeout(finishClose, 180)
      return () => {
        if (closeTimer !== undefined) clearTimeout(closeTimer)
        dialog.removeEventListener('animationend', onAnimationEnd)
        if (dialog.dataset) delete dialog.dataset.closing
      }
    }
  }, [open])

  return (
    <dialog
      aria-labelledby={titleId}
      {...props}
      ref={element}
      className={uiClassName(`ui-${surface}`, className)}
      closedby={dismissible ? 'any' : 'none'}
      onCancel={event => {
        onCancel?.(event)
        const shouldDismiss = dismissible && !event.defaultPrevented
        // 等受控 open 更新后再关闭，让取消与背景点击共用一条路径。
        event.preventDefault()
        if (shouldDismiss) onOpenChange(false)
      }}
      onClose={event => {
        onClose?.(event)
        // method="dialog" 等原生关闭动作也要与受控状态同步。
        if (open && !event.currentTarget.open) onOpenChange(false)
      }}
    >
      <div className="ui-dialog-head"><h2 id={titleId}>{title}</h2>{headerAction}</div>
      {children != null && <div className="ui-dialog-body">{children}</div>}
      {actions != null && <div className="ui-dialog-actions">{actions}</div>}
    </dialog>
  )
}

/** 受控原生模态对话框。 */
export function Dialog(props: DialogProps) {
  return <ModalSurface {...props} surface="dialog" />
}
