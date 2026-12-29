import { useState } from 'react'
import { DashboardPage, IconButton, Meter, RegionFeedback, Text } from '..'
import { BoundedFeed, DashboardActions, DashboardCard, StatusReadout } from '../Dashboard'
import { PackedBoard } from '../PackedBoard'
import { StatusEmitter } from '../StatusEmitter'
import { Terminal } from '../Terminal'

export function DashboardExamples() {
  const [running, change] = useState(false)
  const state = running ? 'thinking' : 'idle'
  return <DashboardPage title="整理进度" actions={<DashboardActions date="今日" info="书库">
    <IconButton icon={running ? 'pause' : 'play'} label={running ? '暂停' : '开始'} onClick={() => change(!running)} />
  </DashboardActions>} panel={<>
    <PackedBoard>
      <DashboardCard title="整理任务" leading={<StatusEmitter state={state} />}>
        <StatusReadout value={running ? '整理中' : '空闲'} />
      </DashboardCard>
      <DashboardCard title="容量" icon="zap"><StatusReadout value="30%" />
        <Meter label="已用" percent={30} /></DashboardCard>
      <DashboardCard title="记录" surface="panel">
        <BoundedFeed label="整理记录"><Text>已载入三本书</Text></BoundedFeed>
      </DashboardCard>
    </PackedBoard>
    <Terminal title="示例终端" layers={['书库', '目录']} label="整理结果" text="三本书可用"
      actions={<RegionFeedback compact phase="success" message="已更新" operation="整理结果" />} />
  </>} />
}
