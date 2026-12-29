import type { ModelsEdit } from './models-data'

export interface EditorProps {
  busy: boolean; readback: boolean; error: string; onClose: () => void; onError: (error: string) => void
  onSave: (edit: ModelsEdit, success: string) => void; onReread: () => void
}
