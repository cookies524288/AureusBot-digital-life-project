import { useNavigate, useRouter } from '@tanstack/react-router'
import { useEffect, useRef, useState } from 'react'

import { usePageQuery } from '../../lib/pagination'
import { useProtectedHeight } from '../../ui/MediaGrid'
import { ApiError } from '../../lib/api'
import { LoadingDots, Badge, Button, ButtonLabel, Card, Checkbox, Drawer, Facts, IconButton, Inline, MediaCanvas, MediaImage, Pager, Stack, Text } from '../../ui'
import { offerGraphQuery } from './graph-handoff'
import { ChangeReview, ObservationEditor, targetKinds, type ActionOwner } from './image-actions'
import {
  actionLabels, detailLimit, imageDetail, imageKey, indexLabels, kindLabels, sourceLabels, stateLabels, thumbnailUrl,
  type Change, type DetailRow, type Edit, type ImageItem, type ImageSection,
} from './image-memory-data'
import { GRAPH_MEMORY_PATH } from './paths'
import { profileTime } from './profile-data'

const actionIcons = { disable: 'pause', restore: 'undo', unlink: 'unlink', remove: 'trash' } as const

const sections = { occurrences: '出现记录', observations: '观察', links: '关联记忆', similar: '相似图片' }
const observationKinds: Record<string, string> = {
  model_description: '模型描述', user_statement: '用户陈述', correction: '人工更正', manual: '人工观察',
  self_action: '自己发送', catalogue: '表情目录', imported: '迁入观察',
}
const states: Record<string, string> = { ...stateLabels, superseded: '已被更正' }
const empty = { occurrences: '暂无出现记录', observations: '暂无观察，可在出现记录中添加。', links: '暂无关联记忆', similar: '没有找到相似图片' }

interface Cursor { ref: string; section: ImageSection; page: number; target?: string }
interface NumberedRow extends DetailRow { position: number }
interface Selection { revision: string; rows: NumberedRow[] }
type Operation = { edit: Edit; handle: string } | { change: Change; labels: string[] }

export function itemOrigin(row: Pick<ImageItem, 'conversation' | 'sender' | 'source'>) {
  return [sourceLabels[row.source], row.conversation || '未知会话', row.sender || '发送者未知']
}

export function itemTitle(item: ImageItem) {
  const kind = kindLabels[item.kind]
  return item.state === 'active' && item.text ? `【${kind}】${item.text}` : kind
}

export function ImagePreview({ item, full }: { full?: boolean; item: Pick<ImageItem, 'thumbnail'> }) {
  const [failed, setFailed] = useState<string | null>(null)
  const key = item.thumbnail
  if (!key || key === failed) return key ? '原图暂不可用' : '缺少原图'
  return full ? <MediaCanvas src={thumbnailUrl(key)} label="图片预览" onError={() => setFailed(key)} />
    : <MediaImage src={thumbnailUrl(key)} alt="图片预览" onError={() => setFailed(key)} />
}

function attribution(row: DetailRow) {
  return [...itemOrigin(row), row.observed_at ? profileTime(row.observed_at) : '时间未知'].join('\n')
}

export function RowContent({ row, section, linked }: {
  row: DetailRow; section: ImageSection; linked?: boolean
}) {
  const note = section === 'observations'
  const link = section === 'links'
  const kind = note ? observationKinds[row.kind] : link ? targetKinds[row.kind] : row.kind === 'sticker' ? '表情' : '图片'
  const current = row.state === 'active' && row.occurrence_state !== 'disabled' && !row.superseded_by
  const historic = !!row.superseded_by || row.state === 'superseded'
  return <>
    <Inline gap="xs">
      <Text>{kind || sections[section]}</Text>
      <Badge tone={current ? 'ok' : 'warn'}>{historic ? '历史版本' : states[row.state] || '不可用'}</Badge>
      {note && <Badge tone={row.confirmation === 'confirmed' ? 'ok' : 'warn'}>
        {row.confirmation === 'confirmed' ? '已确认' : '未经确认'}</Badge>}
      {row.occurrence_state === 'disabled' && row.state !== 'disabled' && <Badge tone="warn">所属记录已停用</Badge>}
    </Inline>
    <Facts items={[
      { label: '来源', value: sourceLabels[row.source] },
      { label: '会话', value: row.conversation || '未知会话' },
      { label: '发送者', value: row.sender || '发送者未知' },
      { label: '时间', value: row.observed_at ? profileTime(row.observed_at) : '时间未知' },
    ]} />
    {section === 'similar' && <>
      <ImagePreview item={row} full />
      {row.score !== null && <Text>画面相似度 {row.score.toFixed(3)}</Text>}
    </>}
    {(!link || linked) && row.text && <Text preserve>{row.text}</Text>}
    {link && linked && !row.text && <Text>当前资料没有可显示的正文。</Text>}
  </>
}

export function availableActions(target: Change['target'], rows: DetailRow[]): Change['action'][] {
  const group = target === 'asset_selection' || target === 'occurrence'
  if (!rows.length || (!group && rows.some(row => row.occurrence_state === 'disabled' || row.superseded_by))) return []
  const result: Change['action'][] = []
  if (rows.every(row => row.state === 'active' || (group && row.state === 'pending'))) {
    result.push('disable')
    if (target === 'link') result.push('unlink')
  }
  if (rows.every(row => row.state === 'disabled')) result.push('restore')
  if (group) result.push('remove')
  return result
}

export function ImageDetailDrawer({ initial, close, changed, checkingList }: {
  checkingList: boolean
  initial: string; close: () => void; changed: (message: string) => void
}) {
  const router = useRouter()
  const navigate = useNavigate()
  const [path, setPath] = useState<Cursor[]>([{ ref: initial, section: 'occurrences', page: 1 }])
  const [selection, setSelection] = useState<Selection>()
  const [operation, setOperation] = useState<Operation>()
  const head = useRef<HTMLDivElement>(null)
  const cursor = path[path.length - 1]
  const current = useRef<Cursor | null>(null)
  useEffect(() => {
    current.current = cursor
    return () => { current.current = null }
  }, [cursor])
  const { ref, section, page } = cursor
  const { query, page: shownPage } = usePageQuery({
    queryKey: [...imageKey, 'detail', ref, section, page],
    queryFn: ({ signal }) => imageDetail(ref, section, page, signal),
    gcTime: 0, staleTime: 0, retry: false, refetchOnWindowFocus: true,
  })
  const checking = checkingList || query.isFetching || query.isPlaceholderData
  const preview = useProtectedHeight(checking)
  const content = useProtectedHeight(checking)
  const error = query.error
  const data = error ? undefined : query.data
  const item = data?.item
  const pages = data && Math.max(1, Math.ceil(data.total / detailLimit))
  const chosen = selection && selection.revision === data?.revision ? selection.rows : []
  const revoked = error instanceof ApiError && [401, 403, 404].includes(error.status)
  function denied() {
    changed('图片记忆或操作权限已变化，请重新选择。')
  }
  useEffect(() => {
    if (revoked) denied()
    if (data && selection && selection.revision !== data.revision) setSelection(undefined)
    if (!query.isPlaceholderData && pages && page > pages) move(section, pages)
  }, [revoked, selection, data, pages, page, query.isPlaceholderData])
  function move(next: ImageSection, position = 1) {
    if (section !== next) setSelection(undefined)
    setPath([...path.slice(0, -1), { ref: item?.handle ?? ref, section: next, page: position }])
    head.current?.scrollIntoView({ block: 'start' })
  }
  function follow(next: Cursor[]) {
    setSelection(undefined)
    setPath(next)
    head.current?.focus()
    head.current?.scrollIntoView({ block: 'start' })
  }
  async function graph() {
    const fresh = await query.refetch()
    const row = fresh.data?.items[0]
    if (current.current !== cursor || fresh.error || !row || !row.text || row.state !== 'active' || row.handle !== cursor.target
      || row.occurrence_state === 'disabled') return
    const text = row.text
    const clear = offerGraphQuery(text.slice(0, 60), cancel => router.subscribe('onBeforeNavigate', event => {
      if (event.toLocation.pathname !== GRAPH_MEMORY_PATH) cancel()
    }))
    void navigate({ to: GRAPH_MEMORY_PATH }).catch(clear)
  }
  function buttons(target: Change['target'], rows: NumberedRow[], revision: string) {
    return availableActions(target, rows).map(action =>
      <IconButton icon={actionIcons[action]} label={`${actionLabels[action]}${target === 'asset_selection' ? '所选' : ''}`} key={action} size="sm" onClick={() => setOperation({
        change: { action, target, handles: rows.map(row => row.handle), expected_revision: revision },
        labels: rows.map(row => [`第 ${row.position} 条${sections[section]}`, attribution(row), row.text].filter(Boolean).join('\n')),
      })} />)
  }
  function edit(row: DetailRow, correction: boolean) {
    setOperation({ handle: row.handle, edit: {
      operation: correction ? 'correct' : 'add', occurrence: row.occurrence,
      observation: correction ? row.handle : undefined, text: correction ? row.text : '', expected_revision: row.revision,
    } })
  }
  const owner: ActionOwner = {
    close: () => setOperation(undefined), changed, denied, checking,
    reload: async () => {
      setSelection(undefined)
      await query.refetch({ throwOnError: true })
    },
  }
  const active = operation && data?.items.find(row => row.handle === ('edit' in operation ? operation.handle : operation.change.handles[0]))
  const checkable = item?.type === 'asset' && item.occurrences > 1 && section === 'occurrences'
  const target = section === 'observations' ? 'observation' : section === 'links' ? 'link' : 'occurrence'
  return <Drawer open title="图片记忆详情" onOpenChange={close}
    headerAction={<IconButton icon="close" autoFocus label="关闭图片记忆详情" onClick={close} />}>
    <Stack gap="sm">
      <Stack gap="xs" tabIndex={-1} ref={head}>
        {path.length > 1 && <IconButton icon="chevronLeft" label="返回上一级图片" size="sm" onClick={() => follow(path.slice(0, -1))} />}
        <Text>{cursor.target ? ' 关联记忆详情' : path.length > 1 ? ' 单次出现' : ' 图片与索引'}</Text>
      </Stack>
      {error && !revoked && <Inline role="alert">
        {error.message}<IconButton icon="refresh" label="重新读取详情" size="sm" onClick={() => void query.refetch()} />
      </Inline>}
      <Stack gap="xs" ref={preview} aria-busy={checking}>
        {checking ? <LoadingDots label="正在核对图片记录…" /> : item && <>
          <ImagePreview item={item} full />
          <Inline gap="xs">
            <Badge>{kindLabels[item.kind]}</Badge>
            <Badge>{item.available ? '有原图' : '缺少原图'}</Badge>
            <Badge>{indexLabels[item.index_status]}</Badge>
            <Badge>{stateLabels[item.state]}</Badge>
          </Inline>
          <Facts items={[
            { label: '出现', value: item.occurrences }, { label: '观察', value: item.observations },
            { label: '关联', value: item.links },
          ]} />
        </>}
      </Stack>
      <Inline gap="xs" role="group" aria-label="详情分区">
        {(Object.keys(sections) as ImageSection[]).map(key => <Button key={key} size="sm"
          variant={section === key ? 'primary' : 'default'} aria-pressed={section === key}
          onClick={() => move(key)}>{sections[key]}</Button>)}
      </Inline>
      <Stack gap="sm" ref={content} inert={checking}>
        {data && !checking && <>
          {checkable && <Inline gap="xs" justify="between" role="group" aria-label="所选出现记录">
            <Inline gap="xs">
              <Text role="status"><ButtonLabel reserve={['已选 100 / 100']}>已选 {chosen.length} / 100</ButtonLabel></Text>
              <Text>只处理手动勾选的记录</Text>
            </Inline>
            {!!chosen.length && <Inline gap="xs" wrap={false}>
              <IconButton icon="deselect" label="取消选择" size="sm" onClick={() => setSelection(undefined)} />
              {buttons('asset_selection', chosen, data.revision)}
            </Inline>}
          </Inline>}
          {!data.total && <Text role="status">{section === 'similar' && data.item.index_status !== 'ready'
            ? '暂无可用图片索引，无法查找相似图片。' : empty[section]}</Text>}
          {section === 'similar' && data.items.length > 0 && <Text>不能据此认定为同一张图。</Text>}
          {data.items.map((row, index) => {
            const position = (page - 1) * detailLimit + index + 1
            const checked = chosen.some(candidate => candidate.handle === row.handle)
            const canEdit = row.occurrence_state !== 'disabled' && !row.superseded_by
            return <Card key={row.handle}><Stack gap="sm">
              {checkable && <Checkbox label={`选择第 ${position} 次出现`} checked={checked} disabled={!checked && chosen.length >= 100}
                onCheckedChange={() => setSelection({ revision: data.revision, rows: checked
                  ? chosen.filter(value => value.handle !== row.handle) : [...chosen, { ...row, position }] })} />}
              <RowContent row={row} section={section} linked={!!cursor.target} />
              <Inline gap="xs" justify="end">
                {row.target && !cursor.target && <IconButton icon="eye" label="查看记忆正文" size="sm" onClick={() => follow([...path, {
                  ref: row.target!, section: 'links', page: 1, target: row.handle,
                }])} />}
                {cursor.target && row.text && row.state === 'active' && row.occurrence_state !== 'disabled' &&
                  <IconButton icon="graph" label="在图谱中查找" size="sm" onClick={() => void graph()} />}
                {row.occurrence !== ref && <IconButton icon={section === 'similar' ? 'image' : 'link'} label={section === 'similar' ? '查看相似图片' : '查看来源'} size="sm" onClick={() => follow([...path, {
                  ref: row.occurrence, section: 'occurrences', page: 1,
                }])} />}
                {canEdit && section === 'occurrences' && <IconButton icon="plus" label="添加观察" size="sm" onClick={() => edit(row, false)} />}
                {canEdit && section === 'observations' && row.state === 'active' &&
                  <IconButton icon="edit" label="更正观察" size="sm" onClick={() => edit(row, true)} />}
                {section !== 'similar' && buttons(target, [{ ...row, position }], row.revision)}
              </Inline>
            </Stack></Card>
          })}
        </>}
      </Stack>
      {pages && pages > 1 && <Pager disabled={checking} page={shownPage} totalPages={pages}
        jumpLabel="详情分页" onPageChange={next => move(section, next)} />}
    </Stack>
    {!error && operation && ('edit' in operation
      ? <ObservationEditor edit={operation.edit} row={active} owner={owner} />
      : <ChangeReview change={operation.change} labels={operation.labels} owner={owner}
        revision={operation.change.target === 'asset_selection' ? data?.revision : active?.revision} />)}
  </Drawer>
}
