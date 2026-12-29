import { createLink } from '@tanstack/react-router'
import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export interface NavItemProps extends ComponentPropsWithRef<'a'> {
  active?: boolean
}

/** 有当前页面语义的导航链接。 */
export function NavItem({ active, className, title, ...props }: NavItemProps) {
  return <a data-tooltip={title} aria-description={title !== props['aria-label'] ? title : undefined} {...props}
    className={uiClassName('ui-nav-item', className)} aria-current={active ? 'page' : props['aria-current']} />
}

export const Destination = createLink(NavItem)
