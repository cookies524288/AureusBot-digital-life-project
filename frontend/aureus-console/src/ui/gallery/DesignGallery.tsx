import { createContext, lazy, Suspense, useContext, useEffect, useId, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'

import {
  ActionRow, ActivityIdle, ActivityList, Badge, Button, ButtonGroup, Card, CardHeading, Checkbox, ConfirmDialog,
  DecisionButton, Dialog, Disclosure, Divider, Drawer, EmptyState, Facts, type FeedbackPhase, Field, FieldHelp, FilePicker,
  ButtonLabel, FilterBar, FlowEdge, FormDialog, FormRow, Grid, IconButton, Inline, Input, ListRow, Meter, Metrics, NavItem, NoticeCard, NoticeSurface,
  Outcome, PageFrame, PageHeader, Pager, Panel, Progress, StatusStrip, ReceiptAction, RecordList,
  LoadingDots, RegionFeedback, SearchField, Section, Select, SelectableRow, Stack, StageRow, Summary, Switch, Tabs, Text, Textarea,
} from '..'
import { Markdown } from '../Markdown'
import { densityLabels, type Density } from '../../lib/density'
import { currentTheme, subscribeTheme } from '../../lib/theme'
import { Icon } from '../icons/Icon'
import { ICON_NAMES } from '../icons/registry'
import { startRouteEntrance } from '../motion/controller'
import {
  currentMotionPreset, MOTION_SLOT_NAMES, MOTION_SLOTS, motionPresetAttributes, watchMotionPreset,
  type MotionPreset, type MotionPresetMap, type MotionSlot,
} from '../motion/presets'
import { NoticeDeck, NoticeGroup, NoticeWait } from '../NoticeCard'
import { Picker } from '../Picker'
import { PixelSlider } from '../PixelSlider'
import { examples, pluginExamples, presetLabels, slotLabels, type GalleryCategory, type GalleryExample } from './catalog'
import './gallery.css'

const TemplateExamples = lazy(() => import('./TemplateExamples').then(module => ({ default: module.TemplateExamples })))

type PreviewTheme = 'light' | 'dark'
type MotionPlayback = { slot: MotionSlot; preset: MotionPreset<MotionSlot>; run: number }

const reducedMotionQuery = '(prefers-reduced-motion: reduce)'
const previewNoticeDurationMs = 2000

function groupCount(category: GalleryCategory) {
  return new Set(examples.filter(item => item.category === category).map(item => item.target)).size
}

const presetCount = MOTION_SLOT_NAMES.reduce((total, slot) => total + MOTION_SLOTS[slot].length, 0)
const categorySummary: Record<string, string> = {
  components: `${groupCount('components')} 组部件`,
  pages: `${groupCount('pages')} 个页面模板`,
  icons: `${ICON_NAMES.length} 个图标`,
  motion: `${MOTION_SLOT_NAMES.length} 种动效，${presetCount} 个预设`,
  plugins: '阅读清单、阅读设置与同步状态',
}

function subscribeReducedMotion(change: () => void) {
  const preference = matchMedia(reducedMotionQuery)
  preference.addEventListener('change', change)
  return () => preference.removeEventListener('change', change)
}

const VisibleGroup = createContext<string | undefined>(undefined)

function GalleryGroup({ title, children }: { title: string; children: ReactNode }) {
  const target = useContext(VisibleGroup)
  if (target && target !== title) return null
  return (
    <Card className="ui-gallery-group">
      <CardHeading title={title} />
      {children}
    </Card>
  )
}

function FeedbackSample() {
  const [stale, setStale] = useState(true)
  const [phase, setPhase] = useState<FeedbackPhase>('idle')
  return <GalleryGroup title="回执与重试">
    <LoadingDots label="正在读取示例…" />
    <RegionFeedback operation="主机列表" phase={stale ? 'stale' : 'success'}
      message={stale ? '显示上次结果' : '列表已更新'} detail={stale ? '连接超时，未能更新主机列表。' : undefined}
      action={{ label: stale ? '重新读取' : '模拟超时', icon: stale ? 'refresh' : 'warning', onClick: () => setStale(!stale) }} />
    <Field label="保存状态"><Select value={phase} onChange={event => setPhase(event.target.value as FeedbackPhase)}
      options={[
        { value: 'idle', label: '待保存' }, { value: 'pending', label: '处理中' },
        { value: 'success', label: '已保存' }, { value: 'error', label: '失败' },
      ]} /></Field>
    <Inline justify="end">
      <ReceiptAction operation="保存示例" label="保存示例" phase={phase}
        successLabel="已保存" errorLabel="重试保存" onClick={() => setPhase(phase === 'success' ? 'idle' : 'success')} />
      <ButtonLabel reserve={['待保存 1 项']}>{phase === 'success' ? '待保存 0 项' : '待保存 1 项'}</ButtonLabel>
    </Inline>
  </GalleryGroup>
}

function SelectionSample() {
  const [query, setQuery] = useState('')
  const [connected, setConnected] = useState(false)
  const [selected, setSelected] = useState(0)
  const [editing, setEditing] = useState(false)
  const [inspecting, setInspecting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('本地主机')
  const hosts = [name, '备用主机']
  const visible = hosts.map((label, index) => ({ label, index }))
    .filter(({ label, index }) => (!connected || index === 0) && label.includes(query.trim()))
  const close = () => setInspecting(false)
  return <GalleryGroup title="筛选与选择">
    <FilterBar label="筛选主机" value={query} onValueChange={setQuery}
      filters={<Checkbox label="仅显示已连接" checked={connected} onCheckedChange={setConnected} />} />
    {visible.map(({ label, index }) => <SelectableRow key={index} label={label} selected={selected === index}
      description={index === 0 ? '已连接' : '未连接'} onSelect={() => setSelected(index)}
      actions={index === 0 && <IconButton icon="eye" size="sm" title="查看主机详情" label={'查看' + name} onClick={() => setInspecting(true)} />} />)}
    {!visible.length && <Text role="status">无匹配主机</Text>}
    <ActionRow label="示例操作" actions={[
      { label: '编辑示例', icon: 'edit', onClick: () => setEditing(true) },
      { label: '清除筛选', icon: 'broom', disabled: !query && !connected, onClick: () => { setQuery(''); setConnected(false) } },
    ]} />
    <FieldHelp title="连接说明" live={<Text>{selected === 0 ? '当前已连接' : '当前未连接'}</Text>}>
      只统计已通过检查的主机。
    </FieldHelp>
    <ConfirmDialog open={inspecting} title="主机详情" pending={busy} onCancel={close} onConfirm={close}
      message={<Stack>
        <Facts items={[{ label: '名称', value: name }, { label: '已连接', value: true }]} />
        <Checkbox label="模拟处理中" checked={busy} onCheckedChange={setBusy} />
      </Stack>} />
    <FormDialog open={editing} title="修改主机名称" busy={false} submitLabel="保存" onClose={() => setEditing(false)}
      onSubmit={form => {
        setName(String(new FormData(form).get('name')).trim())
        setEditing(false)
      }}>
      <FormRow label="主机名称"><Input required name="name" pattern=".*\S.*" defaultValue={name} /></FormRow>
    </FormDialog>
  </GalleryGroup>
}

function ComponentSamples() {
  const [overlay, setOverlay] = useState<'dialog' | 'drawer' | 'confirm'>()
  const [page, setPage] = useState(1)
  const chapters = 12
  const [read, setRead] = useState(7)
  const [locked, setLocked] = useState(false)
  const [segmented, setSegmented] = useState(true)
  const percent = Math.round(read / chapters * 100)
  const [name, setName] = useState('')
  const [action, chooseAction] = useState('')
  const [tab, chooseTab] = useState('first')
  const closeOverlay = () => setOverlay(undefined)
  const closeAction = <IconButton icon="close" label="关闭" onClick={closeOverlay} />

  return (
    <div className="ui-gallery-grid">
      <GalleryGroup title="操作按钮">
        <ButtonGroup className="ui-gallery-variants" aria-label="按钮变体">
          <Button onClick={() => chooseAction('默认')}>默认</Button>
          <Button variant="primary" onClick={() => chooseAction('主要')}>主要</Button>
          <Button variant="danger" onClick={() => chooseAction('危险')}>危险</Button>
          <Button variant="ghost" onClick={() => chooseAction('幽灵')}>幽灵</Button>
          <Button disabled>禁用</Button><Button loading>加载中</Button>
          <Button onClick={() => chooseAction('恢复默认设置')}>恢复默认设置</Button>
          <Button onClick={() => chooseAction('开')}>开</Button>
          <IconButton icon="plus" label="添加" onClick={() => chooseAction('添加')} />
          <Button size="sm" onClick={() => chooseAction('小号')}>小号</Button>
          <IconButton icon="refresh" size="sm" label="刷新示例按钮" onClick={() => chooseAction('刷新')} />
          <IconButton icon="edit" size="sm" variant="toolbar" label="编辑示例按钮" onClick={() => chooseAction('编辑')} />
        </ButtonGroup>
        <ButtonGroup aria-label="确认操作">
          <DecisionButton choice="cancel" onClick={() => chooseAction('取消')} />
          <DecisionButton choice="confirm" label="确认示例操作" variant="primary" onClick={() => chooseAction('确认')} />
        </ButtonGroup>
        {action && <Text role="status">已选择{action}</Text>}
      </GalleryGroup>
      <GalleryGroup title="数值与选择">
        <Field label="已读章节">
          <PixelSlider label="已读章节" value={read} max={chapters} step={1} disabled={locked} onCommit={setRead} />
        </Field>
        <Inline justify="between">
          <Text>已读 {read} / {chapters} 章</Text>
          <Badge tone={read === chapters ? 'ok' : 'accent'}>{percent}%</Badge>
        </Inline>
        <Progress aria-label="章节进度" value={read} max={chapters} segmented={segmented} />
        <Inline gap="sm" justify="between">
          <Checkbox label="分段显示" checked={segmented} onCheckedChange={setSegmented} />
          <Checkbox label="锁定滑块" checked={locked} onCheckedChange={setLocked} />
        </Inline>
        <Inline gap="sm">
          <Text>剩余</Text>
          <Meter label="剩余阅读比例" percent={100 - percent} />
          <Text>{chapters - read} 章</Text>
        </Inline>
      </GalleryGroup>
      <GalleryGroup title="反馈与弹层">
        <NoticeSurface tone="ok">预览已更新。</NoticeSurface>
        <EmptyState title="暂无结果" icon={<Icon name="search" />} />
        <Inline role="group" aria-label="弹层样本" justify="end">
          <IconButton icon="restore" label="打开弹窗" onClick={() => setOverlay('dialog')} />
          <IconButton icon="chevronLeft" label="打开抽屉" onClick={() => setOverlay('drawer')} />
          <IconButton icon="check" label="打开确认框" onClick={() => setOverlay('confirm')} />
        </Inline>
        <Dialog title="弹窗预览" open={overlay === 'dialog'} onOpenChange={closeOverlay} actions={closeAction}>弹窗内容</Dialog>
        <Drawer title="抽屉预览" open={overlay === 'drawer'} onOpenChange={closeOverlay} actions={closeAction}>抽屉内容</Drawer>
        <ConfirmDialog title="确认框预览" open={overlay === 'confirm'} message="确认此样本？"
          onConfirm={closeOverlay} onCancel={closeOverlay} />
      </GalleryGroup>
      <GalleryGroup title="导航与页头">
        <PageHeader title="阅读记录" subtitle="本周读完了 3 篇短文" />
        <nav aria-label="导航样本">
          <NavItem active={tab === 'first'} href="#" onClick={event => { event.preventDefault(); chooseTab('first') }}><Icon name="home" />总览</NavItem>
        </nav>
        <Tabs aria-label="页签样本" value={tab} onValueChange={chooseTab} items={[
          { id: 'first', label: '在读', content: <Text>城市花园观察手册</Text> },
          { id: 'second', label: '读完', content: <Text>夏夜星图</Text> },
          { id: 'draft', label: '草稿', disabled: true, content: null },
        ]} />
      </GalleryGroup>
      <FeedbackSample />
      <GalleryGroup title="摘要与明细">
        <CardHeading title="文件同步" status={<Badge tone="ok">已完成</Badge>} />
        <Facts items={[
          { label: '目录', value: '阅读笔记' }, { label: '最近同步', value: '今天 10:12' }, { label: '大小', value: '23 MB' },
        ]} />
        <Summary text="已同步 6 个文件" detail={<Facts items={[
          { label: '新增', value: 4 }, { label: '更新', value: 2 }, { label: '失败', value: 0 },
        ]} />} />
        <Summary text="没有待处理的任务" />
      </GalleryGroup>
      <GalleryGroup title="步骤与用时">
        <Outcome title="重试已取消" context="第 2 次" tone="cancelled" />
        <Metrics label="上次用时" help="排队和传输分别计时。" items={[
          { label: '排队', value: '0.4 秒' }, { label: '传输', value: '2.8 秒' },
        ]} />
        <StageRow label="校验" status="已完成" duration="0.8 秒" tone="success">
          <Facts items={[{ label: '文件', value: '每周回顾.txt' }, { label: '异常', value: 0 }]} />
        </StageRow>
        <StageRow label="首次传输" status="失败" reason="主机未响应" tone="error">
          <Text preserve>{'检查主机连接。\n文件仍保存在本机。'}</Text>
        </StageRow>
        <StageRow label="再次传输" status="已取消" tone="cancelled" />
      </GalleryGroup>
      <GalleryGroup title="布局积木">
        <Panel className="ui-layout-sample">
          <PageFrame width="full" bleed>
            <Stack>
              <Inline gap="xs" justify="between"><strong>会话摘要</strong><Badge tone="ok">已保存</Badge></Inline>
              <Grid minItemWidth="8em"><Card>未读 2 条</Card><Card>归档 6 条</Card></Grid>
              <FormRow label="标题"><Input defaultValue="本周回顾" /></FormRow>
            </Stack>
          </PageFrame>
        </Panel>
      </GalleryGroup>
      <GalleryGroup title="表单输入">
        <Field className="ui-gallery-field" label="名称" error={!name.trim() && '请输入名称。'}>
          <Input placeholder="例如暖纸" value={name} onChange={event => setName(event.target.value)} />
        </Field>
        <Field className="ui-gallery-field" label="备注"><Textarea rows={2} /></Field>
        <Field className="ui-gallery-field" label="下拉选择"><Select defaultValue="notes" groups={[
          { label: '常用', options: [{ label: '笔记', value: 'notes' }, { label: '摘录', value: 'quotes' }] },
          { label: '归档', options: [{ label: '已封存', value: 'archived', disabled: true }] },
        ]} /></Field>
        <Field className="ui-gallery-field" label="搜索"><SearchField /></Field>
        <Field label="选择文件"><FilePicker /></Field>
        <Field className="ui-gallery-field" label="开关"><Switch defaultChecked /></Field>
      </GalleryGroup>
      <GalleryGroup title="状态与数据">
        <Inline gap="xs">
          <Inline gap="xs"><Badge>默认</Badge><Badge tone="ok">成功</Badge><Badge tone="warn">警告</Badge></Inline>
          <Inline gap="xs"><Badge tone="danger">错误</Badge><Badge tone="info">信息</Badge><Badge tone="accent">重点</Badge></Inline>
        </Inline>
        <Inline justify="between">
          <Text>同步进度</Text>
          <Progress aria-label="示例进度" value={page} max={3} />
        </Inline>
        <StatusStrip items={[{ label: '已保存', tone: 'ok' }, { label: '进行中', tone: 'info' },
          { label: '失败', tone: 'danger' }, { label: '暂停', tone: 'neutral' }]} />
        <Inline gap="sm">
          <Text>电量</Text>
          <Meter label="示例电量" variant="battery" percent={page * 30} />
          <Text>{page * 30}%</Text>
        </Inline>
        <ActivityList label="近期动态" items={[{
          id: page, title: ['更新索引', '检查连接', '保存草稿'][page - 1], dateTime: '2026-12-26', time: '10:12',
        }]} />
        <RecordList label="示例列表"><ListRow>阅读笔记.md</ListRow><ListRow>本周回顾.txt</ListRow></RecordList>
        <Disclosure summary="展开技术信息">已完成 {page} 项，共 3 项。</Disclosure>
        <Pager page={page} totalPages={3} onPageChange={setPage} />
      </GalleryGroup>
      <SelectionSample />
      <GalleryGroup title="容器与面板">
        <Section><Panel className="ui-gallery-inset">
          <Inline gap="sm"><Icon name="folder" />归档清单</Inline>
        </Panel></Section>
        <Divider variant="stitch" />
        <Markdown>{[
          '# 资料整理',
          '- [x] 核对**文件名**\n- [ ] 归档',
          '| 文件 | 用途 |\n| --- | --- |\n| `notes.md` | 笔记 |',
        ].join('\n\n')}</Markdown>
      </GalleryGroup>
    </div>
  )
}

function IconSamples() {
  const [query, setQuery] = useState('')
  const term = query.trim().toLowerCase()
  const matches = ICON_NAMES.filter(name => name.toLowerCase().includes(term))
  return (
    <Stack>
      <SearchField aria-label="筛选图标" placeholder="按图标名称筛选" value={query}
        onChange={event => setQuery(event.currentTarget.value)} />
      {matches.length ? <ul className="ui-gallery-icons" aria-label="语义图标">
        {matches.map(name => <li key={name}><Icon name={name} /><code>{name}</code></li>)}
      </ul> : <Text role="status">没有匹配的图标</Text>}
    </Stack>
  )
}

function MotionSample({ slot, playback, stop }: { slot: MotionSlot; playback?: MotionPlayback; stop: () => void }) {
  const route = useRef<HTMLDivElement>(null)
  const waitId = useId()
  const [triggered, setTriggered] = useState(false)
  useEffect(() => {
    if (!playback) return
    if (slot === 'route-enter' && route.current) {
      const preset = playback.preset as MotionPreset<'route-enter'>
      return startRouteEntrance(route.current, { preset })
    }
    if (slot === 'press' || slot === 'nav-expand' || slot === 'control-feedback' || slot === 'card-hover') {
      // 先绘制起始帧，再触发控件过渡。
      let next = requestAnimationFrame(() => {
        next = requestAnimationFrame(() => setTriggered(true))
      })
      return () => cancelAnimationFrame(next)
    }
  }, [playback, slot])

  const animation = playback ? `ui-anim-${slot}` : undefined
  switch (slot) {
    case 'card-hover': return <Card data-motion-hovered={triggered ? '' : undefined}>
      <Inline gap="sm"><Icon name="folder" />阅读笔记<Badge>3 篇</Badge></Inline>
    </Card>
    case 'tab-switch': return <Panel className={animation}>
      <Inline gap="sm"><Badge tone="accent">在读</Badge>夏夜星图</Inline>
    </Panel>
    case 'control-feedback': return <>
      <Switch checked={triggered} aria-label="控件动效预览" onChange={event => setTriggered(event.target.checked)} />
      <Disclosure summary="同步详情" open={triggered}>已同步 3 条书签</Disclosure>
    </>
    case 'item-enter': return <RecordList label="条目预览"><ListRow className={animation}>
      <Inline gap="sm">周末书单<Badge tone="ok">新增</Badge></Inline>
    </ListRow></RecordList>
    case 'route-enter': return <div ref={route} className="ui-gallery-route">
      <PageHeader title="我的书架" actions={<Badge>3 本</Badge>} />
      <Text>上次读到第 7 章</Text>
    </div>
    case 'dialog-enter': return <Panel className={animation}>
      <Inline gap="sm"><Icon name="check" />已添加书签</Inline>
    </Panel>
    case 'drawer-enter': return <Panel className={animation}>
      <Inline gap="sm"><Icon name="list" />本书目录</Inline>
    </Panel>
    case 'press': return <Button className="ui-gallery-press" tabIndex={-1}
      data-motion-pressed={triggered ? '' : undefined}>应用</Button>
    case 'notice': return playback
      ? <NoticeDeck active={false}>
        <NoticeGroup label="通知预览">
          <NoticeWait id={waitId} message="同步中" />
          <NoticeCard message="已保存" durationMs={previewNoticeDurationMs} onDismiss={stop} />
        </NoticeGroup>
      </NoticeDeck>
      : <NoticeSurface>已保存</NoticeSurface>
    case 'status-pulse': return <Inline>
      <span className={`ui-gallery-dot ${animation ?? ''}`} aria-hidden="true" />在线
    </Inline>
    case 'activity-blink': return playback ? <ActivityIdle label="待机中" /> : <Icon name="zap" />
    case 'ambient-orbit': return <span className={animation}><Icon name="sparkle" /></span>
    case 'flow-dash': return <svg className="ui-gallery-wire" width="108" height="16" viewBox="0 0 108 16" aria-hidden="true">
      {playback ? <FlowEdge path="M4 8h100" position={0} kind="relay" dimmed={false} label="连接" />
        : <path d="M4 8h100" stroke="currentColor" strokeWidth="2" strokeDasharray="4 4" />}
    </svg>
    case 'nav-expand': return <Panel className="ui-anim-nav-expand ui-gallery-nav" data-layout-fixed=""
      data-motion-expanded={triggered ? '' : undefined}>
      <Icon name="home" /><span>{triggered ? '总览' : ''}</span>
    </Panel>
  }
}

function MotionCard({ slot, preset: selection, setPreset, playback, play, stop, reduced }: {
  slot: MotionSlot
  preset?: MotionPreset<MotionSlot>
  setPreset: (preset: MotionPreset<MotionSlot>) => void
  playback?: MotionPlayback
  play: (slot: MotionSlot, preset: MotionPreset<MotionSlot>) => void
  stop: () => void
  reduced: boolean
}) {
  const label = slotLabels[slot]
  const playButton = useRef<HTMLButtonElement>(null)
  const readPreset = () => currentMotionPreset(slot)
  const packPreset = useSyncExternalStore(change => watchMotionPreset(slot, change), readPreset, readPreset)
  const preset = selection ?? packPreset
  return (
    <GalleryGroup title={label}>
      <div className="ui-gallery-stage" {...motionPresetAttributes(slot, preset)}>
        <MotionSample key={playback?.run ?? 'still'} slot={slot} playback={playback} stop={stop} />
      </div>
      <div className="ui-gallery-playback" role="group" aria-label={`${label}控制`}>
        <Select size="sm" aria-label={`${label}预设`} title={preset} value={preset} onChange={event => {
          if (playback) stop()
          setPreset(event.currentTarget.value as MotionPreset<MotionSlot>)
        }} options={MOTION_SLOTS[slot].map(choice => ({ label: presetLabels[choice], value: choice }))} />
        <IconButton ref={playButton} size="sm" icon="play" label={`试播${label}`}
          onClick={() => play(slot, preset)} disabled={reduced} />
        <IconButton size="sm" icon="stop" label="停止" disabled={!playback} onClick={() => {
          stop()
          playButton.current?.focus()
        }} />
      </div>
    </GalleryGroup>
  )
}

function Usage({ example, onReset }: { example: GalleryExample; onReset: () => void }) {
  const plugin = example.category === 'plugins'
  const motion = example.entry === 'ui/motion/presets'
  const source = plugin ? 'docs/handbook/plugin-ui.md' : 'src/' + example.entry
  const sample = (plugin ? 'src/plugins/gallery/' : 'src/ui/gallery/') + example.sample + '.tsx'
  return <Stack gap="xs">
    <Inline justify="between">
      <strong>{example.label}</strong>
      <Button size="sm" onClick={onReset}><Icon name="list" />全部示例</Button>
    </Inline>
    <Disclosure key={example.value} summary="用法与来源">
      <Facts items={[
        { label: '操作', value: example.usage },
        { label: plugin ? '指南' : motion ? '预设' : '导入位置', value: source },
        { label: '示例', value: sample },
      ]} />
    </Disclosure>
  </Stack>
}

export interface DesignGalleryProps {
  labelledBy?: string
  initialTheme?: PreviewTheme
  inheritTheme?: boolean
  initialCategory?: GalleryCategory
  pluginPreview?: ReactNode
}

/** 预览偏好与模拟操作只在当前画廊生效。 */
export function DesignGallery({
  labelledBy, initialTheme = 'light', inheritTheme = false, initialCategory = 'components', pluginPreview,
}: DesignGalleryProps) {
  const heading = useId()
  const systemTheme = useSyncExternalStore(subscribeTheme, currentTheme, () => initialTheme)
  const [selectedTheme, setTheme] = useState<PreviewTheme>()
  const [density, setDensity] = useState<Density | ''>('')
  const [category, setCategory] = useState<string>(initialCategory)
  const [page, setPage] = useState('resources')
  const [narrow, setNarrow] = useState(false)
  const [selected, setSelected] = useState<GalleryExample>()
  const preview = useRef<HTMLDivElement>(null)
  const options = pluginPreview ? examples.concat(pluginExamples) : examples
  const [presets, setPresets] = useState<MotionPresetMap>({})
  const theme = selectedTheme ?? (inheritTheme ? systemTheme : initialTheme)
  const [playback, setPlayback] = useState<MotionPlayback>()
  const run = useRef(0)
  const reduced = useSyncExternalStore(subscribeReducedMotion, () => matchMedia(reducedMotionQuery).matches, () => false)
  const stop = () => setPlayback(undefined)

  useEffect(() => { if (reduced) setPlayback(undefined) }, [reduced])
  useEffect(() => playback && watchMotionPreset(playback.slot, () => setPlayback(undefined)), [playback])

  useEffect(() => {
    if (!selected) return
    preview.current?.focus({ preventScroll: true })
    preview.current?.scrollIntoView({ block: 'start', inline: 'nearest' })
  }, [selected])

  function locate(name: string) {
    const example = options.find(item => item.value === name)
    if (!example) return
    stop()
    setSelected({ ...example })
    setCategory(example.category)
    if (example.category === 'pages') setPage(example.target)
  }

  function changeCategory(next: string) {
    stop()
    setSelected(undefined)
    setCategory(next)
  }

  function play(slot: MotionSlot, preset: MotionPreset<MotionSlot>) {
    if (reduced) return
    const nextRun = ++run.current
    setPlayback({ slot, preset, run: nextRun })
  }

  return (
    <Section className="ui-gallery" aria-labelledby={labelledBy ?? heading}>
      {!labelledBy && <h2 id={heading}>部件与动效预览</h2>}
      <div className="ui-gallery-head">
        <div className="ui-gallery-index">
          <Picker preferExact label="查找示例" icon="search" searchLabel="按名称查找示例" listLabel="示例索引"
            empty="没有匹配的示例" options={options} value={selected?.value} onChoose={locate} />
        </div>
        <div className="ui-gallery-tools" role="group" aria-label="预览选项">
          <ButtonGroup aria-label="预览主题">
            <Button variant={theme === 'light' ? 'primary' : 'default'} aria-pressed={theme === 'light'}
              onClick={() => setTheme('light')}>浅色</Button>
            <Button variant={theme === 'dark' ? 'primary' : 'default'} aria-pressed={theme === 'dark'}
              onClick={() => setTheme('dark')}>深色</Button>
          </ButtonGroup>
          <Field label="预览密度">
            <Select value={density} onChange={event => setDensity(event.currentTarget.value as Density | '')}
              options={[{ value: '', label: '跟随设置' },
                ...Object.entries(densityLabels).map(([value, label]) => ({ value, label }))]} />
          </Field>
          <Button aria-pressed={narrow} variant={narrow ? 'primary' : 'default'}
            onClick={() => setNarrow(!narrow)}>窄屏预览</Button>
        </div>
      </div>
      <div ref={preview} className="ui-gallery-preview" data-ui-preview-theme={!inheritTheme || theme !== systemTheme ? theme : undefined}
        data-density={density || undefined} data-narrow={narrow || undefined}
        role="region" tabIndex={-1} aria-label={selected ? selected.label + ' 示例' : '示例预览'}>
        {selected && <Usage example={selected} onReset={() => { stop(); setSelected(undefined); preview.current?.focus() }} />}
        <Tabs aria-label="预览类别" value={category}
          actions={<span className="ui-gallery-summary">{selected?.description ?? categorySummary[category]}</span>}
          onValueChange={changeCategory} items={[
          { id: 'components', label: '部件', content: category === 'components' &&
            <VisibleGroup.Provider value={selected?.target}><ComponentSamples /></VisibleGroup.Provider> },
          { id: 'pages', label: '页面', content: category === 'pages' &&
            <Suspense fallback={<LoadingDots label="正在加载页面示例…" />}>
              <TemplateExamples page={page} onSelect={next => { setSelected(undefined); setPage(next) }} />
            </Suspense> },
          { id: 'icons', label: '图标', content: category === 'icons' && <IconSamples /> },
          { id: 'motion', label: '动效', content: category === 'motion' && <>
            {reduced && <Text role="status">已启用减少动态效果，当前仅展示静态样本。</Text>}
            <div className="ui-gallery-grid">
              {MOTION_SLOT_NAMES.filter(slot => !selected || slot === selected.target).map(slot => <MotionCard key={slot} slot={slot} reduced={reduced} play={play} stop={stop}
                preset={presets[slot]}
                setPreset={preset => setPresets(previous => ({ ...previous, [slot]: preset }))}
                playback={!reduced && playback?.slot === slot ? playback : undefined} />)}
            </div>
          </> },
          ...pluginPreview ? [{ id: 'plugins', label: '插件', content: category === 'plugins' &&
            <Suspense fallback={<LoadingDots label="正在加载插件示例…" />}>{pluginPreview}</Suspense> }] : [],
        ]} />
      </div>
    </Section>
  )
}
