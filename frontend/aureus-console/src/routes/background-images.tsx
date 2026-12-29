import { Facts, StageRow } from '../ui'
import type { BackgroundTrace } from './live-round-data'
import { durationText } from './round-timing'

const statuses: Record<string, string> = { running: '进行中', completed: '已完成', failed: '失败', cancelled: '已取消' }

export function BackgroundImages({ trace }: { trace: BackgroundTrace | undefined }) {
  if (!trace || (!trace.image_count && trace.reason_code !== 'capacity')) return null
  return <StageRow key={`${trace.round_id}:${trace.submission_sequence}`} label="后台图片描述"
    status={statuses[trace.status] ?? '状态未知'}
    duration={typeof trace.duration_ms === 'number' ? durationText(trace.duration_ms) : undefined}
    tone={trace.status === 'failed' ? 'error' : trace.status === 'running' ? 'running'
      : trace.status === 'cancelled' ? 'cancelled' : 'neutral'}
    reason={trace.reason || (trace.reason_code === 'capacity' ? '识图队列已满。' : undefined)}>
    <Facts items={[
      { label: '轮次', value: typeof trace.round_id === 'number' ? `#${trace.round_id}` : undefined },
      { label: '图片', value: `${trace.image_count} 张` },
      { label: '实际推理', value: typeof trace.inference_count === 'number' ? `${trace.inference_count} 次` : undefined },
      { label: '共享任务', value: typeof trace.joined_count === 'number' ? `${trace.joined_count} 张` : undefined },
      { label: '缓存命中', value: typeof trace.cache_hit_count === 'number' ? `${trace.cache_hit_count} 张` : undefined },
    ]} />
  </StageRow>
}
