import { Button, PageHeader, Select } from '../../ui'
import { useIsFetching, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation, useRouter } from '@tanstack/react-router'
import { useEffect } from 'react'

import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { errorMessage, initialIssueFilter, issueLevels, issueNotices, issueSources, MONITOR_SAMPLE_MS,
  monitorKeys, permissionDenied, readIssues, readMonitorStatus, readPseudoCli, type IssueFilter } from './monitor-data'
import { IssueCard, StatusView } from './monitor-view'
import { PseudoCliPanel } from './pseudo-cli-panel'
import { MONITOR_LOGS_PATH, MONITOR_STATUS_PATH } from './paths'
import '../console-pages.css'
import './monitor.css'

function StatusPanel() {
  const query = useQuery({ queryKey: monitorKeys.status, queryFn: ({ signal }) => readMonitorStatus(signal),
    staleTime: MONITOR_SAMPLE_MS,
    refetchInterval: query => permissionDenied(query.state.error) ? false : MONITOR_SAMPLE_MS })
  const data = permissionDenied(query.error) ? undefined : query.data
  const pseudo = useQuery({ queryKey: monitorKeys.pseudoCli, queryFn: ({ signal }) => readPseudoCli(signal),
    staleTime: MONITOR_SAMPLE_MS, refetchInterval: query => permissionDenied(query.state.error) ? false : MONITOR_SAMPLE_MS })
  const viewport = permissionDenied(pseudo.error) ? undefined : pseudo.data
  useInitialReadWait(query.isFetching, data !== undefined)
  return <div id="monitor-status-panel" role="tabpanel" aria-labelledby="monitor-status-tab">
    {query.isPending && <p role="status">正在读取状态…</p>}
    {query.error && <p role="alert" className="monitor-error">{errorMessage(query.error)}</p>}
    {pseudo.error && <p role="alert" className="monitor-error">伪 CLI 视野读取失败。{errorMessage(pseudo.error)}</p>}
    {pseudo.isPending && <p role="status">正在读取伪 CLI 视野…</p>}
    {viewport && <PseudoCliPanel snapshot={viewport} />}
    {data && <StatusView status={data} />}
  </div>
}

function LogsPanel() {
  const client = useQueryClient()
  const { data: filter } = useQuery({ queryKey: monitorKeys.filter, queryFn: () => initialIssueFilter,
    enabled: false, initialData: initialIssueFilter, gcTime: Infinity })
  const query = useQuery({ queryKey: monitorKeys.logs(filter), queryFn: ({ signal }) => readIssues(filter, signal),
    staleTime: MONITOR_SAMPLE_MS,
    refetchInterval: query => permissionDenied(query.state.error) ? false : MONITOR_SAMPLE_MS })
  const data = permissionDenied(query.error) ? undefined : query.data
  useInitialReadWait(query.isFetching, data !== undefined)
  useEffect(() => {
    if (permissionDenied(query.error)) client.removeQueries({ queryKey: monitorKeys.issues, type: 'inactive' })
  }, [client, query.error])
  const update = (patch: Partial<IssueFilter>) => client.setQueryData(monitorKeys.filter, { ...filter, ...patch })
  return <div id="monitor-logs-panel" role="tabpanel" aria-labelledby="monitor-logs-tab">
    <div className="monitor-filters">
      <label>时间范围<Select size="sm" value={filter.hours} onChange={event => update({ hours: Number(event.target.value) as IssueFilter['hours'] })}>
        <option value={1}>1 小时</option><option value={24}>24 小时</option><option value={168}>7 天</option>
      </Select></label>
      <label>级别<Select size="sm" value={filter.level} onChange={event => update({ level: event.target.value as IssueFilter['level'] })}>
        <option value="">全部</option>{Object.entries(issueLevels).map(([id, text]) => <option key={id} value={id}>{text}</option>)}
      </Select></label>
      <label>来源<Select size="sm" value={filter.source} onChange={event => update({ source: event.target.value as IssueFilter['source'] })}>
        <option value="">全部</option>{Object.entries(issueSources).map(([id, text]) => <option key={id} value={id}>{text}</option>)}
      </Select></label>
      <Button type="button" disabled={query.isFetching} aria-label="刷新日志"
        onClick={() => void runActiveRequest(() => query.refetch())}>刷新</Button>
    </div>
    {query.isPending && <p role="status">正在读取日志…</p>}
    {query.error && <p role="alert" className="monitor-error">日志刷新失败。{errorMessage(query.error)}</p>}
    {data && <><p role="status">{issueNotices(data)}</p>
      <div className="monitor-issues">{data.items.map(issue => <IssueCard key={issue.key} issue={issue} />)}</div></>}
  </div>
}

export default function MonitorPage() {
  const client = useQueryClient()
  const pathname = useLocation({ select: location => location.pathname })
  const router = useRouter()
  const logs = pathname === MONITOR_LOGS_PATH
  const statusFetching = useIsFetching({ queryKey: monitorKeys.status }) > 0
  const pseudoCliFetching = useIsFetching({ queryKey: monitorKeys.pseudoCli }) > 0
  return <section className="monitor-page" data-view={logs ? 'logs' : 'status'} aria-labelledby="monitor-heading">
    <PageHeader title="观察" headingId="monitor-heading" actions={!logs && <Button size="sm" type="button" disabled={statusFetching || pseudoCliFetching}
        onClick={() => void runActiveRequest(async () => {
          await Promise.all([
            client.refetchQueries({ queryKey: monitorKeys.status }),
            client.refetchQueries({ queryKey: monitorKeys.pseudoCli }),
          ])
        })}>刷新状态</Button>} />
    <div className="monitor-tabs" role="tablist" aria-label="观察视图">
      {[['status', '状态', MONITOR_STATUS_PATH], ['logs', '日志', MONITOR_LOGS_PATH]].map(([id, title, path]) =>
        <button className="ui-tab" key={id} id={`monitor-${id}-tab`} role="tab" type="button" aria-controls={`monitor-${id}-panel`}
          aria-selected={logs === (id === 'logs')} onClick={() => void router.navigate({ href: path })}>{title}</button>)}
    </div>
    {logs ? <LogsPanel /> : <StatusPanel />}
  </section>
}
