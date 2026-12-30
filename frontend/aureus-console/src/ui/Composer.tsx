import { useId, useLayoutEffect, useRef } from 'react'

import { IconButton } from './Button'
import { Textarea } from './Textarea'
import './composer.css'

const nativeSizing = typeof CSS !== 'undefined' && CSS.supports('field-sizing', 'content')

function fitDraft(box: HTMLTextAreaElement) {
  box.style.height = 'auto'
  if (box.value) box.style.height = `${box.scrollHeight}px`
}

interface ComposerProps {
  neutralSend?: boolean
  id?: string
  label: string
  placeholder?: string
  value: string
  onChange: (draft: string) => void
  onSend: () => void
  disabled?: boolean
  submitDisabled?: boolean
  pendingLabel?: string
  hint?: string
}

export function Composer({ neutralSend, id, label, placeholder, value, onChange, onSend, disabled, submitDisabled,
  pendingLabel, hint }: ComposerProps) {
  const field = useRef<HTMLTextAreaElement>(null)
  const fieldId = useId()
  const helpId = useId()
  const shortcut = 'Enter 发送，Shift+Enter 换行'
  const blocked = disabled || submitDisabled || Boolean(pendingLabel) || !value.trim()
  useLayoutEffect(() => {
    if (!nativeSizing && field.current) fitDraft(field.current)
  }, [value])
  useLayoutEffect(() => {
    const box = field.current
    if (nativeSizing || !box) return
    // Ignore height changes caused by our own measurements on older engines.
    let width = box.offsetWidth
    let frame = 0
    const observer = new ResizeObserver(() => {
      if (width === box.offsetWidth) return
      width = box.offsetWidth
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => fitDraft(box))
    })
    observer.observe(box, { box: 'border-box' })
    return () => { observer.disconnect(); cancelAnimationFrame(frame) }
  }, [])

  return <form className="ui-composer" data-neutral-send={neutralSend || undefined} data-motion-module="" data-motion-composer=""
    onSubmit={event => { event.preventDefault(); if (!blocked) onSend() }}>
    <label htmlFor={id ?? fieldId}>{label}</label>
    <Textarea id={id ?? fieldId} ref={field} rows={1} value={value} disabled={disabled}
      placeholder={placeholder} title={shortcut} aria-describedby={helpId}
      onChange={event => onChange(event.currentTarget.value)}
      onKeyDown={event => {
        if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
        event.preventDefault()
        if (!blocked) onSend()
      }} />
    <IconButton circular icon="plus" label="添加" variant="toolbar" disabled={disabled} />
    <span id={helpId} role="status" hidden={!hint && !pendingLabel}>{pendingLabel ?? hint ?? shortcut}</span>
    <IconButton circular icon="arrowRight" label="发送" variant="primary" type="submit"
      disabled={blocked} loading={Boolean(pendingLabel)} />
  </form>
}
