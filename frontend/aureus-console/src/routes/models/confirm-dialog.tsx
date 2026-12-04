import { ConfirmDialog } from '../../ui/ConfirmDialog'

/** 模型库删除确认框，复用全局 ConfirmDialog 以获得一致的滚动与断行。 */
export function ModelConfirmDialog({ message, onCancel, onConfirm }: {
  message: string; onCancel: () => void; onConfirm: () => void
}) {
  return (
    <ConfirmDialog
      open
      title="确认删除"
      message={message}
      confirmLabel="是"
      cancelLabel="否"
      danger
      onCancel={onCancel}
      onConfirm={onConfirm}
    />
  )
}
