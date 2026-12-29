import { useState, type ReactNode, type Ref } from 'react'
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
  label: string
  src?: string
  error?: string
  onRetry: () => void
  open: boolean
  onOpenChange: (open: boolean) => void
  caption?: ReactNode
  actions?: ReactNode
}

/** The caller manages the authorized resource lifetime, including the full-size view. */
export function MediaPreview({ ref, label, src, error, onRetry, open, onOpenChange, caption, actions }: MediaPreviewProps) {
  return <figure className="ui-media" ref={ref} aria-label={label}>
    <div className="ui-media-thumbnail">
      {src && !error
        ? <Button variant="ghost" onClick={() => onOpenChange(true)} aria-label={'查看' + label}>
          <img src={src} alt={label} decoding="async" referrerPolicy="no-referrer" />
        </Button>
        : error ? <p role="status">{error}</p> : <LoadingDots label={'正在加载' + label} />}
      {error && <IconButton icon="refresh" label="重试图片" onClick={onRetry} />}
    </div>
    {actions}
    {caption && <p className="ui-media-caption ui-anim-reveal" role={typeof caption === 'string' ? 'status' : undefined}>{caption}</p>}
    {(src || open) && <Dialog size="wide" open={open} onOpenChange={onOpenChange} title={label}
      headerAction={<IconButton icon="close" onClick={() => onOpenChange(false)} label="关闭图片预览" />}>
      {src && <MediaCanvas src={src} label={label} />}
    </Dialog>}
  </figure>
}
