import { useEffect, useRef, type ReactNode, type Ref, type PointerEvent } from 'react'

import { Button, IconButton } from './Button'
import { Card } from './Card'
import { Checkbox } from './Controls'
import { Inline } from './Inline'
import { Stack } from './Stack'
import type { MediaSize } from './MediaGrid'
import './asset-grid.css'

export function AssetWorkspace({ automatic, controls, summary, batch, status, children }: {
  automatic: boolean; controls: ReactNode; summary: string; batch: ReactNode; status: ReactNode; children: ReactNode
}) {
  return <Stack className="ui-asset-workspace" data-automatic={automatic} gap="sm">
    <div className="ui-asset-toolbar">
      <div className="ui-asset-controls">{controls}</div>
      <Inline gap="sm" className="ui-asset-batch" role="group" aria-label="批量操作">
        <span data-tooltip={summary}>{summary}</span>
        {batch}
      </Inline>
      <Inline gap="sm" className="ui-asset-status">{status}</Inline>
    </div>
    {children}
  </Stack>
}

export function AssetGrid({ label, ref, view, size, rows, pending, children }: {
  label: string; ref?: Ref<HTMLDivElement>; view: 'auto' | 'grid' | 'list'; size: MediaSize; rows?: number; pending?: boolean; children: ReactNode
}) {
  return <div className="ui-asset-grid" ref={ref} data-view={view} data-size={size}
    style={rows ? { gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))` } : undefined}
    role="region" aria-label={label} aria-busy={pending} inert={pending}>{children}</div>
}

export function AssetPreview({ ref, small, children }: { ref?: Ref<HTMLElement>; small?: boolean; children: ReactNode }) {
  return <figure className={small ? 'ui-asset-preview' : 'ui-asset-original'} ref={ref}>{children}</figure>
}

export interface AssetCardProps {
  label: string
  title: string
  status: ReactNode
  preview: ReactNode
  previewRef?: Ref<HTMLElement>
  retry?: () => void
  counts?: readonly string[]
  tags?: string
  selected: boolean
  disabled?: boolean
  onSelect: (selected: boolean) => void
  onOpen: () => void
  actions: ReactNode
  actionLabel: string
  busy?: boolean
}

export function AssetCard({ label, title, status, preview, previewRef, retry, counts, tags,
  selected, disabled, onSelect, onOpen, actions, actionLabel, busy }: AssetCardProps) {
  const trigger = useAssetPress(() => { if (!disabled) onSelect(true) }, onOpen)
  return <Card className="ui-asset-card" aria-label={label} data-selected={selected || undefined}>
    <figure className="ui-asset-frame" ref={previewRef}>
      <Button data-motion-press="none" className="ui-asset-open" variant="ghost" aria-label={'查看' + label} aria-haspopup="dialog" {...trigger}>
        {preview}
      </Button>
      {retry && <IconButton icon="refresh" label="重试图片" size="sm" onClick={retry} />}
    </figure>
    <Button data-motion-press="none" className="ui-asset-info" variant="ghost" onClick={onOpen} aria-label={label + ' 完整信息'} aria-haspopup="dialog">
      <span className="ui-asset-title">{title}</span>
      <span className="ui-asset-meta">
        {status}
        {counts?.map(item => <span key={item} className="ui-asset-counts">{item}</span>)}
        {tags && <span className="ui-asset-tags">{tags}</span>}
      </span>
    </Button>
    <Checkbox hideLabel label={'选择' + label} checked={selected} disabled={disabled} onCheckedChange={onSelect} />
    <div className="ui-asset-actions" role="group" aria-label={actionLabel} aria-busy={busy || undefined}>{actions}</div>
  </Card>
}

const longPressDelay = 450
const longPressTolerance = 10

function useAssetPress(onSelect: () => void, onOpen: () => void) {
  const press = useRef<{ timer: number; x: number; y: number; selected: boolean } | undefined>(undefined)
  function clearTimer() {
    if (press.current) window.clearTimeout(press.current.timer)
  }
  useEffect(() => clearTimer, [])
  return {
    onPointerDown: (event: PointerEvent<HTMLButtonElement>) => {
      clearTimer()
      press.current = undefined
      if (event.pointerType === 'mouse' || !event.isPrimary) return
      const state = { timer: 0, x: event.clientX, y: event.clientY, selected: false }
      state.timer = window.setTimeout(() => { state.selected = true; onSelect() }, longPressDelay)
      press.current = state
    },
    onPointerMove: (event: PointerEvent<HTMLButtonElement>) => {
      const state = press.current
      if (state && (Math.abs(state.x - event.clientX) > longPressTolerance || Math.abs(state.y - event.clientY) > longPressTolerance)) clearTimer()
    },
    onPointerCancel: clearTimer,
    onPointerUp: clearTimer,
    onClick: (event: React.MouseEvent<HTMLButtonElement>) => {
      const selected = press.current?.selected
      clearTimer()
      press.current = undefined
      if (!selected || !event.detail) onOpen()
    },
    onContextMenu: (event: React.MouseEvent<HTMLButtonElement>) => {
      if (press.current) event.preventDefault()
    },
  }
}
