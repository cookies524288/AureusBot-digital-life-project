import { isValidElement, type ComponentPropsWithRef, type ReactNode } from 'react'

import { Icon, ShellIcon, type IconProps } from './icons/Icon'
import { uiClassName } from './class-name'

export interface ButtonProps extends ComponentPropsWithRef<'button'> {
  variant?: 'default' | 'primary' | 'danger' | 'ghost'
  size?: 'sm' | 'md'
  iconOnly?: boolean
  fullWidth?: boolean
  loading?: boolean
  'data-motion-press'?: 'none' | 'flat' | 'tactile-3d'
  /** 已有独立命中层的复合控件保留自己的内容布局。 */
  framed?: boolean
}

const glyphs = new Intl.Segmenter()

function squareContent(children: ReactNode) {
  if (typeof children === 'string' || typeof children === 'number') {
    const text = String(children).trim()
    return glyphs.segment(text).containing(0)?.segment === text
  }
  return isValidElement(children) && (children.type === Icon || children.type === ShellIcon)
}

/** 统一操作按钮，纯图标按钮由调用者提供可读名称。 */
export function Button({
  variant = 'default', size = 'md', iconOnly = false, fullWidth, loading = false, framed, className, disabled, title, type = 'button', ...props
}: ButtonProps) {
  const layered = !framed && props['data-motion-press'] !== 'none' && props['data-motion-press'] !== 'flat'
  return (
    <button
      data-tooltip={title}
      aria-description={title !== props['aria-label'] ? title : undefined}
      {...props}
      type={type}
      data-square={!fullWidth && (iconOnly || squareContent(props.children)) || undefined}
      data-full-width={fullWidth || undefined}
      className={uiClassName('ui-btn', variant !== 'default' && `ui-btn-${variant}`,
        size === 'sm' && 'ui-btn-sm', iconOnly && 'ui-btn-icon', className)}
      aria-busy={loading || props['aria-busy']}
      disabled={disabled || loading}
    >
      {layered ? <span data-button-face="">{props.children}</span> : props.children}
    </button>
  )
}

export interface DecisionButtonProps extends Omit<ButtonProps, 'children' | 'iconOnly'> {
  choice: 'cancel' | 'confirm'
  label?: string
}

/** Use a short visible choice while preserving the operation name and contextual hint. */
export function DecisionButton({ choice, label, title, ...props }: DecisionButtonProps) {
  const caption = choice === 'cancel' ? '取消' : '确认'
  const name = label ?? props['aria-label'] ?? caption
  return <Button {...props} data-decision={choice} aria-label={name} title={title ?? name}>
    {caption}
  </Button>
}

export interface IconButtonProps extends Omit<ButtonProps, 'children' | 'iconOnly' | 'aria-label' | 'variant'> {
  icon: IconProps['name']
  label: string
  circular?: boolean
  variant?: ButtonProps['variant'] | 'toolbar'
}

export function IconButton({ icon, label, title = label, variant, circular = icon === 'refresh', ...props }: IconButtonProps) {
  return <Button data-toolbar={variant === 'toolbar' || undefined} data-circular={circular || undefined}
    variant={variant === 'toolbar' ? 'ghost' : variant} {...props} iconOnly title={title} aria-label={label}>
    <Icon name={icon} />
  </Button>
}

export interface DownloadButtonProps {
  icon?: IconProps['name']
  href: string
  label: string
  variant?: 'default' | 'primary'
}

/** Preserve native download semantics and keyboard access. */
export function DownloadButton({ href, label, icon = 'download', variant }: DownloadButtonProps) {
  return <a href={href} download aria-label={label} data-tooltip={label} data-square
    className={uiClassName('ui-btn', 'ui-btn-icon', variant === 'primary' && 'ui-btn-primary')}>
    <span data-button-face=""><Icon name={icon} /></span>
  </a>
}
