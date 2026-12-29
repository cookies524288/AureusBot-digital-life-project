import { QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { createConsoleQueryClient } from '../../lib/query'
import { SessionSettingsDialog, sessionSettingsPath } from './session-settings'

test('session settings use the complete route and the backend empty-group convention', () => {
  const base = '/api/sessions/'
  const terminal = sessionSettingsPath({ platform: 'terminal', account_id: '', kind: 'local', recipient_id: 'local', temporary_group_id: null })
  const temporary = sessionSettingsPath({ platform: 'qq', account_id: 'bot', kind: 'private', recipient_id: '42', temporary_group_id: '12' })
  expect(decodeURIComponent(terminal.slice(base.length))).toBe('["terminal","","local","local",""]')
  expect(decodeURIComponent(temporary.slice(base.length))).toBe('["qq","bot","private","42","12"]')
})

test('session settings dialog renders loading state when opened', () => {
  const markup = renderToStaticMarkup(
    createElement(QueryClientProvider, { client: createConsoleQueryClient() }, createElement(SessionSettingsDialog, {
      conversation: { platform: 'qq', account_id: 'bot', kind: 'group', recipient_id: '42', temporary_group_id: null },
      open: true,
      onOpenChange: () => {},
    })),
  )
  expect(markup).toContain('正在读取会话设置…')
  expect(markup).not.toContain('ui-region-feedback')
})
