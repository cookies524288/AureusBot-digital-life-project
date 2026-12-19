import { expect, test } from 'vitest'

import { formatModelName, resolveAutoModelName } from './model-editor'

test('formatModelName prefixes identifier with provider when available', () => {
  expect(formatModelName('openai', 'gpt-5')).toBe('[openai]gpt-5')
  expect(formatModelName('合成厂商', 'fixture-model')).toBe('[合成厂商]fixture-model')
  expect(formatModelName('', 'gpt-5')).toBe('gpt-5')
})

test('resolveAutoModelName fills empty names and tracks automatic names while adding', () => {
  expect(resolveAutoModelName('', 'openai', '', 'openai', 'gpt-5', true)).toBe('[openai]gpt-5')
  expect(resolveAutoModelName('   ', 'openai', '', 'openai', 'gpt-5', true)).toBe('[openai]gpt-5')
  expect(resolveAutoModelName('[openai]gpt-5', 'openai', 'gpt-5', 'openai', 'gpt-5-mini', true)).toBe('[openai]gpt-5-mini')
  expect(resolveAutoModelName('[openai]gpt-5', 'openai', 'gpt-5', 'azure', 'gpt-5', true)).toBe('[azure]gpt-5')
})

test('resolveAutoModelName preserves custom names and existing names during edit', () => {
  expect(resolveAutoModelName('主力模型', 'openai', 'gpt-5', 'openai', 'gpt-5-mini', true)).toBe('主力模型')
  expect(resolveAutoModelName('主力模型', 'openai', 'gpt-5', 'azure', 'gpt-5', true)).toBe('主力模型')
  expect(resolveAutoModelName('[openai]gpt-5', 'openai', 'gpt-5', 'openai', 'gpt-5-mini', false)).toBe('[openai]gpt-5')
  expect(resolveAutoModelName('', 'openai', 'gpt-5', 'openai', 'gpt-5-mini', false)).toBe('[openai]gpt-5-mini')
})
