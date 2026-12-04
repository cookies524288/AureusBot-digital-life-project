import { useCallback, useEffect, useId, useRef, useState } from 'react'

import { apiData, jsonPost } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import { NoticeCard } from '../../notices/NoticeCard'
import type { ModelKind } from './models-data'

const capabilities: Record<string, string> = {
  text: '文本', vision: '视觉', tools: '工具调用', embedding: '文本嵌入', image_embedding: '图片嵌入', transcription: '语音转录', reranker: '重排序',
}
const reasoningLabels: Record<string, string> = {
  none: '关闭', default: '默认', minimal: '极简', low: '低', medium: '中', high: '高', xhigh: '极高',
}
const latencyLabels: Record<ModelKind, string> = {
  llm: '首字延迟', embedding: '向量响应耗时', image_embedding: '向量响应耗时', transcription: '转写响应耗时', reranker: '重排序响应耗时',
}
type ProbeKind = 'provider' | 'model'
type Input = { messages?: { content: string | { type: string; text?: string }[] }[]; input?: unknown[];
  tools?: { function: { name: string } }[]; file?: string; reasoning_effort?: string; query?: string; documents?: string[]; top_n?: number }
type Check = { capability: string; input: Input; reply: string; sent: boolean; error?: string; latency_ms?: number }
export type ModelReport = { model: string; provider: string; kind: ModelKind; checks: Check[]; latency_ms?: number | null }
type Notice = { id: number; title: string; summary: string; failed: boolean; report?: ModelReport }

export function useModelProbes(allowed: boolean) {
  const [notices, setNotices] = useState<Notice[]>([])
  const [pending, setPending] = useState<string[]>([])
  const requests = useRef(new Map<string, AbortController>())
  const sequence = useRef(0)
  const dismiss = useCallback((id: number) => setNotices(current => current.filter(notice => notice.id !== id)), [])
  useEffect(() => {
    const running = requests.current
    if (!allowed) { setNotices([]); setPending([]) }
    return () => { for (const request of running.values()) request.abort(); running.clear() }
  }, [allowed])

  async function probe(kind: ProbeKind, name: string) {
    const key = `${kind}:${name}`
    if (!allowed || requests.current.has(key)) return
    const request = new AbortController()
    requests.current.set(key, request)
    setPending([...requests.current.keys()])
    const id = ++sequence.current
    function publish(next: Omit<Notice, 'id'>) {
      if (request.signal.aborted) return
      setNotices(current => current.some(notice => notice.title === next.title && notice.summary === next.summary
        && notice.failed === next.failed) ? current : [...current, { id, ...next }])
    }
    try {
      if (kind === 'provider') {
        const reply = await runActiveRequest(() => apiData<{ latency_ms: number; status: number }>('/api/models/provider-test', {
          ...jsonPost({ provider: name }), signal: request.signal,
        }))
        publish({ title: '模型厂商网络测试', summary: `${name} · ${reply.latency_ms} ms`, failed: false })
      } else {
        const report = await runActiveRequest(() => apiData<ModelReport>('/api/models/test', {
          ...jsonPost({ model: name }), signal: request.signal,
        }))
        const passed = report.checks.filter(check => !check.error).length
        const failed = passed !== report.checks.length
        const delay = report.latency_ms == null ? '' : ` · ${latencyLabels[report.kind]} ${report.latency_ms} ms`
        publish({ title: failed ? `模型测试 ${passed}/${report.checks.length} 通过` : '模型测试通过',
          summary: `${report.model} · ${report.provider}${delay}`, failed, report })
      }
    } catch (failure) {
      publish({ title: kind === 'provider' ? '模型厂商网络测试失败' : '模型测试失败',
        summary: `${name} · ${failure instanceof Error ? failure.message : '请求失败。'}`, failed: true })
    } finally {
      if (requests.current.get(key) === request) {
        requests.current.delete(key)
        setPending([...requests.current.keys()])
      }
    }
  }
  return { notices, dismiss, probe, isPending: (kind: ProbeKind, name: string) => pending.includes(`${kind}:${name}`) }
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
      <h2 id={title}>测速详情 · {report.model} · {report.provider}</h2>
    </div>
    <div className="ui-dialog-body">
      {report.checks.map(check => <section className="models-card" key={check.capability}>
        <h3>{capabilities[check.capability] ?? check.capability.replace('reasoning/', '思考等级 · ')}</h3>
        <p>{check.error ?? `通过 · ${check.latency_ms ?? '—'} ms`}</p>
        <strong>{check.sent ? '发送内容' : '预定输入（未确认发出）'}</strong>
        <ul>{inputLines(check.input).map((line, index) => <li key={index}>{line}</li>)}</ul>
        <strong>收到的回复</strong><p>{replyText(check)}</p>
      </section>)}
    </div>
    <div className="ui-dialog-actions">
      <button type="button" className="ui-btn" onClick={onClose}>关闭详情</button>
    </div>
  </dialog>
}

function ProbeCard({ notice, dismiss, onDetails }: { notice: Notice; dismiss: (id: number) => void; onDetails: (value: ModelReport) => void }) {
  const { id, title, summary, failed, report } = notice
  // 付费模型测速报告持久保留，不走 NoticeCard 的自动关闭计时器，避免用户来不及看清或点开详情就销毁。
  if (report) {
    const kind = failed ? 'error' : 'ok'
    return (
      <div className={`notice-card ${kind}`} role={failed ? 'alert' : 'status'}>
        <div className="notice-copy">
          <strong>{title}</strong>
          <span>{summary}</span>
        </div>
        <div className="notice-actions">
          <button type="button" className="btn notice-info" aria-label="查看详情" onClick={() => onDetails(report)}>
            <span className="notice-sr-only">查看详情</span>
          </button>
          <button type="button" className="btn notice-close" aria-label="关闭提示" onClick={() => dismiss(id)}>
            <ShellIcon name="close" />
          </button>
        </div>
      </div>
    )
  }
  // 厂商网络测试无详情，沿用自动消失的通知卡。
  return <NoticeCard message={`${title} · ${summary}`}
    kind={failed ? 'error' : 'ok'} onDismiss={() => dismiss(id)} />
}

export function ProbeNotices({ notices, dismiss }: { notices: Notice[]; dismiss: (id: number) => void }) {
  const [details, setDetails] = useState<ModelReport>()
  return <>
    {notices.length > 0 && <section className="models-probes" role="status" aria-live="polite" aria-label="测试结果">
      {notices.map(notice => <ProbeCard key={notice.id} notice={notice} dismiss={dismiss} onDetails={setDetails} />)}
    </section>}
    {details && <ProbeDetails report={details} onClose={() => setDetails(undefined)} />}
  </>
}
