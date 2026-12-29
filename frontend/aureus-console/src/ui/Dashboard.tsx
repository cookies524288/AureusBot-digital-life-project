import { useRef, type ReactNode } from 'react'
import { Link } from '@tanstack/react-router'

import { Card } from './Card'
import { CardHeading } from './Composites'
import { Inline } from './Inline'
import { ScrollEdge } from './ScrollEdge'
import { Stack } from './Stack'
import { TileFace, useTileTracking } from './Tile'
import { ShellIcon } from './icons/Icon'
import type { ShellIconName } from './icons/registry'
import './dashboard.css'

export function DashboardActions({ date, info, children }: {
  date?: ReactNode; info?: ReactNode; children: ReactNode
}) {
  return <div className="ui-dashboard-actions">
    <span>{date}</span><span>{info}</span>{children}
  </div>
}

export interface DashboardCardProps {
  title: string
  label?: string
  icon?: ShellIconName
  status?: ReactNode
  actions?: ReactNode
  children: ReactNode
  surface?: 'tile' | 'panel'
  leading?: ReactNode
  footer?: ReactNode
}

export function DashboardCard({ title, label = title, icon, leading, actions, status, children, footer,
  surface = 'tile' }: DashboardCardProps) {
  const heading = <CardHeading level={2} title={<span className="ui-dashboard-title">
    {icon && <ShellIcon name={icon} />}{title}
  </span>} actions={actions} status={status} />
  if (surface === 'panel') return <Card variant="flush" className="ui-dashboard-card" role="region"
    aria-label={label}>
    {heading}
    <div className="ui-dashboard-body">{children}</div>{footer}
  </Card>
  return <article className="ui-dashboard-tile" role="region" aria-label={label}>
    <TileFace>{leading ? <Inline gap="sm">{leading}<Stack gap="xs">{heading}{children}</Stack></Inline>
      : <Stack gap="sm">{heading}{children}</Stack>}{footer}</TileFace>
  </article>
}

export function StatusReadout({ value, signal, detail, reserve }: {
  value: ReactNode
  signal?: 'idle' | 'thinking' | 'paused'
  detail?: string
  reserve?: string
}) {
  return <div className="ui-readout" role={typeof value === 'string' ? 'status' : undefined} aria-atomic="true">
    {signal && <span aria-hidden="true" data-signal={signal}
      className={signal === 'idle' ? 'ui-signal ui-anim-status-pulse' : 'ui-signal'} />}
    <strong data-reserve={reserve}>{reserve ? <span>{value}</span> : value}</strong>{detail && <span>{detail}</span>}
  </div>
}

export function BoundedFeed({ label, children, compact, reserve }: {
  label: string; children: ReactNode; compact?: boolean; reserve?: 'brief' | 'full'
}) {
  return <ScrollEdge><div className="ui-bounded-feed" data-compact={compact || undefined} data-reserve={reserve}
    tabIndex={children ? 0 : undefined}
    role={children ? 'region' : undefined} aria-label={children ? label : undefined}>{children}</div></ScrollEdge>
}

export function TileLinks({ label, items }: {
  label: string
  items: readonly { to: string; icon: ShellIconName; label: string }[]
}) {
  const nav = useRef<HTMLElement>(null)
  useTileTracking(nav)
  return <nav ref={nav} className="ui-dashboard-links" aria-label={label}>
    {items.map(({ to, icon, label }) => <Link className="ui-dashboard-tile" key={to} to={to}>
      <TileFace kind="link"><ShellIcon name={icon} />{label}<ShellIcon name="arrowRight" /></TileFace>
    </Link>)}
  </nav>
}
