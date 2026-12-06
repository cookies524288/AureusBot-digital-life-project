import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'

import { Button, Card, Field, Inline, NoticeSurface, Progress, Select, Stack } from '../../../ui'
import { learningError, readWorkbenchIds, workbenchIdsKey } from '../api'
import { useLearningSearchParams } from '../learning-search'
import { TextLearningPanel } from './text-learning-panel'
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
      for (const resource of ['emoji', 'expression', 'jargon']) {
        void client.invalidateQueries({ queryKey: ['learning', resource] })
      }
    } else if (!result.data.finished) wasRunning.current = true
  }, [client, result.data])

  const status = result.data
  return <Card aria-label="工作台 ID 整理状态"><Stack gap="sm">
    <h2>工作台 ID 整理</h2>
    {result.isPending && <p role="status">正在读取整理状态…</p>}
    {result.isError && <NoticeSurface tone="danger"><Inline>{learningError(result.error)}
      <Button size="sm" onClick={() => void result.refetch()}>重新读取整理状态</Button></Inline></NoticeSurface>}
    {status?.error && <NoticeSurface tone="danger">{status.error}</NoticeSurface>}
    {status && !status.error && <>
      <p role="status">{status.finished ? '工作台 ID 整理完成' : '正在整理工作台 ID'}（{status.done} / {status.total}）</p>
      {!status.finished && <Progress aria-label="工作台 ID 整理进度" value={status.done} max={Math.max(1, status.total)} />}
    </>}
  </Stack></Card>
}

export default function LearningOverview() {
  const [params, update] = useLearningSearchParams()
  const kind = params.get('learningKind') === 'jargon' ? 'jargon' : 'expression'
  return <Stack gap="section">
    <WorkbenchIdStatus />
    <Card><Stack>
      <h2>文本学习</h2>
      <Field label="学习类型"><Select value={kind} onChange={event => {
        const value = event.currentTarget.value
        update(search => search.set('learningKind', value), true)
      }}>
        {Object.entries(learningKinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </Select></Field>
      <div hidden={kind !== 'expression'}><TextLearningPanel kind="expression" /></div>
      <div hidden={kind !== 'jargon'}><TextLearningPanel kind="jargon" /></div>
    </Stack></Card>
  </Stack>
}
