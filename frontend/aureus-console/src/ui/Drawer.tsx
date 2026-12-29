import { ModalSurface, type DialogProps } from './Dialog'

export type DrawerProps = DialogProps

/** 共享对话框语义和焦点行为的侧边抽屉。 */
export function Drawer(props: DrawerProps) {
  return <ModalSurface {...props} surface="drawer" />
}
