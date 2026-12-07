import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { PlannerToolDirectory } from './organ-details'

test('工具目录展示大厅、通用会话、QQ 群聊、QQ 私聊与子代理工具池', () => {
  const enter = { name: 'enter_conversation', description: '进入允许的会话', parameters: {
    properties: { platform: { description: '目标平台' } }, required: ['platform'],
  } }
  const leave = { name: 'leave_conversation', description: '退出当前窗口', parameters: {} }
  const poke = { name: 'qq_poke', description: '戳一戳', parameters: {} }
  const openChat = { name: 'qq_open_private_chat', description: '打开群成员私聊', parameters: {} }
  const search = { name: 'query_memory', description: '查询记忆', parameters: {} }
  const markup = renderToStaticMarkup(<PlannerToolDirectory data={{
    tools: [leave], planner_tool_groups: [
      { mode: 'lobby', tools: [enter] }, { mode: 'in_conversation', tools: [leave] },
      { mode: 'qq_group', tools: [openChat, poke] }, { mode: 'qq_private', tools: [poke] },
      { mode: 'subagent', tools: [search] },
    ],
  }} />)
  expect(markup).toMatch(/<h3>大厅态工具<\/h3>.*<h4>enter_conversation<\/h4>.*platform（必填）/)
  expect(markup).toMatch(/<h3>通用会话工具<\/h3>.*<h4>leave_conversation<\/h4>/)
  expect(markup).toMatch(/<h3>QQ 群聊专属工具<\/h3>.*<h4>qq_open_private_chat<\/h4>/)
  expect(markup).toMatch(/<h3>QQ 私聊工具<\/h3>.*<h4>qq_poke<\/h4>/)
  expect(markup).toMatch(/<h3>Subagent 工具池<\/h3>.*<h4>query_memory<\/h4>/)
  expect(markup.match(/leave_conversation/g)).toHaveLength(1)
})
