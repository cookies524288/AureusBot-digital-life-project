import { expect, test } from 'vitest'

import type { Model, Provider } from './models-data'
import { generationFields, formatModelName, resolveAutoModelName } from './model-editor'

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

test('type and protocol switches keep hidden model values and apply only active edits', () => {
  const fields = new FormData()
  fields.set('temperature', '0.45')
  fields.set('max_tokens', '512')
  const saved = { temperature: 0.8, max_tokens: 90, web_search: true } as Model
  const responses = { protocol: 'openai_responses' } as Provider
  for (const kind of ['image_embedding', 'embedding', 'transcription'] as const) {
    expect(generationFields(kind, responses, fields, saved)).toEqual(saved)
  }
  expect(generationFields('reranker', responses, fields)).toEqual({ temperature: null, max_tokens: null, web_search: false })
  expect(generationFields('llm', responses, fields, saved)).toEqual({ temperature: 0.45, max_tokens: 512, web_search: false })
  expect(generationFields('llm', { protocol: 'openai' } as Provider, fields, saved).web_search).toBe(true)
  fields.set('web_search', 'on')
  expect(generationFields('llm', responses, fields, saved).web_search).toBe(true)
})
