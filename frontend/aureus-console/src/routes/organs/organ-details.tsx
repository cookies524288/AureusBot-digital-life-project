import { Button, IconButton } from '../../ui'
import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useEffect, useRef, type ReactNode } from 'react'

import { coverageKeys } from '../../lib/query'
import { organLabel } from '../../lib/organ-labels'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { configFields, configOptions } from '../config/config-data'
import { readIndex, readTools, type IndexItem, type PlannerTool } from './organ-data'

const indexLabels = { expression: '本地表达 · 持久索引', images: '收件图片 · 持久索引',
  emoji_content: '表情内容 · 持久索引', emoji_emotion: '表情情绪 · 持久索引', emoji_image: '表情图片 · 持久索引',
  emoji_sample: '表情选择 · 候选样本', knowledge: '长期记忆 · 知识索引', memory_semantic: '长期记忆 · 向量召回',
  memory_rerank: '长期记忆 · 即时重排' }
const indexStates = { disabled: '功能未启用', no_model: '没有适用的已接管模型', unavailable: '暂时无法统计',
  on_demand: '按需调用', empty: '没有适用候选', missing: '尚未建立', partial: '部分已建立', complete: '已建立' }
const expression = 'language.recall_enabled'
const progressSegments = 12
export const organError = (error: unknown) => error instanceof Error ? error.message : '器官请求失败。'

export { HeartbeatFlow } from './heartbeat-workflow'

export function IndexProgressRow({ item }: { item: IndexItem }) {
  const label = indexLabels[item.kind] + (item.route === null ? '' : ` · 路线 ${item.route}`)
  const sample = item.kind === 'emoji_sample'
  const state = indexStates[item.state]
  const countLabel = '已建立 / 可建立'
  const filled = item.eligible !== null && item.eligible > 0 && item.established !== null
    ? Math.floor(item.established / item.eligible * progressSegments) : 0
  const focus = item.kind === 'expression' ? expression : sample ? 'heartbeat.qq_emoji_selection_enabled' : undefined
  const { data: settings } = useQuery({ ...configOptions, enabled: item.state === 'disabled' && Boolean(focus) })
  const fields = settings ? configFields(settings, true) : []
  const title = fields.find(field => field.key === focus)?.title
  const instruction = title ? `需「${title}」开启。` : ''
  if (sample) return <section className="organ-index-row"><h4>{label}</h4>
    <p>可发送 {item.eligible} · {item.established === null ? '未启用表情选择' : `候选样本最多 ${item.established}`}</p>
    <p className="console-page-muted">候选上限不影响持久索引统计。视觉兜底可与向量排序同时使用。</p>
    {item.state === 'disabled' && focus && <p>{instruction} <Link to="/config" search={{ focus }}>去设置页查看</Link></p>}
  </section>
  return <section className="organ-index-row">
    <h4>{label}</h4>
    {item.eligible !== null && item.established !== null && <>
      {item.eligible > 0 && <div className="organ-index-track" role="progressbar" aria-label={label}
        aria-valuetext={`${countLabel}：${item.established} / ${item.eligible}`}
        aria-valuemin={0} aria-valuenow={item.established} aria-valuemax={item.eligible}>
        {Array.from({ length: progressSegments }, (_, index) => <span key={index} aria-hidden="true"
          data-filled={index < filled || undefined} />)}
      </div>}
      <p>{countLabel}：{item.established} / {item.eligible}</p>
    </>}
    <p className="console-page-muted">{state}{item.kind === 'memory_rerank' && item.state === 'on_demand' && '。语义查询返回多个候选时可调用重排模型。'}</p>
    {item.state === 'disabled' && focus && <p className="console-page-muted">配置嵌入模型后自动建立。{instruction}{' '}
      <Link to="/config" search={{ focus }}>去设置页查看</Link></p>}
  </section>
}

export function IndexProgress({ organ, revision }: { organ: string; revision: number }) {
  const query = useQuery({ queryKey: [...coverageKeys.organs, organ, revision], staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => readIndex(organ, signal) })
  useInitialReadWait(query.isFetching, query.data !== undefined)
  if (query.error) return <div role="alert">{organError(query.error)} <Button type="button" disabled={query.isFetching}
    onClick={() => void runActiveRequest(() => query.refetch())}>重读嵌入统计</Button></div>
  if (query.isFetching || !query.data) return <p role="status">正在读取嵌入统计…</p>
  return query.data.items.length ? query.data.items.map(item => <IndexProgressRow key={`${item.kind}:${item.route}`} item={item} />)
    : <p>没有嵌入统计。</p>
}

export function OrganDialog({ title, onClose, locked = false, className = '', drawer = false, children }: {
  title: string; onClose: () => void; locked?: boolean; className?: string; drawer?: boolean; children: ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { dialog.current?.showModal(); if (!drawer) heading.current?.focus() }, [drawer])
  if (drawer) return <dialog ref={dialog} className={`ui-drawer organ-dialog organ-editor-drawer ${className}`} aria-label={title}
    {...{ closedby: locked ? 'none' : 'any' }} onClose={onClose} onCancel={event => { if (locked) event.preventDefault() }}>
    <div className="organ-editor-shell"><header><h2>{title}</h2>
      <IconButton icon="close" label="关闭编辑" disabled={locked} autoFocus onClick={() => dialog.current?.close()} /></header><div className="organ-editor-body">{children}</div></div>
  </dialog>
  return <dialog closedby={locked ? 'closerequest' : 'any'} ref={dialog} className={`ui-dialog organ-dialog ${className}`} aria-label={title}
    onCancel={event => { event.preventDefault(); if (!locked) onClose() }}>
    <header className="console-page-card-heading"><h2 ref={heading} tabIndex={-1}>{title}</h2>
      <IconButton icon="close" label="关闭详情" onClick={onClose} disabled={locked} /></header>
    {children}
  </dialog>
}

const plannerGroupLabels = {
  lobby: '大厅态工具', in_conversation: '通用会话工具', qq_group: 'QQ 群聊专属工具',
  qq_private: 'QQ 私聊工具', subagent: 'Subagent 工具池',
}

function PlannerToolDetails({ tool }: { tool: PlannerTool }) {
  return <div className="organ-index-row">
    <h4>{tool.name}</h4><p>{tool.description}</p>
    {tool.name === 'chat_lookup' && <p>仅在已授权的 QQ 会话中可用，具体操作受原消息、发言者身份和写入权限限制。</p>}
    {tool.name === 'manage_session_notes' && <p>本轮有来信且已开启会话注意事项时可用。</p>}
    {tool.name === 'read_merged_forward' && <p>仅可打开已授权原件中的合并转发。</p>}
    <dl>{Object.entries(tool.parameters.properties ?? {}).map(([name, param]) => <div key={name}>
      <dt>{name}{tool.parameters.required?.includes(name) && '（必填）'}</dt><dd>{param.description}</dd></div>)}</dl>
  </div>
}

export function PlannerToolDirectory({ data }: { data: Awaited<ReturnType<typeof readTools>> }) {
  const groups = data.planner_tool_groups?.filter(group => group.tools.length) ?? []
  if (!groups.length && !data.tools.length) return <p>当前规划器没有已启用的模型。</p>
  return <>
    <p>以下工具按当前运行配置列出。单轮规划会按会话范围限制工具和参数。子代理工具池中的操作可由规划器委派。</p>
    {groups.length ? groups.map(group => <section key={group.mode} aria-label={plannerGroupLabels[group.mode]}>
      <h3>{plannerGroupLabels[group.mode]}</h3>
      {group.tools.map(tool => <PlannerToolDetails key={tool.name} tool={tool} />)}
    </section>) : data.tools.map(tool => <PlannerToolDetails key={tool.name} tool={tool} />)}
  </>
}

export function PlannerTools({ organ, close }: { organ: string; close: () => void }) {
  const query = useQuery({ queryKey: ['organs', 'tools', organ], staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => readTools(organ, signal) })
  useInitialReadWait(query.isFetching, query.data !== undefined)
  return <OrganDialog title={`${organLabel(organ)} · 工具列表`} onClose={close}>
    {query.isPending && <p role="status">正在加载…</p>}
    {query.error && <p role="alert">{organError(query.error)}</p>}
    {!query.error && query.data && <PlannerToolDirectory data={query.data} />}
  </OrganDialog>
}
