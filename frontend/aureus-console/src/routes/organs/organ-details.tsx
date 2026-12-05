import { Button } from '../../ui'
import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useEffect, useRef, type ReactNode } from 'react'

import { useBotPronoun } from '../../lib/auth'
import { organLabel } from '../../lib/organ-labels'
import { ShellIcon } from '../../shell-icons'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { configFields, configOptions } from '../config/config-data'
import { readIndex, readTools, type IndexItem } from './organ-data'

const indexLabels = { expression: '本地表达 · 持久索引', images: '收件图片 · 持久索引',
  emoji_cache: '表情描述 · 内存缓存', memory_rerank: '长期记忆 · 即时重排' }
const indexStates = { disabled: '功能未启用', no_model: '没有适用的已接管模型', unavailable: '暂时无法统计',
  on_demand: '按请求编码，不建立全库向量索引', empty: '没有适用候选', missing: '尚未建立', partial: '部分已建立', complete: '已建立' }
const cacheStates = { missing: '尚未缓存', partial: '部分已缓存', complete: '已缓存' }
const expression = 'language.recall_enabled'
const emoji = 'heartbeat.qq_emoji_visual_enabled'
const progressSegments = 12
export const organError = (error: unknown) => error instanceof Error ? error.message : '器官请求失败。'

export function HeartbeatFlow() {
  const pronoun = useBotPronoun()
  const stages = [
    [
      ['QQ 来信 → 平台收件箱', '已绑定用户、特别关心的人和被点名的来信可以优先唤醒心跳。空闲时，规划器从有权限的未读会话中选择；有未读私聊就先读一个，也可选择多个群。自主翻阅每次合计默认读取 35 条。', true],
      ['网页、终端来信 → 感知队列', '直接唤醒心跳。日程等内部事件另行检查，符合条件时也可启动其他任务。', true],
    ],
    [['心跳收下新来信', '识别来源并追加到时间线。收件箱按会话记录已读进度，优先唤醒时跳过的旧来信仍能翻阅。身份无法确认时只记录。', false]],
    [['检查本轮能否开始处理', `一次处理同一会话的一批来信。${pronoun}可以留在当前会话，直到主动退出或另一个会话有特别关心来信。开启防抖后，同会话来信默认在 4 秒内合并。`, false]],
    [
      ['按需判断', '满足触发条件时，请判断器官提供情绪建议。心跳可把产生的变化带入后续处理。', true],
      ['按会话规划', '每个精力档位都先规划，再按建议决定是否回复。开启防抖后使用流式规划，同会话的新消息可在首次规划中加入本轮，默认最多重开 4 次。', false],
    ],
    [
      ['沉默', '规划明确选择沉默时，心跳记录该决定并结束本轮；规划无法读取时也结束本轮。', true],
      ['生成回复并再审', '回复器按计划生成文稿。驳回理由只交回规划器一次。重审未决定回复、再次驳回或标记不完整时，本轮静默结束。', true],
    ],
    [['分段并发回原会话', '开启分条时，快速模型可建议切点，正文由回复器提供。权限允许时先记录分段；开启打字延迟后首段不用等待，后续按打字时间和随机延迟发送。等待期间仍可收信，每段发送前复查权限。', true]],
    [['结束本轮', '器官在后台工作，心跳在后续拍收回结果。回复、学习和整理按各自条件调用器官。', false]],
  ] as const
  return <details className="console-page-card organ-heartbeat">
    <summary>查看一轮来信处理流程</summary>
    <div className="organ-heartbeat-body">
      <h2 id="organ-heartbeat-flow">一轮来信处理</h2>
      <p className="console-page-muted">实线：进入本轮后 · 虚线：条件分支</p>
      <ol>{stages.map((branches, index) => <li key={index}>{branches.map(([name, detail, conditional]) =>
        <section key={name} data-conditional={conditional}><h3>{name}</h3><p>{detail}</p></section>)}</li>)}</ol>
    </div>
  </details>
}

function IndexProgressRow({ item }: { item: IndexItem }) {
  const label = indexLabels[item.kind] + (item.route === null ? '' : ` · 路线 ${item.route}`)
  const cache = item.kind === 'emoji_cache'
  const state = cache && Object.hasOwn(cacheStates, item.state) ? cacheStates[item.state as keyof typeof cacheStates] : indexStates[item.state]
  const countLabel = cache ? '已缓存 / 可缓存' : '已建立 / 可建立'
  const filled = item.eligible !== null && item.eligible > 0 && item.established !== null
    ? Math.floor(item.established / item.eligible * progressSegments) : 0
  const focus = item.kind === 'expression' ? expression : cache ? emoji : undefined
  const { data: settings } = useQuery({ ...configOptions, enabled: item.state === 'disabled' && Boolean(focus) })
  const fields = settings ? configFields(settings, true) : []
  const settingNames = (focus === expression ? [expression] : ['qq.enabled', 'heartbeat.qq_emoji_selection_enabled', emoji])
    .map(key => fields.find(field => field.key === key)?.title)
  const instruction = settingNames.every(Boolean)
    ? focus === expression ? `需「${settingNames[0]}」开启。` : `需「${settingNames[0]}」和「${settingNames[1]}」开启，且「${settingNames[2]}」保持关闭。`
    : ''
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
    <p className="console-page-muted">{state}{item.kind === 'memory_rerank' && item.state !== 'on_demand' && '；此用途不建立全库向量索引'}</p>
    {item.state === 'disabled' && focus && <p className="console-page-muted">配置嵌入模型后自动建立。{instruction}{' '}
      <Link to="/config" search={{ focus }}>去设置页查看</Link></p>}
  </section>
}

export function IndexProgress({ organ, revision }: { organ: string; revision: number }) {
  const query = useQuery({ queryKey: ['organs', 'index', organ, revision], staleTime: 0, gcTime: 0,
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
      <Button type="button" aria-label="关闭编辑" disabled={locked} autoFocus onClick={() => dialog.current?.close()}>
        <ShellIcon name="close" /></Button></header><div className="organ-editor-body">{children}</div></div>
  </dialog>
  return <dialog closedby={locked ? 'closerequest' : 'any'} ref={dialog} className={`ui-dialog organ-dialog ${className}`} aria-label={title}
    onCancel={event => { event.preventDefault(); if (!locked) onClose() }}>
    <header className="console-page-card-heading"><h2 ref={heading} tabIndex={-1}>{title}</h2>
      <Button type="button" onClick={onClose} disabled={locked}>关闭</Button></header>
    {children}
  </dialog>
}

export function PlannerTools({ organ, close }: { organ: string; close: () => void }) {
  const query = useQuery({ queryKey: ['organs', 'tools', organ], staleTime: 0, gcTime: 0,
    queryFn: ({ signal }) => readTools(organ, signal) })
  useInitialReadWait(query.isFetching, query.data !== undefined)
  return <OrganDialog title={`${organLabel(organ)} · 工具列表`} onClose={close}>
    {query.isPending && <p role="status">正在加载…</p>}
    {query.error && <p role="alert">{organError(query.error)}</p>}
    {!query.error && query.data && (query.data.tools.length ? <>
      <p>以下工具按当前运行配置列出。单轮规划会按会话范围限制工具和参数。</p>
      {query.data.tools.map(tool => <section className="organ-index-row" key={tool.name}>
        <h3>{tool.name}</h3><p>{tool.description}</p>
        <dl>{Object.entries(tool.parameters.properties ?? {}).map(([name, param]) => <div key={name}>
          <dt>{name}{tool.parameters.required?.includes(name) && '（必填）'}</dt><dd>{param.description}</dd></div>)}</dl>
      </section>)}
    </> : <p>当前规划器没有已启用的模型。</p>)}
  </OrganDialog>
}
