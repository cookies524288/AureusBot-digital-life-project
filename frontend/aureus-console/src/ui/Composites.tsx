import type { ReactNode } from 'react'

import { IconButton, type ButtonProps, type IconButtonProps } from './Button'
import { ButtonGroup } from './ButtonGroup'
import { Disclosure } from './Disclosure'
import { FieldHelp } from './FieldHelp'
import { useStatusChange } from './motion/updates'
import { Icon } from './icons/Icon'

export interface TextProps {
  children: ReactNode
  role?: 'status' | 'alert'
  preserve?: boolean | 'full'
  id?: string
  tabIndex?: number
  'aria-label'?: string
  'aria-describedby'?: string
}

export function Text({ children, role, preserve, ...props }: TextProps) {
  return <p {...props} className="ui-text" role={role} data-preserve={preserve || undefined}>{children}</p>
}

export interface CardHeadingProps {
  title: ReactNode
  level?: 2 | 3 | 4
  status?: ReactNode
  actions?: ReactNode
  id?: string
}

export function CardHeading({ title, level = 3, status, actions, id }: CardHeadingProps) {
  return <header className="ui-card-heading">
    {level === 2 ? <h2 id={id}>{title}</h2> : level === 3 ? <h3 id={id}>{title}</h3> : <h4 id={id}>{title}</h4>}
    {status}
    {actions}
  </header>
}

export interface FactsProps {
  items: readonly { label: string, value: ReactNode, help?: string }[]
}

function factRows(items: FactsProps['items']) {
  return items.filter(({ value }) => value != null && value !== '')
    .map(({ label, value, help }, index) => <div key={label + ':' + index}>
      <dt>{help ? <FieldHelp title={label}>{help}</FieldHelp> : label}</dt>
      <dd>{typeof value === 'boolean' ? (value ? '是' : '否') : value}</dd>
    </div>)
}

export function Facts({ items }: FactsProps) {
  const rows = factRows(items)
  return rows.length ? <dl className="ui-facts">{rows}</dl> : null
}

export interface MetricsProps extends FactsProps {
  label?: string
  help?: string
}

export function Metrics({ label, help, items }: MetricsProps) {
  const rows = factRows(items)
  if (!rows.length) return null
  return <div className="ui-metrics">
    {help ? <FieldHelp title={label || '指标说明'}>{help}</FieldHelp> : label && <span>{label}</span>}
    <dl>{rows}</dl>
  </div>
}

export type StageTone = 'running' | 'success' | 'error' | 'cancelled' | 'neutral'

export interface OutcomeProps {
  title: string
  context?: string
  tone?: StageTone
  children?: ReactNode
}

export function Outcome({ title, context, tone = 'neutral', children }: OutcomeProps) {
  const label = useStatusChange(tone + ':' + title)
  return <div className="ui-outcome" data-tone={tone}>
    <strong ref={label} className="ui-outcome-title">{title}</strong>
    {context && <span className="ui-outcome-context">{context}</span>}
    {children}
  </div>
}

export interface StageRowProps {
  label: string
  status?: string
  duration?: string
  durationHelp?: string
  reason?: string
  inlineReason?: boolean
  tone?: StageTone
  children?: ReactNode
}

function hasDetail(detail: ReactNode): boolean {
  if (Array.isArray(detail)) return detail.some(hasDetail)
  return detail != null && detail !== '' && typeof detail !== 'boolean'
}

/** The caller keys each row by attempt. A status or time update keeps its native open state. */
export function StageRow({ label, status, duration, durationHelp, reason, inlineReason, tone = 'neutral', children }: StageRowProps) {
  const statusLabel = useStatusChange(tone + ':' + status)
  const expandable = (reason && !inlineReason) || hasDetail(children)
  const line = <>
    {expandable && <Icon name="chevronRight" />}
    <span className="ui-stage-label">{label}</span>
    {status && <span ref={statusLabel} className="ui-stage-status">{status}</span>}
    {duration && (durationHelp && !expandable
      ? <div className="ui-stage-duration"><FieldHelp title={duration}>{durationHelp}</FieldHelp></div>
      : <span className="ui-stage-duration">{duration}</span>)}
    {tone === 'running' && <span className="ui-stage-cursor ui-anim-activity-blink" aria-hidden="true" />}
    {reason && <span className="ui-stage-reason">{reason}</span>}
  </>
  return expandable
    ? <Disclosure className="ui-stage-row" data-tone={tone} summary={line}>{children}</Disclosure>
    : <div className="ui-stage-row" data-tone={tone}>{line}</div>
}

export interface ActionRowProps {
  label: string
  actions: readonly {
    label: string
    icon: IconButtonProps['icon']
    onClick: () => void
    variant?: ButtonProps['variant']
    disabled?: boolean
    loading?: boolean
  }[]
  busy?: boolean
}

export function ActionRow({ label, actions, busy }: ActionRowProps) {
  if (!actions.length) return null
  return <ButtonGroup className="ui-action-row" aria-label={label} aria-busy={busy}>
    {actions.map((action, index) => <IconButton key={action.label + ':' + index} {...action} disabled={busy || action.disabled} />)}
  </ButtonGroup>
}

export interface SummaryProps {
  text: string
  detail?: ReactNode
}

export function Summary({ text, detail }: SummaryProps) {
  return hasDetail(detail)
    ? <Disclosure className="ui-summary" summary={text}>{detail}</Disclosure>
    : <Text>{text}</Text>
}
