import { useQuery } from '@tanstack/react-query'
import { useId, useRef, useState } from 'react'

import { organLabel } from '../../lib/organ-labels'
import { LoadingDots, CardHeading, Dialog, EmptyState, Field, FixedToolbar, IconButton, RegionFeedback,
  Select, Stack, Text } from '../../ui'
import { SourceBlock } from '../../ui/editors'
import { denied, errorText, readPreview } from './prompt-data'

const roleLabels: Record<string, string> = {
  system: '系统提示',
  user: '用户输入',
  assistant: '助手回复',
  tool: '工具返回',
}

export function PromptPreview({ organ, close, nested = false }: {
  organ: string; close: () => void; nested?: boolean
}) {
  const body = useRef<HTMLDivElement>(null)
  const descriptionId = useId()
  const [selected, select] = useState('')
  const query = useQuery({ queryKey: ['prompts', 'preview', organ], staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => readPreview(organ, signal) })
  const scenes = denied(query.error) ? undefined : query.data?.scenes
  const scene = scenes?.find(item => item.id === selected) ?? scenes?.[0]
  return <Dialog open size="wide" title={`${organLabel(organ)}完整提示词`} nested={nested}
    aria-describedby={descriptionId} onOpenChange={close}
    headerAction={<IconButton icon="close" autoFocus label="关闭预览" onClick={close} />}>
    <FixedToolbar label="预览原文" bodyRef={body} toolbar={<Stack gap="sm">
      <Text id={descriptionId}>合成预览使用当前模板和示例输入，不调用模型。实际请求见「观察」。</Text>
      {scene && <Field label="运行场景"><Select aria-label="运行场景" value={scene.id}
        options={scenes?.map(item => ({ value: item.id, label: item.label }))}
        onChange={event => {
          select(event.target.value)
          if (body.current) body.current.scrollTop = 0
        }} /></Field>}
    </Stack>}>
      {query.isPending && <LoadingDots label="正在加载…" />}
      {query.error && <RegionFeedback phase="error" operation="预览" announcement="alert"
        message={errorText(query.error)} action={{ label: '重试预览', pending: query.isFetching,
          onClick: () => void query.refetch() }} />}
      {scene && <Stack>
        {scene.note && <Text role="status" preserve>{scene.note}</Text>}
        {scene.messages.map((message, index) => <Stack key={index} gap="sm">
          <CardHeading title={roleLabels[message.role] ?? message.role} />
          {typeof message.content === 'string' ? <SourceBlock>{message.content}</SourceBlock>
            : message.content.map((part, partIndex) => part.type === 'image'
              ? <Text key={partIndex}>{part.label}</Text> : <SourceBlock key={partIndex}>{part.text}</SourceBlock>)}
        </Stack>)}
      </Stack>}
      {scenes?.length === 0 && <EmptyState compact title="当前器官没有可预览的场景。" />}
    </FixedToolbar>
  </Dialog>
}
