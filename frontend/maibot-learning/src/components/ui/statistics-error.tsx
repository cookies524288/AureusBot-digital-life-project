import { Button } from './button'

/** 统计失败局部呈现，不能将未知数伪装成零（3.153 C3）。 */
export function StatisticsError({ error, pending, onRetry }: {
  error: Error | null; pending: boolean; onRetry: () => void
}) {
  if (!error) return null
  return <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-destructive">
    <span>统计读取失败：{error.message}</span>
    <Button variant="outline" size="sm" disabled={pending} onClick={onRetry}>重试统计</Button>
  </div>
}
