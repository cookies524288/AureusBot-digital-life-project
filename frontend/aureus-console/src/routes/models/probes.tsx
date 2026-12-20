import { Button } from '../../ui'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { apiData, jsonPost } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
import { NoticeCard } from '../../notices/NoticeCard'
import { sameModelsValue, type Model, type ModelKind, type Provider } from './models-data'

const capabilities: Record<string, string> = {
  text: '文本', vision: '视觉', tools: '工具调用', embedding: '文本嵌入', image_embedding: '图片嵌入', transcription: '语音转录', reranker: '重排序',
}
const reasoningLabels: Record<string, string> = {
  none: '关闭', default: '默认', minimal: '极简', low: '低', medium: '中', high: '高', xhigh: '极高',
}
const latencyLabels: Record<ModelKind, string> = {
  llm: '首字延迟', embedding: '向量响应耗时', image_embedding: '向量响应耗时', transcription: '转写响应耗时', reranker: '重排序响应耗时',
}
const MODEL_PROBE_SUCCESS_MS = 5_000
const MODEL_PROBE_FAILURE_MS = 8_000
type ProbeKind = 'provider' | 'model'
type Input = { messages?: { content: string | { type: string; text?: string }[] }[]; input?: unknown[];
  tools?: { function: { name: string } }[]; file?: string; reasoning_effort?: string; query?: string; documents?: string[]; top_n?: number }
type Check = { capability: string; input: Input; reply: string; sent: boolean; error?: string; latency_ms?: number }
export type ModelReport = { model: string; provider: string; kind: ModelKind; checks: Check[]; latency_ms?: number | null }
type Notice = { id: number; probe: ProbeKind; title: string; summary: string; failed: boolean; report?: ModelReport }

const checkLabel = (key: string) => capabilities[key] ?? '思考·' + (reasoningLabels[key.slice(10)] ?? key.slice(10))
type Run = { provider: Provider; model: Model; checks: Check[]; pending: string[]; paused: boolean; error?: string }
export function failedChecks(run: Pick<Run, 'checks'>) {
  return run.checks.filter(item => item.error || !item.sent).map(item => item.capability)
}

export function useModelProbes(allowed: boolean) {
  const [notices, setNotices] = useState<Notice[]>([])
  const [pending, setPending] = useState<string[]>([])
  const [runs, setRuns] = useState(new Map<string, Run>())
  const requests = useRef(new Map<string, AbortController>())
  const pauses = useRef(new Set<string>())
  const sequence = useRef(0)
  const dismiss = useCallback((id: number) => setNotices(current => current.filter(notice => notice.id !== id)), [])
  useEffect(() => {
    const running = requests.current
    if (!allowed) { setNotices([]); setPending([]); setRuns(new Map()) }
    return () => { for (const request of running.values()) request.abort(); running.clear() }
  }, [allowed])

  function progress(run: Run) {
    setRuns(current => new Map(current).set(run.model.name, run))
  }
  function pause(run: Run) {
    pauses.current.add(run.model.name)
    progress({ ...run, paused: true })
  }

  async function probe(provider: Provider, target?: { model: Model; plan: string[] }, resume?: Run) {
    const model = target?.model
    const kind = model ? 'model' : 'provider'
    const name = model?.name ?? provider.name
    const key = `${kind}:${name}`
    if (!allowed || requests.current.has(key)) return
    const request = new AbortController()
    requests.current.set(key, request)
    setPending([...requests.current.keys()])
    const id = ++sequence.current
    function publish(next: Omit<Notice, 'id' | 'probe'>) {
      if (request.signal.aborted) return
      setNotices(current => current.some(notice => notice.title === next.title && notice.summary === next.summary
        && notice.failed === next.failed) ? current : [...current, { id, probe: kind, ...next }])
    }
    let run: Run | undefined
    try {
      if (!model) {
        const reply = await runActiveRequest(() => apiData<{ latency_ms: number; status: number }>('/api/models/provider-test', {
          ...jsonPost({ provider: name, expected_provider: provider }), signal: request.signal,
        }))
        publish({ title: '地址可达', summary: `${name} · ${reply.latency_ms} ms · HTTP ${reply.status}，未验证密钥或推理能力。`, failed: false })
        return
      }
      const plan = target.plan
      pauses.current.delete(name)
      run = { model, provider, checks: resume?.checks ?? [], paused: false,
        pending: resume ? resume.pending.length ? resume.pending : failedChecks(resume) : plan }
      progress(run)
      while (run.pending.length && !request.signal.aborted) {
        const capability: string = run.pending[0]
        const result = await runActiveRequest(() => apiData<ModelReport>('/api/models/test', {
          ...jsonPost({ model: name, capability, expected_provider: provider, expected_model: model }), signal: request.signal,
        }))
        if (request.signal.aborted) return
        const check = result.checks[0]
        if (result.checks.length !== 1 || check.capability !== capability) throw new Error('测试回执与请求不符，已停止。')
        const checks: Check[] = [...run.checks.filter(item => item.capability !== capability), check]
        run = { ...run, checks, pending: run.pending.slice(1), paused: pauses.current.has(name) }
        progress(run)
        if (run.paused && run.pending.length) return
      }
      const checks = plan.flatMap(key => run!.checks.filter(item => item.capability === key))
      const report = { model: name, provider: provider.name, kind: model.kind, checks, latency_ms: checks[0]?.latency_ms }
      const passed = checks.length - failedChecks(run).length
      const failed = passed !== checks.length
      const delay = report.latency_ms == null ? '' : ` · ${latencyLabels[report.kind]} ${report.latency_ms} ms`
      publish({ title: failed ? `模型测试 ${passed}/${checks.length} 通过` : '模型测试通过',
        summary: `${name} · ${provider.name}${delay}`, failed, report })
    } catch (failure) {
      if (request.signal.aborted) return
      const error = failure instanceof Error ? failure.message : '请求失败。'
      if (run) progress({ ...run, paused: true, error })
      publish({ title: kind === 'provider' ? '地址测试失败' : '模型测试失败',
        summary: `${name} · ${error}`, failed: true })
    } finally {
      if (requests.current.get(key) === request) {
        requests.current.delete(key)
        setPending([...requests.current.keys()])
      }
    }
  }
  return { notices, dismiss, probe, pause, runs, isPending: (kind: ProbeKind, name: string) => pending.includes(`${kind}:${name}`) }
}

export function ProbePlan({ model, provider, probes, blocked, plan, expanded }: {
  model: Model; provider: Provider; plan: string[]; probes: ReturnType<typeof useModelProbes>; blocked: boolean; expanded: boolean
}) {
  const run = probes.runs.get(model.name)
  const active = probes.isPending('model', model.name)
  const current = run && sameModelsValue(model, run.model) && sameModelsValue(provider, run.provider)
  const failed = run ? failedChecks(run) : []
  return <div className="models-probe-plan">
    {expanded && <span>测试约 {plan.length} 次 · {plan.map(checkLabel).join('、')}</span>}
    {run && !current && <p>目标已变更，旧测试不能续跑。</p>}
    {run && current && <>
      <p role="status">{active ? run.paused ? '当前项结束后暂停' : '测试中' : run.pending.length ? '已暂停' : '已结束'} · 已发 {run.checks.filter(check => check.sent).length} · 未发 {run.checks.filter(check => !check.sent).length} · 失败 {failed.length} · 待测 {run.pending.length}</p>
      {!!run.checks.length && <details><summary>各项结果</summary>
        {run.checks.map(check => <p key={check.capability}>{checkLabel(check.capability)} · {check.sent ? '已发' : '未发'} · {check.error ?? '通过'}</p>)}
      </details>}
      {run.error && <p>未收到本项有效回执，请核对目标和用量。再次请求可能收费。</p>}
      {active && run.pending.length > 1 && <Button type="button" size="sm" disabled={run.paused} onClick={() => probes.pause(run)}>暂停后续测试</Button>}
      {!active && (!!run.pending.length || !!failed.length) && <Button type="button" size="sm" disabled={blocked}
        onClick={() => void probes.probe(provider, { model, plan }, run)}>{run.pending.length ? '继续测试' : '仅重试失败项'}（{run.pending.length || failed.length} 项）</Button>}
    </>}
  </div>
}

function inputLines(input: Input) {
  const lines: string[] = []
  for (const message of input.messages ?? []) {
    if (typeof message.content === 'string') lines.push(message.content)
    else for (const part of message.content) {
      if (part.type === 'text' && part.text) lines.push(part.text)
      if (part.type === 'image_url') lines.push('测试图片')
    }
  }
  for (const item of input.input ?? []) lines.push(typeof item === 'string' ? item : '测试图片')
  for (const tool of input.tools ?? []) lines.push(`可调用工具：${tool.function.name}`)
  if (input.query !== undefined) lines.push(`查询：${input.query}`)
  if (input.documents) lines.push(...input.documents.map((document, index) => `候选 ${index + 1}：${document}`))
  if (input.top_n !== undefined) lines.push(`结果条数：${input.top_n}`)
  if (input.file) lines.push(`测试音频：${input.file}`)
  if (input.reasoning_effort) lines.push(`思考等级：${reasoningLabels[input.reasoning_effort] ?? input.reasoning_effort}`)
  return lines.length ? lines : ['没有输入内容']
}

function replyText(check: Check) {
  if (!check.reply) return '未收到回复'
  if (check.capability === 'embedding' || check.capability === 'image_embedding') {
    try {
      const vector: unknown = JSON.parse(check.reply)
      if (Array.isArray(vector)) return `收到 ${vector.length} 维向量。`
    } catch { return check.reply }
  }
  return check.reply
}

function ProbeDetails({ report, onClose }: { report: ModelReport; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog closedby="any" className="ui-dialog models-editor" ref={dialog} aria-labelledby={title} onCancel={event => { event.preventDefault(); onClose() }}>
    <div className="ui-dialog-head">
      <h2 id={title}>能力测试详情 · {report.model} · {report.provider}</h2>
    </div>
    <div className="ui-dialog-body">
      {report.checks.map(check => <section className="ui-card models-card" key={check.capability}>
        <h3>{capabilities[check.capability] ?? check.capability.replace('reasoning/', '思考等级 · ')}</h3>
        <p>{check.error ?? `通过 · ${check.latency_ms ?? '—'} ms`}</p>
        <strong>{check.sent ? '发送内容' : '预定输入（未确认发出）'}</strong>
        <ul>{inputLines(check.input).map((line, index) => <li key={index}>{line}</li>)}</ul>
        <strong>收到的回复</strong><p>{replyText(check)}</p>
      </section>)}
    </div>
    <div className="ui-dialog-actions">
      <Button type="button" onClick={onClose}>关闭详情</Button>
    </div>
  </dialog>
}

function ProbeCard({ notice, dismiss, onDetails }: { notice: Notice; dismiss: (id: number) => void; onDetails: (value: ModelReport) => void }) {
  const { id, probe, title, summary, failed, report } = notice
  const durationMs = probe === 'model' ? (failed ? MODEL_PROBE_FAILURE_MS : MODEL_PROBE_SUCCESS_MS) : undefined
  return <NoticeCard title={report ? title : undefined} message={report ? summary : `${title} · ${summary}`}
    kind={failed ? 'error' : 'ok'} durationMs={durationMs} details={Boolean(report)}
    onDetails={report ? () => onDetails(report) : undefined} onDismiss={() => dismiss(id)} />
}

export function ProbeNotices({ notices, dismiss }: { notices: Notice[]; dismiss: (id: number) => void }) {
  const [details, setDetails] = useState<ModelReport>()
  const cards = notices.length > 0 ? <section className="models-probes" aria-live="polite" aria-label="测试结果">
    {notices.map(notice => <ProbeCard key={notice.id} notice={notice} dismiss={dismiss} onDetails={setDetails} />)}
  </section> : null
  return <>
    {typeof document === 'undefined' ? cards : createPortal(cards, document.body)}
    {details && <ProbeDetails report={details} onClose={() => setDetails(undefined)} />}
  </>
}
