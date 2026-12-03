import { useEffect, useId, useRef } from 'react'

export function ModelConfirmDialog({ message, onCancel, onConfirm }: {
  message: string; onCancel: () => void; onConfirm: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog ref={dialog} className="models-editor models-confirm-dialog" aria-labelledby={id}
    onCancel={event => { event.preventDefault(); onCancel() }}>
    <p id={id}>{message}</p>
    <footer className="models-model-foot">
      <button type="button" onClick={onCancel}>否</button>
      <button type="button" className="console-primary" onClick={onConfirm}>是</button>
    </footer>
  </dialog>
}
