import { Button } from '../../ui'
import type { ComponentPropsWithoutRef } from 'react'

import { Icon } from '../../ui/icons/Icon'

const icons = { '测速': 'zap', '编辑': 'edit', '删除': 'trash' } as const

export function ModelAction({ model, action, ...props }: ComponentPropsWithoutRef<'button'> & { model: string; action: keyof typeof icons }) {
  const label = `${action}模型 ${model}`
  return <Button {...props} iconOnly variant={action === '删除' ? 'danger' : 'default'} title={action}
    aria-label={label} className={`models-icon-action${action === '删除' ? ' models-icon-delete' : ''}`}>
    <Icon name={icons[action]} />
  </Button>
}
