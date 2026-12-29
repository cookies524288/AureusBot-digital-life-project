import type { ReactNode, Ref } from 'react'
import { Icon } from './icons/Icon'
import { FilePicker } from './FilePicker'
import { EditForm } from './Editing'
import './forms.css'

interface FormProps {
  label: string
  onSubmit: () => void
  children: ReactNode
  id?: string
  ref?: Ref<HTMLFormElement>
}

export function FileSelection({ ref, label, accept, disabled, fileName, dropHint, onChoose }: {
  ref?: Ref<HTMLInputElement>; label: string; accept: string; disabled?: boolean
  fileName?: string; dropHint?: string; onChoose: (file?: File) => void
}) {
  return <label className="ui-file-selection" data-drop={dropHint ? true : undefined}
    onDragOver={dropHint ? event => event.preventDefault() : undefined}
    onDrop={dropHint ? event => {
      event.preventDefault()
      if (!disabled && event.dataTransfer.files.length) onChoose(event.dataTransfer.files[0])
    } : undefined}>
    <FilePicker ref={ref} accept={accept} disabled={disabled} aria-label={label}
      onChange={event => {
        onChoose(event.currentTarget.files?.[0])
        if (dropHint) event.currentTarget.value = ''
      }} />
    {dropHint && <Icon name="upload" />}
    <span>{label}</span>
    <span data-tooltip={fileName}>{fileName || dropHint || '未选择文件'}</span>
  </label>
}

export function Form({ label, onSubmit, children, id, ref }: FormProps) {
  return <EditForm label={label} id={id} ref={ref}
    onSubmit={event => { event.preventDefault(); onSubmit() }}>{children}</EditForm>
}

export function SearchForm({ label, onSubmit, children, id, ref }: FormProps) {
  return <EditForm search label={label} id={id} ref={ref}
    onSubmit={event => { event.preventDefault(); onSubmit() }}>{children}</EditForm>
}
