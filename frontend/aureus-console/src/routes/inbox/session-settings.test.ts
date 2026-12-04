import { expect, test } from 'vitest'
import { sessionSettingsPath } from './session-settings'

test('session settings use the complete route and the backend empty-group convention', () => {
  const base = '/api/sessions/'
  const terminal = sessionSettingsPath({ platform: 'terminal', account_id: '', kind: 'local', recipient_id: 'local', temporary_group_id: null })
  const temporary = sessionSettingsPath({ platform: 'qq', account_id: 'bot', kind: 'private', recipient_id: '42', temporary_group_id: '12' })
  expect(decodeURIComponent(terminal.slice(base.length))).toBe('["terminal","","local","local",""]')
  expect(decodeURIComponent(temporary.slice(base.length))).toBe('["qq","bot","private","42","12"]')
})
