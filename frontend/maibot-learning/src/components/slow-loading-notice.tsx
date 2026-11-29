/**
 * 列表读取超过 3 秒时在原地说明后端忙（D213 第五条）。
 *
 * 计时从加载占位出现时开始，每秒更新；60 秒后换成可以刷新页面的提示。
 * 只提示、不取消请求：前端放弃不会取消服务端的工作，结果会变成未知。
 */
import { useEffect, useState } from 'react'

import { cn } from '@/lib/utils'

export const SLOW_NOTICE_MS = 3000
export const LONG_WAIT_MS = 60_000

export function SlowLoadingNotice({ className }: { className?: string }) {
  const [startedAt] = useState(() => performance.now())
  const [now, setNow] = useState(startedAt)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(performance.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const elapsed = now - startedAt
  if (elapsed < SLOW_NOTICE_MS) return null
  const seconds = Math.floor(elapsed / 1000)
  return (
    <p className={cn('text-muted-foreground mt-2 text-xs', className)}>
      {elapsed >= LONG_WAIT_MS
        ? `后端长时间没有响应（已 ${seconds} 秒），可以刷新页面重试`
        : `后端忙，仍在加载（已 ${seconds} 秒）`}
    </p>
  )
}
