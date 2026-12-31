export type GalleryCategory = 'components' | 'pages' | 'icons' | 'motion' | 'plugins'

export interface GalleryExample {
  value: string
  label: string
  group: string
  description: string
  category: GalleryCategory
  target: string
  entry: string
  sample: string
  usage: string
}

export const slotLabels = {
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

export const presetLabels = {
  'blur-reveal': '由虚到实', 'slide-up': '快速淡入', fade: '淡入', instant: '即时显示',
  'blur-scale': '模糊缩放', pop: '弹出', 'blur-slide': '模糊滑入', slide: '滑入',
  'tactile-3d': '立体按压', flat: '平面按压', none: '无动效',
  'fade-progress': '淡入计时', 'slide-progress': '滑入计时',
  'ring-ping': '光圈扩散', 'soft-breath': '柔和呼吸',
  'pixel-step': '像素闪烁', 'smooth-fade': '渐明渐暗',
  march: '匀速流动', 'slow-march': '缓慢流动', 'star-wave': '星光起伏', calm: '轻柔闪烁',
  'bezier-reveal': '平滑展开', snappy: '快速展开', lift: '轻微上浮',
  reveal: '渐显', responsive: '平滑过渡', rise: '快速淡入',
}

// The public entry may differ from the file that owns the drawing.
type Exports = Record<string, string>

function group(category: GalleryCategory, title: string, target: string, description: string,
  sample: string, usage: string, exports: Exports): GalleryExample[] {
  return Object.entries(exports).flatMap(([entry, symbols]) => symbols.split(' ').map(label => ({
    value: label, label, group: title, category, target, description, entry, sample, usage,
  })))
}

function controls(title: string, symbols: string, usage: string, more: Exports = {}) {
  return group('components', '部件与布局', title, title, 'DesignGallery', usage, { ui: symbols, ...more })
}

function page(id: string, label: string, sample: string, usage: string, exports: Exports) {
  return group('pages', '页面与组合', id, label, sample, usage, exports)
}

export const examples = [
  ...controls('操作按钮', 'Button ButtonGroup IconButton', '试用不同大小和状态的按钮，查看下方的操作记录。'),
  ...controls('操作按钮', 'DecisionButton', '取消在左、确认在右，悬停可查看完整操作名称。'),
  ...controls('数值与选择', 'Meter', '拖动滑块或用方向键改变已读章节，观察阅读进度。', { 'ui/editors': 'PixelSlider' }),
  ...controls('容器与面板', 'Card Section Panel Divider Text', '用面板分组，用分隔线标出段落。'),
  ...group('components', '部件与布局', '容器与面板', '容器与面板', 'DesignGallery',
    '传入 Markdown 字符串即可显示任务清单和表格。默认不加载图片或打开链接。', { 'ui/Markdown': 'Markdown' }),
  ...controls('表单输入', 'Field Input Textarea Select Switch SearchField FilePicker', '输入名称可消除校验错误。'),
  ...controls('筛选与选择', 'FilterBar Checkbox SelectableRow ActionRow FieldHelp FormDialog',
    '悬停查看提示，选择一行或打开“编辑示例”。', { 'ui/FieldHelp': 'TooltipHost' }),
  ...controls('回执与重试', 'RegionFeedback ReceiptAction ButtonLabel LoadingDots', '切换保存状态，或点击“重新读取”。'),
  ...controls('摘要与明细', 'CardHeading Summary Facts', '点击摘要展开有序的名称和值。'),
  ...controls('步骤与用时', 'Metrics Outcome StageRow', '展开失败步骤查看原因和原文。'),
  ...controls('反馈与弹层', 'NoticeSurface EmptyState Dialog ConfirmDialog Drawer',
    '打开弹层后按 Esc 关闭，焦点回到触发按钮。', { 'ui/Dialog': 'ModalSurface' }),
  ...controls('状态与数据', 'Badge Progress StatusStrip ActivityList RecordList ListRow Disclosure Pager',
    '翻页更新进度和近期动态。'),
  ...controls('导航与页头', 'PageHeader NavItem Tabs useTabIndicator', '聚焦页签后用左右方向键切换。',
    { 'ui/Tabs': 'TabStrip' }),
  ...controls('布局积木', 'PageFrame Inline Stack Grid FormRow', '切换窄屏，观察网格列数和表单排列。'),
  ...page('resources', '资料', 'TemplateExamples', '筛选并选择文档，可打开详情和目录抽屉。',
    { ui: 'ResourcePage DirectoryDetail' }),
  ...page('settings', '编辑', 'TemplateExamples', '查找提醒分区，分别调整选中状态。',
    { ui: 'SettingsPage SettingsLayout' }),
  ...page('dashboard', '看板', 'TemplateExamples', '让看板按可用宽度排列卡片。', { ui: 'DashboardPage Board' }),
  ...page('stream', '会话', 'StreamExamples', '输入笔记，按 Enter 发送或 Shift+Enter 换行。',
    { ui: 'ConversationPage FixedToolbar', 'ui/streams': 'Composer ConnectionStatus Message MessageFeed MessageTime Typing' }),
  ...page('task', '单项', 'TaskExamples', '清空名称后提交可查看校验结果。', {
    ui: 'TaskPage DownloadButton', 'ui/icons/marks': 'LoginMark',
  }),
  ...page('shell', '外壳', 'ShellExamples', '打开“预览导航与窗口”，切换书架和笔记。', {
    ui: 'AppShell WindowBar Navigation ThemeSwitch Destination',
    'ui/Dashboard': 'TileLinks', 'ui/icons/marks': 'BrandMark', 'ui/icons/Icon': 'ShellIcon',
  }),
  ...page('catalog', '表格与选择', 'ResourceExamples', '点击“选择读物”，在“查找书籍”中用方向键选择。',
    { 'ui/editors': 'DataTable Picker', 'ui/Picker': 'PickerPanel' }),
  ...page('editing', '表单编辑', 'EditingExamples', '选择“跟随主题”锁定纸张，再保存本地示例。',
    { ui: 'Timestamp', 'ui/Editing': 'EditForm FieldGroup FieldHeading OptionRow SettingRow ParameterName' }),
  ...page('management', '目录与编辑', 'ManagementExamples', '在目录或关系图中选择段落，调整顺序后预览原文。', {
    ui: 'useTileTracking', 'ui/editors': 'DirectoryEditor DirectoryEntries OrderedList SourceBlock', 'ui/FlowBoard': 'FlowBoard',
  }),
  ...page('metrics', '看板组件', 'DashboardExamples', '点击“开始”更新任务状态。', {
    ui: 'ScrollEdge TileFace', 'ui/Dashboard': 'DashboardActions DashboardCard StatusReadout BoundedFeed',
    'ui/PackedBoard': 'PackedBoard', 'ui/StatusEmitter': 'StatusEmitter', 'ui/Terminal': 'Terminal',
  }),
  ...page('threads', '会话目录', 'InboxExamples', '选择讨论组查看活动，点击“重试图片”查看预览。', {
    'ui/threads': 'ShortcutGrid DesktopIcon Avatar DirectoryItem ThreadLayout ThreadHeading ThreadActivity ThreadActions InteractionNotice MediaPreview',
    'ui/icons/marks': 'QQMark',
  }),
  ...page('events', '事件流', 'StreamExamples', '切换借阅类型，只显示还书记录。',
    { 'ui/EventStream': 'EventStream EventGroup EventEntry EventBoundary ExpandableText EventFilters' }),
  ...page('memory', '关系与目录', 'MemoryExamples', '选择节点或关系，查看顶部说明。',
    { ui: 'PanelOutlet RoutePanel WorkbenchFeedback', 'ui/Network': 'Network' }),
  ...page('learning', '资料与操作', 'LearningExamples', '打开资料卡片，或切到“素材列表”选择图片。', {
    'ui/Collection': 'Collection CollectionDirectory CollectionList CollectionOption CollectionFeedback CollectionNotice CollectionNotices CollectionFields',
    'ui/AssetGrid': 'AssetWorkspace AssetGrid AssetCard AssetPreview', 'ui/PreviewCard': 'PreviewCard PreviewList',
  }),
  ...page('media', '相册', 'MediaExamples', '查找样片，点击缩略图预览。', {
    ui: 'MediaBrowser MediaAttributes MediaGrid MediaCard MediaPager MediaCanvas MediaImage FileSelection Form SearchForm',
  }),
  ...group('icons', '图标', 'icons', '语义图标', 'DesignGallery', '将图标名称传给 name。', { 'ui/icons/Icon': 'Icon' }),
  ...Object.entries(slotLabels).flatMap(([slot, name]) => group('motion', '动效', slot, name, 'DesignGallery',
    '选择预设后试播。减少动态效果时只显示静态样本。', {
      'ui/motion/presets': slot,
      ...slot === 'activity-blink' && { ui: 'ActivityIdle' },
      ...slot === 'notice' && { ui: 'NoticeCard', 'ui/NoticeCard': 'NoticeDeck NoticeGroup NoticeWait' },
      ...slot === 'flow-dash' && { ui: 'FlowEdge' },
    })),
]

export const pluginExamples = group('plugins', '插件', 'plugins', '插件预览', 'PluginExamples',
  '查看阅读清单、阅读设置或同步状态。操作仅在预览中生效。', {
    'docs/handbook/plugin-ui.md': 'routes navigation panels settings commands resource status facts text actions open_route open_plugins refresh_status incremental_updates console.read',
  })
