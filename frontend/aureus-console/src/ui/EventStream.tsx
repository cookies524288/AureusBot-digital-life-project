import { useId, useRef, useState, type ReactNode, type Ref } from 'react'

import { Button, IconButton } from './Button'
import { ButtonGroup } from './ButtonGroup'
import { useTabIndicator } from './Tabs'
import { Timestamp } from './ActivityList'
import { Card } from './Card'
import './event-stream.css'

export function EventStream({ children, ref, busy }: { children: ReactNode; ref?: Ref<HTMLDivElement>; busy?: boolean }) {
  return <Card className="ui-events" ref={ref} aria-busy={busy}>{children}</Card>
}

export function EventGroup({ label, continued, children }: { label: string; continued?: boolean; children: ReactNode }) {
  return <section className="ui-event-group" aria-label={label} data-motion-module="">
    {!continued && <h2>{label}</h2>}
    {children}
  </section>
}

export function EventBoundary({ before, after }: { before: string; after: string }) {
  return <div className="ui-event-boundary"><span>↑ {before}</span><span>↓ {after}</span></div>
}

interface EventEntryProps {
  entry: number | string
  highlighted?: boolean
  title: string
  badge?: ReactNode
  timestamp: string
  timeLabel: string
  meta: readonly string[]
  children: ReactNode
}

export function EventEntry({ entry, highlighted, title, badge, timestamp, timeLabel, meta, children }: EventEntryProps) {
  return <article className="ui-event" data-record-id={entry} data-in-context={highlighted || undefined}>
    <header>
      <strong>{title}</strong>{badge}
      <div className="ui-event-meta">
        <Timestamp value={timestamp} label={timeLabel} />
        {meta.map((item, index) => item && <span key={index}>{item}</span>)}
      </div>
    </header>
    {children}
  </article>
}

export function ExpandableText({ text }: { text: string }) {
  const id = useId()
  const [expanded, setExpanded] = useState(false)
  const body = useRef<HTMLParagraphElement>(null)
  const preview = Array.from(text).slice(0, 160).join('').split('\n').slice(0, 3).join('\n')
  const truncated = text !== preview
  return <>
    <p ref={body} id={id} className={expanded ? 'ui-event-body ui-anim-reveal' : 'ui-event-body'}>
      {expanded || !truncated ? text : preview + '…'}
    </p>
    {truncated && <IconButton size="sm" icon={expanded ? 'chevronUp' : 'chevronDown'}
      label={expanded ? '收起正文' : '展开正文'} aria-controls={id} aria-expanded={expanded} onClick={() => {
        if (!expanded && body.current) body.current.style.setProperty('--motion-expand-from', body.current.offsetHeight + 'px')
        setExpanded(!expanded)
      }} />}
  </>
}

export function EventFilters({ label, range, choices, value, onChange }: {
  label: string
  range?: ReactNode
  choices: readonly (readonly [string, string])[]
  value: string
  onChange: (value: string) => void
}) {
  const indicator = useTabIndicator<HTMLDivElement>(value, choices.length, ':scope > [aria-pressed="true"]')
  return <div className="ui-event-filters">
    {range}
    <ButtonGroup {...indicator} aria-label={label}>
      <span className="ui-tab-indicator" aria-hidden="true" />
      {choices.map(([name, key]) => <Button key={key} variant="ghost" size="sm" data-motion-press="none"
        aria-pressed={key === value} onClick={() => onChange(key)}>{name}</Button>)}
    </ButtonGroup>
  </div>
}
