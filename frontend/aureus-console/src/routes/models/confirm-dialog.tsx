import { ConfirmDialog, Facts, Stack, Text } from '../../ui'
import type { affectedRoutes } from './route-impact'

export function ModelConfirmDialog({ question, impact, onCancel, onConfirm }: {
  question: string
  impact: ReturnType<typeof affectedRoutes>
  onCancel: () => void
  onConfirm: () => void
}) {
  return (
    <ConfirmDialog
      open
      title="确认删除"
      message={<Stack>
        <Text>{question}</Text>
        {impact.length > 0 && <>
          <Text>将保留失效引用。删除后的本地路线如下。</Text>
          <Facts items={impact.map(route => ({ label: route.label, value: route.after }))} />
        </>}
      </Stack>}
      confirmLabel="是"
      cancelLabel="否"
      danger
      onCancel={onCancel}
      onConfirm={onConfirm}
    />
  )
}
