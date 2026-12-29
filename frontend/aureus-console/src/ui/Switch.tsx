import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type SwitchProps = Omit<ComponentPropsWithRef<'input'>, 'type' | 'role'>

/** 以原生复选框保留键盘、受控值和表单提交行为。 */
export function Switch({ className, title, ...props }: SwitchProps) {
  return (
    <label data-tooltip={title} className={uiClassName('ui-switch', className)}>
      <input aria-description={title} {...props} type="checkbox" role="switch" />
      <span className="ui-switch-track" aria-hidden="true" />
    </label>
  )
}
