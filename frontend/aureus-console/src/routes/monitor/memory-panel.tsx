import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { Badge, Button, Disclosure, Inline } from '../../ui'
import { PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH } from '../memory/paths'
import { monitorKeys, permissionDenied, readMemory, type LiveMemory } from './monitor-data'

type ShortTerm = NonNullable<LiveMemory['short_term']>
type Member = ShortTerm['groups'][number]['members'][number]
const states = { empty: '尚未生成摘要', pending: '等待整理', ready: '已整理', stale: '等待重建', cleared: '已清空', error: '整理失败' }
const results: Record<string, string> = {
  observed: '已看到', confirmed: '已确认', unconfirmed: '未确认', failed: '失败', blocked: '受阻',
  answered: '已回应', expired: '已过期', intention: '仅有意向',
}
const kinds: Record<string, string> = {
  qzone_post: '空间帖子', qzone_comment: '空间评论', qzone_reply: '楼中楼回复', message: '对话', reply_delivered: '已发送回复',
  like: '点赞', unlike: '取消点赞', post: '发帖', comment: '评论', delete: '删除帖子', explore: '探索', initiative: '主动联系',
  agenda_added: '添加日程', agenda_done: '完成日程', agenda_dropped: '放弃日程', agenda_expired: '日程过期', agenda_cancelled: '取消日程',
}

function Time({ value }: { value: string }) {
  return <time dateTime={value}>{new Date(value).toLocaleString()}</time>
}

function Experience({ member }: { member: Member }) {
  return <article className="monitor-experience">
    <Inline>
      <strong>{member.attribution}</strong>
      <span>{kinds[member.kind] || '经历'} · {member.source_label || '本地'}</span>
      <Badge tone={member.status === 'failed' ? 'danger' : member.status === 'unconfirmed' ? 'warn' : 'neutral'}>
        {results[member.status] || '状态未知'}
      </Badge>
    </Inline>
    <p className="monitor-memory-body">{member.text}</p>
    <div className="monitor-memory-meta">
      {member.occurred_at && <span>{member.kind.startsWith('qzone_') ? '发布于' : '发生于'} <Time value={member.occurred_at} /></span>}
      <span>看到于 <Time value={member.observed_at} /></span>
      {member.reason && <span>入选原因 · {member.reason}</span>}
      {member.timeline_id ? <a href={'/timeline?record=' + member.timeline_id}>查看时间线原件</a> : <span>暂无可查看的时间线原件</span>}
    </div>
  </article>
}

function Activities({ items }: { items: LiveMemory['activities'] }) {
  return items.length > 0 && <Disclosure summary={'近期活动 · ' + items.length + ' 条'}>
    <p>意向和尝试不能证明行动成功。</p>
    {items.map((item, index) => <p className="monitor-memory-body" key={index}>
      <Time value={item.timestamp} /> · {item.kind === 'monologue' && <Badge>仅有意向</Badge>} {item.summary}
    </p>)}
  </Disclosure>
}

function Recent({ short }: { short: ShortTerm }) {
  return <section className="monitor-memory-layer">
    <Inline><h2>短期记忆 · 近期经历</h2><Badge tone="ok">当前可用</Badge><Time value={short.as_of} /></Inline>
    <p>当前可用 {short.visible_groups} / {short.capacity} 组，整理时保护最近 {short.retain} 组。共待整理 {short.pending_groups} 组，来自 {short.source_count} 条原件。</p>
    {!short.groups.length && <p>暂无近期经历。</p>}
    {short.groups.map(group => {
      const first = group.members[0]
      return <Disclosure key={group.key} className="monitor-memory-thread" summary={<>
        <Time value={first.observed_at} /> · {first.attribution} · {kinds[first.kind] || '经历'}
        {group.members.length > 1 && '等 ' + group.members.length + ' 条'} {group.protected && <Badge tone="accent">保护中</Badge>}
      </>}>
        {group.members.map((member, index) => <Experience member={member} key={index} />)}
      </Disclosure>
    })}
    <Activities items={short.activities} />
  </section>
}

export function MemoryLayers({ memory }: { memory: LiveMemory }) {
  const { short_term: short, mid_term: mid } = memory
  return <>
    {short ? <Recent short={short} /> : <section className="monitor-memory-layer">
      <h2>短期记忆 · 近期经历</h2>
      {memory.items.map(item => <p className="monitor-memory-body" key={item.source_kind + '-' + item.record_id}>{item.scope} · {item.content}</p>)}
      <Activities items={memory.activities} />
    </section>}
    <section className="monitor-memory-layer">
      <Inline><h2>中期记忆 · 滚动摘要</h2>{mid && <Badge tone={mid.state === 'error' ? 'danger' : 'neutral'}>{states[mid.state]}</Badge>}</Inline>
      {mid?.rolling_text && mid.updated_at && <p className="monitor-memory-meta">上次整理于 <Time value={mid.updated_at} /> · {mid.source_count} 条来源</p>}
      {(mid?.rolling_text ?? memory.summary) && <p className="monitor-memory-body">{mid?.rolling_text ?? memory.summary}</p>}
    </section>
    {mid?.reflection_text && <section className="monitor-memory-layer"><h2>自主反思</h2><p className="monitor-memory-body">{mid.reflection_text}</p></section>}
    <section className="monitor-memory-layer">
      <Inline><h2>长期记忆</h2><a href={TEXT_MEMORY_PATH}>经历、知识与事实</a><a href={PROFILE_MAINTENANCE_PATH}>人物与关系</a></Inline>
      {memory.index_available === false && <p>长期记忆索引当前不可用。</p>}
    </section>
  </>
}

export function MemoryPanel() {
  const [before, setBefore] = useState<string>()
  const [reset, setReset] = useState(false)
  const heading = useRef<HTMLParagraphElement>(null)
  const query = useQuery({
    queryKey: [...monitorKeys.pseudoCli, 'memory', before], queryFn: ({ signal }) => readMemory(signal, before),
    retry: false, gcTime: 0,
  })
  const conflict = query.error instanceof ApiError && query.error.status === 409
  function navigate(cursor?: string, stale = false) {
    setBefore(cursor)
    setReset(stale)
    heading.current?.focus()
  }
  useEffect(() => {
    if (before && conflict) navigate(undefined, true)
  }, [before, conflict])
  const memory = query.error ? undefined : query.data
  const older = memory?.short_term?.next_before
  return <div className="monitor-memory" aria-busy={query.isFetching}>
    <p ref={heading} tabIndex={-1}>当前可用的记忆可能与上方最近发出的请求不同。每页按入选顺序排列。</p>
    {reset && <p role="status">记忆已更新，已回到最新一页。</p>}
    {query.isPending && <p role="status">正在读取记忆…</p>}
    {query.error && !(conflict && before) && <div role="alert" className="console-page-error">
      {permissionDenied(query.error) ? '当前无权查看记忆。' : conflict ? '记忆已变化，请刷新。' : '记忆读取失败。'}
      <Button size="sm" disabled={query.isFetching} onClick={() => void query.refetch()}>重试</Button>
    </div>}
    {(older || before) && <Inline>
      {older && <Button size="sm" onClick={() => navigate(older)}>更早的经历</Button>}
      {before && <Button size="sm" onClick={() => navigate()}>返回最新</Button>}
    </Inline>}
    {memory && <MemoryLayers memory={memory} />}
  </div>
}
