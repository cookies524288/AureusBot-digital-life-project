import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { Button, IconButton, Disclosure, Field, FilePicker, Input, Select } from '../../ui'
import { ApiError } from '../../lib/api'
import { queryClient, queryKeys } from '../../lib/query'
import { beginActiveRequest } from '../../lib/wait'
import { ConfirmDialog } from '../../ui/ConfirmDialog'
import {
  archivePath, bundleDownloadPath, bundleLabels, exportBundle, importArchive, importBundle, importMemeWiki,
  labelsForCounts, listBundleInstallations, listBundleSources, memeImportFormat, previewArchive, previewBundle,
  previewBundleExport, setBundleInstalled, transferCategoryLabels,
  type BundleExportPreview, type BundleExportSelection, type BundleInstallation,
} from './transfer-data'
import { CorpusMaintenance } from './corpus'
import './audit.css'
import { transferError, useTransferUpload } from './transfer-upload'
import { MemoryPageHeader } from './memory-page'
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
  const [fileName, setFileName] = useState('')
  const { input, state, choose, cancel, confirm } = useTransferUpload(previewArchive, '正在检视记忆包…',
    () => '检视通过，请确认是否追加导入。', '已取消，未导入。')
  const writing = state.phase === 'writing'
  return <div className="console-transfer-controls">
    <label className="console-transfer-file">
      <FilePicker ref={input} accept=".jsonl,application/x-ndjson" disabled={writing} aria-label="选择记忆包"
        onChange={event => {
          setFileName(event.currentTarget.files?.[0]?.name ?? '')
          void choose(event.currentTarget.files?.[0])
        }} />
      <span className="console-transfer-file-button">选择记忆包</span>
      <span className="console-transfer-file-name">{fileName || '未选择文件'}</span>
    </label>
    <div className="console-transfer-summary" aria-live="polite">
      {state.phase === 'approved' && <div className="console-transfer-report">
        <p>文字包共 {state.report.total} 条。</p>
        <Counts counts={state.report.counts} labels={transferCategoryLabels} />
        <p>这是包内数量，不是预计新增数量。确认后才检查与本地记录是否相同或冲突。</p>
      </div>}
    </div>
    <div className="console-transfer-actions">
      <Button type="button" variant="primary" disabled={state.phase !== 'approved'} onClick={() => { void confirm(async (file, signal) => {
        const result = await importArchive(file, signal)
        invalidateMemory(false, signal)
        return `新增 ${result.added} 条，跳过相同记录 ${result.skipped} 条。`
      }, '导入中…').finally(() => setFileName('')) }}>确认追加导入</Button>
      <Button type="button" disabled={writing || !fileName} onClick={() => { setFileName(''); cancel() }}>取消</Button>
    </div>
    <p role="status">{'status' in state ? state.status : ''}</p>
    {state.phase === 'error' && <p role="alert">{state.error}</p>}
  </div>
}

function MemeWikiImportCard() {
  const [fileName, setFileName] = useState('')
  const { input, state, choose, confirm } = useTransferUpload(
    async file => memeImportFormat(file), '正在检查文件格式…',
    () => '文件已选定，请确认导入。', '已取消，未导入。',
  )
  return <section className="ui-card console-transfer-card" aria-labelledby="meme-wiki-title">
    <h4 id="meme-wiki-title">本地梗百科</h4>
    <p>支持 JSON 或 CSV。导入时，同名词条会更新释义、别名和出处。</p>
    <div className="console-transfer-controls">
      <label className="console-transfer-file">
        <FilePicker ref={input} accept=".json,.csv,application/json,text/csv"
          disabled={state.phase === 'writing'} aria-label="选择梗库文件" onChange={event => {
            setFileName(event.currentTarget.files?.[0]?.name ?? '')
            void choose(event.currentTarget.files?.[0])
          }} />
        <span className="console-transfer-file-button">选择梗库文件</span>
        <span className="console-transfer-file-name">{fileName || '未选择文件'}</span>
      </label>
      <div className="console-transfer-actions">
        <Button type="button" variant="primary" disabled={state.phase !== 'approved'} onClick={() => {
          void confirm(async (file, signal) => {
            const { imported } = await importMemeWiki(file, signal)
            return `导入完成，共处理 ${imported} 条词条。`
          }, '正在导入梗库…').finally(() => setFileName(''))
        }}>确认导入梗库</Button>
      </div>
      <p role="status">{'status' in state ? state.status : ''}</p>
      {state.phase === 'error' && <p role="alert">{state.error}</p>}
    </div>
  </section>
}

function BundleImportCard() {
  const [pages, setPages] = useState([0])
  const [fileName, setFileName] = useState('')
  const [change, setChange] = useState<{ id: string; status?: string; error?: string; busy: boolean }>()
  const [pendingToggle, setPendingToggle] = useState<BundleInstallation>()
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
    setFileName('')
  }

  async function update(item: BundleInstallation) {
    if (mutation.current || writing) return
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
    <label className="console-transfer-file">
      <FilePicker ref={input} accept=".amembundle" disabled={writing} aria-label="选择 MaiBot 记忆包"
        onChange={event => {
          setFileName(event.currentTarget.files?.[0]?.name ?? '')
          void upload.choose(event.currentTarget.files?.[0])
        }} />
      <span className="console-transfer-file-button">选择 MaiBot 记忆包</span>
      <span className="console-transfer-file-name">{fileName || '未选择文件'}</span>
    </label>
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
        <Button type="button" disabled={change?.busy} onClick={() => { void install('merge') }}>确认合并</Button>
        {!report.restore_blocked && <Button type="button" disabled={change?.busy} onClick={() => { void install('restore') }}>确认空库恢复</Button>}
      </>}
      <Button type="button" disabled={writing || !fileName} onClick={() => { setFileName(''); upload.cancel() }}>取消</Button>
    </div>}
    <p role="status">{'status' in state ? state.status : ''}</p>
    {state.phase === 'error' && <p role="alert">{state.error}</p>}
    <div className="console-transfer-actions">
      <h4>安装记录</h4>
      <IconButton icon="refresh" label="刷新安装记录" disabled={result.isFetching} onClick={refresh} />
    </div>
    {result.error && <p role="alert">{result.error.message}</p>}
    {change?.status && <p role="status">{change.status}</p>}
    {change?.error && <p role="alert">{change.error}</p>}
    {!denied && result.data?.rows.length === 0 && <p role="status">没有安装记录。导入或生成一个记忆包后会显示在这里。</p>}
    <div className="console-transfer-list">
      {!denied && result.data?.rows.map(item => <article className="console-transfer-installation" key={item.installation_id}>
        <span>{item.name} · {levelNames[item.content_level]} · {item.installed ? '已安装' : '已卸载'}</span>
        <Button type="button" disabled={writing || change?.busy} onClick={() => setPendingToggle(item)}>{item.installed ? '卸载' : '恢复'}</Button>
        <a className="ui-btn" href={bundleDownloadPath(item.installation_id)} download>下载原包</a>
      </article>)}
    </div>
    {!denied && result.data?.next != null && <Button type="button" disabled={result.isFetching} onClick={() =>
      setPages(current => [...current, result.data!.next!])}>加载更多</Button>}
    <ConfirmDialog
      open={Boolean(pendingToggle)}
      title={pendingToggle?.installed ? '确认卸载记忆包' : '确认恢复记忆包'}
      message={pendingToggle?.installed ? '卸载只停用该包独占资料，原件保留。继续？' : '恢复此包？'}
      danger={Boolean(pendingToggle?.installed)}
      pending={Boolean(change?.busy)}
      onCancel={() => setPendingToggle(undefined)}
      onConfirm={() => {
        const target = pendingToggle
        setPendingToggle(undefined)
        if (target) void update(target)
      }}
    />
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
    <Field label="内容层级" className="console-transfer-level"><Select value={selection.content_level} disabled={exporting} onChange={event => {
      clear(); setSelection({ ...selection, content_level: event.currentTarget.value as BundleExportSelection['content_level'] })
    }}><option value="knowledge">知识包</option><option value="full">完整包</option></Select></Field>
    <label className="row"><Input type="checkbox" checked={selection.include_images} disabled={exporting} onChange={event => {
      clear(); setSelection({ ...selection, include_images: event.currentTarget.checked })
    }} />包含获准的归档图片</label>
    <div className="console-transfer-actions">
      <h4>可信来源</h4>
      <IconButton icon="refresh" label="刷新可信来源并清除选择" disabled={exporting || sources.isFetching} onClick={() => {
        clear(); setSelection({ ...selection, source_ids: [] }); void sources.refetch()
      }} />
    </div>
    <div className="console-transfer-choices">
      {sources.error ? <p role="alert">{sources.error.message}</p>
        : sources.data?.items.length === 0 && <div>没有可选择的可信迁入批次。先导入或迁移资料后再生成。</div>}
      {sources.data?.items.map(item => <label className="row" key={item.source_id}>
        <Input type="checkbox" checked={selection.source_ids.includes(item.source_id)} disabled={exporting} onChange={event => {
          const checked = event.currentTarget.checked
          clear()
          setSelection(current => ({ ...current, source_ids: checked ? [...current.source_ids, item.source_id]
            : current.source_ids.filter(id => id !== item.source_id) }))
        }} />{item.instance}
      </label>)}
    </div>
    <Button type="button" disabled={phase !== 'idle' || !ready} onClick={review}>预检生成范围</Button>
    <div className="console-transfer-result">
      {reviewed && <div className="console-transfer-report">
        <Counts counts={reviewed.result.counts} />
        {Object.entries(reviewed.result.excluded).map(([reason, count]) => <p key={reason}>排除 {count} 条：{reason}</p>)}
        {reviewed.result.limitations.map(item => <p key={item}>{item}</p>)}
      </div>}
      {status && <p role="status">{status}</p>}
      {problem && <p role="alert">{problem}</p>}
      {(phase === 'reviewing' || reviewed) && <div className="console-transfer-actions">
        {phase === 'reviewing' && <Button type="button" onClick={clear}>取消预检</Button>}
        <Button type="button" disabled={phase !== 'idle' || !ready || !reviewed?.result.can_export} onClick={generate}>确认生成并下载</Button>
      </div>}
    </div>
  </div>
}

export default function MemoryTransferView() {
  const [corpusOpen, setCorpusOpen] = useState(false)
  return <section className="console-memory-home console-transfer-page" aria-label="导入导出">
    <MemoryPageHeader current="transfer" subtitle="导入导出" />
    <section className="console-transfer" aria-labelledby="transfer-title">
      <header className="console-transfer-heading">
        <h3 id="transfer-title">归档管理</h3>
        <p>文字记忆包与 MaiBot 知识包只做全局导入导出，确认预检后写入。</p>
      </header>
      <div className="console-transfer-grid">
        <section className="ui-card console-transfer-card" aria-labelledby="archive-title">
          <h4 id="archive-title">文字记忆包</h4>
          <p>包含文字原件、来源、证据和网页修订；不包含图片、媒体和时间线。</p>
          <a className="ui-btn console-transfer-download" href={archivePath} download>导出文字记忆包</a>
          <ArchiveControls />
        </section>
        <section className="ui-card console-transfer-card" aria-labelledby="bundle-title">
          <h4 id="bundle-title">MaiBot 知识包与完整包</h4>
          <p>支持 .amembundle；确认预检后安装。</p>
          <BundleExportCard />
          <BundleImportCard />
        </section>
        <MemeWikiImportCard />
      </div>
      <Disclosure summary="学习语料导入导出与完整性预览" open={corpusOpen}
        onToggle={event => setCorpusOpen(event.currentTarget.open)}>
        {corpusOpen && <CorpusMaintenance />}
      </Disclosure>
    </section>
  </section>
}
