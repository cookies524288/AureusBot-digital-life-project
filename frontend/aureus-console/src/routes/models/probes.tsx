import { IconButton, Card, Dialog, Facts, Stack, StageRow, Text } from '../../ui'
import { useCallback, useEffect, useRef, useState } from 'react'

import { apiData, jsonPost } from '../../lib/api'
import { runActiveRequest } from '../../lib/wait'
import type { NoticeCardProps } from '../../ui/NoticeCard'
import { ScopedNotices } from '../../notices/ToastHost'
import type { Model, ModelKind, Provider } from './models-data'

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

const checkLabel = (key: string) => capabilities[key] ?? '思考等级 ' + (reasoningLabels[key.slice(10)] ?? key.slice(10))

export function probeSummary(checks: Check[]) {
  const passed = checks.filter(check => check.sent && !check.error).length
  const failed = passed !== checks.length
  return { failed, title: failed ? `模型测试 ${passed}/${checks.length} 通过` : '模型测试通过' }
}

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

  async function probe(provider: Provider, target?: { model: Model; plan: string[] }) {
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
    try {
      if (!model) {
        const reply = await runActiveRequest(() => apiData<{ latency_ms: number; status: number }>('/api/models/provider-test', {
          ...jsonPost({ provider: name, expected_provider: provider }), signal: request.signal,
        }))
        publish({ title: '地址可达', summary: `${name}  ${reply.latency_ms} ms\nHTTP ${reply.status}  未验证密钥或推理能力`, failed: false })
        return
      }
      const checks: Check[] = []
      for (const capability of target.plan) {
        const result = await runActiveRequest(() => apiData<ModelReport>('/api/models/test', {
          ...jsonPost({ model: name, capability, expected_provider: provider, expected_model: model }), signal: request.signal,
        }))
        if (request.signal.aborted) return
        const check = result.checks[0]
        if (result.checks.length !== 1 || check.capability !== capability) throw new Error('测试回执与请求不符，已停止。')
        checks.push(check)
      }
      const report = { model: name, provider: provider.name, kind: model.kind, checks, latency_ms: checks[0]?.latency_ms }
      const delay = report.latency_ms == null ? '' : `\n${latencyLabels[report.kind]} ${report.latency_ms} ms`
      publish({ ...probeSummary(checks), summary: `${name}（${provider.name}）${delay}`, report })
    } catch (failure) {
      if (request.signal.aborted) return
      const error = failure instanceof Error ? failure.message : '请求失败。'
      const hint = model ? '\n未收到本项有效回执，请核对目标和用量。再次请求可能收费。' : ''
      publish({ title: kind === 'provider' ? '地址测试失败' : '模型测试失败',
        summary: `${name}\n${error}${hint}`, failed: true })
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
  return <Dialog open size="wide" title="能力测试详情" onOpenChange={onClose}
    actions={<IconButton icon="close" label="关闭详情" onClick={onClose} />}>
    <Stack>
      <Facts items={[{ label: '模型', value: report.model }, { label: '厂商', value: report.provider }]} />
      {report.checks.map(check => <Card key={check.capability}>
        <StageRow label={checkLabel(check.capability)} status={check.error ? '失败' : check.sent ? '通过' : '未发'}
          duration={check.latency_ms == null ? undefined : `${check.latency_ms} ms`}
          tone={check.error || !check.sent ? 'error' : 'success'} />
        {check.error && <Text preserve>{check.error}</Text>}
        <Facts items={[
          { label: check.sent ? '发送内容' : '预定输入（未确认发出）',
            value: <Text preserve>{inputLines(check.input).join('\n')}</Text> },
          { label: '收到的回复', value: <Text preserve>{replyText(check)}</Text> },
        ]} />
      </Card>)}
    </Stack>
  </Dialog>
}

function probeCard(notice: Notice, dismiss: (id: number) => void, onDetails: (value: ModelReport) => void): NoticeCardProps & { id: number } {
  const { id, probe, title, summary, failed, report } = notice
  const durationMs = probe === 'model' ? (failed ? MODEL_PROBE_FAILURE_MS : MODEL_PROBE_SUCCESS_MS) : undefined
  return { id, title, message: summary, kind: failed ? 'error' : 'ok', durationMs, details: Boolean(report),
    onDetails: report ? () => onDetails(report) : undefined, onDismiss: () => dismiss(id) }
}

export function ProbeNotices({ notices, dismiss }: { notices: Notice[]; dismiss: (id: number) => void }) {
  const [details, setDetails] = useState<ModelReport>()
  return <>
    <ScopedNotices label="测试结果" cards={notices.map(notice => probeCard(notice, dismiss, setDetails))} />
    {details && <ProbeDetails report={details} onClose={() => setDetails(undefined)} />}
  </>
}
