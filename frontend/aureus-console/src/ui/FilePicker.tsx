import type { ComponentPropsWithRef } from 'react'

import { uiClassName } from './class-name'

export type FilePickerProps = Omit<ComponentPropsWithRef<'input'>, 'type'>

/** 保留系统选文件、文件名显示及原生表单行为。 */
export function FilePicker({ className, ...props }: FilePickerProps) {
  return <input {...props} type="file" className={uiClassName('ui-file-picker', className)} />
}
