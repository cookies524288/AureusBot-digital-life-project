import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type SwitchProps = Omit<ComponentPropsWithRef<'input'>, 'type' | 'role'>

/** 以原生复选框保留键盘、受控值和表单提交行为。 */
export function Switch({ className, ...props }: SwitchProps) {
  return (
    <label className={uiClassName('ui-switch', className)}>
      <input {...props} type="checkbox" role="switch" />
      <span className="ui-switch-track" aria-hidden="true" />
    </label>
  )
}
