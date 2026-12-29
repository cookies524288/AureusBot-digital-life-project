import type { ReactNode, Ref } from 'react'

export interface PageHeaderProps {
  title: ReactNode
  subtitle?: ReactNode
  actions?: ReactNode
  headingId?: string
  headingRef?: Ref<HTMLHeadingElement>
  className?: string
}

/** 统一缝线页头，确保各页 h1 使用 24px 标题档位并对齐右侧操作区。 */
export function PageHeader({ title, subtitle, actions, headingId, headingRef, className }: PageHeaderProps) {
  return (
    <header className={className ? `ui-page-header ${className}` : 'ui-page-header'}>
      <div className="ui-page-header-main">
        <h1 id={headingId} ref={headingRef} tabIndex={headingRef ? -1 : undefined}>{title}</h1>
        {subtitle && <p className="ui-page-header-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="ui-page-header-actions">{actions}</div>}
    </header>
  )
}
