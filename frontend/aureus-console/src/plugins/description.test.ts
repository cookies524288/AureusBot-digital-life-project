import { readFileSync } from 'node:fs'
import { expect, test } from 'vitest'

import { parseDescription } from './description'

interface Example {
  name: string
  pluginId: string
  description: unknown
  permissions: string[]
  valid: boolean
}

const cases: Example[] = JSON.parse(readFileSync(new URL('../../tests/plugin-descriptions.json', import.meta.url), 'utf8'))
test.each(cases)('shared declaration: $name', ({ pluginId, permissions, description, valid }) => {
  const parse = () => parseDescription(description, pluginId, permissions)
  if (valid) expect(parse).not.toThrow()
  else expect(parse).toThrow(/reading-list.*description/)
})

test('the example publishes scoped destinations and a mounted panel with no permission', () => {
  const file = new URL('../../examples/reading-list/entry.json', import.meta.url)
  const result = parseDescription(JSON.parse(readFileSync(file, 'utf8')), 'reading-list', [])
  expect(result.navigation[0].href).toBe('/extensions/reading-list/notes')
  expect(result.panels[0]).toMatchObject({ slot: 'plugins', pluginId: 'reading-list' })
  expect(result.readsStatus).toBe(false)
})

test('field limits count Unicode code points and retain literal whitespace', () => {
  const panel = (title: string, text: string) => parseDescription({
    schemaVersion: 1, panels: [{ id: 'p', slot: 'plugins', title, sections: [{ type: 'text', text }] }],
  }, 'test', [])
  const title = '📚'.repeat(80)
  const text = ' ' + '📕'.repeat(1999)
  expect(panel(title, text).panels[0]).toMatchObject({ title, sections: [{ text }] })
  expect(() => panel(title + 'a', text)).toThrow(/title/)
  for (const bad of [text + '1', '\ud800', '\udfff', ' \t']) expect(() => panel(title, bad)).toThrow(/text/)
})

test('enforces item, section, collection and identifier limits before publication', () => {
  const parse = (rows = 32, sections = 1, items = 1, length = 64) => parseDescription({
    schemaVersion: 1,
    routes: Array.from({ length: rows }, (_, i) => ({
      id: String(i).padStart(length, 'a'), path: '/extensions/a/' + i, template: 'settings', title: 'test',
      sections: Array(sections).fill({ type: 'facts', title: 'test', items: Array(items).fill({ label: 'test', value: 'x' }) }),
    })),
  }, 'a', [])
  expect(parse().routes).toHaveLength(32)
  expect(parse(1, 32, 64).routes[0].sections).toHaveLength(32)
  expect(() => parse(33)).toThrow(/routes/)
  expect(() => parse(1, 33)).toThrow(/sections/)
  expect(() => parse(1, 1, 65)).toThrow(/items/)
  expect(() => parse(1, 1, 1, 65)).toThrow(/id/)
})

test('refusal reports the field location without interpolating untrusted input', () => {
  const panel = { id: 'p', title: 'test', slot: 'plugins', sections: [{ type: 'unknown-user-text' }] }
  const parse = () => parseDescription({ schemaVersion: 1, panels: [panel] }, 'test', [])
  expect(parse).toThrow(/panels\[0\].sections\[0\].type/)
  expect(parse).not.toThrow(/unknown-user-text/)
})
