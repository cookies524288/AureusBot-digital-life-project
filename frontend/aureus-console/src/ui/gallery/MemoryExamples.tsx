import { lazy, Suspense, useState } from 'react'

import { FixedToolbar, RegionFeedback, ResourcePage, RoutePanel, Stack, LoadingDots, WorkbenchFeedback } from '..'

const Network = lazy(() => import('../Network').then(module => ({ default: module.Network })))
const from = { id: 'a', name: '图书馆' }, to = { id: 'b', name: '阅览室' }
const items = [{ id: 'r', name: '包含', from, to, label: '图书馆包含阅览室' }]

export function MemoryExamples() {
  const [current, select] = useState('')
  return <ResourcePage workbench panelFeedback title="馆藏关系" panel={<RoutePanel scrollable title="位置">
    <FixedToolbar fill label="场馆关系" toolbar={<WorkbenchFeedback>
      <RegionFeedback operation="场馆关系" phase="idle"
        message={current === 'r' ? items[0].label : current === 'a' ? from.name : current === 'b' ? to.name : '选择节点或关系'} />
    </WorkbenchFeedback>}>
      <Stack>
        <Suspense fallback={<LoadingDots label="正在加载关系图…" />}>
          <Network label="场馆示例" items={items} onOpen={select} />
        </Suspense>
      </Stack>
    </FixedToolbar>
  </RoutePanel>} />
}
