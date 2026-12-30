import { useId, type ReactNode, type Ref } from 'react'

import { Button, IconButton, type ButtonProps } from './Button'
import { Icon, type IconProps } from './icons/Icon'
import { watchLoadingContent } from './motion/updates'

/** Keep the spoken status separate from the three fixed pixel positions. */
export function LoadingDots({ label, inline }: { label: string; inline?: boolean }) {
  return <span ref={inline ? undefined : watchLoadingContent} className="ui-loading-dots" role="status" data-inline={inline || undefined}>
    <span className="ui-sr-only">{label}</span>
    <span aria-hidden="true" />
  </span>
}

export type FeedbackPhase = 'idle' | 'pending' | 'success' | 'stale' | 'error' | 'uncertain'

export interface ReceiptActionProps {
  operation: string
  label: string
  phase: FeedbackPhase
  pendingLabel?: string
  loadingLabel?: string
  successLabel?: string
  errorLabel?: string
  detail?: string
  icon?: IconProps['name']
  compact?: boolean
  disabled?: boolean
  variant?: ButtonProps['variant']
  type?: 'button' | 'submit'
  form?: string
  ref?: Ref<HTMLButtonElement>
  onClick?: () => void
}

function failed(phase: FeedbackPhase) {
  return phase === 'error' || phase === 'stale' || phase === 'uncertain'
}

/** Measure the longest label in the same grid cell as the visible content. */
export function ButtonLabel({ children, reserve }: { children: ReactNode; reserve: readonly (string | undefined)[] }) {
  return <span className="ui-receipt-slot">
    {reserve.map((text, index) => text && <span key={index} aria-hidden="true" data-reserved={text} />)}
    <span>{children}</span>
  </span>
}

/** Disabled pending actions stay in the tab order. */
export function ReceiptAction({ operation, label, phase, loadingLabel, pendingLabel = loadingLabel ?? '处理中', successLabel, errorLabel,
  detail, icon, compact, disabled, variant, type, form, ref, onClick }: ReceiptActionProps) {
  const pending = phase === 'pending'
  const current = pending ? pendingLabel : phase === 'success' ? successLabel ?? label
    : failed(phase) ? errorLabel ?? label : label
  const symbol = icon ?? (compact ? 'refresh' : 'save')
  return <Button iconOnly ref={ref} className="ui-receipt-action" data-phase={phase} form={form} type={type}
    data-circular={symbol === 'refresh' || undefined} aria-label={operation} title={detail ?? current}
    variant={variant} disabled={disabled} aria-description={detail ?? current}
    aria-busy={pending} aria-disabled={pending || undefined}
    onClick={event => {
      if (pending) event.preventDefault()
      else onClick?.()
    }}>
    {pending && loadingLabel ? <LoadingDots label={loadingLabel} inline /> : <Icon name={phase === 'success' ? 'check' : symbol} />}
  </Button>
}

export interface RegionFeedbackProps {
  plainRefresh?: boolean
  operation: string
  phase: FeedbackPhase
  announcement?: 'status' | 'alert'
  message?: ReactNode
  detail?: string
  compact?: boolean
  action?: {
    label: string
    ariaLabel?: string
    icon?: IconProps['name']
    pending?: boolean
    disabled?: boolean
    ref?: Ref<HTMLButtonElement>
    onClick: () => void
  }
}

/** Keep the slot mounted throughout a refresh. Only the text announces changes. */
export function RegionFeedback({ operation, phase, announcement = 'status', message, detail, compact, action, plainRefresh }: RegionFeedbackProps) {
  const id = useId()
  return <div className="ui-region-feedback" data-phase={phase} data-compact={compact || undefined}
    role="group" aria-label={operation} data-plain-refresh={plainRefresh || undefined}>
    <span className="ui-feedback-text" role={typeof message === 'object' && message !== null ? undefined : announcement} aria-atomic="true">{message}</span>
    {detail && <>
      <IconButton variant="ghost" className="ui-feedback-trigger" popoverTarget={id}
        icon="info" label={operation + '详情'} />
      <div id={id} className="ui-feedback-detail" popover="auto" tabIndex={0}>{detail}</div>
    </>}
    {action && <ReceiptAction operation={action.ariaLabel ?? action.label} ref={action.ref}
      phase={action.pending ? 'pending' : 'idle'} label={action.label} disabled={action.disabled}
      icon={action.icon ?? 'refresh'} pendingLabel={action.label}
      onClick={action.onClick} />}
  </div>
}
