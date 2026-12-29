import { useEffect, useRef, useState } from 'react'

import { typedPost, type EndpointBody, type EndpointResponse } from '../../lib/typed-api'
import { beginActiveRequest } from '../../lib/wait'
import { LoadingDots, IconButton, Disclosure, Field, Inline, Input, ScrollEdge, Textarea } from '../../ui'

type PreviewEndpoint = 'POST /api/resources/memory/recall-tuning/preview'
type Projection = EndpointResponse<PreviewEndpoint>
type Draft = { text: string; person: string; from_date: string; before_date: string }

const empty: Draft = { text: '', person: '', from_date: '', before_date: '' }
const reasons = {
  selected: '预计纳入', count_limit: '综合排名超出条数上限', character_limit: '剩余字数不足以放下完整条目', zero_weight: '所在分支权重为零',
  wrong_person: '归属不符或无法确认人物', time: '时间不符或缺少来源时间', disabled: '已停用召回',
  stale: '有效期或证据状态不满足当前检索条件', duplicate: '与已有事实的正文和原件重复',
}
const states = {
  ready: '按当前运行设置估算，实际请求还会受对话上下文和授权变化影响。',
  no_terms: '没有提取出有效话题，请补充具体名称或内容。',
  no_match: '当前授权和筛选范围内没有匹配的资料。',
  disabled: '本地话题联想未启用。请检查记忆索引、回复记忆检索、规划前自动召回和日常话题联想设置。',
}

export async function projectRecall(draft: Draft, signal: AbortSignal) {
  if (!draft.text.trim() || [...draft.text.trim()].length > 1000) throw new Error('请填写 1–1000 字的试验文本。')
  if (draft.from_date && draft.before_date && draft.from_date >= draft.before_date) throw new Error('起始日期必须早于截止日期。')
  const body: EndpointBody<PreviewEndpoint> = {
    text: draft.text.trim(), person: draft.person.trim() || undefined,
    from_date: draft.from_date || undefined, before_date: draft.before_date || undefined,
  }
  return typedPost('/api/resources/memory/recall-tuning/preview', body, { signal })
}

function total(count: number | null) {
  return count === null ? '未运行' : count + ' 条'
}

export function RecallProjection({ data }: { data: Projection }) {
  const { terms, coverage, branches, selected, rejected } = data
  return <section className="console-audit" aria-label="本地预览结果">
    <div className="console-audit-event">
      <strong>话题词：{terms.join('、') || '无'}</strong>
      <span>{states[data.state]}</span>
      <span>文本检索 {total(branches.text)} · 关系图 {total(branches.graph)} · 向量检索 {total(branches.vector)}</span>
      <span>预计纳入 {selected.length} / {data.count_limit} 条，占用 {data.projected_chars} / {data.character_limit} 字符。另有 {rejected.length} 条未纳入。</span>
      <small>未纳入原因仅涵盖本次检索及抽查到的可见记录。下方编号可与监控中的实发来源对照。</small>
      <small>分词索引 {coverage.revision} · {coverage.complete ? '重建完成' : '正在重建，短词可能漏检'}</small>
    </div>
    {(selected.length > 0 || rejected.length > 0) && <ScrollEdge>
      <div className="console-audit-list" role="region" tabIndex={0} aria-label="候选来源和取舍">
        {[...selected, ...rejected].map(row => <Inline key={row.id} className="console-audit-record" justify="between">
          <span><code>{row.id}</code> · {row.rank == null ? '未参与综合排名' : '综合第 ' + row.rank + ' 名'}</span>
          <small>{[row.text_rank && '文本第 ' + row.text_rank + ' 名', row.graph_rank && '关系图第 ' + row.graph_rank + ' 名'].filter(Boolean).join(' · ')}</small>
          <span>{reasons[row.reason]}</span>
        </Inline>)}
      </div>
    </ScrollEdge>}
  </section>
}

export function RecallPreview() {
  const [draft, setDraft] = useState(empty)
  const [data, setData] = useState<Projection>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const active = useRef<AbortController>(null)
  useEffect(() => () => active.current?.abort(), [])

  function edit(next: Partial<Draft>) {
    active.current?.abort()
    active.current = null
    setData(undefined)
    setError('')
    setPending(false)
    setDraft({ ...draft, ...next })
  }

  async function run() {
    if (active.current) return
    const request = new AbortController()
    active.current = request
    setPending(true)
    setError('')
    setData(undefined)
    const done = beginActiveRequest()
    request.signal.addEventListener('abort', done, { once: true })
    try {
      const result = await projectRecall(draft, request.signal)
      if (!request.signal.aborted) setData(result)
    } catch (reason) {
      if (!request.signal.aborted) setError(reason instanceof Error ? reason.message : '暂时无法预览本地召回。')
    } finally {
      done()
      if (active.current === request) { active.current = null; setPending(false) }
    }
  }

  return <Disclosure summary="本地联想预览" onToggle={event => { if (!event.currentTarget.open) edit(empty) }}>
    <form className="console-audit" onSubmit={event => { event.preventDefault(); void run() }}>
      <p>用一条来信估算当前可见资料的排名和占用。预览不会调用模型、发送消息或改变记忆。实际发出的来源请查看监控。</p>
      <Field label="试验文本（1–1000 字）"><Textarea rows={3} required maxLength={1000} value={draft.text}
        onChange={event => edit({ text: event.currentTarget.value })} /></Field>
      <Inline>
        <Field label="人物（可选）"><Input value={draft.person} maxLength={64} placeholder="唯一的完整称呼"
          onChange={event => edit({ person: event.currentTarget.value })} /></Field>
        <Field label="起始日期（含）"><Input type="date" value={draft.from_date}
          onChange={event => edit({ from_date: event.currentTarget.value })} /></Field>
        <Field label="截止日期（不含）"><Input type="date" value={draft.before_date}
          onChange={event => edit({ before_date: event.currentTarget.value })} /></Field>
      </Inline>
      <Inline>
        <IconButton icon="eye" label="预览本地召回" type="submit" disabled={pending || !draft.text.trim()} />
        <IconButton icon="reset" label="清空预览" type="button" onClick={() => edit(empty)} />
        <small>日期采用当前运行时区。</small>
      </Inline>
      {error && <p role="alert">{error}</p>}
      {pending ? <LoadingDots label="正在查询本地资料…" /> : data && <div role="status"><RecallProjection data={data} /></div>}
    </form>
  </Disclosure>
}
