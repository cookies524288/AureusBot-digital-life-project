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
