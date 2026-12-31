import { PreviewCard } from '../../ui/PreviewCard'
import { EditForm } from '../../ui/Editing'
import { type FormEvent, useState } from 'react'

import { Badge, DecisionButton, IconButton, Card, CardHeading, Disclosure, Facts, Field, Inline, Input, NavItem, Progress,
  Stack, Text } from '../../ui'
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
  return `${person.robot_source === 'planner' ? '规划器' : '维护员'}标记（${person.robot_verified ? '已锁定' : '未锁定'}）`
}

export function PeopleCard({ card, open }: { card: PersonCard; open: () => void }) {
  const platforms = [...new Set(card.accounts.map(([platform]) => platformLabel(platform)))]
  return <PreviewCard title={card.name} icon="people" aria-haspopup="dialog" onOpen={open}
    badges={<>{card.is_user && <Badge tone="ok">维护员</Badge>}{card.special && <Badge>特别关心</Badge>}</>}
    details={<>
      {platforms.length ? platforms.map(name => <Badge key={name}>{name}</Badge>) : '暂无账号'}
      {(card.account_count ?? 0) > 1 && Number.isInteger(card.platform_count) && <>
        <Badge>关联账号 {card.account_count}</Badge><Badge>平台 {card.platform_count}</Badge>
      </>}
      {card.is_robot && <Badge>{robotStatus(card)}</Badge>}
      <Badge>首次记录 {firstSeen(card)}</Badge>
    </>}
    progress={card.affinity === null ? '好感未启用' : <>好感 {card.affinity.toFixed(1)}
      <Progress aria-label={`${card.name}的好感`} max={100} value={card.affinity} /></>}
    body={card.profile_summary || '暂无画像'} />
}

export function AccountForm({ action, defaultPlatform = '', disabled, onAddress }: {
  action: 'link' | 'register'; defaultPlatform?: string; disabled: boolean; onAddress: (address: AccountAddress) => Promise<boolean>;
}) {
  const [platform, setPlatform] = useState(defaultPlatform)
  const [account, setAccount] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (disabled) return
    const address = { platform: platform.trim(), account_id: account.trim() }
    if (await onAddress(address)) {
      setPlatform(defaultPlatform)
      setAccount('')
    }
  }

  return <EditForm onSubmit={submit} actions={action === 'register'
    ? <DecisionButton choice="confirm" label="确认登记" type="submit" disabled={disabled} />
    : <IconButton icon="link" label="关联账号" type="submit" disabled={disabled} />}>
    <Field label="平台"><Input aria-label={action === 'link' ? '关联平台' : undefined} required maxLength={accountWidth.platform}
      disabled={disabled} value={platform} onChange={event => setPlatform(event.target.value)} /></Field>
    <Field label="账号"><Input aria-label={action === 'link' ? '关联账号' : undefined} required maxLength={accountWidth.accountId}
      disabled={disabled} value={account} onChange={event => setAccount(event.target.value)} /></Field>
  </EditForm>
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

  return <Stack>
    <Stack gap="sm"><CardHeading title="账号" />
      {person.is_robot && <Text>{robotStatus(person)}</Text>}
      {person.accounts.map((pair, index) => <Text key={index}>{pair.join(':')}</Text>)}</Stack>
    <Stack gap="sm"><CardHeading title="首次记录" /><Text>{firstSeen(person)}</Text></Stack>
    <Stack gap="sm"><CardHeading title="好感" /><Text>{person.affinity_text}</Text></Stack>
    <Stack gap="sm"><CardHeading title="画像" />
      {person.profile_refresh?.pending && <Text>画像依据已更新，自动画像等待重新生成。</Text>}
      {currentProfile ? <>
        <Text>{person.profile_summary || currentProfile.summary}</Text>
        {person.profile_summary && person.profile_summary !== currentProfile.summary &&
          <Text>本账号自动画像：{currentProfile.summary}</Text>}
        {currentProfile.can_rollback && <Inline justify="end"><IconButton icon="undo" label="回退自动画像" type="button" disabled={pending}
          onClick={() => setReview({ version: currentProfile.id, action: 'rollback' })} /></Inline>}
        {!!profiles.length && <Disclosure summary="原始画像">{profiles.map((profile, index) => <Text key={index}>{profile}</Text>)}</Disclosure>}
      </> : profiles.length ? profiles.map((profile, index) => <Text key={index}>{profile}</Text>) : <Text>{person.profile_summary || '暂无画像'}</Text>}
      {draft && <Stack gap="sm">
        <CardHeading level={4} title="待审核的自动画像草稿" />
        <Text>{draft.summary}</Text>
        <Inline justify="end" gap="sm">
          <IconButton icon="check" label="采用草稿" type="button" disabled={pending} onClick={() => setReview({ version: draft.id, action: 'adopt' })} />
          <IconButton icon="close" label="忽略草稿" type="button" disabled={pending} onClick={() => setReview({ version: draft.id, action: 'ignore' })} />
        </Inline>
      </Stack>}
    </Stack>
    {review && <ConfirmDialog open title={reviewLabel[review.action]}
      message={<Text>确认更新这位人物的自动画像？</Text>} pending={pending}
      onCancel={() => setReview(undefined)} onConfirm={async () => {
        if (review && await save({ kind: 'profile-refresh', personId: person.person_id, ...review })) setReview(undefined)
      }} />}
    <Stack gap="sm"><CardHeading title="跨平台关联" />{person.is_user ? <><Text>维护员账号可手动授权或通过 QQ 私聊验证。</Text><NavItem href="/persona#owner-accounts">管理维护员账号</NavItem></> : <>
      {person.links.length === 0 && <Text>暂无关联账号。</Text>}
      {person.links.map((link, index) => {
        const unique = counts.get(accountKey(link)) === 1
        return <Card key={index}>
          <Facts items={[
            { label: '账号', value: <>{link.platform}:{link.account_id}</> },
            { label: '原归属人', value: link.owner_name },
            { label: '方向', value: link.direction === 'incoming' ? '由其他人物关联' : '本人物关联' },
          ]} />
          {unique ? permissions.link && <Inline justify="end"><IconButton icon="unlink" label="拆分" type="button" disabled={pending}
            onClick={() => void save({ kind: 'unlink', personId: person.person_id, address: link })} /></Inline>
            : <Text>此账号有多条关联，暂不能在此拆分。</Text>}
        </Card>
      })}
      {permissions.link && <AccountForm action="link" disabled={pending}
        onAddress={address => save({ kind: 'link', personId: person.person_id, address })} />}
    </>}</Stack>
    {person.clues.length > 0 && <Stack gap="sm"><CardHeading title="人物线索" />{person.clues.map((clue, index) => <Text key={index}>{clue}</Text>)}</Stack>}
    {permissions.robot && person.is_robot && <Text>锁定后不会自动取消标记，也不会检测身份。取消后需手动加回特别关心。</Text>}
    {confirmMark && permissions.robot && <ConfirmDialog open title="将这位联系人标记为机器人？"
      message={<Text>{person.special ? '将移出特别关心并停止主动联系。取消机器人标记后，需要手动加回特别关心。'
        : '标记后不再主动联系。'}</Text>}
      confirmLabel="确认标记" pending={pending} onCancel={() => setConfirmMark(false)}
      onConfirm={async () => {
        if (await save({ kind: 'robot', personId: person.person_id, robot: true, verified: false })) setConfirmMark(false)
      }} />}
    <Inline justify="end">
      {permissions.special && <IconButton icon={person.special ? 'starOff' : 'star'} label={person.special ? '移出特别关心' : '加入特别关心'} type="button"
        disabled={pending}
        onClick={() => void save({ kind: 'special', personId: person.person_id, special: !person.special })} />}
      {permissions.robot && <>
        {!person.is_robot && <IconButton icon="robot" label="标记为机器人" type="button" disabled={pending} onClick={() => setConfirmMark(true)} />}
        {person.is_robot && !person.robot_verified &&
          <IconButton icon="lock" label="锁定机器人标记" type="button" disabled={pending} onClick={() => robot(true, true)} />}
        {person.is_robot && <IconButton icon="robotOff" label="取消机器人标记" type="button" disabled={pending} onClick={() => robot(false, false)} />}
      </>}
    </Inline>
  </Stack>
}
