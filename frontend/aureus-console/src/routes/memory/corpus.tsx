import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { learningResourceKeys } from '../../lib/query'
import { Button, Input } from '../../ui'
import {
  exportLanguage, importCorpus, inspectIntegrity, previewCorpus,
  type CorpusKind, type IntegrityReport, type LanguageCorpus, type LanguagePreview, type MaterialReport,
} from './corpus-data'
import { transferError } from './transfer-upload'

const corpusTitles = { expression: '表达方式', jargon: '黑话', emoji: '素材集' }

type Preview = { file: File; register: boolean; report: LanguagePreview | MaterialReport }
type ImportState = { phase: 'idle' | 'previewing' | 'writing'; message?: string }
  | { phase: 'approved'; preview: Preview }
  | { phase: 'error'; message: string }

function PreviewDetails({ preview }: { preview: Preview }) {
  const report = preview.report
  return 'members' in report ? <>
    <p>预计新增 {report.added} 张，登记 {report.registered} 张，跳过 {report.skipped} 张。</p>
    {preview.register && <p>容量不足 {report.capacity_blocked} 张，缺少描述 {report.missing_description} 张。</p>}
    <ul>{report.members.map(member => <li key={member.digest}>
      {member.description || '未填写描述'} · {member.bytes} 字节 · 许可：{member.source_license}
    </li>)}</ul>
  </> : <p>可导入保存 {report.can_save} 条，可参与召回 {report.can_recall} 条。</p>
}

function ImportDialog({ kind, close }: { kind: CorpusKind; close: () => void }) {
  const client = useQueryClient()
  const dialog = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const pending = useRef<AbortController>(null)
  const writing = useRef(false)
  const [file, setFile] = useState<File>()
  const [register, setRegister] = useState(false)
  const [imported, setImported] = useState(false)
  const [state, setState] = useState<ImportState>({ phase: 'idle' })

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => { pending.current?.abort(); element?.close() }
  }, [])

  function clearPreview() {
    pending.current?.abort()
    pending.current = null
    setState({ phase: 'idle' })
  }

  async function preview() {
    if (!file || writing.current || pending.current) return
    const request = new AbortController()
    pending.current = request
    setState({ phase: 'previewing', message: '正在预检…' })
    try {
      const report = await previewCorpus(kind, file, register, request.signal)
      if (pending.current === request && !request.signal.aborted) {
        setState({ phase: 'approved', preview: { file, register, report } })
      }
    } catch (error) {
      if (!request.signal.aborted) setState({ phase: 'error', message: `预检失败：${transferError(error)}` })
    } finally {
      if (pending.current === request) pending.current = null
    }
  }

  async function confirm() {
    if (writing.current || pending.current || state.phase !== 'approved') return
    const approved = state.preview
    if (approved.file !== input.current?.files?.[0] || approved.register !== register) return
    const request = new AbortController()
    pending.current = request
    writing.current = true
    setState({ phase: 'writing', message: '正在导入…' })
    try {
      const receipt = await importCorpus(kind, approved.file, approved.register, approved.report.digest, request.signal)
      if (!request.signal.aborted) {
        if (input.current) input.current.value = ''
        setFile(undefined)
        const message = 'registered' in receipt
          ? `导入完成：新增 ${receipt.added} 张，登记 ${receipt.registered} 张，跳过 ${receipt.skipped} 张。`
          : receipt.can_recall === null
            ? `导入完成：新增 ${receipt.added} 条，跳过 ${receipt.skipped} 条。复用资格暂时无法统计。`
            : `导入完成：新增 ${receipt.added} 条，跳过 ${receipt.skipped} 条，可参与召回 ${receipt.can_recall} 条。`
        setState({ phase: 'idle', message })
        setImported(true)
        void client.invalidateQueries({ queryKey: learningResourceKeys[kind] })
      }
    } catch (error) {
      if (!request.signal.aborted) setState({ phase: 'error', message: `无法确认是否已导入：${transferError(error)}` })
    } finally {
      pending.current = null
      writing.current = false
    }
  }

  const busy = state.phase === 'writing'
  return <dialog closedby={busy ? 'closerequest' : 'any'} ref={dialog} className="ui-dialog console-audit-dialog" aria-labelledby="corpus-import-title"
    onCancel={event => { event.preventDefault(); if (!writing.current) close() }}>
    <h3 id="corpus-import-title">导入{corpusTitles[kind]}</h3>
    <form onSubmit={event => { event.preventDefault(); void preview() }}>
      <div className="console-audit-actions">
        <label>选择 JSON 文件<Input ref={input} type="file" accept=".json,application/json" disabled={busy}
          onChange={event => { clearPreview(); setImported(false); setFile(event.currentTarget.files?.[0]) }} /></label>
        {kind === 'emoji' && <label><Input type="checkbox" checked={register} disabled={busy}
          onChange={event => { clearPreview(); setImported(false); setRegister(event.currentTarget.checked) }} />导入时同时登记满足条件的新素材</label>}
      </div>
      <div role="status">
        {state.phase === 'approved' && <><PreviewDetails preview={state.preview} /><p>预检通过，确认后才写入。</p></>}
        {state.phase !== 'approved' && state.phase !== 'error' && state.message && <p>{state.message}</p>}
      </div>
      {state.phase === 'error' && <p role="alert">{state.message}</p>}
      <div className="console-audit-actions">
        <Button type="submit" disabled={!file || busy || state.phase === 'previewing'}>预检</Button>
        <Button type="button" disabled={state.phase !== 'approved'} onClick={() => { void confirm() }}>确认导入</Button>
        <Button type="button" disabled={busy} onClick={() => { if (!writing.current) close() }}>{imported ? '关闭' : '取消'}</Button>
      </div>
    </form>
  </dialog>
}

export function CorpusMaintenance() {
  const [importKind, setImportKind] = useState<CorpusKind>()
  const [activity, setActivity] = useState('')
  const [error, setError] = useState('')
  const [integrity, setIntegrity] = useState<IntegrityReport>()
  const pending = useRef<AbortController>(null)
  useEffect(() => () => pending.current?.abort(), [])

  async function read(kind: LanguageCorpus | 'integrity') {
    if (pending.current) return
    const request = new AbortController()
    pending.current = request
    setActivity(kind)
    setError('')
    if (kind === 'integrity') setIntegrity(undefined)
    try {
      if (kind === 'integrity') {
        const report = await inspectIntegrity(request.signal)
        if (!request.signal.aborted) setIntegrity(report)
      } else {
        const file = await exportLanguage(kind, request.signal)
        if (request.signal.aborted) return
        const url = URL.createObjectURL(file)
        const link = document.createElement('a')
        link.href = url
        link.download = `aureus-${kind}.json`
        link.click()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (failure) {
      if (!request.signal.aborted) {
        setError(`${kind === 'integrity' ? '检查' : '导出'}失败：${transferError(failure)}`)
      }
    } finally {
      pending.current = null
      if (!request.signal.aborted) setActivity('')
    }
  }

  return <section className="ui-card console-audit console-corpus-card" aria-labelledby="corpus-maintenance-title">
    <h3 id="corpus-maintenance-title">学习语料</h3>
    <p>导入表达、黑话或表情素材前先预览。预览和取消不会写入；原件检查只在点击后运行。</p>
    <div className="console-audit-actions" role="group" aria-label="语言包">
      {(['expression', 'jargon'] as const).map(kind => <span className="console-audit-actions" key={kind}>
        <Button type="button" onClick={() => setImportKind(kind)}>导入{corpusTitles[kind]}</Button>
        <Button type="button" disabled={!!activity} onClick={() => { void read(kind) }}>导出{corpusTitles[kind]}</Button>
      </span>)}
    </div>
    <div className="console-audit-actions" role="group" aria-label="表情维护">
      <Button type="button" onClick={() => setImportKind('emoji')}>导入素材集</Button>
      <Button type="button" disabled={!!activity} onClick={() => { void read('integrity') }}>完整性预览</Button>
    </div>
    <div role="status">
      {activity === 'integrity' && <p>正在检查已登记的表情原件…</p>}
      {activity && activity !== 'integrity' && <p>正在导出…</p>}
      {integrity && <>
        <h3>表情原件完整性预览</h3>
        <p>检查 {integrity.checked} 条，原图不可用 {integrity.unavailable} 条。</p>
        <p>此预览不修改原件或登记。定期复查只维护发送候选。</p>
        {integrity.examples.length > 0 && <ul>{integrity.examples.map(example => <li key={example}>{example}</li>)}</ul>}
      </>}
    </div>
    {error && <p role="alert">{error}</p>}
    {importKind && <ImportDialog kind={importKind} close={() => setImportKind(undefined)} />}
  </section>
}
