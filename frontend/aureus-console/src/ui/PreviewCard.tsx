import type { ReactNode, Ref } from 'react'
import { Button } from './Button'
import { Icon, type IconProps } from './icons/Icon'
import { ListRow, RecordList } from './ListRow'
import './preview-card.css'

export function PreviewList({ label, cards, children }: { label: string; cards?: boolean; children: ReactNode }) {
  return <div className="ui-previews" data-cards={cards || undefined}>
    <RecordList label={label}>{children}</RecordList>
  </div>
}

export interface PreviewCardProps {
  title?: string
  label?: string
  icon?: IconProps['name']
  iconTile?: { name: IconProps['name']; caption?: string }
  badges?: ReactNode
  details?: ReactNode
  progress?: ReactNode
  body?: string
  actions?: ReactNode
  layout?: 'row'
  footer?: ReactNode
  onOpen: () => void
  disabled?: boolean
  triggerRef?: Ref<HTMLButtonElement>
  'aria-haspopup'?: 'dialog'
}

export function PreviewCard({ title, label, icon, iconTile, badges, details, progress, body, actions, layout, footer,
  onOpen, disabled, triggerRef, 'aria-haspopup': popup }: PreviewCardProps) {
  const leading = iconTile && <span className="ui-preview-mark">
    <span><Icon name={iconTile.name} /></span>
    {iconTile.caption && <span>{iconTile.caption}</span>}
  </span>
  const content = <>
    <span className="ui-preview-heading">
      {icon && <Icon name={icon} />}
      {title && <strong className="ui-preview-name">{title}</strong>}
      {badges}
      <Icon name="chevronRight" />
    </span>
    {details && <span className="ui-preview-details">{details}</span>}
    {progress && <span className="ui-preview-progress">{progress}</span>}
    {body && <span className="ui-preview-body">{body}</span>}
  </>
  return <ListRow data-surface-frame="card">
    <div className="ui-preview-card ui-card" data-layout={layout}>
      <Button variant="ghost" className="ui-preview-open" data-motion-press="none"
        title={title} aria-label={label ?? title} aria-haspopup={popup}
        ref={triggerRef} onClick={onOpen} disabled={disabled}>
        {leading ? <>{leading}<span className="ui-preview-copy">{content}</span></> : content}
      </Button>
      {actions}
      {footer && <div className="ui-preview-footer">{footer}</div>}
    </div>
  </ListRow>
}
