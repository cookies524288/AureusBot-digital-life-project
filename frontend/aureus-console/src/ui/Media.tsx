import { useState, type ReactNode, type Ref } from 'react'
import { createPortal } from 'react-dom'
import { Button, IconButton } from './Button'
import { Dialog } from './Dialog'
import { LoadingDots } from './Feedback'
import './media.css'

export function MediaImage({ src, alt, loading = 'lazy', onError }: {
  src: string; alt: string; loading?: 'eager' | 'lazy'; onError?: () => void
}) {
  return <img src={src} alt={alt} loading={loading} referrerPolicy="no-referrer" onError={onError} />
}

export function Avatar({ initial, src }: { initial: string; src?: string }) {
  const [failed, setFailed] = useState<string>()
  return <span className="ui-avatar" aria-hidden="true">
    {src && failed !== src
      ? <img src={src} alt="" loading="lazy" decoding="async" referrerPolicy="same-origin" onError={() => setFailed(src)} />
      : initial}
  </span>
}

export function MediaCanvas({ src, label, onError }: { src: string; label: string; onError?: () => void }) {
  return <div className="ui-media-canvas"><MediaImage src={src} alt={label} loading="eager" onError={onError} /></div>
}

export interface MediaPreviewProps {
  ref?: Ref<HTMLElement>
  inline?: boolean
  label: string
  src?: string
  error?: string
  onError?: () => void
  onRetry: () => void
  open: boolean
  onOpenChange: (open: boolean) => void
  caption?: ReactNode
  actions?: ReactNode
}

/** 调用方管理授权资源的生命周期。行内图片在点击后才挂载预览，弹窗放在段落之外。 */
export function MediaPreview({
  ref, inline, label, src, error, onError, onRetry, open, onOpenChange, caption, actions,
}: MediaPreviewProps) {
  const thumbnail = src && !error
    ? <Button variant="ghost" data-motion-press={inline ? 'flat' : undefined}
        onClick={() => onOpenChange(true)} aria-label={'查看' + label}>
      <img src={src} alt={label} decoding="async" loading={inline ? 'lazy' : undefined}
        referrerPolicy="no-referrer" onError={onError} />
    </Button>
    : error ? <>
      {inline ? <span role="status">{label} · {error}</span> : <p role="status">{error}</p>}
      <IconButton icon="refresh" label="重试图片" onClick={onRetry} />
    </> : <LoadingDots inline={inline} label={'正在加载' + label} />
  const preview = <Dialog size="wide" open={open} onOpenChange={onOpenChange} title={label}
    headerAction={<IconButton icon="close" onClick={() => onOpenChange(false)} label="关闭图片预览" />}>
    {inline && error ? thumbnail : src && <MediaCanvas src={src} label={label} onError={onError} />}
  </Dialog>
  if (inline) return <span ref={ref} className="ui-media-thumbnail" data-inline>
    {thumbnail}
    {open && typeof document !== 'undefined' && createPortal(preview, document.body)}
  </span>
  return <figure className="ui-media" ref={ref} aria-label={label}>
    <div className="ui-media-thumbnail">{thumbnail}</div>
    {actions}
    {caption && <p className="ui-media-caption ui-anim-reveal" role={typeof caption === 'string' ? 'status' : undefined}>{caption}</p>}
    {(src || open) && preview}
  </figure>
}
