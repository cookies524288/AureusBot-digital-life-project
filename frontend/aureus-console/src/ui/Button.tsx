import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export interface ButtonProps extends ComponentPropsWithRef<'button'> {
  variant?: 'default' | 'primary' | 'danger' | 'ghost'
  size?: 'sm' | 'md'
  iconOnly?: boolean
  loading?: boolean
}

/** 统一操作按钮，纯图标按钮由调用者提供可读名称。 */
export function Button({
  variant = 'default', size = 'md', iconOnly = false, loading = false, className, disabled, type = 'button', ...props
}: ButtonProps) {
  return (
    <button
      {...props}
      type={type}
      className={uiClassName('ui-btn', variant !== 'default' && `ui-btn-${variant}`,
        size === 'sm' && 'ui-btn-sm', iconOnly && 'ui-btn-icon', className)}
      aria-busy={loading || props['aria-busy']}
      disabled={disabled || loading}
    />
  )
}
