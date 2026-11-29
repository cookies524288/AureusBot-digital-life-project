import type { ComponentPropsWithoutRef } from 'react'

const icons = {
  '测速': 'M9 1h3v2h-1v2h-1v2h4v2h-2v2h-2v2H8v2H5v-2h1v-2h1V9H2V7h2V5h2V3h3z',
  '编辑': 'M11 1h2v1h1v1h1v2h-1v1h-1v1h-1v1h-1v1h-1v1H9v1H8v1H7v1H6v1H3v1H1v-2h1v-3h1V9h1V8h1V7h1V6h1V5h1V4h1V3h1V2h1zm0 3h-1v1h1v1h1V5h1V4h-1V3h-1zM5 10H4v2h2v-1H5z',
  '删除': 'M6 1h4v2h5v2H1V3h5zM3 6h2v6h1v1h4v-1h1V6h2v7h-1v1h-1v1H5v-1H4v-1H3zm3 0h1v5H6zm3 0h1v5H9z',
} as const

export function ModelAction({ model, action, ...props }: ComponentPropsWithoutRef<'button'> & { model: string; action: keyof typeof icons }) {
  const label = `${action}模型 ${model}`
  return <button {...props} type="button" title={action} aria-label={label} className={`models-icon-action${action === '删除' ? ' models-icon-delete' : ''}`}>
    <svg aria-hidden="true" viewBox="0 0 16 16" width="16" height="16" fill="currentColor"><path d={icons[action]} /></svg>
  </button>
}
