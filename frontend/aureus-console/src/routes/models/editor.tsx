import { useEffect, useId, useRef, type ReactNode } from 'react'
import type { ModelsEdit } from './models-data'

export interface EditorProps {
  busy: boolean; readback: boolean; error: string; onClose: () => void; onError: (error: string) => void
  onSave: (edit: ModelsEdit, success: string) => void; onReread: () => void
}

export function Editor({ title, busy, readback, error, onClose, onReread, children }: EditorProps & { title: string; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const instance = dialog.current
    instance?.showModal()
    return () => instance?.close()
  }, [])
  return <dialog className="models-editor" ref={dialog} aria-labelledby={id}
    onCancel={event => { event.preventDefault(); if (!busy) onClose() }}>
    <h2 id={id}>{title}</h2>
    {error && <p role="alert" className="console-error">{error}</p>}
    {readback && <button type="button" disabled={busy} onClick={onReread}>重新读取配置</button>}
    {children}
  </dialog>
}
