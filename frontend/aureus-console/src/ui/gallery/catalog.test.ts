/// <reference types="vite/client" />
import { readFileSync } from 'node:fs'
import { expect, test } from 'vitest'

import { MOTION_SLOT_NAMES } from '../motion/presets'
import { pickerGroups } from '../Picker'
import { examples, pluginExamples, slotLabels } from './catalog'

// Eager loading is test-only. Compare public names with the compiled component modules.
const modules = import.meta.glob<Record<string, unknown>>([
  '../*.tsx', '../icons/*.tsx', '!../*.test.tsx', '!../icons/*.test.tsx',
  '../index.ts', '../editors.ts', '../threads.ts', '../streams.ts',
], { eager: true })
const entries = new Map(Object.entries(modules).map(([path, exports]) => [
  path.replace(/^\.\.\//, 'ui/').replace(/(?:\/index)?\.tsx?$/, ''), exports,
]))

test('所有共享组件和聚合入口与索引一致，公开名称能从标注的入口直接导入', () => {
  const indexed = new Set(examples.map(item => item.label))
  for (const [entry, exports] of entries) {
    for (const name of Object.keys(exports)) {
      if (name === 'PageFrameContext') continue
      if (entry !== 'ui' && !/^[A-Z][A-Za-z0-9]+$/.test(name)) continue
      expect(indexed.has(name), entry + ': ' + name).toBe(true)
    }
  }
  for (const example of examples) {
    if (example.entry === 'ui/motion/presets') continue
    expect(entries.get(example.entry), example.entry + ': ' + example.label).toHaveProperty(example.label)
  }
})

test('每一项均指向实际组件示例或其组合父级', () => {
  const containing: Record<string, string> = {
    TooltipHost: 'FieldHelp', ModalSurface: 'Dialog', Board: 'DashboardPage', PickerPanel: 'Picker',
    DirectoryEntries: 'DirectoryEditor', DirectoryDetail: 'ResourcePage', FixedToolbar: 'ConversationPage',
    Navigation: 'AppShell', ShellIcon: 'AppShell', BrandMark: 'AppShell', ScrollEdge: 'BoundedFeed',
    TileFace: 'DashboardCard', PanelOutlet: 'ResourcePage', TabStrip: 'Tabs', useTabIndicator: 'Tabs', useTileTracking: 'FlowBoard',
  }
  for (const item of examples) {
    if (item.entry === 'ui/motion/presets') continue
    const source = readFileSync(new URL('./' + item.sample + '.tsx', import.meta.url), 'utf8')
    expect(source, item.label).toMatch(new RegExp(`<${containing[item.label] ?? item.label}\\b`))
  }
  const motions = examples.filter(item => item.entry === 'ui/motion/presets')
  expect(motions.map(item => item.target).sort()).toEqual([...MOTION_SLOT_NAMES].sort())
  for (const { label, description } of motions) expect(slotLabels[label as keyof typeof slotLabels]).toBe(description)
})

test('同名部件、插件字段和长名称各自可用键盘定位，普通选择器保留原顺序', () => {
  const all = examples.concat(pluginExamples)
  expect(new Set(all.map(item => item.value)).size).toBe(all.length)
  for (const item of all) {
    const result = [...pickerGroups(all, item.label, true).values()].flat()
    expect(result[0]).toBe(item)
  }
  expect([...pickerGroups(all, 'text').values()].flat()[0].label).toBe('Text')
  expect([...pickerGroups(all, '  tExT ', true).values()].flat()[0].label).toBe('Text')
  expect([...pickerGroups(all, '示例缺失', true).values()]).toEqual([])
  expect(pluginExamples.map(item => item.value)).toEqual([
    'routes', 'navigation', 'panels', 'settings', 'commands', 'resource', 'status', 'facts', 'text',
    'actions', 'open_route', 'open_plugins', 'refresh_status', 'incremental_updates', 'console.read',
  ])
})
