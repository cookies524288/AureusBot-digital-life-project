import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'

import { learningResourceKeys } from '../../../lib/query'
import { Badge, Button, IconButton, ButtonGroup, Card, CardHeading, Inline, NoticeSurface, Progress, Stack, Text } from '../../../ui'
import { learningError, readWorkbenchIds, workbenchIdsKey } from '../api'
import { useLearningSearchParams } from '../learning-search'
import { TextLearningView } from './text-learning-panel'
import { useTextLearning } from './use-text-learning'
import { modelsOptions } from '../../models/models-data'
import { learningKinds } from './text-learning-data'

const workbenchIdIntervalMs = 1000

export function WorkbenchIdStatus() {
  const client = useQueryClient()
  const wasRunning = useRef(false)
  const result = useQuery({
    queryKey: workbenchIdsKey,
    queryFn: ({ signal }) => readWorkbenchIds(signal),
    refetchInterval: query => query.state.data?.finished === false && !query.state.data.error && !query.state.error
      ? workbenchIdIntervalMs : false,
  })
  useEffect(() => {
    if (!result.data) return
    if (result.data.finished && wasRunning.current) {
      wasRunning.current = false
      for (const queryKey of Object.values(learningResourceKeys)) {
        void client.invalidateQueries({ queryKey })
      }
    } else if (!result.data.finished) wasRunning.current = true
  }, [client, result.data])

  const status = result.data
  const running = !!status && !status.error && !status.finished
  if (!running && !status?.error && !result.isError) return null
  return <Card aria-label="工作台 ID 整理状态"><Stack gap="sm">
    <Stack gap="xs">
      <CardHeading level={2} title="工作台 ID 整理" />
      <Text>统一迁入条目的编号，完成后自动刷新。</Text>
    </Stack>
    {result.isError && <NoticeSurface tone="danger"><Inline>{learningError(result.error)}
      <IconButton icon="refresh" label="重新读取整理状态" size="sm" onClick={() => void result.refetch()} /></Inline></NoticeSurface>}
    {status?.error && <NoticeSurface tone="danger">{status.error}</NoticeSurface>}
    {running && <>
      <Text role="status">正在整理工作台 ID（{status.done} / {status.total}）</Text>
      <Progress aria-label="工作台 ID 整理进度" value={status.done} max={Math.max(1, status.total)} />
    </>}
  </Stack></Card>
}

export default function LearningOverview() {
  const [params, update] = useLearningSearchParams()
  const expression = useTextLearning('expression')
  const jargon = useTextLearning('jargon')
  const models = useQuery({ ...modelsOptions, staleTime: 30_000 })
  const providers = new Set(models.data?.config.organs.summarizer?.models.map(name =>
    models.data?.config.models.find(item => item.name === name)?.provider).filter(name => name !== undefined))
  const kind = params.get('learningKind') === 'jargon' ? 'jargon' : 'expression'
  const active = kind === 'expression' ? expression : jargon
  const other = kind === 'expression' ? jargon : expression
  return <Stack>
    <Card><Stack>
      <Inline gap="sm" justify="between">
        <Stack gap="xs">
          <CardHeading level={2} title="文本学习" />
        </Stack>
        <ButtonGroup aria-label="学习类型">
          {Object.entries(learningKinds).map(([value, label]) => <Button key={value} size="sm"
            variant={kind === value ? 'primary' : 'default'} aria-pressed={kind === value}
            onClick={() => update(search => search.set('learningKind', value), true)}>{label}</Button>)}
        </ButtonGroup>
      </Inline>
      {other.task.chunks.length > 0 && <Inline>
        <Badge>{learningKinds[other.kind]}</Badge><Text role="status">已处理 {other.succeeded + other.failed.length} / {other.task.chunks.length} 段</Text>
          <Badge>{other.running ? other.paused ? '即将暂停' : '正在提取' : '已保留进度'}</Badge>
        {other.running && <IconButton icon="pause" label="当前段完成后暂停" disabled={other.paused} onClick={other.pause} />}
      </Inline>}
      <TextLearningView key={kind} learning={active} providers={models.isError ? [] : [...providers]} />
    </Stack></Card>
    <WorkbenchIdStatus />
  </Stack>
}
