import { Button } from '../../ui'
import { useEffect, useId, useRef, type FormEventHandler, type ReactNode } from 'react'

import { ShellIcon } from '../../shell-icons'
import type { EditorProps } from './editor'
import './model-dialog.css'

export function ModelDialog({ title, busy, readback, error, onClose, onReread, onSubmit, children, actions }: EditorProps & {
  title: string; onSubmit: FormEventHandler<HTMLFormElement>; children: ReactNode; actions: ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const returnFocus = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null)
  const titleId = useId()
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    element?.querySelector<HTMLInputElement>('[name="model_name"]')?.focus()
    return () => {
      element?.close()
      if (returnFocus.current?.isConnected) returnFocus.current.focus()
    }
  }, [])
  return <dialog ref={dialog} className="ui-dialog models-editor models-model-dialog" aria-labelledby={titleId} closedby={busy ? 'closerequest' : 'any'}
    onCancel={event => { event.preventDefault(); if (!busy) onClose() }}>
    <div className="models-model-shell"><header className="models-model-head"><h2 id={titleId}>{title}</h2>
      <Button type="button" aria-label="关闭编辑" disabled={busy} onClick={onClose}><ShellIcon name="close" /></Button></header>
      <form onSubmit={onSubmit} className="models-model-form"><div className="models-model-body">
        {error && <p role="alert" className="models-model-error">{error}</p>}
        {readback && <Button type="button" disabled={busy} onClick={onReread}>重新读取配置</Button>}
        {children}
      </div><footer className="models-model-foot">{actions}</footer></form>
    </div>
  </dialog>
}
