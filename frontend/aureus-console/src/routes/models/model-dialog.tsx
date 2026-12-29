import type { ReactNode, Ref } from 'react'

import { FormDialog, RegionFeedback } from '../../ui'
import type { EditorProps } from './editor'

export function ModelDialog({ editor, title, submitLabel, onSubmit, children, fieldsetRef, locked, headerAction }: {
  editor: EditorProps
  title: string
  submitLabel: string
  onSubmit: (form: HTMLFormElement) => void
  children: ReactNode
  fieldsetRef?: Ref<HTMLFieldSetElement>
  locked?: boolean
  headerAction?: ReactNode
}) {
  return <FormDialog open size={headerAction ? 'editor' : 'wide'} headerAction={headerAction}
    title={title} submitLabel={submitLabel} cancelLabel="取消"
    busy={editor.busy || Boolean(locked)} submitDisabled={editor.readback} onSubmit={onSubmit}
    onClose={editor.onClose} fieldsetRef={fieldsetRef}
    feedback={<RegionFeedback operation="保存配置" announcement={editor.error ? 'alert' : 'status'}
      phase={editor.readback ? 'uncertain' : editor.error ? 'error' : 'idle'} message={editor.error}
      action={editor.readback ? { label: '重新读取配置', onClick: editor.onReread, pending: editor.busy } : undefined} />}>
    {children}
  </FormDialog>
}
