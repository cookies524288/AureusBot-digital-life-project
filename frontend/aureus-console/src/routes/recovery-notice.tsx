import { useState } from 'react'

import { acknowledgeCrash, useLastCrash } from '../lib/auth'
import { Facts, RegionFeedback, Stack, type FeedbackPhase } from '../ui'
import { DashboardCard } from '../ui/Dashboard'

export function RecoveryNotice() {
  const summary = useLastCrash()
  const [phase, setPhase] = useState<FeedbackPhase>('idle')
  if (!summary) return null

  async function acknowledge() {
    setPhase('pending')
    try {
      await acknowledgeCrash()
      setPhase('idle')
    } catch {
      setPhase('error')
    }
  }

  const file = summary.log_file.split(/[\\/]/).at(-1)
  return <DashboardCard title="上次运行异常退出" label="异常退出提示">
    <Stack gap="sm">
      <Facts items={[
        { label: '时间', value: new Date(summary.time).toLocaleString() },
        { label: '异常', value: summary.exception_type },
        { label: '任务', value: summary.task_name },
        { label: '位置', value: summary.location },
        { label: '日志', value: file },
      ]} />
      <RegionFeedback operation="确认异常退出" phase={phase}
        message={phase === 'error' ? '确认失败，请重试' : '程序已重新启动'}
        action={{ label: '我知道了', icon: 'check', pending: phase === 'pending', onClick: () => void acknowledge() }} />
    </Stack>
  </DashboardCard>
}
