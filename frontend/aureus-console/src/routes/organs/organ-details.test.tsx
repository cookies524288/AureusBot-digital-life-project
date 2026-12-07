import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { PlannerToolDirectory } from './organ-details'

test('工具目录按大厅视图和会话视图列出服务端工具', () => {
  const enter = { name: 'enter_conversation', description: '进入允许的会话', parameters: {
    properties: { platform: { description: '目标平台' } }, required: ['platform'],
  } }
  const leave = { name: 'leave_conversation', description: '退出当前窗口', parameters: {} }
  const markup = renderToStaticMarkup(<PlannerToolDirectory data={{
    tools: [leave], planner_tool_groups: [
      { mode: 'lobby', tools: [enter] }, { mode: 'in_conversation', tools: [leave] },
    ],
  }} />)
  expect(markup).toMatch(/<h3>大厅视图<\/h3>.*<h4>enter_conversation<\/h4>.*platform（必填）/)
  expect(markup).toMatch(/<h3>会话视图<\/h3>.*<h4>leave_conversation<\/h4>/)
  expect(markup.match(/leave_conversation/g)).toHaveLength(1)
})
