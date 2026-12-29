import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { configDependencyReason, configFields, type ConfigData } from './config-data'
import { FieldControl } from './settings'

const parent = 'heartbeat.planner_subagent_enabled'
const child = 'heartbeat.planner_subagent_async_enabled'
const hint = '子代理改为在后台运行：派发后立刻返回任务id，Bot可以继续聊天，子代理结束时结论作为一条新消息送回并唤醒Planner；同时提供查看和终止后台任务的工具。需要先开启“子代理任务派发”。'

function config(enabled: boolean): ConfigData {
  return {
    biochemical_sources: {}, chat_meme_glossary_count: 0,
    exists: true, readonly: [], password_sections: [], no_default: [],
    config: { heartbeat: { planner_subagent_enabled: enabled, planner_subagent_async_enabled: true } },
    schema: { properties: { heartbeat: { properties: {
      planner_subagent_enabled: { type: 'boolean', default: true,
        'x-aureus-meta': { title: '子代理任务派发', hint: '', tab: 'heartbeat' } },
      planner_subagent_async_enabled: { type: 'boolean', default: true,
        'x-aureus-meta': { title: '高级子代理', hint, tab: 'heartbeat', depends_on: parent } },
    } } } },
  }
}

test('父开关的草稿值控制子开关禁用状态并保留子开关草稿', () => {
  const data = config(true)
  const field = configFields(data, true).find(item => item.key === child)!
  expect(field).toMatchObject({ title: '高级子代理', hint, dependsOn: parent })
  const render = (value: boolean, raw?: boolean) => renderToStaticMarkup(<FieldControl
    field={field} raw={raw} onChange={() => undefined} isQQ={false}
    dependencyReason={configDependencyReason(field, data, { [parent]: value })} />)
  expect(render(false)).toContain('disabled=""')
  expect(render(false)).toContain('checked=""')
  expect(render(false, false)).not.toContain('checked=""')
  expect(render(true, false)).not.toMatch(/disabled=|checked=/)
  expect(configDependencyReason(field, config(false), {})).toBe('需要先开启「子代理任务派发」。')
  expect(configDependencyReason(field, config(false), { [parent]: true })).toBeUndefined()
})
