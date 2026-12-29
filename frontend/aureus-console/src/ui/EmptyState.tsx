import type { AriaRole, ReactNode } from 'react'

import { uiClassName } from './class-name'

export interface EmptyStateProps {
  title: ReactNode
  description?: ReactNode
  action?: ReactNode
  icon?: ReactNode
  compact?: boolean
  role?: AriaRole
  className?: string
}

/** 共用空状态卡片，替代各页内联空白提示。 */
export function EmptyState({ title, description, action, icon, compact, role, className }: EmptyStateProps) {
  return (
    <div className={uiClassName('ui-empty', className)} data-compact={compact || undefined} role={role}>
      {icon && <div className="ui-empty-icon" aria-hidden="true">{icon}</div>}
      <p className="ui-empty-title">{title}</p>
      {description && <p className="ui-empty-desc">{description}</p>}
      {action && <div className="ui-empty-action">{action}</div>}
    </div>
  )
}
