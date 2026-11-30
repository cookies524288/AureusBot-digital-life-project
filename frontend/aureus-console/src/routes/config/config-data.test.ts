import { expect, test } from 'vitest'

import { configFields, nestedChanges, parseConfigValue, searchConfig, type ConfigData } from './config-data'

test('补图阈值由schema控制；通用与QQ分区可共同搜索，写回真实配置节', () => {
  const data: ConfigData = {
    exists: true, readonly: ['config_version'], password_sections: [], no_default: [],
    config: { config_version: 1, log_level: 'INFO', heartbeat: { qq_emoji_followup_threshold: 0.25 } },
    schema: { properties: {
      config_version: { type: 'integer', const: 1 },
      log_level: { type: 'string', enum: ['INFO', 'DEBUG'], default: 'INFO' },
      heartbeat: { $ref: '#/$defs/Heartbeat' },
    }, $defs: { Heartbeat: { properties: {
      qq_emoji_followup_threshold: { type: 'number', minimum: 0, maximum: 1, default: 0.25 },
    } } } },
  }
  const fields = configFields(data, true)
  const threshold = fields.find(item => item.key === 'heartbeat.qq_emoji_followup_threshold')!
  expect(fields.find(item => item.key === 'config_version')).toMatchObject({ readonly: true, canRestore: false })
  expect(searchConfig(fields, '补图 匹配阈值', true)).toEqual([
    { key: threshold.key, tab: 'qq', title: '补图匹配阈值 · QQ 设置 · 表情' },
  ])
  expect(searchConfig(fields, 'log_level', true)).toEqual([{ key: 'log_level', tab: '', title: '日志级别 · 通用' }])
  expect(threshold).toMatchObject({ original: 0.25, tab: 'qq', canRestore: true })
  expect(parseConfigValue(threshold, '0.7')).toEqual({ value: 0.7 })
  expect(parseConfigValue(threshold, '1.1').error).toBeTruthy()
  expect(nestedChanges({ log_level: 'DEBUG', [threshold.key]: 0.7 }))
    .toEqual({ log_level: 'DEBUG', heartbeat: { qq_emoji_followup_threshold: 0.7 } })
})

test('QQ 补图与斗图冷却分别显示有效值，并按真实配置键保存', () => {
  const cooldown = { type: 'number', minimum: 0, maximum: 86400 }
  const data: ConfigData = {
    exists: true, readonly: [], password_sections: [], no_default: [],
    config: { heartbeat: { qq_emoji_followup_cooldown_seconds: 75, qq_emoji_duel_cooldown_seconds: 75 } },
    schema: { properties: { heartbeat: { $ref: '#/$defs/HeartbeatConfig' } }, $defs: { HeartbeatConfig: { properties: {
      qq_emoji_followup_cooldown_seconds: { ...cooldown, default: 60 },
      qq_emoji_duel_cooldown_seconds: { ...cooldown, default: 180 },
    } } } },
  }
  for (const full of [false, true]) {
    const fields = configFields(data, full)
    const followup = fields.find(field => field.key === 'heartbeat.qq_emoji_followup_cooldown_seconds')!
    const duel = fields.find(field => field.key === 'heartbeat.qq_emoji_duel_cooldown_seconds')!
    expect(followup).toMatchObject({ title: '正文补图冷却（秒）', original: 75, defaultValue: 60, tab: 'qq', readonly: false, canRestore: true })
    expect(duel).toMatchObject({ title: '自动斗图冷却（秒）', original: 75, defaultValue: 180, tab: 'qq', readonly: false, canRestore: true })
    expect(parseConfigValue(duel, '86401').error).toBeTruthy()
    expect(nestedChanges({ [followup.key]: parseConfigValue(followup, '0').value }))
      .toEqual({ heartbeat: { qq_emoji_followup_cooldown_seconds: 0 } })
    expect(nestedChanges({ [duel.key]: parseConfigValue(duel, '210.5').value }))
      .toEqual({ heartbeat: { qq_emoji_duel_cooldown_seconds: 210.5 } })
  }
})
