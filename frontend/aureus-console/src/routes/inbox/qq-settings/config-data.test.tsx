import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { createConsoleQueryClient } from '../../../lib/query'
import { configFields, configKey, nestedChanges, parseConfigValue } from '../../config/config-data'
import type { ConfigData } from '../../config/config-data'
import RuntimeSettings from '../../config/settings'
import QQSettings from './index'

const meta = (title: string, group: string, tab = 'qq') => ({ 'x-aureus-meta': { title, hint: '', tab, group } })

const sample: ConfigData = {
  biochemical_sources: {}, chat_meme_glossary_count: 0,
  exists: true, readonly: ['qq.endpoint', 'heartbeat.chat_meme_glossary'], no_default: [], password_sections: ['web'],
  config: { qq: { endpoint: 'ws://synthetic.invalid', poke_cooldown_seconds: 30 }, qzone: { enabled: false },
    heartbeat: { qq_emoji_followup_enabled: false, qq_reaction_allowed_ids: ['66'], quote_distance_threshold: 8, chat_meme_glossary: {} },
    web: { qq_avatars_enabled: false } },
  schema: { properties: { qq: { $ref: '#/$defs/QQ' }, qzone: { $ref: '#/$defs/Qzone' }, heartbeat: { $ref: '#/$defs/Heartbeat' }, web: { $ref: '#/$defs/Web' } },
    $defs: { Qzone: { properties: { enabled: { type: 'boolean', default: false, ...meta('启用空间', 'qzone', 'qzone') } } }, QQ: { properties: { endpoint: { type: 'string', default: '', ...meta('QQ 网关地址', 'connection') },
      poke_cooldown_seconds: { type: 'number', exclusiveMinimum: 0, maximum: 60, default: 30, ...meta('戳一戳冷却（秒）', 'actions') },
      token_key: { type: 'string' } } }, Heartbeat: { properties: { qq_emoji_followup_enabled: { type: 'boolean', default: false, ...meta('正文后补发表情', 'emoji', 'heartbeat') },
      quote_distance_threshold: { type: 'integer', minimum: 1, maximum: 100, default: 8, ...meta('自动引用消息距离', '', 'heartbeat') },
      qq_reaction_allowed_ids: { type: 'array', default: [], ...meta('随机贴表情白名单', 'actions') }, chat_meme_glossary: { type: 'object', default: {}, ...meta('自定义梗词典', 'tools', 'heartbeat') } } },
      Web: { properties: { qq_avatars_enabled: { type: 'boolean', default: false, ...meta('平台会话 QQ 头像', 'scope') } } } } },
}

test('全局设置和 QQ 设置各自保留草稿、校验错误和密码提示', () => {
  const client = createConsoleQueryClient()
  client.setQueryData(configKey, sample)
  const settings = (global: boolean) => renderToStaticMarkup(
    <QueryClientProvider client={client}>
      {global ? <RuntimeSettings /> : <QQSettings onBack={() => undefined} />}
    </QueryClientProvider>,
  )
  client.setQueryData(['config', 'draft', 'qq'], {
    raw: { 'web.qq_avatars_enabled': true, 'heartbeat.qq_reaction_allowed_ids': '01' },
    values: { 'web.qq_avatars_enabled': true }, errors: { 'heartbeat.qq_reaction_allowed_ids': '表情格式错误' },
  })
  expect(settings(false)).toContain('未保存 2 项')
  expect(settings(false)).toContain('当前网页密码')
  expect(settings(false)).toContain('表情格式错误')
  expect(settings(true)).toContain('未保存 0 项')
  expect(settings(true)).not.toContain('当前网页密码')
  client.setQueryData(['config', 'draft', 'global'], {
    raw: { 'heartbeat.quote_distance_threshold': '2' },
    values: { 'heartbeat.quote_distance_threshold': 2 }, errors: {},
  })
  expect(settings(true)).toContain('未保存 1 项')
  expect(settings(true)).not.toContain('表情格式错误')
  expect(settings(false)).toContain('未保存 2 项')
  client.clear()
})

test('从已提供的真实schema只展示旧QQ白名单，保留跨节分组与只读', () => {
  const fields = configFields(sample, false, true)
  expect(fields).toHaveLength(5)
  expect(fields.find(field => field.key === 'qq.token_key')).toBeUndefined()
  expect(fields.some(field => field.key === 'heartbeat.qq_emoji_selection_enabled')).toBe(false)
  expect(fields.find(field => field.key === 'qq.endpoint')).toMatchObject({ readonly: true, canRestore: false })
  expect(fields.find(field => field.key === 'web.qq_avatars_enabled')?.group).toBe('scope')
  expect(fields.find(field => field.key === 'qzone.enabled')?.group).toBe('qzone')
  expect(configFields(sample, true).find(field => field.key === 'heartbeat.quote_distance_threshold')?.tab).toBe('heartbeat')
  expect(configFields(sample, true).find(field => field.key === 'heartbeat.quote_distance_threshold')?.group).toBe('')
  expect(fields.find(field => field.key === 'heartbeat.qq_emoji_followup_enabled')).toBeUndefined()
  expect(fields.find(field => field.key === 'heartbeat.qq_reaction_allowed_ids')?.group).toBe('actions')
  expect(configFields(sample, true).find(field => field.key === 'heartbeat.chat_meme_glossary')?.tab).toBe('heartbeat')
})

test('数值验证覆盖整数、闭区间及开区间，不把非法输入送出', () => {
  const integer = configFields(sample, true).find(field => field.key === 'heartbeat.quote_distance_threshold')!
  for (const raw of ['', '0', '1.1', '101', 'NaN']) expect(parseConfigValue(integer, raw).error).toBeTruthy()
  expect(parseConfigValue(integer, '100')).toEqual({ value: 100 })
  const decimal = configFields(sample, false, true).find(field => field.key === 'qq.poke_cooldown_seconds')!
  expect(parseConfigValue(decimal, '0').error).toBeTruthy()
  expect(parseConfigValue(decimal, '0.5')).toEqual({ value: 0.5 })
})

test('QQ原生贴表情数组校验原格式，跨节保存不改TOML节名', () => {
  const field = configFields(sample, false, true).find(item => item.key === 'heartbeat.qq_reaction_allowed_ids')!
  expect(parseConfigValue(field, '76， 66 182')).toEqual({ value: ['76', '66', '182'] })
  expect(parseConfigValue(field, '')).toEqual({ value: [] })
  for (const raw of ['01', '12345678901', '-1', '1.5']) expect(parseConfigValue(field, raw).error).toBeTruthy()
  expect(nestedChanges({ 'qq.poke_cooldown_seconds': 20, 'heartbeat.qq_emoji_followup_enabled': true, 'web.qq_avatars_enabled': true }))
    .toEqual({ qq: { poke_cooldown_seconds: 20 }, heartbeat: { qq_emoji_followup_enabled: true }, web: { qq_avatars_enabled: true } })
})

test('QQ设置保留六组、只读词典、空草稿隐藏密码且无全站重置', () => {
  const client = createConsoleQueryClient()
  client.setQueryData(configKey, sample)
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><QQSettings onBack={() => undefined} /></QueryClientProvider>)
  for (const title of ['连接与账号', '会话范围', 'QQ 原生动作', 'QQ 空间', '高级与排障']) expect(html).toContain(`aria-label="${title}"`)
  expect(html).not.toContain('当前网页密码')
  expect(html).not.toContain('恢复全部默认设置')
  expect(html).not.toContain('恢复全站')
  expect(html).not.toContain('恢复受保护设置')
  expect(html).not.toContain('恢复 QQ 默认')
  expect(html).not.toContain('正文后补发表情')
  expect(html).not.toContain('token_key')
  client.clear()
})
