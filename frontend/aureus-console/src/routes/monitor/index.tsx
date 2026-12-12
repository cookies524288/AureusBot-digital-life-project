import { Button, PageHeader, Select } from '../../ui'
import { useIsFetching, useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useLocation, useRouter } from '@tanstack/react-router'
import { useEffect } from 'react'

import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { errorMessage, initialIssueFilter, issueLevels, issueNotices, issueSources, MONITOR_SAMPLE_MS,
  monitorKeys, permissionDenied, readIssues, readMonitorFeed, readMonitorOverview, readPseudoCli,
  statusFeeds, type IssueFilter, type StatusFeed } from './monitor-data'
import { FeedCard, IssueCard, OverviewCards, StatusView } from './monitor-view'
import { PseudoCliPanel } from './pseudo-cli-panel'
import { MONITOR_LOGS_PATH, MONITOR_STATUS_PATH } from './paths'
import '../console-pages.css'
import './monitor.css'

function useMonitorQuery<Data>(queryKey: QueryKey, read: (signal: AbortSignal) => Promise<Data>, label: string) {
  const query = useQuery({ queryKey, queryFn: ({ signal }) => read(signal),
    staleTime: MONITOR_SAMPLE_MS,
    refetchInterval: query => permissionDenied(query.state.error) ? false : MONITOR_SAMPLE_MS })
  const data = permissionDenied(query.error) ? undefined : query.data
  useInitialReadWait(query.isFetching, data !== undefined)
  const refresh = () => void runActiveRequest(() => query.refetch())
  const notice = query.isPending ? <p role="status">正在读取{label}…</p> : query.error &&
    <div className="console-page-error" role="alert">
      <p>{label}刷新失败。{errorMessage(query.error)}</p>
      <Button size="sm" type="button" aria-label={`重试${label}`} disabled={query.isFetching} onClick={refresh}>重试</Button>
    </div>
  return { data, notice, refresh, isFetching: query.isFetching, error: query.error }
}

function FeedPanel({ feed }: { feed: StatusFeed }) {
  const { data, notice } = useMonitorQuery(monitorKeys.feed(feed.id), signal => readMonitorFeed(feed, signal), feed.title)
  return <FeedCard feed={feed} data={data} notice={notice} />
}

function StatusPanel() {
  const overview = useMonitorQuery(monitorKeys.status, readMonitorOverview, '运行状态')
  const pseudo = useMonitorQuery(monitorKeys.pseudoCli, readPseudoCli, '伪 CLI 视野')
  return <div id="monitor-status-panel" role="tabpanel" aria-labelledby="monitor-status-tab">
    {pseudo.notice}
    {pseudo.data && <PseudoCliPanel snapshot={pseudo.data} />}
    {overview.notice}
    <StatusView>
      {overview.data && <OverviewCards overview={overview.data} />}
      {statusFeeds.map(feed => <FeedPanel key={feed.id} feed={feed} />)}
    </StatusView>
  </div>
}

function LogsPanel() {
  const client = useQueryClient()
  const { data: filter } = useQuery({ queryKey: monitorKeys.filter, queryFn: () => initialIssueFilter,
    enabled: false, initialData: initialIssueFilter, gcTime: Infinity })
  const { data, notice, refresh, isFetching, error } = useMonitorQuery(monitorKeys.logs(filter),
    signal => readIssues(filter, signal), '日志')
  useEffect(() => {
    if (permissionDenied(error)) client.removeQueries({ queryKey: monitorKeys.issues, type: 'inactive' })
  }, [client, error])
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
      <Button type="button" disabled={isFetching} aria-label="刷新日志" onClick={refresh}>刷新</Button>
    </div>
    {notice}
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
