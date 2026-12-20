import { Icon } from '../../ui/icons/Icon'
import { type FormEvent, useState } from 'react'

import { Badge, Button, Card, Disclosure, Field, Input, NoticeSurface, Progress } from '../../ui'
import { ConfirmDialog } from '../../ui/ConfirmDialog'

import { accountKey, accountWidth, linkCounts, personActions, type AccountAddress, type PeopleChange,
  type PersonCard, type PersonDetail, type ProfileReviewAction } from './people-data'

const firstSeenFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
const platformLabel = (name: string) => ({ qq: 'QQ', web: '网页', terminal: '终端' } as Record<string, string>)[name] ?? name

function firstSeen(person: PersonCard) {
  const date = new Date(person.first_seen)
  return Number.isFinite(date.getTime()) ? firstSeenFormat.format(date) : person.first_seen
}

function robotStatus(person: PersonCard) {
  return `${person.robot_source === 'planner' ? '规划器' : '维护者'}标记 · ${person.robot_verified ? '已锁定' : '未锁定'}`
}

function linkedAccounts(person: PersonCard) {
  if (Number.isInteger(person.account_count) && Number.isInteger(person.platform_count)) {
    return `已关联 ${person.account_count} 个账号 · ${person.platform_count} 个平台`
  }
}

export function PeopleCard({ card, open }: { card: PersonCard; open: () => void }) {
  return <li className="ui-card people-card">
    <button type="button" className="ui-nav-item people-card-open" aria-label={card.name} aria-haspopup="dialog" onClick={open}>
      <span className="people-card-heading">
        <Icon name="people" /><strong className="people-card-title">{card.name}</strong>
        {card.is_user && <Badge tone="ok">主人</Badge>}{card.special && <Badge>特别关心</Badge>}
        <Icon name="chevronRight" />
      </span>
      <span className="people-accounts">{[...new Set(card.accounts.map(([platform]) => platformLabel(platform)))].join(' · ') || '暂无账号'}</span>
      <span className="people-card-status">{[linkedAccounts(card), card.is_robot && robotStatus(card)].filter(Boolean).join(' · ')}</span>
      <span className="people-affinity">
        {card.affinity === null ? '好感未启用' : <>好感 {card.affinity.toFixed(1)}
          <Progress aria-label={`${card.name}的好感`} max={100} value={card.affinity} /></>}
      </span>
      <span className="people-first-seen">首次记录 · {firstSeen(card)}</span>
      <span className="people-summary">{card.profile_summary || '暂无画像'}</span>
    </button>
  </li>
}

export function AccountForm({ label, defaultPlatform = '', disabled, onAddress }: {
  label: string; defaultPlatform?: string; disabled: boolean; onAddress: (address: AccountAddress) => Promise<boolean>;
}) {
  const [platform, setPlatform] = useState(defaultPlatform)
  const [account, setAccount] = useState('')
  const [validation, setValidation] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled) return
    const address = { platform: platform.trim(), account_id: account.trim() }
    if (!address.platform || !address.account_id) {
      setValidation('请填写平台和账号。')
      return
    }
    setValidation('')
    if (await onAddress(address)) {
      setPlatform(defaultPlatform)
      setAccount('')
    }
  }

  return <form className="people-account-form" onSubmit={submit}>
    <Field label="平台"><Input aria-label={label === '关联账号' ? '关联平台' : undefined} required maxLength={accountWidth.platform}
      disabled={disabled} value={platform} onChange={event => setPlatform(event.target.value)} /></Field>
    <Field label="账号"><Input aria-label={label === '关联账号' ? '关联账号' : undefined} required maxLength={accountWidth.accountId}
      disabled={disabled} value={account} onChange={event => setAccount(event.target.value)} /></Field>
    <Button type="submit" disabled={disabled}>{label}</Button>
    {validation && <NoticeSurface tone="danger">{validation}</NoticeSurface>}
  </form>
}

export function PersonEditor({ person, editing, pending, save }: {
  person: PersonDetail; editing: boolean; pending: boolean; save: (change: PeopleChange) => Promise<boolean>;
}) {
  const [confirmMark, setConfirmMark] = useState(false)
  const [review, setReview] = useState<{ version: number; action: ProfileReviewAction }>()
  const currentProfile = person.profile_refresh?.current
  const draft = person.profile_refresh?.draft
  const reviewLabel = { adopt: '采用草稿', ignore: '忽略草稿', rollback: '回退自动画像' }
  const permissions = personActions(person, editing)
  const counts = linkCounts(person.links)
  const profiles = person.profile_platforms?.map(profile => `${profile.platform || '未知平台'}：${profile.summary}`)
    ?? person.profile_sections
  const robot = (enabled: boolean, verified: boolean) => {
    void save({ kind: 'robot', personId: person.person_id, robot: enabled, verified })
  }

  return <div className="people-details">
    <section className="ui-panel"><h3>账号</h3>
      {person.is_robot && <p>{robotStatus(person)}</p>}
      {person.accounts.map((pair, index) => <p key={index}>{pair.join(':')}</p>)}</section>
    <section className="ui-panel"><h3>首次记录</h3><p>{firstSeen(person)}</p></section>
    <section className="ui-panel"><h3>好感</h3><p>{person.affinity_text}</p></section>
    <section className="ui-panel"><h3>画像</h3>
      <p>在这里审核自动画像。历史画像的别名、正文和证据请到长期记忆中检修，先预览再应用。</p>
      {person.profile_refresh?.pending && <p>画像依据已更新，自动画像等待重新生成。</p>}
      {currentProfile ? <>
        <p>{person.profile_summary || currentProfile.summary}</p>
        {person.profile_summary && person.profile_summary !== currentProfile.summary &&
          <p>本账号自动画像：{currentProfile.summary}</p>}
        {currentProfile.can_rollback && <Button type="button" disabled={pending}
          onClick={() => setReview({ version: currentProfile.id, action: 'rollback' })}>回退自动画像</Button>}
        {!!profiles.length && <Disclosure summary="原始画像">{profiles.map((profile, index) => <p key={index}>{profile}</p>)}</Disclosure>}
      </> : profiles.length ? profiles.map((profile, index) => <p key={index}>{profile}</p>) : <p>{person.profile_summary || '暂无画像'}</p>}
      {draft && <div>
        <h4>待审核的自动画像草稿</h4>
        <p>{draft.summary}</p>
        <Button type="button" disabled={pending} onClick={() => setReview({ version: draft.id, action: 'adopt' })}>采用草稿</Button>
        <Button type="button" disabled={pending} onClick={() => setReview({ version: draft.id, action: 'ignore' })}>忽略草稿</Button>
      </div>}
    </section>
    {review && <ConfirmDialog open title={reviewLabel[review.action]}
      message={<p>确认更新这位人物的自动画像？</p>} pending={pending}
      onCancel={() => setReview(undefined)} onConfirm={async () => {
        if (review && await save({ kind: 'profile-refresh', personId: person.person_id, ...review })) setReview(undefined)
      }} />}
    <section className="ui-panel"><h3>跨平台关联</h3>{person.is_user ? <p>主人账号可手动授权或通过 QQ 私聊验证。请到<a href="/persona#owner-accounts">人设 · 主人账号</a>查看授权来源或撤销权限。</p> : <>
      {person.links.length === 0 && <p>暂无关联账号。</p>}
      {person.links.map((link, index) => {
        const unique = counts.get(accountKey(link)) === 1
        return <Card className="people-link" key={index}>
          <p>{link.platform}:{link.account_id} · 原主人：{link.owner_name} · {link.direction === 'incoming' ? '由其他人物关联' : '本人物关联'}</p>
          {unique ? permissions.link && <Button type="button" disabled={pending}
            onClick={() => void save({ kind: 'unlink', personId: person.person_id, address: link })}>拆分</Button>
            : <p>此账号有多条关联，暂不能在此拆分。</p>}
        </Card>
      })}
      {permissions.link && <AccountForm label="关联账号" disabled={pending}
        onAddress={address => save({ kind: 'link', personId: person.person_id, address })} />}
    </>}</section>
    {person.clues.length > 0 && <section className="ui-panel"><h3>人物线索</h3>{person.clues.map((clue, index) => <p key={index}>{clue}</p>)}</section>}
    {permissions.robot && <p>{person.is_robot
      ? '锁定可防止系统自动取消机器人标记，不会检测身份。手动取消标记后，如有需要请重新加入特别关心。'
      : '标记后不再主动联系，已有的特别关心也会移除。'}</p>}
    {confirmMark && permissions.robot && <ConfirmDialog open title="将这位联系人标记为机器人？"
      message={<p>将移出特别关心并停止主动联系。取消机器人标记后，需要手动加回特别关心。</p>}
      confirmLabel="确认标记" pending={pending} onCancel={() => setConfirmMark(false)}
      onConfirm={async () => {
        if (await save({ kind: 'robot', personId: person.person_id, robot: true, verified: false })) setConfirmMark(false)
      }} />}
    <div className="people-actions">
      {permissions.special && <Button type="button" disabled={pending}
        onClick={() => void save({ kind: 'special', personId: person.person_id, special: !person.special })}>
        {person.special ? '移出特别关心' : '加入特别关心'}</Button>}
      {permissions.robot && <>
        {!person.is_robot && <Button type="button" disabled={pending} onClick={() => person.special ? setConfirmMark(true) : robot(true, false)}>标记为机器人</Button>}
        {person.is_robot && !person.robot_verified &&
          <Button type="button" disabled={pending} onClick={() => robot(true, true)}>锁定机器人标记</Button>}
        {person.is_robot && <Button type="button" disabled={pending} onClick={() => robot(false, false)}>取消机器人标记</Button>}
      </>}
    </div>
  </div>
}
