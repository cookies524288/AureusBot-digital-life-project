import type { ReactNode } from 'react'

export interface EmptyStateProps {
  title: ReactNode
  description?: ReactNode
  action?: ReactNode
  icon?: ReactNode
  className?: string
}

/** 共用空状态卡片，替代各页内联空白提示。 */
export function EmptyState({ title, description, action, icon, className }: EmptyStateProps) {
  return (
    <div className={className ? `ui-empty ${className}` : 'ui-empty'}>
      {icon && <div className="ui-empty-icon" aria-hidden="true">{icon}</div>}
      <p className="ui-empty-title">{title}</p>
      {description && <p className="ui-empty-desc">{description}</p>}
      {action && <div className="ui-empty-action">{action}</div>}
    </div>
  )
}
