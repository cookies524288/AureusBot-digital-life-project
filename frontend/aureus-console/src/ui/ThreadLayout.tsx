import { isValidElement, useLayoutEffect, useRef, type ReactNode, type Ref } from 'react'

import { Badge } from './Badge'
import { Button, IconButton } from './Button'
import { ListRow } from './ListRow'
import { revealPanel } from './motion/updates'
import { ScrollEdge } from './ScrollEdge'
import { useTabIndicator } from './Tabs'
import './threads.css'

export interface ThreadLayoutProps {
  directory: ReactNode
  label: string
  active?: string
  showThread: boolean
  wheelSwitch?: boolean
  children: ReactNode
}

/** Keep both panes mounted when switching views on a small screen. */
export function ThreadLayout({ directory, label, active, showThread, wheelSwitch = true, children }: ThreadLayoutProps) {
  const indicator = useTabIndicator<HTMLElement>(active, directory, '.ui-thread-entry[data-selected=true]',
    wheelSwitch && '.ui-thread-open')
  const pane = useRef<HTMLElement>(null)
  const identity = (isValidElement(children) ? children.key : null) ?? active
  const previous = useRef(identity)
  useLayoutEffect(() => {
    const changed = previous.current !== identity
    previous.current = identity
    const body = pane.current?.querySelector<HTMLElement>('.ui-toolbar-body')
    if (changed && body) return revealPanel(body)
  }, [identity])
  return <div className="ui-threads" data-open={showThread}>
    <ScrollEdge>
      <nav {...indicator} className="ui-thread-list" aria-label={label}>
        <span className="ui-tab-indicator" aria-hidden="true" />
        {directory}
      </nav>
    </ScrollEdge>
    {active && <section ref={pane} className="ui-thread-pane" aria-label={active}>{children}</section>}
  </div>
}

export interface DirectoryItemProps {
  name: string
  preview?: string
  avatar?: ReactNode
  time?: ReactNode
  badge?: ReactNode
  unread?: number
  selected: boolean
  ref?: Ref<HTMLButtonElement>
  onSelect: () => void
  actions?: ReactNode
}

export function DirectoryItem({ name, preview, avatar, time, badge, unread = 0, selected, ref, onSelect, actions }: DirectoryItemProps) {
  return <ListRow className="ui-thread-entry" data-selected={selected}>
    <Button variant="ghost" className="ui-thread-open" data-motion-press="flat" ref={ref} aria-pressed={selected} onClick={onSelect}>
      {avatar}
      <span className="ui-thread-copy">
        <span className="ui-thread-title" data-tooltip={name}>{name}</span>
        {preview && <span className="ui-thread-preview" data-tooltip={preview}>{preview}</span>}
      </span>
      <span className="ui-thread-details">
        {time}
        {badge}
        {unread > 0 && <Badge tone="danger" aria-label={unread + ' 条未读消息'}>{unread > 99 ? '99+' : unread}</Badge>}
      </span>
    </Button>
    {actions}
  </ListRow>
}

export interface ThreadHeadingProps {
  title: string
  onBack: () => void
  badge?: ReactNode
  detail?: string
}

export function ThreadHeading({ title, onBack, badge, detail }: ThreadHeadingProps) {
  return <header className="ui-thread-heading">
    <IconButton className="ui-thread-back" icon="chevronRight" label="返回会话列表" onClick={onBack} />
    <h2 data-tooltip={title}>{title}</h2>
    {badge}
    {detail && <span className="ui-thread-score">{detail}</span>}
  </header>
}

export function ThreadActions({ children }: { children: ReactNode }) {
  return <div className="ui-thread-actions">{children}</div>
}

export interface ThreadActivityProps {
  label: string
  title: ReactNode
  status: string
  feedback?: ReactNode
  children: ReactNode
}

export function ThreadActivity({ label, title, status, feedback, children }: ThreadActivityProps) {
  return <section className="ui-thread-activity" aria-label={label} tabIndex={0}>
    <header>
      <h3>{title}</h3>
      <span className="ui-thread-status" role="status">
        <i className="ui-anim-activity-blink" aria-hidden="true" />{status}
      </span>
      {feedback}
    </header>
    {children}
  </section>
}

export function InteractionNotice({ actor, action, target, suffix }: {
  actor: string; action: string; target: string; suffix: string
}) {
  return <><strong>{actor}</strong>{action}<strong>{target}</strong>{suffix}</>
}
