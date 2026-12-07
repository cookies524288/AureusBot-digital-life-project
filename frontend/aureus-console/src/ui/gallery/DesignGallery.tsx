import { useEffect, useId, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'

import {
  Badge, Button, ButtonGroup, Card, ConfirmDialog, Dialog, Disclosure, Divider, Drawer, EmptyState,
  Field, FilePicker, FormRow, Grid, Inline, Input, ListRow, NavItem, NoticeSurface, PageFrame, PageHeader, Pager,
  Panel, Progress, SearchField, Section, Select, Stack, Switch, Tabs, Textarea,
} from '..'
import { densityLabels, type Density } from '../../lib/density'
import { currentTheme, subscribeTheme } from '../../lib/theme'
import { NoticeCard } from '../../notices/NoticeCard'
import { Icon } from '../icons/Icon'
import { ICON_NAMES } from '../icons/registry'
import { startRouteEntrance } from '../motion/controller'
import {
  currentMotionPreset, MOTION_SLOT_NAMES, MOTION_SLOTS, motionPresetAttributes,
  type MotionPreset, type MotionSlot,
} from '../motion/presets'
import './gallery.css'

type PreviewTheme = 'light' | 'dark'
type MotionPlayback = { slot: MotionSlot; preset: MotionPreset<MotionSlot>; run: number }

const slotLabels: Record<MotionSlot, string> = {
  'route-enter': '切页入场',
  'dialog-enter': '弹窗入场',
  'drawer-enter': '抽屉入场',
  press: '按钮按压',
  notice: '通知与倒计时',
  'status-pulse': '状态脉冲',
  'activity-blink': '活动闪烁',
  'flow-dash': '连线流动',
  'ambient-orbit': '星盘波纹',
  'nav-expand': '导航展开',
  'card-hover': '卡片表面',
  'tab-switch': '面板切换',
  'control-feedback': '控件反馈',
  'item-enter': '条目入场',
}
const reducedMotionQuery = '(prefers-reduced-motion: reduce)'
const previewNoticeDurationMs = 2000

function subscribeReducedMotion(change: () => void) {
  const preference = matchMedia(reducedMotionQuery)
  preference.addEventListener('change', change)
  return () => preference.removeEventListener('change', change)
}

function GalleryGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card className="ui-gallery-group">
      <h3>{title}</h3>
      {children}
    </Card>
  )
}

function ComponentSamples() {
  const [overlay, setOverlay] = useState<'dialog' | 'drawer' | 'confirm'>()
  const [page, setPage] = useState(1)
  const closeOverlay = () => setOverlay(undefined)
  const closeAction = <Button onClick={closeOverlay}>关闭</Button>

  return (
    <div className="ui-gallery-grid">
      <GalleryGroup title="容器与面板">
        <Section><Panel className="ui-gallery-inset">面板内容</Panel></Section>
        <Divider variant="stitch" />
        <p>缝线分隔</p>
      </GalleryGroup>
      <GalleryGroup title="操作按钮">
        <ButtonGroup aria-label="按钮变体">
          <Button>默认</Button><Button variant="primary">主要</Button>
          <Button variant="danger">危险</Button><Button variant="ghost">幽灵</Button>
          <Button disabled>禁用</Button><Button loading>加载中</Button>
          <Button iconOnly aria-label="添加"><Icon name="plus" /></Button>
        </ButtonGroup>
      </GalleryGroup>
      <GalleryGroup title="表单输入">
        <Field label="名称" error="请输入名称。"><Input placeholder="例如暖纸" /></Field>
        <Field label="备注"><Textarea rows={2} /></Field>
        <Field label="下拉选择"><Select defaultValue="first"><option value="first">第一个选项</option></Select></Field>
        <Field label="搜索"><SearchField /></Field>
        <Field label="选择文件"><FilePicker /></Field>
        <Field label="开关"><Switch defaultChecked /></Field>
      </GalleryGroup>
      <GalleryGroup title="反馈与弹层">
        <NoticeSurface tone="ok">预览已更新。</NoticeSurface>
        <EmptyState title="暂无结果" icon={<Icon name="search" />} />
        <ButtonGroup aria-label="弹层样本">
          <Button onClick={() => setOverlay('dialog')}>打开弹窗</Button>
          <Button onClick={() => setOverlay('drawer')}>打开抽屉</Button>
          <Button onClick={() => setOverlay('confirm')}>打开确认框</Button>
        </ButtonGroup>
        <Dialog title="弹窗预览" open={overlay === 'dialog'} onOpenChange={closeOverlay} actions={closeAction}>弹窗内容</Dialog>
        <Drawer title="抽屉预览" open={overlay === 'drawer'} onOpenChange={closeOverlay} actions={closeAction}>抽屉内容</Drawer>
        <ConfirmDialog title="确认框预览" open={overlay === 'confirm'} message="确认此样本？"
          onConfirm={closeOverlay} onCancel={closeOverlay} />
      </GalleryGroup>
      <GalleryGroup title="状态与数据">
        <div className="ui-gallery-badges">
          <Badge>默认</Badge><Badge tone="ok">成功</Badge><Badge tone="warn">警告</Badge>
          <Badge tone="danger">错误</Badge><Badge tone="info">信息</Badge><Badge tone="accent">重点</Badge>
        </div>
        <Progress aria-label="示例进度" value={65} max={100} />
        <ul className="ui-gallery-rows"><ListRow>列表条目</ListRow></ul>
        <Disclosure summary="展开技术信息">技术信息内容</Disclosure>
        <Pager page={page} totalPages={3} onPageChange={setPage} />
      </GalleryGroup>
      <GalleryGroup title="导航与页头">
        <PageHeader title="样本页头" subtitle="页头副标题" />
        <nav aria-label="导航样本">
          <NavItem active href="#" onClick={event => event.preventDefault()}><Icon name="home" />总览</NavItem>
        </nav>
        <Tabs aria-label="页签样本" items={[
          { id: 'first', label: '第一页', content: '第一页内容' },
          { id: 'second', label: '第二页', content: '第二页内容' },
        ]} />
      </GalleryGroup>
      <GalleryGroup title="布局积木">
        <Panel className="ui-layout-sample">
          <PageFrame width="full" bleed>
            <Stack>
              <Inline gap="xs" justify="between"><strong>会话摘要</strong><Badge tone="ok">已保存</Badge></Inline>
              <Grid minItemWidth="7em"><Card>未读 2 条</Card><Card>归档 6 条</Card></Grid>
              <FormRow label="标题"><Input defaultValue="本周回顾" /></FormRow>
            </Stack>
          </PageFrame>
        </Panel>
      </GalleryGroup>
    </div>
  )
}

function IconSamples() {
  return (
    <ul className="ui-gallery-icons" aria-label="语义图标">
      {ICON_NAMES.map(name => <li key={name}><Icon name={name} /><code>{name}</code></li>)}
    </ul>
  )
}

function MotionSample({ slot, playback, stop }: { slot: MotionSlot; playback?: MotionPlayback; stop: () => void }) {
  const route = useRef<HTMLDivElement>(null)
  const [triggered, setTriggered] = useState(false)
  useEffect(() => {
    if (!playback) return
    if (slot === 'route-enter' && route.current) {
      const preset = playback.preset as MotionPreset<'route-enter'>
      return startRouteEntrance(route.current, { preset })
    }
    if (slot === 'press' || slot === 'nav-expand') {
      // 先呈现初始样式，再改变按压或展开状态以试播真实过渡。
      let next = requestAnimationFrame(() => {
        next = requestAnimationFrame(() => setTriggered(true))
      })
      return () => cancelAnimationFrame(next)
    }
  }, [playback, slot])

  const animation = playback ? `ui-anim-${slot}` : undefined
  switch (slot) {
    case 'card-hover': return <Card><Button>悬停预览</Button></Card>
    case 'tab-switch': return <Panel className={animation}>切换后的面板内容</Panel>
    case 'control-feedback': return <>
      <Switch defaultChecked={Boolean(playback)} aria-label="控件动效预览" />
      <Disclosure summary="展开详情" open={Boolean(playback)}>详情内容</Disclosure>
    </>
    case 'item-enter': return <ul className="ui-gallery-rows">
      {playback ? <ListRow>新增条目</ListRow> : <li className="ui-list-row">新增条目</li>}
    </ul>
    case 'route-enter': return <div ref={route}>
      <div className="ui-page-header">
        <div className="ui-page-header-main"><h4>焦点标题</h4></div>
        <div className="ui-page-header-actions"><Button size="sm">操作一</Button><Button size="sm">操作二</Button></div>
      </div>
      <Panel>首屏信息</Panel><Panel>内容列表</Panel>
    </div>
    case 'dialog-enter':
    case 'drawer-enter': return <Panel className={animation}><div className="ui-gallery-inset">{slotLabels[slot]}</div></Panel>
    case 'press': return <Button className="ui-gallery-press" tabIndex={-1}
      data-motion-pressed={triggered ? '' : undefined}>应用</Button>
    case 'notice': return playback
      ? <NoticeCard message="已保存" durationMs={previewNoticeDurationMs} onDismiss={stop} />
      : <NoticeSurface>已保存</NoticeSurface>
    case 'status-pulse': return <span className={`ui-gallery-dot ${animation ?? ''}`} aria-label="在线" role="img" />
    case 'activity-blink':
    case 'ambient-orbit': return <span className={animation}><Icon name={slot === 'activity-blink' ? 'zap' : 'sparkle'} /></span>
    case 'flow-dash': return <svg className="ui-gallery-wire" width="108" height="16" viewBox="0 0 108 16" aria-hidden="true">
      <path className={animation} d="M4 8h100" pathLength="100" stroke="currentColor" strokeWidth="2" strokeDasharray="5 5" />
    </svg>
    case 'nav-expand': return <Panel className="ui-anim-nav-expand ui-gallery-nav" data-motion-expanded={triggered ? '' : undefined}>
      <Icon name="home" /><span>{triggered ? '总览' : ''}</span>
    </Panel>
  }
}

function MotionCard({ slot, playback, play, stop, reduced }: {
  slot: MotionSlot
  playback?: MotionPlayback
  play: (slot: MotionSlot, preset: MotionPreset<MotionSlot>) => void
  stop: () => void
  reduced: boolean
}) {
  const label = slotLabels[slot]
  const [preset, setPreset] = useState<MotionPreset<MotionSlot>>(() => currentMotionPreset(slot))
  return (
    <GalleryGroup title={label}>
      <Field label="动效预设">
        <Select value={preset} onChange={event => {
          if (playback) stop()
          setPreset(event.currentTarget.value as MotionPreset<MotionSlot>)
        }}>
          {MOTION_SLOTS[slot].map(choice => <option key={choice}>{choice}</option>)}
        </Select>
      </Field>
      <div className="ui-gallery-stage" {...motionPresetAttributes(slot, preset)}>
        <MotionSample key={playback?.run ?? 'still'} slot={slot} playback={playback} stop={stop} />
      </div>
      <ButtonGroup aria-label={`${label}控制`}>
        <Button onClick={() => play(slot, preset)} disabled={reduced} aria-label={`试播${label}`}>试播</Button>
        {playback && <Button onClick={stop}>停止</Button>}
      </ButtonGroup>
    </GalleryGroup>
  )
}

export interface DesignGalleryProps {
  initialTheme?: PreviewTheme
  inheritTheme?: boolean
}

/** 在局部主题与密度下查看部件、图标与共享动效预设。 */
export function DesignGallery({ initialTheme = 'light', inheritTheme = false }: DesignGalleryProps) {
  const heading = useId()
  const systemTheme = useSyncExternalStore(subscribeTheme, currentTheme, () => initialTheme)
  const [selectedTheme, setTheme] = useState<PreviewTheme>()
  const [density, setDensity] = useState<Density | ''>('')
  const theme = selectedTheme ?? (inheritTheme ? systemTheme : initialTheme)
  const [playback, setPlayback] = useState<MotionPlayback>()
  const run = useRef(0)
  const reduced = useSyncExternalStore(subscribeReducedMotion, () => matchMedia(reducedMotionQuery).matches, () => false)
  const stop = () => setPlayback(undefined)

  useEffect(() => { if (reduced) setPlayback(undefined) }, [reduced])

  function play(slot: MotionSlot, preset: MotionPreset<MotionSlot>) {
    if (reduced) return
    const nextRun = ++run.current
    setPlayback({ slot, preset, run: nextRun })
  }

  return (
    <Section className="ui-gallery" aria-labelledby={heading}>
      <div className="ui-gallery-head">
        <h2 id={heading}>部件与动效预览</h2>
        <ButtonGroup aria-label="预览主题">
          <Button variant={theme === 'light' ? 'primary' : 'default'} aria-pressed={theme === 'light'} onClick={() => setTheme('light')}>浅色</Button>
          <Button variant={theme === 'dark' ? 'primary' : 'default'} aria-pressed={theme === 'dark'} onClick={() => setTheme('dark')}>深色</Button>
        </ButtonGroup>
        <Field label="预览密度"><Select value={density} onChange={event => setDensity(event.currentTarget.value as Density | '')}>
          <option value="">跟随设置</option>
          {Object.entries(densityLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select></Field>
      </div>
      <div className="ui-gallery-preview" data-ui-preview-theme={!inheritTheme || theme !== systemTheme ? theme : undefined}
        data-density={density || undefined}>
        <Tabs aria-label="预览类别" onValueChange={stop} items={[
          { id: 'components', label: '部件', content: <ComponentSamples /> },
          { id: 'icons', label: '图标', content: <IconSamples /> },
          { id: 'motion', label: '动效', content: <>
            {reduced && <p role="status">已启用减少动态效果，当前仅展示静态样本。</p>}
            <div className="ui-gallery-grid">
              {MOTION_SLOT_NAMES.map(slot => <MotionCard key={slot} slot={slot} reduced={reduced} play={play} stop={stop}
                playback={!reduced && playback?.slot === slot ? playback : undefined} />)}
            </div>
          </> },
        ]} />
      </div>
    </Section>
  )
}
