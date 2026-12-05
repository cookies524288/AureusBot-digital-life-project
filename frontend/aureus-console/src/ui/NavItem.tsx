import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export interface NavItemProps extends ComponentPropsWithRef<'a'> {
  active?: boolean
}

/** 有当前页面语义的导航链接。 */
export function NavItem({ active, className, ...props }: NavItemProps) {
  return <a {...props} className={uiClassName('ui-nav-item', className)} aria-current={active ? 'page' : props['aria-current']} />
}
