import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { apiData } from '../lib/api'
import { queryKeys } from '../lib/query'
import { typedGet, typedPost, type EndpointResponse } from '../lib/typed-api'
import { Badge, Button, Card, CardHeading, Checkbox, ConfirmDialog, Divider, DownloadButton, EmptyState,
  Field, FileSelection, Grid, Inline, Input, ListRow, LoadingDots, RecordList, ResourcePage, Stack, Text } from '../ui'
import { downloadLink } from '../ui/download'
import { Icon } from '../ui/icons/Icon'

const exportsPath = '/api/data-management/exports'
type History = EndpointResponse<'GET /api/data-management/exports'>
type Inspection = EndpointResponse<'POST /api/data-management/inspect'>
type Group = Inspection['groups'][number]
const groups = ['config', 'data', 'plugins', 'logs'] as const
const labels = { config: '配置', data: '数据', plugins: '插件', logs: '日志' }
const defaults: Group[] = ['config', 'data']
const retention = '压缩包保留 24 小时，下载后重新计时'

function downloadPath(id: string) {
  return exportsPath + '/' + encodeURIComponent(id)
}

function ExportList({ items }: { items: History['items'] }) {
  if (!items.length) return <EmptyState title="还没有导出记录" description={retention} icon={<Icon name="package" />} />
  return <Stack gap="sm">
    <Text>{retention}</Text>
    <RecordList label="导出历史">
      {items.map(item => <ListRow key={item.id}>
        <Inline justify="between" wrap={false}>
          <Stack gap="xs">
            <Text>{item.filename}</Text>
            <Text>{item.size.toLocaleString('zh-CN')} 字节 · {new Date(item.created_at).toLocaleString('zh-CN')}</Text>
          </Stack>
          <DownloadButton href={downloadPath(item.id)} label={'下载 ' + item.filename} />
        </Inline>
      </ListRow>)}
    </RecordList>
  </Stack>
}

function ExportPanel({ history, error, loading, refresh }: {
  history?: History; error: Error | null; loading: boolean; refresh: () => void
}) {
  const [plugins, setPlugins] = useState(false)
  const [logs, setLogs] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const submitting = useRef(false)
  const selected = ['配置与数据', plugins && '插件列表', logs && '日志'].filter(Boolean)
  const create = useMutation({
    mutationFn: () => typedPost(exportsPath, { plugins, logs }),
    onSuccess: item => {
      downloadLink(item.filename, downloadPath(item.id))
      refresh()
    },
    onSettled: () => {
      submitting.current = false
      setConfirming(false)
    },
  })
  function confirmExport() {
    if (submitting.current) return
    submitting.current = true
    create.mutate()
  }
  return <Card role="region" aria-label="导出" variant="task">
    <CardHeading level={2} title={<><Badge aria-hidden tone="warn">01</Badge>导出</>}
      status={<Text>生成带 manifest.json 的 ZIP 包</Text>} />
    <Stack gap="sm">
      <Text>打包内容</Text>
      <Grid columns={2} role="group" aria-label="打包内容">
        <Checkbox label="配置与数据" description="config / data" checked fixed onCheckedChange={() => {}} />
        <Checkbox label="插件列表" description="只导出插件 ID" checked={plugins} disabled={create.isPending} onCheckedChange={setPlugins} />
        <Checkbox label="日志" description="logs" checked={logs} disabled={create.isPending} onCheckedChange={setLogs} />
      </Grid>
    </Stack>
    <Inline justify="between">
      <Text role="status">已选 {selected.length} 项</Text>
      <Button variant="primary" loading={create.isPending} onClick={() => setConfirming(true)}>
        <Icon name="download" />{create.isPending ? '正在导出' : '开始导出'}
      </Button>
    </Inline>
    {confirming && <ConfirmDialog open title="确认导出数据包" confirmLabel="确认导出"
      pending={create.isPending} onConfirm={confirmExport} onCancel={() => setConfirming(false)}
      message={<Stack gap="sm">
        <Text>将打包并下载{selected.join('、')}。</Text>
        {plugins && <Text>插件列表只记录已安装的插件 ID，不包含插件文件、设置或授权。</Text>}
      </Stack>} />}
    {create.error && <Text role="alert">{create.error.message}</Text>}
    <Divider />
    <CardHeading title="导出历史" actions={<Button variant="ghost" aria-label="刷新导出历史" loading={loading} onClick={refresh}>
      <Icon name="refresh" />刷新
    </Button>} />
    {error && <Text role="alert">{error.message}</Text>}
    {history ? <ExportList items={history.items} /> : loading && <LoadingDots label="读取导出历史" />}
  </Card>
}

function ImportPanel({ pending, onQueued }: { pending: boolean; onQueued: () => void }) {
  const request = useRef<AbortController>(null)
  const password = useRef<HTMLInputElement>(null)
  const [fileName, setFileName] = useState('')
  const [inspection, setInspection] = useState<Inspection>()
  const [selected, setSelected] = useState(defaults)
  const [checking, setChecking] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [writing, setWriting] = useState(false)
  const [problem, setProblem] = useState('')
  useEffect(() => () => request.current?.abort(), [])

  async function choose(file?: File) {
    request.current?.abort()
    setFileName(file?.name ?? '')
    setProblem('')
    setInspection(undefined)
    setSelected(defaults)
    setChecking(false)
    if (!file) return
    if (!/\.zip$/i.test(file.name)) {
      setProblem('请选择 Aureus 导出的 .zip 数据包。')
      return
    }
    const controller = new AbortController()
    request.current = controller
    setChecking(true)
    try {
      const result = await apiData<Inspection>('/api/data-management/inspect', {
        method: 'POST', body: file, headers: { 'Content-Type': 'application/zip' }, signal: controller.signal,
      })
      if (controller.signal.aborted) return
      setInspection(result)
      setSelected(defaults.filter(group => result.groups.includes(group)))
    } catch (error) {
      if (!controller.signal.aborted) setProblem((error as Error).message)
    } finally {
      if (!controller.signal.aborted) setChecking(false)
    }
  }

  async function confirm() {
    if (!inspection || !selected.length || pending || !password.current?.reportValidity()) return
    const secret = password.current.value
    password.current.value = ''
    setWriting(true)
    setProblem('')
    try {
      await typedPost('/api/data-management/import', {
        id: inspection.id, groups: selected, confirm: true, password: secret,
      })
      onQueued()
      setConfirming(false)
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setWriting(false)
    }
  }

  return <>
    <Card role="region" aria-label="导入" variant="task">
      <CardHeading level={2} title={<><Badge aria-hidden tone="ok">02</Badge>导入</>}
        status={<Text>仅支持本功能导出的数据包</Text>} />
      <FileSelection label="拖入 .zip 数据包，或点击选择" accept=".zip,application/zip"
        dropHint="选择文件后再勾选要导入的内容" fileName={fileName}
        disabled={pending || writing} onChoose={choose} />
      <Stack gap="sm">
        <Text>导入内容</Text>
        <Grid columns={2} role="group" aria-label="导入内容">
          {groups.map(group => <Checkbox key={group} label={labels[group]} description={group}
            disabled={pending || writing || !inspection?.groups.includes(group)} checked={selected.includes(group)}
            onCheckedChange={checked => setSelected(current => checked
              ? [...current, group] : current.filter(item => item !== group))} />)}
        </Grid>
      </Stack>
      {problem && !confirming && <Text role="alert">{problem}</Text>}
      <Inline justify="between">
        <Text role="status">{pending ? '已安排导入，请重启 Aureus。' : checking ? '正在校验数据包…'
          : !inspection ? '先选择数据包' : selected.length ? '已选 ' + selected.length + ' 项' : '请勾选要导入的内容'}</Text>
        <Button variant="primary" disabled={pending || !inspection || !selected.length || writing}
          onClick={() => setConfirming(true)}><Icon name="upload" />开始导入</Button>
      </Inline>
    </Card>
    {confirming && <ConfirmDialog open danger title="确认导入数据包" confirmLabel="确认导入"
      pending={writing} onConfirm={confirm} onCancel={() => { setConfirming(false); setProblem('') }}
      message={<Stack>
        <Text>{fileName} · {selected.map(group => labels[group]).join('、')}</Text>
        <Text>请确认数据包由你导出。下次启动 Aureus 时会先自动备份，再覆盖所选内容中的同名文件。
          {selected.includes('config') && '配置可能包含身份和人设。'}
          {selected.includes('data') && '导入数据会恢复包内数据库，之后需要重新登录。'}</Text>
        <Field label="当前网页密码"><Input ref={password} required type="password" autoComplete="current-password" disabled={writing} /></Field>
        {problem && <Text role="alert">{problem}</Text>}
      </Stack>} />}
  </>
}

export default function DataManagement() {
  const client = useQueryClient()
  const [scheduled, setScheduled] = useState(false)
  const history = useQuery({
    queryKey: queryKeys.dataManagement, staleTime: 0,
    queryFn: ({ signal }) => typedGet(exportsPath, { signal }),
  })
  function queued() {
    setScheduled(true)
    client.setQueryData<History>(queryKeys.dataManagement, current => current && { ...current, pending: true })
    void history.refetch()
  }
  return <ResourcePage title="数据管理" tools={<Text>备份或迁移 Aureus，默认包含配置与数据，插件列表和日志按需选择。</Text>}
    list={<Grid gap="lg" minItemWidth="27rem">
      <ExportPanel history={history.data} loading={history.isFetching} error={history.error}
        refresh={() => { void history.refetch() }} />
      <ImportPanel pending={scheduled || Boolean(history.data?.pending)} onQueued={queued} />
    </Grid>} />
}
