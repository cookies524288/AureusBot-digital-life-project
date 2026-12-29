import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ApiError } from '../../lib/api'
import { coverageKeys } from '../../lib/query'
import { IndexProgress, PlannerToolDirectory } from './organ-details'

test('同版本刷新保留嵌入统计，换版本或失权后不再显示旧统计', async () => {
  const client = new QueryClient()
  const organ = 'text_embedding'
  const queryKey = [...coverageKeys.organs, organ, 1]
  const render = (revision: number) => renderToStaticMarkup(<QueryClientProvider client={client}>
    <IndexProgress organ={organ} revision={revision} />
  </QueryClientProvider>)
  const snapshot = (established: number) => ({ items: [
    { kind: 'images', route: null, state: 'partial', established, eligible: 12 },
  ] })
  client.setQueryData(queryKey, snapshot(5))
  const refresh = client.fetchQuery({ queryKey, queryFn: async () => snapshot(8) })
  expect(client.isFetching({ queryKey })).toBe(1)
  expect(render(1)).toContain('5 / 12')
  expect(render(2)).toContain('正在读取嵌入统计')
  await refresh
  expect(render(1)).toContain('8 / 12')
  const denied = new ApiError(403, '无权查看统计')
  await expect(client.fetchQuery({ queryKey, retry: false, queryFn: async () => { throw denied } })).rejects.toBe(denied)
  const revoked = render(1)
  expect(revoked).not.toContain('8 / 12')
  expect(revoked).toContain('无权查看统计')
  client.clear()
})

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
  expect(markup).toMatch(/<h3>Subagent 工具池<\/h3>.*规划器可委派子代理工具池中的操作。.*<h4>query_memory<\/h4>/)
  expect(markup).not.toContain('工具和参数受会话范围限制')
  expect(markup.match(/leave_conversation/g)).toHaveLength(1)
  expect(markup).not.toContain('无需委派')
})

test('通用会话工具按实际定义展示直接查梗的条件、必填词和可选目标', () => {
  const meme = { name: 'query_meme', description: '查梗百科。数字也可能只是数字。', parameters: {
    properties: { keyword: { description: '要查的词' }, target_record_id: { description: '多条来信时指定目标' }, monologue: {} },
    required: ['keyword'],
  } }
  const markup = renderToStaticMarkup(<PlannerToolDirectory data={{
    tools: [meme], planner_tool_groups: [{ mode: 'in_conversation', tools: [meme] }],
  }} />)
  expect(markup.match(/query_meme/g)).toHaveLength(1)
  expect(markup).not.toContain('规划器可委派')
  expect(markup).toContain(meme.description)
  expect(markup).toContain('仅在获准的 QQ 会话中查通用梗。可以直接查询，无需委派。')
  expect(markup).toContain('<dt>keyword（必填）</dt><dd>要查的词</dd>')
  expect(markup).toContain('<dt>target_record_id</dt><dd>多条来信时指定目标</dd>')
  expect(markup).toContain('<dt>monologue</dt><dd>—</dd>')
})
