import { Input, type InputProps } from './Input'
import { uiClassName } from './class-name'
import { Icon } from './icons/Icon'

export type SearchFieldProps = Omit<InputProps, 'type'>

/** 使用原生搜索框并配上语义搜索图标。 */
export function SearchField({ className, ...props }: SearchFieldProps) {
  return (
    <span className={uiClassName('ui-search-field', className)}>
      <span className="ui-search-icon" aria-hidden="true"><Icon name="search" /></span>
      <Input placeholder=" " {...props} type="search" />
    </span>
  )
}
