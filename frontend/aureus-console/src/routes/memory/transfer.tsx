import { Link } from '@tanstack/react-router'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { queryClient, queryKeys } from '../../lib/query'
import { beginActiveRequest } from '../../lib/wait'
import {
  archivePath, bundleDownloadPath, bundleLabels, exportBundle, importArchive, importBundle,
  labelsForCounts, listBundleInstallations, listBundleSources, previewArchive, previewBundle,
  previewBundleExport, setBundleInstalled, transferCategoryLabels,
  type BundleExportPreview, type BundleExportSelection, type BundleInstallation,
} from './transfer-data'
import { transferError, useTransferUpload } from './transfer-upload'
import '../console-pages.css'
import './home.css'
import './transfer.css'

const levelNames = { knowledge: '知识包', full: '完整包' }
const installationKey = ['memory', 'bundle-installations'] as const
const sourcesKey = ['memory', 'bundle-sources'] as const

function Counts({ counts, labels = bundleLabels }: { counts: Record<string, number>; labels?: Record<string, string> }) {
  const entries = labelsForCounts(counts, labels)
  return entries.length > 0 && <p>{entries.join(' · ')}</p>
}

function invalidateMemory(bundle: boolean, signal: AbortSignal) {
  if (signal.aborted) return
  void queryClient.invalidateQueries({ queryKey: queryKeys.textMemory, refetchType: 'none' })
  void queryClient.invalidateQueries({ queryKey: queryKeys.memoryFlow, refetchType: 'none' })
  if (bundle) {
    for (const queryKey of [queryKeys.profiles, queryKeys.pictures, sourcesKey]) {
      void queryClient.invalidateQueries({ queryKey, refetchType: 'none' })
    }
  }
}

function ArchiveControls() {
  const { input, state, choose, cancel, confirm } = useTransferUpload(previewArchive, '正在检视记忆包…',
    () => '检视通过，请确认是否追加导入。', '已取消，未导入。')
  const writing = state.phase === 'writing'
  return <div className="console-transfer-controls">
    <label className="stack">选择记忆包<input ref={input} type="file" accept=".jsonl,application/x-ndjson" disabled={writing}
      onChange={event => { void choose(event.currentTarget.files?.[0]) }} /></label>
    <div className="console-transfer-summary" aria-live="polite">
      {state.phase === 'approved' && <div className="console-transfer-report">
        <p>文字包共 {state.report.total} 条。</p>
        <Counts counts={state.report.counts} labels={transferCategoryLabels} />
        <p>这是包内数量，不是预计新增数量。确认后才检查与本地记录是否相同或冲突。</p>
      </div>}
    </div>
    <div className="console-transfer-actions">
      <button type="button" className="transfer-confirm" disabled={state.phase !== 'approved'} onClick={() => { void confirm(async (file, signal) => {
        const result = await importArchive(file, signal)
        invalidateMemory(false, signal)
        return `新增 ${result.added} 条，跳过相同记录 ${result.skipped} 条。`
      }, '导入中…') }}>确认追加导入</button>
      <button type="button" disabled={writing || !input.current?.files?.length} onClick={cancel}>取消</button>
    </div>
    <p role="status">{'status' in state ? state.status : ''}</p>
    {state.phase === 'error' && <p role="alert">{state.error}</p>}
  </div>
}

function BundleImportCard() {
  const [pages, setPages] = useState([0])
  const [change, setChange] = useState<{ id: string; status?: string; error?: string; busy: boolean }>()
  const mutation = useRef<AbortController>(null)
  const result = useQuery({ queryKey: [...installationKey, pages], queryFn: async ({ signal }) => {
    const rows: BundleInstallation[] = []
    let next: number | null = 0
    for (const offset of pages) {
      if (next !== offset) break
      const page = await listBundleInstallations(offset, signal)
      rows.push(...page.items)
      next = page.next_offset
    }
    return { rows, next }
  } })
  const upload = useTransferUpload(previewBundle, '正在预检 MaiBot 记忆包…', report => report.status === 'new'
    ? '预检通过，请选择安装方式。' : report.status === 'installed' ? '此包已安装。' : '此包已卸载，可从安装记录恢复。',
  '已取消，未安装。')
  const { state, input } = upload
  const report = state.phase === 'approved' ? state.report : undefined
  const writing = state.phase === 'writing'
  const denied = result.error instanceof ApiError && [401, 403].includes(result.error.status)

  useEffect(() => () => { mutation.current?.abort() }, [])

  function refresh() {
    if (pages.length > 1) setPages([0])
    void queryClient.invalidateQueries({ queryKey: installationKey })
  }

  async function install(mode: 'merge' | 'restore') {
    await upload.confirm(async (file, signal) => {
      const installed = await importBundle(file, mode, signal)
      if (!signal.aborted) { invalidateMemory(true, signal); refresh() }
      return installed.already_installed ? '此包已经安装。' : `安装成功，新增 ${installed.added} 条原件及关联。`
    }, '正在安装…', current => current.status === 'new' && (mode === 'merge' || !current.restore_blocked))
  }

  async function update(item: BundleInstallation) {
    if (mutation.current || writing || !window.confirm(item.installed ? '卸载只停用该包独占资料，原件保留。继续？' : '恢复此包？')) return
    const request = new AbortController()
    mutation.current = request
    setChange({ id: item.installation_id, busy: true, status: '正在更新安装记录…' })
    const finish = beginActiveRequest('save')
    request.signal.addEventListener('abort', finish, { once: true })
    try {
      await setBundleInstalled(item.installation_id, item.installed ? 'uninstall' : 'restore', request.signal)
      if (request.signal.aborted) return
      setChange({ id: item.installation_id, busy: false, status: item.installed ? '卸载完成。' : '恢复完成。' })
      invalidateMemory(true, request.signal)
      refresh()
    } catch (error) {
      if (!request.signal.aborted) setChange({ id: item.installation_id, busy: false, error: transferError(error) })
    } finally { finish(); mutation.current = null }
  }

  return <>
    <label className="stack">选择 MaiBot 记忆包<input ref={input} type="file" accept=".amembundle" disabled={writing}
      onChange={event => { void upload.choose(event.currentTarget.files?.[0]) }} /></label>
    <div className="console-transfer-summary" aria-live="polite">
      {report && <div className="console-transfer-report">
        <p>{report.name} · {levelNames[report.content_level]}</p>
        <Counts counts={report.counts} />
        {report.components.map((item, index) => <p key={`${index}:${item.name}`}>
          {item.status === 'skip' ? '跳过' : '将安装'} {item.name}{item.reason ? `：${item.reason}` : ''}
        </p>)}
        <p>{report.restore_blocked || '当前可以恢复到空记忆库，提交时会再次检查。'}</p>
      </div>}
    </div>
    {state.phase !== 'idle' && <div className="console-transfer-actions">
      {report?.status === 'new' && <>
        <button type="button" disabled={change?.busy} onClick={() => { void install('merge') }}>确认合并</button>
        {!report.restore_blocked && <button type="button" disabled={change?.busy} onClick={() => { void install('restore') }}>确认空库恢复</button>}
      </>}
      <button type="button" disabled={writing || !input.current?.files?.length} onClick={upload.cancel}>取消</button>
    </div>}
    <p role="status">{'status' in state ? state.status : ''}</p>
    {state.phase === 'error' && <p role="alert">{state.error}</p>}
    <h4>安装记录</h4>
    <button type="button" disabled={result.isFetching} onClick={refresh}>刷新安装记录</button>
    {result.error && <p role="alert">{result.error.message}</p>}
    {change?.status && <p role="status">{change.status}</p>}
    {change?.error && <p role="alert">{change.error}</p>}
    {!denied && result.data?.rows.length === 0 && <p role="status">没有安装记录。导入或生成一个记忆包后会显示在这里。</p>}
    <div className="console-transfer-list">
      {!denied && result.data?.rows.map(item => <article className="console-transfer-installation" key={item.installation_id}>
        <span>{item.name} · {levelNames[item.content_level]} · {item.installed ? '已安装' : '已卸载'}</span>
        <button type="button" disabled={writing || change?.busy} onClick={() => { void update(item) }}>{item.installed ? '卸载' : '恢复'}</button>
        <a href={bundleDownloadPath(item.installation_id)} download>下载原包</a>
      </article>)}
    </div>
    {!denied && result.data?.next != null && <button type="button" disabled={result.isFetching} onClick={() =>
      setPages(current => [...current, result.data!.next!])}>加载更多</button>}
  </>
}

function BundleExportCard() {
  const sources = useQuery({ queryKey: sourcesKey, queryFn: ({ signal }) => listBundleSources(signal) })
  const [selection, setSelection] = useState<BundleExportSelection>({ source_ids: [], content_level: 'knowledge', include_images: false })
  const [reviewed, setReviewed] = useState<{ selection: BundleExportSelection; result: BundleExportPreview }>()
  const [phase, setPhase] = useState<'idle' | 'reviewing' | 'exporting'>('idle')
  const [status, setStatus] = useState('')
  const [problem, setProblem] = useState('')
  const pending = useRef<AbortController>(null)
  const sourceIds = sources.data?.items.map(item => item.source_id) ?? []
  const ready = selection.source_ids.length > 0 && selection.source_ids.every(id => sourceIds.includes(id))
  const exporting = phase === 'exporting'
  useEffect(() => () => { pending.current?.abort() }, [])

  function clear() {
    pending.current?.abort()
    pending.current = null
    setReviewed(undefined)
    setPhase('idle')
    setStatus('')
    setProblem('')
  }

  async function request<Result>(phase: 'reviewing' | 'exporting', operation: (signal: AbortSignal) => Promise<Result>, apply: (result: Result) => void) {
    const controller = new AbortController()
    pending.current = controller
    setPhase(phase)
    setStatus(phase === 'reviewing' ? '正在核对选定资料…' : '正在生成记忆包…')
    const finish = beginActiveRequest()
    controller.signal.addEventListener('abort', finish, { once: true })
    try {
      const result = await operation(controller.signal)
      if (pending.current === controller && !controller.signal.aborted) apply(result)
    } catch (error) {
      if (pending.current === controller && !controller.signal.aborted) { setStatus(''); setProblem(transferError(error)) }
    } finally {
      finish()
      if (pending.current === controller && !controller.signal.aborted) { pending.current = null; setPhase('idle') }
    }
  }

  function review() {
    if (pending.current || !ready) return
    clear()
    void request('reviewing', signal => previewBundleExport(selection, signal), result => {
      setReviewed({ selection, result })
      setStatus('预检完成，确认后才生成并下载。')
    })
  }

  function generate() {
    if (pending.current || !ready || reviewed?.selection !== selection || !reviewed.result.can_export) return
    const { result } = reviewed
    clear()
    void request('exporting', signal => exportBundle(selection, result.preview_digest, signal), blob => {
      const href = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = href
      link.download = 'aureus-memory.amembundle'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(href), 1000)
      setStatus('记忆包已生成，并交给浏览器下载。')
    })
  }

  return <div className="console-transfer-controls">
    <h4>从本库新生成</h4>
    <label className="row console-transfer-level">内容层级<select value={selection.content_level} disabled={exporting} onChange={event => {
      clear(); setSelection({ ...selection, content_level: event.currentTarget.value as BundleExportSelection['content_level'] })
    }}><option value="knowledge">知识包</option><option value="full">完整包</option></select></label>
    <label className="row"><input type="checkbox" checked={selection.include_images} disabled={exporting} onChange={event => {
      clear(); setSelection({ ...selection, include_images: event.currentTarget.checked })
    }} />包含获准的归档图片</label>
    <button type="button" disabled={exporting || sources.isFetching} onClick={() => {
      clear(); setSelection({ ...selection, source_ids: [] }); void sources.refetch()
    }}>刷新可信来源</button>
    <div className="console-transfer-choices">
      {sources.error ? <p role="alert">{sources.error.message}</p>
        : sources.data?.items.length === 0 && <div>没有可选择的可信迁入批次。先导入或迁移资料后再生成。</div>}
      {sources.data?.items.map(item => <label className="row" key={item.source_id}>
        <input type="checkbox" checked={selection.source_ids.includes(item.source_id)} disabled={exporting} onChange={event => {
          const checked = event.currentTarget.checked
          clear()
          setSelection(current => ({ ...current, source_ids: checked ? [...current.source_ids, item.source_id]
            : current.source_ids.filter(id => id !== item.source_id) }))
        }} />{item.instance}
      </label>)}
    </div>
    <button type="button" disabled={phase !== 'idle' || !ready} onClick={review}>预检生成范围</button>
    <div className="console-transfer-result">
      {reviewed && <div className="console-transfer-report">
        <Counts counts={reviewed.result.counts} />
        {Object.entries(reviewed.result.excluded).map(([reason, count]) => <p key={reason}>排除 {count} 条：{reason}</p>)}
        {reviewed.result.limitations.map(item => <p key={item}>{item}</p>)}
      </div>}
      {status && <p role="status">{status}</p>}
      {problem && <p role="alert">{problem}</p>}
      {(phase === 'reviewing' || reviewed) && <div className="console-transfer-actions">
        {phase === 'reviewing' && <button type="button" onClick={clear}>取消预检</button>}
        <button type="button" disabled={phase !== 'idle' || !ready || !reviewed?.result.can_export} onClick={generate}>确认生成并下载</button>
      </div>}
    </div>
  </div>
}

export default function MemoryTransferView() {
  return <section className="console-memory-home console-transfer-page" aria-labelledby="transfer-title">
    <header className="console-page-header"><h2 id="memory-home-title">长期记忆</h2></header>
    <nav aria-label="长期记忆工作台" className="console-memory-home-tabs">
      <Link preload={false} className="console-page-button" to="/memory">记忆查询</Link>
      <Link preload={false} className="console-page-button" to="/memory/images">图片记忆</Link>
      <Link preload={false} className="console-page-button" to="/memory/flow">记忆流</Link>
      <Link preload={false} className="console-page-button" aria-current="location" to="/memory/transfer">导入导出</Link>
      <div role="group" aria-label="记忆维护" className="console-memory-home-tabs">
        <Link preload={false} className="console-page-button" to="/memory/inspection">记忆检修</Link>
        <Link preload={false} className="console-page-button" to="/memory/operations">记忆移除</Link>
      </div>
    </nav>
    <section className="console-transfer" aria-labelledby="transfer-title">
      <header className="console-transfer-heading">
        <h3 id="transfer-title">导入导出</h3>
        <p>文字记忆包与 MaiBot 知识包都只在全局范围内导入或导出；确认预检结果后才写入。</p>
      </header>
      <div className="console-transfer-grid">
        <section className="console-transfer-card" aria-labelledby="archive-title">
          <h4 id="archive-title">文字记忆包</h4>
          <p>文字记忆包包含原件、来源、证据和网页维护的修订及召回设置。已移除项留在本机，不随包导出；图片附件、媒体资产和本地时间线经历也不随包传输。</p>
          <a className="console-transfer-download" href={archivePath} download>导出文字记忆包</a>
          <ArchiveControls />
        </section>
        <section className="console-transfer-card" aria-labelledby="bundle-title">
          <h4 id="bundle-title">MaiBot 知识包与完整包</h4>
          <p>支持兼容的 .amembundle；预检会列出将安装和跳过的成员，确认后才写入。</p>
          <BundleExportCard />
          <BundleImportCard />
        </section>
      </div>
    </section>
  </section>
}
