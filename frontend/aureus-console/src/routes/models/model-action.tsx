import { IconButton } from '../../ui'
import type { ComponentPropsWithoutRef } from 'react'

const icons = { '测试能力': 'zap', '编辑': 'edit', '删除': 'trash' } as const

export function ModelAction({ model, action, ...props }: ComponentPropsWithoutRef<'button'> & { model: string; action: keyof typeof icons }) {
  const label = action === '测试能力' ? `测试模型 ${model}` : `${action}模型 ${model}`
  return <IconButton {...props} icon={icons[action]} variant={action === '删除' ? 'danger' : 'default'} title={action}
    label={label} className={`models-icon-action${action === '删除' ? ' models-icon-delete' : ''}`} />
}
