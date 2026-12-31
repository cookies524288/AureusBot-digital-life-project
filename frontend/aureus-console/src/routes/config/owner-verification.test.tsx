import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { OwnerVerification, type Challenge } from './owner-verification'
import { GroupModeration } from '../inbox/group-moderation'

test('维护员验证按签发时的账号显示转移影响、明确授权及撤销入口', () => {
  const render = (effect: Challenge['effect']) => renderToStaticMarkup(<OwnerVerification
    challenge={{ effect, account_id: '2345', command: 'test', expires_in: 300, challenge_id: 'fixture' }}
    issue={() => {}} finish={() => {}} />)
  for (const [effect, copy] of [['legacy', '历史归属不变'], ['transfer', '撤销权限不会还原这次转移'],
    ['new', '此账号将关联到你'], ['manual', '两种来源独立']] as const) {
    const html = render(effect)
    expect(html).toContain(copy)
    expect(html).toMatch(/<button[^>]*aria-label="确认授予 QQ 2345 维护员权限"[^>]*><span data-button-face="">确认<\/span><\/button>/)
    expect(html).toContain('查看维护员账号')
    expect(html).toMatch(/<button[^>]*aria-label="撤销验证码"[^>]*><span data-button-face=""><svg/)
  }
})

test('拒绝再入群仅在允许踢人时提供单独的选择', () => {
  const render = (saved: 'off' | 'kick' | 'kick_reject') => renderToStaticMarkup(<GroupModeration
    account="123" group="456" saved={saved} blocked={false} save={() => {}} />)
  expect(render('off')).not.toContain('踢人时允许拒绝对方再次入群')
  expect(render('kick')).toContain('踢人时允许拒绝对方再次入群')
  expect(render('kick')).not.toContain('checked=""')
  expect(render('kick_reject')).toContain('checked=""')
})
