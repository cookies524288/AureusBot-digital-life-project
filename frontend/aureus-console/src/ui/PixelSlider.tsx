import { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import type { FieldControlProps } from './Field'
import './pixel-slider.css'

export const DEFAULT_TEMPERATURE = 0.7

export interface PixelSliderProps extends FieldControlProps {
  label: string
  value: number | null
  defaultValue?: number
  onCommit: (value: number) => void
  disabled?: boolean
  min?: number
  max?: number
  step?: number
}

/** The native range is a coarse editor. Only an explicit edit may replace an exact or inherited value. */
export function PixelSlider({ label, value, defaultValue = DEFAULT_TEMPERATURE, disabled, onCommit, min = 0, max = 2, step = 0.1,
  id, 'aria-describedby': description, 'aria-invalid': invalid }: PixelSliderProps) {
  const drag = useRef<{ pointer: number; start: number; cancelled?: boolean }>(undefined)
  const [preview, setPreview] = useState<number>()
  const shown = preview ?? value ?? defaultValue
  const bounded = Math.min(max, Math.max(min, shown))
  const position = max > min ? (bounded - min) / (max - min) : 0
  const text = String(shown)

  function finish() {
    drag.current = undefined
    setPreview(undefined)
  }
  function cancel() {
    // A late input after blur or Escape still belongs to this cancelled gesture.
    if (drag.current) drag.current.cancelled = true
    setPreview(undefined)
  }
  useLayoutEffect(cancel, [disabled, value, defaultValue, min, max, step])

  return <div className="ui-pixel-slider" data-disabled={disabled || undefined}
    style={{ '--position': position } as CSSProperties}>
    <input type="range" aria-label={label} aria-valuetext={text} min={min} max={max} step={step}
      id={id} aria-describedby={description} aria-invalid={invalid} value={bounded} disabled={disabled}
      onPointerDown={event => {
        if (!event.isPrimary || event.button !== 0) return
        drag.current = { pointer: event.pointerId, start: event.currentTarget.valueAsNumber }
      }}
      onFocus={() => { if (drag.current?.cancelled) finish() }}
      onKeyDown={event => {
        if (event.key === 'Escape' && drag.current) {
          event.preventDefault()
          event.stopPropagation()
          cancel()
        }
      }}
      onChange={event => {
        const next = event.currentTarget.valueAsNumber
        if (drag.current) {
          if (!drag.current.cancelled) setPreview(next)
        } else if (next !== shown) onCommit(next)
      }}
      onPointerUp={event => {
        if (drag.current?.pointer !== event.pointerId) return
        const { start, cancelled } = drag.current
        const next = event.currentTarget.valueAsNumber
        finish()
        if (!cancelled && next !== start) onCommit(next)
      }}
      onPointerCancel={finish} onLostPointerCapture={finish} onBlur={cancel} />
    <span aria-hidden="true" data-thumb="">{text}</span>
  </div>
}
