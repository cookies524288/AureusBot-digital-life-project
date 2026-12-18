import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'

import { learningResourceKeys } from '../../../lib/query'
import { Button, ButtonGroup, Card, Inline, NoticeSurface, Progress, Stack } from '../../../ui'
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
      for (const queryKey of Object.values(learningResourceKeys)) {
        void client.invalidateQueries({ queryKey })
      }
    } else if (!result.data.finished) wasRunning.current = true
  }, [client, result.data])

  const status = result.data
  const running = !!status && !status.error && !status.finished
  if (status?.finished && !status.error && !result.isError) {
    return <p className="learning-workbench-ready" role="status">工作台 ID 整理完成（{status.done} / {status.total}）</p>
  }
  return <Card aria-label="工作台 ID 整理状态"><Stack gap="sm">
    <div className="learning-section-head">
      <h2>工作台 ID 整理</h2>
      <p>把迁入的表情包、表达方式和黑话统一成工作台编号，完成后各子页会自动刷新。</p>
    </div>
    {result.isPending && <p role="status">正在读取整理状态…</p>}
    {result.isError && <NoticeSurface tone="danger"><Inline>{learningError(result.error)}
      <Button size="sm" onClick={() => void result.refetch()}>重新读取整理状态</Button></Inline></NoticeSurface>}
    {status?.error && <NoticeSurface tone="danger">{status.error}</NoticeSurface>}
    {status && !status.error && <>
      <p role="status">{status.finished ? '工作台 ID 整理完成' : '正在整理工作台 ID'}（{status.done} / {status.total}）</p>
      {running && <Progress aria-label="工作台 ID 整理进度" value={status.done} max={Math.max(1, status.total)} />}
    </>}
  </Stack></Card>
}

export default function LearningOverview() {
  const [params, update] = useLearningSearchParams()
  const kind = params.get('learningKind') === 'jargon' ? 'jargon' : 'expression'
  return <Stack>
    <Card><Stack>
      <Inline gap="sm" justify="between" className="learning-toolbar">
        <div className="learning-section-head">
          <h2>文本学习</h2>
          <p>粘贴聊天记录或文章，提取出可用的表达方式或黑话，确认后导入学习工作台。</p>
        </div>
        <ButtonGroup aria-label="学习类型">
          {Object.entries(learningKinds).map(([value, label]) => <Button key={value} size="sm"
            variant={kind === value ? 'primary' : 'default'} aria-pressed={kind === value}
            onClick={() => update(search => search.set('learningKind', value), true)}>{label}</Button>)}
        </ButtonGroup>
      </Inline>
      <div hidden={kind !== 'expression'}><TextLearningPanel kind="expression" /></div>
      <div hidden={kind !== 'jargon'}><TextLearningPanel kind="jargon" /></div>
    </Stack></Card>
    <WorkbenchIdStatus />
  </Stack>
}
