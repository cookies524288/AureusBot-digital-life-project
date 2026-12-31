import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test, vi } from 'vitest'

import { AccountForm, PeopleCard, PersonEditor } from './people-view'
import type { PersonDetail } from './people-data'

const person: PersonDetail = {
  person_id: 7, name: '合成联系人', accounts: [['qq', '123']], account_count: 3, platform_count: 2,
  is_user: false, is_robot: false, robot_verified: false, robot_source: null, first_seen: '2026-11-30T00:00:00Z',
  special: false, affinity: 0, affinity_text: '合成好感描述', profile_summary: '合成画像摘要', profile_sections: ['过时备用画像'],
  profile_platforms: [{ platform: 'qq', summary: '最新画像' }, { platform: '', summary: '未知来源摘要' }],
  clues: ['<script>合成人物线索</script>'],
  links: [
    { platform: 'qq', account_id: '123', owner_person_id: 7, owner_name: '甲', direction: 'outgoing' },
    { platform: 'qq', account_id: '123', owner_person_id: 7, owner_name: '甲', direction: 'incoming' },
    { platform: 'web', account_id: '123', owner_person_id: 9, owner_name: '乙', direction: 'incoming' },
  ],
}

const renderEditor = (item: PersonDetail, editing = true, pending = false) =>
  renderToStaticMarkup(<PersonEditor person={item} editing={editing} pending={pending} save={vi.fn()} />)

test('概览显示关联组、零值好感、机器人来源与验证状态', () => {
  const markup = renderToStaticMarkup(<PeopleCard card={{ ...person, is_robot: true, robot_source: 'planner' }} open={vi.fn()} />)
  expect(markup).toContain('合成联系人')
  expect(markup).toContain('QQ')
  expect(markup).not.toContain('qq:123')
  expect(renderEditor(person)).toContain('qq:123')
  expect(markup).toContain('aria-label="合成联系人" aria-haspopup="dialog"')
  expect(markup).toContain('关联账号 3')
  expect(markup).toContain('平台 2')
  expect(markup).toContain('好感 0.0')
  expect(markup).toContain('规划器标记（未锁定）')
  expect(markup).toContain('合成画像摘要')
})

test.each([0, 1])('只有 %i 个账号时省去两项计数', count => {
  const card = { ...person, accounts: person.accounts.slice(0, count), account_count: count, platform_count: count }
  const markup = renderToStaticMarkup(<PeopleCard card={card} open={vi.fn()} />)
  expect(markup).toContain(count ? 'QQ' : '暂无账号')
  expect(markup).not.toMatch(/关联账号 [01]|平台 [01]/)
})

test('详情优先显示最新分平台画像、关联方向及人物线索，只允许单一关联拆分', () => {
  const markup = renderEditor(person)
  expect(markup).toContain('标记为机器人')
  expect(markup).not.toContain('标记后不再主动联系')
  expect(markup).toContain('qq：最新画像')
  expect(markup).toContain('未知平台：未知来源摘要')
  expect(markup).not.toContain('过时备用画像')
  expect(markup).toContain('合成好感描述')
  expect(markup).toContain('&lt;script&gt;合成人物线索&lt;/script&gt;')
  expect(markup).toContain('本人物关联')
  expect(markup).toContain('由其他人物关联')
  expect(markup.match(/<button[^>]*aria-label="拆分"/g)).toHaveLength(1)
  expect(markup.match(/暂不能在此拆分/g)).toHaveLength(2)
  expect(markup).not.toContain('href="/legacy#memory"')
})

test('真人、维护员、机器人与只读权限渲染不同操作，保存期间禁用编辑', () => {
  expect(renderEditor(person)).toContain('加入特别关心')
  expect(renderEditor({ ...person, special: true })).toContain('移出特别关心')
  expect(renderEditor({ ...person, is_user: true })).toContain('维护员账号可手动授权或通过 QQ 私聊验证')
  expect(renderEditor({ ...person, is_user: true })).not.toMatch(/<button|关联平台/)
  const robot = renderEditor({ ...person, is_robot: true })
  expect(robot).toContain('锁定机器人标记')
  expect(robot).toContain('取消机器人标记')
  expect(robot).toContain('不会检测身份')
  expect(robot).not.toContain('aria-label="加入特别关心"')
  expect(renderEditor({ ...person, is_robot: true, robot_verified: true })).not.toContain('aria-label="锁定机器人标记"')
  expect(renderEditor(person, false)).not.toMatch(/<button|关联平台/)
  const pending = renderEditor(person, true, true)
  expect(pending).toMatch(/<button[^>]*aria-label="关联账号"[^>]*type="submit"[^>]*disabled=""/)
  expect(pending).toMatch(/<button[^>]*aria-label="拆分"[^>]*type="button"[^>]*disabled=""/)
})

test('已锁定机器人标记登记沿用 qq 默认值、既有字段长度和键盘表单', () => {
  const markup = renderToStaticMarkup(<AccountForm action="register" defaultPlatform="qq" disabled={false} onAddress={vi.fn()} />)
  expect(markup).toMatch(/<input[^>]*maxLength="64"[^>]*value="qq"/)
  expect(markup).toContain('maxLength="200"')
  expect(markup).toMatch(/<button[^>]*data-decision="confirm"[^>]*aria-label="确认登记"[^>]*type="submit"[^>]*><span data-button-face="">确认<\/span><\/button>/)
})


test('自动画像与待确认草稿分别提供回退和审核操作', () => {
  const draft = { id: 2, summary: '合成草稿', recorded_at: '2026-12-05T00:00:00Z' }
  const current = { ...draft, id: 1, summary: '已发布画像', can_rollback: true }
  const updating = renderEditor({ ...person, profile_refresh: { pending: true } })
  expect(updating).toContain('自动画像等待重新生成')
  const pending = renderEditor({ ...person, profile_refresh: { draft } })
  expect(pending).toContain('qq：最新画像')
  expect(pending).toContain('待审核的自动画像草稿')
  expect(pending).toContain('合成草稿')
  expect(pending).toContain('采用草稿')
  expect(pending).toContain('忽略草稿')
  expect(pending).not.toContain('回退自动画像')
  const published = renderEditor({ ...person, profile_refresh: { current } })
  expect(published).toContain('已发布画像')
  expect(published).toContain('回退自动画像')
  expect(published).toContain('原始画像')
  expect(published).not.toContain('合成草稿')
})
