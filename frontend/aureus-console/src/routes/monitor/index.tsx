import { Button, IconButton, PageHeader, Select, useTabIndicator } from '../../ui'
import { useIsFetching, useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'
import { Outlet, useLocation, useRouter } from '@tanstack/react-router'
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

export function StatusPanel() {
  const overview = useMonitorQuery(monitorKeys.status, readMonitorOverview, '运行状态')
  const pseudo = useMonitorQuery(monitorKeys.pseudoCli, readPseudoCli, '伪 CLI 视野')
  return <div id="monitor-status-panel" className="ui-anim-tab-switch" role="tabpanel" aria-labelledby="monitor-status-tab">
    {pseudo.notice}
    {pseudo.data && <PseudoCliPanel snapshot={pseudo.data} />}
    {overview.notice}
    <StatusView>
      {overview.data && <OverviewCards overview={overview.data} />}
      {statusFeeds.map(feed => <FeedPanel key={feed.id} feed={feed} />)}
    </StatusView>
  </div>
}

export function LogsPanel() {
  const client = useQueryClient()
  const { data: filter } = useQuery({ queryKey: monitorKeys.filter, queryFn: () => initialIssueFilter,
    enabled: false, initialData: initialIssueFilter, gcTime: Infinity })
  const { data, notice, refresh, isFetching, error } = useMonitorQuery(monitorKeys.logs(filter),
    signal => readIssues(filter, signal), '日志')
  useEffect(() => {
    if (permissionDenied(error)) client.removeQueries({ queryKey: monitorKeys.issues, type: 'inactive' })
  }, [client, error])
  const update = (patch: Partial<IssueFilter>) => client.setQueryData(monitorKeys.filter, { ...filter, ...patch })
  return <div id="monitor-logs-panel" className="ui-anim-tab-switch" role="tabpanel" aria-labelledby="monitor-logs-tab">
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
      <IconButton icon="refresh" label="刷新日志" disabled={isFetching} onClick={refresh} />
    </div>
    {notice}
    {data && <><p role="status">{issueNotices(data)}</p>
      <div className="monitor-issues">{data.items.map(issue => <IssueCard key={issue.key} issue={issue} />)}</div></>}
  </div>
}

const monitorTabs = [['status', '状态', MONITOR_STATUS_PATH], ['logs', '日志', MONITOR_LOGS_PATH]] as const

export default function MonitorPage() {
  const client = useQueryClient()
  const pathname = useLocation({ select: location => location.pathname })
  const router = useRouter()
  const logs = pathname === MONITOR_LOGS_PATH
  const view = logs ? 'logs' : 'status'
  const indicator = useTabIndicator<HTMLDivElement>(view, monitorTabs.length)
  const statusFetching = useIsFetching({ queryKey: monitorKeys.status }) > 0
  const pseudoCliFetching = useIsFetching({ queryKey: monitorKeys.pseudoCli }) > 0
  return <section className="monitor-page" data-view={view} aria-labelledby="monitor-heading">
    <PageHeader title="观察" headingId="monitor-heading" actions={!logs && <IconButton icon="refresh" label="刷新状态" disabled={statusFetching || pseudoCliFetching}
        onClick={() => void runActiveRequest(async () => {
          await Promise.all([
            client.refetchQueries({ queryKey: monitorKeys.status }),
            client.refetchQueries({ queryKey: monitorKeys.pseudoCli }),
          ])
        })} />} />
    <div {...indicator} className="monitor-tabs ui-tab-list" role="tablist" aria-label="观察视图">
      <span className="ui-tab-indicator" aria-hidden="true" />
      {monitorTabs.map(([id, title, path]) =>
        <button
          className="ui-tab"
          key={id}
          id={`monitor-${id}-tab`}
          role="tab"
          type="button"
          aria-controls={`monitor-${id}-panel`}
          aria-selected={view === id}
          tabIndex={view === id ? 0 : -1}
          onClick={() => void router.navigate({ href: path })}
          onKeyDown={event => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
            event.preventDefault()
            const targetId = event.key === 'Home' ? 'status' : event.key === 'End' ? 'logs' : (view === 'status' ? 'logs' : 'status')
            const target = monitorTabs.find(([tabId]) => tabId === targetId)
            if (!target) return
            event.currentTarget.ownerDocument.getElementById(`monitor-${target[0]}-tab`)?.focus()
            void router.navigate({ href: target[2] })
          }}
        >{title}</button>)}
    </div>
    <Outlet />
  </section>
}
