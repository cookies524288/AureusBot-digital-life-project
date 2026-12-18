import type { ComponentPropsWithRef } from 'react'

import { Icon, type IconProps } from './icons/Icon'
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

export interface IconButtonProps extends Omit<ButtonProps, 'children' | 'iconOnly' | 'aria-label'> {
  icon: IconProps['name']
  label: string
}

export function IconButton({ icon, label, title = label, ...props }: IconButtonProps) {
  return <Button {...props} iconOnly title={title} aria-label={label}>
    <Icon name={icon} />
  </Button>
}
