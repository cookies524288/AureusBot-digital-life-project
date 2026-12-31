# 控制台开发手册

[开发手册](README.md) · [HTTP 接口](http.md) · [界面验收](console-audit.md) · [插件开发](plugin-ui.md)

浏览器和 Windows 桌面共用一套 React 和 TypeScript 页面。TanStack Router 管理路由、搜索参数和按需加载，TanStack Query 管理服务端数据与刷新，Vite 生成静态资源。业务模块处理数据、权限和操作，共享组件负责布局、交互和样式。

## 组件开发预览

首次使用在 `frontend/aureus-console` 安装开发依赖（`npm ci`）。Windows 可双击根目录的 `预览界面.cmd` 打开 VS Code 和浏览器。习惯用终端时，在该前端目录运行 `npm run dev`，用 Ctrl+C 停止。服务仅监听本机 5173 端口，使用组件库的模拟示例，无需启动 Aureus 或登录。

在 [预览样式](../../frontend/aureus-console/preview/tune.css) 调整数值，按 Ctrl+S 后观察页面变化。样式只用于开发预览。确认效果后，再把选定的变化放到共享组件对应的样式中，按下文的组件边界检查和[界面验收](console-audit.md)验证。

1. 打开 [本机预览](http://127.0.0.1:5173/)，在「部件 → 操作按钮」里点「主要」。将 `--mat-btn-radius` 从 `11px` 改为 `16px` 并保存。Vite 会替换浏览器中的样式，按钮下方的操作记录应保留。按 Ctrl+Z 后再保存即可还原。
2. 试着将 `.ui-tab-list` 里的 `--mat-nav-item-active-bg` 改成 `transparent` 去掉标签选中底色。切换「页面 → 编辑」和「页面 → 会话」检查效果，再用 Tab 检查键盘焦点。侧栏导航有自己的选中规则。
3. 在「动效」中试播，切换深色和窄屏复查。示例只演示组件与模板，实际业务页面的数据、路由和权限仍须另行验收。

日常开发时，可以直接编辑 `src/ui` 下的共享样式和组件。若某个属性已被 `tune.css` 覆盖，先注释掉对应的预览声明再核对正式样式。提交前在前端目录运行 `npm run check`。开发服务占用终端期间，另开终端执行检查。若 5173 已被占用，先确认是否已打开同一预览。

## 真实页面热更新

1. 保持 Aureus 运行，双击根目录的 [预览实页.cmd](../../预览实页.cmd)。首次使用需按开发指南安装项目依赖，并在 `frontend/aureus-console` 运行 `npm ci`。
2. 在自动打开的浏览器中进入[总览](http://127.0.0.1:5174/overview)、[设置](http://127.0.0.1:5174/config)或[对话](http://127.0.0.1:5174/chat)。如有登录提示，在浏览器中正常登录。**发送消息、保存设置等操作会影响正在运行的实例。** 只想试点按钮时用 5173 的模拟画廊。
3. 保持浏览器和终端打开，保存 `src` 下的样式或组件。CSS 通常就地更新，React 组件改动有时会重新加载页面，先保存重要输入。此入口不加载画廊的 `preview/tune.css`。正式桌面窗口仍使用已构建的资源。
4. 在启动窗口按 Ctrl+C 停止预览，Aureus 继续运行。后端换端口后重新打开预览。提示未发现实例时，确认实例与预览使用相同的数据根目录。若 5174 已占用，检查是否已启动预览。

[启动器](../../scripts/launch_live_console.py) 按照与 Windows 启动程序相同的目录规则读取已运行实例登记的端口。[开发服务器](../../frontend/aureus-console/live.config.ts) 只监听本机 127.0.0.1，沿用正式页面入口、登录和权限，转发接口、聊天连接和所需资源。浏览器按来源单独保存主题、字体等本地偏好。

## 从入口到页面

[main.tsx](../../frontend/aureus-console/src/main.tsx) 初始化应用。[路由树](../../frontend/aureus-console/src/router.tsx)通过 `ProtectedLayout` 管理鉴权，[ConsoleShell](../../frontend/aureus-console/src/Shell.tsx) 提供全局导航、标题栏和内容区。[书签解析](../../frontend/aureus-console/src/lib/bookmarks.ts)将旧地址映射到已有页面，登录后的 `next` 地址须通过白名单校验。[桌面适配器](../../frontend/aureus-console/src/lib/desktop.ts)处理原生桥接，[窗口标题栏](../../frontend/aureus-console/src/DesktopTitleBar.tsx)只影响桌面窗口，浏览器沿用常规导航。

| 页面 | 源码 | 页面行为 |
|---|---|---|
| `/`、`/auth` | [鉴权](../../frontend/aureus-console/src/lib/auth.ts) · [表单](../../frontend/aureus-console/src/routes/auth.tsx) | 根路径默认打开总览。根据会话状态显示核验、登录、改密或已就绪页面。核验期间隐藏受保护内容。 |
| `/overview` | [总览](../../frontend/aureus-console/src/routes/overview.tsx) · [恢复提示](../../frontend/aureus-console/src/routes/recovery-notice.tsx) | 汇总运行状态、轮次、规划器当前页与子任务。崩溃摘要只展示日志文件名。确认失败时保留提示。 |
| `/monitor`、`/monitor/logs` | [观察台](../../frontend/aureus-console/src/routes/monitor/index.tsx) · [数据](../../frontend/aureus-console/src/routes/monitor/monitor-data.ts) | 共用标题与标签栏，状态和日志为独立面板。切换时保留外层布局。 |
| `/timeline`、`/chat` | [时间线](../../frontend/aureus-console/src/routes/timeline.tsx) · [网页聊天](../../frontend/aureus-console/src/routes/chat/index.tsx) | 按授权显示历史事件、轮次与直接消息。没有有效来源时隐藏滚动摘要。 |
| `/inbox` | [QQ 收件箱](../../frontend/aureus-console/src/routes/inbox/index.tsx) · [会话设置](../../frontend/aureus-console/src/routes/inbox/session-settings.tsx) | 按当前会话读取内容。会话往来分数 `conversation_affinity` 可为零，未分类归档没有分数。合并转发中的图像复用原消息的访问检查。 |
| `/people` | [人物](../../frontend/aureus-console/src/routes/people/index.tsx) · [详情](../../frontend/aureus-console/src/routes/people/people-view.tsx) | `peopleTab` 为 `special`、`robots` 或 `others`。优先显示当前有权读取的个人事实，再用已验证的迁移资料补充人物线索。 |
| `/memory` 及子路由 | [记忆工作台](../../frontend/aureus-console/src/routes/memory/memory-page.tsx) · [路径](../../frontend/aureus-console/src/routes/memory/paths.ts) | 保留同一标题和五个标签。旧 `operations`、`inspection` 路径重定向到文字记忆。 |
| `/data-management` | [数据管理](../../frontend/aureus-console/src/routes/data-management.tsx) | 独立管理整机 ZIP 导出、下载和恢复。确认前不生成导出记录。 |
| `/learning` | [学习](../../frontend/aureus-console/src/routes/learning/index.tsx) · [查询参数](../../frontend/aureus-console/src/routes/learning/learning-search.ts) | `useLearningSearchParams` 保存 `overview`、`emoji`、`expression`、`jargon` 及筛选状态，子页按需加载。 |
| `/config`、`/persona`、`/prompts` | [设置](../../frontend/aureus-console/src/routes/config/index.tsx) · [身份](../../frontend/aureus-console/src/routes/persona/index.tsx) · [提示词](../../frontend/aureus-console/src/routes/prompts/index.tsx) | `focus` 定位设置，`preview=gallery` 打开[组件预览](#组件预览)。身份和人格分层编辑。提示词按模板保留草稿与预览。 |
| `/models`、`/organs`、`/keys` | [服务商和模型](../../frontend/aureus-console/src/routes/models/index.tsx) · [器官绑定](../../frontend/aureus-console/src/routes/organs/index.tsx) · [密钥](../../frontend/aureus-console/src/routes/keys/index.tsx) | 分开显示本地配置兼容性、当前生效的绑定和网络探测结果。 |
| `/plugins` | [插件](../../frontend/aureus-console/src/routes/plugins/index.tsx) | 已安装清单包含 SnowLuma 适配器。每个插件的界面集中在它自己的设置页。 |

新增静态页时，同步调整 `consoleDestinations`、延迟加载的路由、导航、后端 [CONSOLE_PAGE_PATHS](../../aureus/web/console_assets.py) 和[固定页巡检](../../tests/web/audit_pages.py)。从导航进入、直接访问、刷新以及登录后返回，都应到达同一页面。鼠标或键盘触发预加载时只取路由模块，进入页面后再读取数据。

## 请求与缓存

- 请求已有完整类型声明的 JSON 接口时，使用[类型化客户端](../../frontend/aureus-console/src/lib/typed-api.ts)的 `typedGet`、`typedPost`、`typedPut`、`typedPatch`、`typedDelete`。模板路径参数放在 `path`，查询参数放在 `query`。把查询函数的 `signal` 传至请求层，例如 `typedGet('/api/overview', { signal })`。请求体和返回类型来自[生成文件](../../frontend/aureus-console/src/lib/generated/api-types.ts)。
- 表单上传使用 `typedPostForm`，要读取状态码和响应头时用 `typedGetResponse` 或 `typedPostResponse`。其他同源请求使用 [api、apiData、apiFile](../../frontend/aureus-console/src/lib/api.ts)。鉴权层处理 401。收到 403 时，清理已无权查看的缓存内容。只有当接口用 404 表示授权失效时，才启用 `meta.clearOnNotFound`。
- [queryKeys](../../frontend/aureus-console/src/lib/query.ts) 统一管理资源键。已有快照加字段时复用原查询，比如 `overviewSnapshot`。读取范围由账号、会话、筛选条件和每页条数共同决定。学习资源共用 `learningResourceKeys`，让后台刷新和页面读取命中同一份缓存。
- [usePageQuery](../../frontend/aureus-console/src/lib/pagination.ts) 把末尾页码、偏移或筛选对象中的 `page` 提取到 `pageIdentity`。上次读取成功、数据仍然有效且读取范围相同时，`pagePlaceholder` 可暂时保留旧数据。`pageView` 按当前可见的记录显示页码，复核完成前旧行只读。
- [时间线合并](../../frontend/aureus-console/src/routes/timeline-data.ts)比较 `window_start` 时，按 UTC 取较晚的起点，保留恰好位于起点的记录。合并时保留微秒精度、最新摘要和阅读位置。过期记录只从当前列表移出。切换会话时取消旧聊天请求，忽略迟到的响应。
- 按 [D585](../10-decisions.md#d585--内容缩短时保留阅读位置2026-12-30) 保留阅读位置。时间线、网页聊天和收件箱会话在内容缩短时从上方补足滚动空间，向下滚可看到最新内容或空状态。设置、目录和记忆列表从下方补足，向上滚可回到内容。

### 实时通知

[createConsoleLive](../../frontend/aureus-console/src/lib/console-live.ts) 在鉴权后建立 [WebSocket](../../frontend/aureus-console/src/lib/ws.ts) 连接 `/ws?events=1`。页面通过 `useConsoleLive().subscribe` 订阅，卸载时取消订阅。调用 `sendChat({ text, request_id })` 发送直接消息。收到 `accepted` 时只拿到 `message_key`，后续再接收 `reply`、`notice` 或 `error`。

| 主题 | [查询失效范围](../../frontend/aureus-console/src/lib/live-query.ts) |
|---|---|
| `timeline`、`inbox`、`round`、`viewport` | 刷新时间线、总览、当前轮次或观察台的相关子项。[会话活动](../../frontend/aureus-console/src/routes/inbox/inbox-activity-refresh.ts)还要核对当前会话。 |
| `inbox` 带 `session_settings=true` | 额外刷新 `queryKeys.sessionSettings`、表达和黑话查询。普通来信不触发设置重读。 |
| `resources` | `language` 刷新黑话和表达，`expression` 或 `emoji` 只刷新指定学习资源及相应覆盖率。其他资源按记忆查询组处理。 |
| `console` | 依据 `data.section` 更新设置、主题、人物、模型、器官、密钥、提示词、插件或备忘。模型及器官变化还影响提示目录。 |
| `resync` | 重新同步跨页缓存、称呼和主题包，处理断线期间遗漏的变化。 |

登录和重连后，控制台读取 `GET /api/status` 返回的 `incremental_updates`。开启增量更新时，聊天和时间线通过 `since_id` 读取新增记录，关闭时重读最新窗口。控制台以 250 毫秒为间隔合并通知，最长等待 2 秒。若收到通知时读取尚未完成，等当前请求结束后再刷新。每次读取仍须鉴权。

## 读取轮次与送达

[RoundFlow](../../frontend/aureus-console/src/routes/round-flow.tsx) 展示决策结果和各阶段用时。[轮次选择](../../frontend/aureus-console/src/routes/round-data.ts)区分当前活动与最近一次完成的记录。[耗时明细](../../frontend/aureus-console/src/routes/round-timing.tsx)中的 `total_first_token_ms` 从收件等待结束算到首次确认送达，`total_end_to_end_ms` 从通道收到消息时起算。保留零值，缺失值留空。要确认全部片段是否送达，查看逐段回执。

总览和观察台的「调用详情」只显示当前轮次有权读取的回复独白。同轮有多次回复时显示最近一条非空独白。送达后的复查、等待或结束不会清空它。切换轮次或会话时，上一轮的独白不会带入。

[deliverySummaries](../../frontend/aureus-console/src/routes/delivery-summary.ts) 按回复 ID 分组，对有序号的片段去重，单独统计非文本动作。遇到 `planned_emoji` 时还要核对表情结果。缺少标识、序号不连续或回执冲突时，显示「无法确定」。

总览用[实时读取](../../frontend/aureus-console/src/routes/live-round-data.ts)跟踪全局轮次。跟踪期间，同一查询连续失败三次后显示提示，只统计已结束的请求，取消不计入。查询成功或跟踪结束时清除提示。

| 要确认的问题 | 数据与显示 |
|---|---|
| 向模型提交了哪些内容 | [规划器输入](../../frontend/aureus-console/src/routes/monitor/pseudo-cli-panel.tsx)和[时间线尝试](../../frontend/aureus-console/src/routes/timeline-item.tsx)区分预览、准备失败、取消与实际请求。 |
| 图片说明何时可用 | [后台图片](../../frontend/aureus-console/src/routes/background-images.tsx)按提交序号显示后台处理进度。消息编号的顺序可能与提交顺序不同。 |
| 哪些旧图进入了本轮 | [图片回忆](../../frontend/aureus-console/src/routes/monitor/image-recall.tsx)分别显示本地命中、被排除的结果、迟到的结果和各角色的实际引用。 |
| 为什么会话与总览显示不同 | [会话活动](../../frontend/aureus-console/src/routes/inbox/inbox-activity.tsx)按完整路由筛选，总览采用全局查询。先检查访问范围和采样时点。 |

## 页面模板与共享组件

从 [ui/index.ts](../../frontend/aureus-console/src/ui/index.ts) 引入公共组件，编辑器、会话和线程专用组件分别从 [ui/editors](../../frontend/aureus-console/src/ui/editors.ts)、[ui/streams](../../frontend/aureus-console/src/ui/streams.ts)、[ui/threads](../../frontend/aureus-console/src/ui/threads.ts) 取用。创建页面时，先选[固定模板](../../frontend/aureus-console/src/ui/Templates.tsx)。需要新布局或样式时，优先扩展对应的共享组件，避免在路由模块中重复实现。

| 场景 | 模板与组合 | 调用端负责什么 |
|---|---|---|
| 配置编辑 | `SettingsPage`、[SettingsLayout](../../frontend/aureus-console/src/ui/SettingsLayout.tsx) | 搜索条件、匹配结果、当前节、编辑草稿和生效提示。工作台可通过 `subpage` 显示子页，保留隐藏工作台的编辑状态。两种布局都可用 `headingRef` 聚焦标题。 |
| 资源列表 | `ResourcePage`、`DirectoryDetail` | 筛选、翻页、选择、详情和返回。工具反馈用 `headerFeedback`，工作台子页通过 `WorkbenchFeedback` 接入预留区域。 |
| 多项运行状态 | `DashboardPage`、`Board`、[PackedBoard](../../frontend/aureus-console/src/ui/PackedBoard.tsx) | 每张卡片单独维护状态和操作。按实测高度分列，底部快捷操作横跨各列。 |
| 阅读与对话 | `ConversationPage`、`FixedToolbar` | 将固定控件、可滚动内容和输入区分开。只读页面可以省略输入区。 |
| 登录与恢复 | `TaskPage` | 脱离主界面布局时用 `standalone`，可传 `mark`、`onSubmit`、`announcement`。等待鉴权时使用 `pending`，页面只保留一个主内容区。 |

### 按操作选择控件

| 操作 | 共享组件与用法 |
|---|---|
| 标题与滚动 | [PageHeader](../../frontend/aureus-console/src/ui/PageHeader.tsx) 使用静态标题和独立操作。[ScrollEdge](../../frontend/aureus-console/src/ui/ScrollEdge.tsx) 直接包裹独立滚动区域，固定工具留在外面。`--ui-scroll-paint-space` 为按钮阴影预留绘制范围。 |
| 分组与阅读 | `Card`、`Panel`、`Section`、`Divider` 构造分区。`Card` 的 `summary` 变体展示所选对象。[Composites.tsx](../../frontend/aureus-console/src/ui/Composites.tsx) 提供 `Text`、`CardHeading`、`Facts`、`ActionRow`、`Summary`、`Metrics`、`Outcome`、`StageRow`。 |
| Markdown 说明 | [Markdown](../../frontend/aureus-console/src/ui/Markdown.tsx) 在卡片标题下展示格式化文字。直接从 `ui/Markdown` 导入，传入 Markdown 字符串。组件使用 `react-markdown` 与 `remark-gfm` 处理标题、列表、任务项、表格等内容。用 `headingLevel` 指定一级标题的实际层级，默认从卡片内的四级标题开始，最深为六级。代码块与宽表格可在卡片内横向滚动。省略 `resources` 时只显示文字和文档结构。需要图片和链接时，由调用方提供 `link`、`image` 两个地址解析函数，返回 `undefined` 表示只显示文字。要定位当前文档的标题，`link` 返回以 `#` 开头的片段，组件负责解码和查找。图片使用 [MediaPreview](../../frontend/aureus-console/src/ui/Media.tsx) 在行内显示图片，点击放大。 |
| 普通与确认操作 | [Button](../../frontend/aureus-console/src/ui/Button.tsx) 支持 `default`、`primary`、`danger`、`ghost`。`IconButton` 要有图标和清晰的中文名称，独立刷新可用圆形样式。成对使用 `DecisionButton` 时，按取消、确认的顺序居中排列，在正文说明费用和操作后果。 |
| 编辑与搜索 | [Editing.tsx](../../frontend/aureus-console/src/ui/Editing.tsx) 提供 `EditForm`、`FieldGroup`、`OptionRow`、`SettingRow` 与 `focusSetting`。`Field` 和 `FormRow` 在同一预留区域交替展示提示和校验错误。`Switch` 表示开关，`Checkbox` 用于选择、筛选与确认。 |
| 选择与排序 | [Select](../../frontend/aureus-console/src/ui/Select.tsx) 保留原生选择语义，支持 `options` 和分组。[Picker](../../frontend/aureus-console/src/ui/Picker.tsx) 提供可搜索选项与键盘操作。`PickerOption.value` 应唯一。选择器与设置搜索共用 `PickerPanel` 下拉面板。在「页面 → 表格与选择」中点击「选择读物」即可预览。`OrderedList` 用稳定键保持次序。连续数值可用 [PixelSlider](../../frontend/aureus-console/src/ui/PixelSlider.tsx)。 |
| 目录与表格 | [DirectoryEditor](../../frontend/aureus-console/src/ui/Management.tsx)、[DataTable](../../frontend/aureus-console/src/ui/DataTable.tsx)、[Collection](../../frontend/aureus-console/src/ui/Collection.tsx)、[PreviewCard](../../frontend/aureus-console/src/ui/PreviewCard.tsx) 分别用于编辑目录、显示数据表、展示集合和预览。分开显示无数据、读取错误和资源不可用的状态。 |
| 标签与分页 | [Tabs](../../frontend/aureus-console/src/ui/Tabs.tsx) 用 `id`、`label`、`content`、`disabled` 定义项目。`footer` 放切换时要保留的共享控件。[Pager](../../frontend/aureus-console/src/ui/Pager.tsx) 绑定当前显示的页码，`RoutePanel` 显示子页。 |
| 对话框与抽屉 | [Dialog、FormDialog](../../frontend/aureus-console/src/ui/Dialog.tsx)、[Drawer](../../frontend/aureus-console/src/ui/Drawer.tsx)、[ConfirmDialog](../../frontend/aureus-console/src/ui/ConfirmDialog.tsx) 管理焦点和关闭操作。把长度可变的内容放进滚动区，给固定按钮留出空间。 |
| 文件与媒体 | [FileSelection](../../frontend/aureus-console/src/ui/Forms.tsx) 处理文件拖放和选择，下载使用 `DownloadButton` 和 [downloadBlob](../../frontend/aureus-console/src/ui/download.ts)。[MediaGrid](../../frontend/aureus-console/src/ui/MediaGrid.tsx)、[AssetGrid](../../frontend/aureus-console/src/ui/AssetGrid.tsx) 按布局决定可容纳的项目数。`MediaCard`、`MediaPreview` 分开呈现列表与详情。 |
| 会话与事件流 | [ThreadLayout](../../frontend/aureus-console/src/ui/ThreadLayout.tsx) 组合目录、标题和活动。[MessageFeed](../../frontend/aureus-console/src/ui/Messages.tsx)、[Composer](../../frontend/aureus-console/src/ui/Composer.tsx)、[EventStream](../../frontend/aureus-console/src/ui/EventStream.tsx) 分别负责消息、输入与事件。滚动时用 [useThreadAnchor](../../frontend/aureus-console/src/ui/useThreadAnchor.ts) 及[消息锚点](../../frontend/aureus-console/src/ui/message-anchor.ts)保存当前可见消息和跟随状态。 |
| 图与状态面板 | [FlowBoard](../../frontend/aureus-console/src/ui/FlowBoard.tsx) 负责关系展示、键盘移动和复位。[Network](../../frontend/aureus-console/src/ui/Network.tsx) 与[布局算法](../../frontend/aureus-console/src/ui/network-layout.ts)用于网络图。[Dashboard](../../frontend/aureus-console/src/ui/Dashboard.tsx)、[Terminal](../../frontend/aureus-console/src/ui/Terminal.tsx) 负责状态和终端内容。数值尚未测量或没有上限时，给 `Meter` 传入 `null` 并附文字说明。 |

### 异步反馈

[FeedbackPhase](../../frontend/aureus-console/src/ui/Feedback.tsx) 的取值为 `idle`、`pending`、`success`、`stale`、`error` 或 `uncertain`。页面据此决定显示哪些内容、是否允许编辑。

| 场景 | 处理方式 |
|---|---|
| 首次读取 | 先挂载标题、已有工具和页面框架。仅在等待数据的区域显示带中文 `label` 的 `LoadingDots`，依赖数据的操作暂时不可用。 |
| 后台刷新 | 保留有效且仍获授权的旧内容、焦点、位置和按钮尺寸。普通等待不发送全局通知。 |
| 读取失败 | 首次失败时在出错区域显示错误与重试按钮。已有结果时标注过期，只重读受影响的来源。成功读取且确实没有记录时才显示空列表。 |
| 编辑被拒绝 | 保留可复核的草稿，清除敏感输入。在具体字段或当前对话框解释原因。 |
| 写入已确认 | 显示回执和生效时间。后续刷新失败时保留成功回执，并提供重新读取的入口。 |
| 写入结果未知 | 提示结果未知，先核对状态，禁止自动重放。密钥列表不显示密钥值，无法据此确认具体写入内容。 |
| 访问被撤销 | 移除受保护数据、待处理通知和相关选择。丢弃迟到响应中的旧内容。 |

`ReceiptAction` 在等待时保留键盘焦点并阻止重复激活。`RegionFeedback` 处理局部状态，`CollectionFeedback` 分别显示读写结果。用户点击重试时，[useReadAction](../../frontend/aureus-console/src/lib/wait.ts) 会复用进行中的请求。`watchReadFailures` 只统计目标查询中已结束的失败请求。

在应用根节点挂载 [ToastHost](../../frontend/aureus-console/src/notices/ToastHost.tsx)，浏览器测试也要挂载。普通消息、成功通知和写入进度显示在右上角，错误通知从右下角向上排列。每个角落最多显示三条，第四条到达时最早的一条退出。用 [pushToast、dismissNotices](../../frontend/aureus-console/src/notices/toast.ts) 按类别和操作合并或清理通知。通知覆盖对话框时，检查下层控件是否仍可按预期点击。

## 主题与动效

[基础变量](../../frontend/aureus-console/src/ui/tokens.css)和[表面样式](../../frontend/aureus-console/src/ui/surfaces.css)统一颜色、间距、层级与材质。图标来自 16 × 16 的[像素注册表](../../frontend/aureus-console/src/ui/icons/registry.ts)和 [Icon](../../frontend/aureus-console/src/ui/icons/Icon.tsx)，新增图标时同时核对[主题包服务](../../aureus/web/theme_packs.py)的允许列表。`TooltipHost` 和 [FieldHelp](../../frontend/aureus-console/src/ui/FieldHelp.tsx) 共用短提示。鼠标悬停默认等待 600 毫秒，键盘聚焦时直接显示提示。用 Escape 关闭详情弹层时，焦点回到触发按钮，控件跳过这一次提示，避免在关闭过程中再次打开弹层。

- [主题](../../frontend/aureus-console/src/lib/theme.ts)、[字体](../../frontend/aureus-console/src/lib/font.ts)与[密度](../../frontend/aureus-console/src/lib/density.ts)分别保存偏好。[主题包](../../frontend/aureus-console/src/lib/theme-pack.ts)用 `packAsset` 校验目录与版本，`applyActiveThemePack` 和 `refreshThemePack` 同步 CSS、图标与动效。
- [路由进入](../../frontend/aureus-console/src/ui/motion/controller.ts)动画在路由提交后播放，后台刷新时不重播。父容器控制首次出现的动效，内部控件处理后续变化。`RecordList`、`ActivityList` 使用稳定记录 ID，`PanelOutlet` 和 `RoutePanel` 保持工作台外层稳定。
- [动效预设](../../frontend/aureus-console/src/ui/motion/presets.ts)和[统一样式](../../frontend/aureus-console/src/ui/motion/motion.css)管理时长、缓动和减少动态效果。命令式动画通过 `watchMotionPreset` 监听预设变化，结束或卸载时清理订阅。对话框关闭即释放焦点，退出动画期间不再响应操作。

### 组件预览

在「设置 → 基础设置」滚到最底部，点「部件与动效预览」打开独立子页（`/config?preview=gallery`）。点「返回基础设置」回到原入口。切换浅色、深色、预览密度或窄屏预览，只影响下方示例。选择「部件」「页面」「图标」「动效」或「插件」浏览，也可用「查找示例」按组件名、中文主题或插件字段定位。方向键移动，回车选择。「用法与来源」列出操作方式和源码位置。「全部示例」返回当前分类。

「图标」支持按名称筛选。在「动效」中按中文名称选择预设后点试播。切换类别或停止试播会结束当前动效。系统开启减少动态效果时仅显示静态样本。[DesignGallery](../../frontend/aureus-console/src/ui/gallery/DesignGallery.tsx) 从[目录](../../frontend/aureus-console/src/ui/gallery/catalog.ts)加载[页面示例](../../frontend/aureus-console/src/ui/gallery/TemplateExamples.tsx)和[插件示例](../../frontend/aureus-console/src/plugins/gallery/PluginExamples.tsx)。检查窄屏、键盘操作、局部失败重试、焦点返回与低动效模式。预览只用模拟数据。

### 组件边界检查

在 `frontend/aureus-console` 下执行 `npm run check:ui`。[检查入口](../../frontend/aureus-console/scripts/check-ui-guardrails.mjs)从生产入口追踪导入、再导出和懒加载，并校验路由与书签。出现 `no-native-view`、`no-presentation-prop` 或 `no-opaque-props` 时，把样式和布局移回[实际绘制控件](../../frontend/aureus-console/scripts/composition-owners.mjs)，由调用方通过明确的属性传入内容和交互行为。`require-page-template` 要求页面返回注册过的完整模板。

新增共享控件时同步补全[入口核对](../../frontend/aureus-console/scripts/composition-entry.mjs)、[组合规则](../../frontend/aureus-console/scripts/composition-rules.mjs)、[样式归属](../../frontend/aureus-console/scripts/composition-css.mjs)、测试和预览。新增检查模块也要纳入配套源码包。

## 设置与授权

[RuntimeSettings](../../frontend/aureus-console/src/routes/config/settings.tsx) 负责草稿、生效提示、保存和恢复。`configFields` 从[字段元数据](../../frontend/aureus-console/src/routes/config/config-data.ts)构造控件，[场景导航](../../frontend/aureus-console/src/routes/config/destinations.ts)与[字段控件](../../frontend/aureus-console/src/routes/config/settings-controls.tsx)共享定位键。结构化列表通过[编辑器](../../frontend/aureus-console/src/routes/config/structured-editor.tsx)和[编码规则](../../frontend/aureus-console/src/routes/config/structured-values.ts)处理。字段本身的默认值、范围和依赖见[运行参数](config.md)。

每行保留“恢复默认”，需要放弃未保存的草稿或撤销上次修改时使用顶部的整批操作。字体、密度和材质直接选择生效，要改回原样可重新选择。参数帮助和恢复预览按字段的 `effect` 显示[生效时机](backend.md#运行设置何时生效)。保存后按回执提示本次结果，按 `pending_runtime` 显示仍需重启的项和实际运行值。一批修改可以同时包含两种生效方式。

| 操作 | 核对事项 |
|---|---|
| 平台设置 | 参考 [QQSettings](../../frontend/aureus-console/src/routes/inbox/qq-settings/index.tsx) 和 [qqGroups](../../frontend/aureus-console/src/routes/config/qq-fields.ts)。页面沿用全局布局、搜索和反馈，各平台分别保存草稿。在横屏和手机上检查能否直接定位设置、滚动到最后一项。 |
| 账号核验 | [OwnerVerification](../../frontend/aureus-console/src/routes/config/owner-verification.tsx) 显示服务端返回的账号和操作影响。`/api/qq-link/confirm` 要带回同一个 `challenge_id`。[身份表单](../../frontend/aureus-console/src/routes/persona/persona-editors.tsx)按来源区分授权。移除手工配置后，单独验证过的账号仍保留相应权限。 |
| 恢复默认值 | [ResetPreview](../../frontend/aureus-console/src/routes/config/reset-preview.tsx) 先请求 `/api/config/restore-defaults/preview`，确认时提交同一范围和快照。受保护的更改还需要当前密码。 |
| 备忘上限 | [CapacityReview](../../frontend/aureus-console/src/routes/config/memo-capacity.tsx) 对照 `/api/config/memos/preview` 的记录编号、版本、内容和保留数量。内容变动后重新审阅。 |
| 身体与额度 | [BodyTopic](../../frontend/aureus-console/src/routes/config/body-settings.tsx) 读取 `vital_signs.daily_quota`、`optional_ceiling`、`month_remaining`。分别显示未读到、未限制和已耗尽。若保存的值需重启才生效，重启前继续显示当前读数。 |
| 会话授权 | [SessionSettingsDialog](../../frontend/aureus-console/src/routes/inbox/session-settings.tsx) 按会话路径区分缓存。备注、群管理和学习各有权限。清理提案见 [InboxRetention](../../frontend/aureus-console/src/routes/inbox/inbox-retention.tsx)，关闭对话框时丢弃对应快照。 |

### 模型诊断

模型表可通过 `/models?model=…` 筛选，`/organs?organ=…` 定位绑定。新增模型沿用当前服务商，删除前显示[路由影响](../../frontend/aureus-console/src/routes/models/route-impact.ts)。[模型编辑器](../../frontend/aureus-console/src/routes/models/model-editor.tsx)的 `context_window_tokens` 可留空采用离线估算。`detected_context_windows` 是服务端探测结果，应与手工值分开。

[器官详情](../../frontend/aureus-console/src/routes/organs/organ-details.tsx)按路由顺序显示优先级和协议能力。修改前核对当前配置，提交时带上 `expected_config`。服务器取得写锁后再次检查，防止旧草稿覆盖新配置。

`eligible_models` 列出本地配置兼容的模型。[真实能力探测](../../frontend/aureus-console/src/routes/models/probes.tsx)会向服务商发送请求，可能产生费用，必须先提示用户并等待用户主动操作。测试使用模拟响应。[密钥操作](../../frontend/aureus-console/src/routes/keys/keys-data.ts)不回显凭据。[提示预览](../../frontend/aureus-console/src/routes/prompts/prompt-preview.tsx)显示示例材料，观察台显示实际提交的内容。

## 记忆与学习

| 功能 | 路由与入口 | 读取和编辑规则 |
|---|---|---|
| 文字记忆 | [文字目录](../../frontend/aureus-console/src/routes/memory/text.tsx) · [编辑器](../../frontend/aureus-console/src/routes/memory/text-editor.tsx) | `/memory` 和 `/memory/text` 共享目录与缓存。分开显示启用、可召回、已被新版本取代和可恢复等状态。只在展开「核对来源」时取原件，失败时隐藏旧文本。 |
| 人物画像 | [画像列表](../../frontend/aureus-console/src/routes/memory/profiles.tsx) · [画像编辑](../../frontend/aureus-console/src/routes/memory/profile-editor.tsx) | `/memory/profiles` 只列有画像的人物。维护动作置于抽屉标题区，受权限控制。 |
| 关系图 | [图谱读取](../../frontend/aureus-console/src/routes/memory/graph-data.ts) · [跨页定位](../../frontend/aureus-console/src/routes/memory/graph-handoff.ts) | `/memory/graph` 检查 `X-Aureus-Graph-Revision`。授权失效或版本变化时丢弃旧快照。 |
| 图片记忆 | [图片页](../../frontend/aureus-console/src/routes/memory/pictures.tsx) · [目录](../../frontend/aureus-console/src/routes/memory/image-directory.tsx) · [详情](../../frontend/aureus-console/src/routes/memory/image-detail.tsx) | `/memory/images` 区分原件是否可读与索引状态。收件图片按消息 ID 和附件位置定位。相似检索要求有效索引。 |
| 记忆流 | [事件列表](../../frontend/aureus-console/src/routes/memory/flow.tsx) · [查询](../../frontend/aureus-console/src/routes/memory/audit-data.ts) | `/memory/flow` 使用 `key_only=true`。服务端按时间、会话和类型筛选后分页。页面只展示事件，不加载或预取后台任务、历史回填和图片处理数据。 |

[图片管理客户端](../../frontend/aureus-console/src/routes/memory/image-memory-data.ts)和[更改确认](../../frontend/aureus-console/src/routes/memory/image-actions.tsx)绑定当前版本、选择和预览数量。修改后刷新受影响的行与详情。图片记录开关、历史读取与主动查询的有效条件见[记忆设置](../../frontend/aureus-console/src/routes/config/memory-settings.tsx)和[后端图片记忆](backend.md#图片记忆)。关闭上级开关时保留下级选项的设置。

[召回调试](../../frontend/aureus-console/src/routes/memory/recall-preview.tsx)只在用户提交后执行本地预览。预览显示覆盖率、各分支的候选和本地估算。要核实哪些信息进入了模型请求，按相同来源键查找 `recall_dispatches`。

[表达与黑话学习](../../frontend/aureus-console/src/routes/learning/learning-scope.tsx)分别显示会话偏好和实际学习资格。[表情目录](../../frontend/aureus-console/src/routes/learning/emoji/emoji-data.ts)按格式、状态和分页键读取。[文本学习](../../frontend/aureus-console/src/routes/learning/overview/use-text-learning.ts)分为准备、逐段抽取和导入，抽取可能产生费用。暂停在段落之间生效，重试时只选择失败的段落。

整机 ZIP 在「数据管理」中处理。取消或按 Escape 保留选择，不创建导出记录。插件清单只含 ID。恢复时先检查压缩包、选择可用分组并核对影响，确认后在下一次 Core 启动时应用。详见[导入与备份](backend.md#web-接口与数据迁移)。

## 插件与宿主

[插件管理页](../../frontend/aureus-console/src/routes/plugins/index.tsx)默认打开「已安装」。搜索和「有更新」可以与「更多筛选」中的分类、状态组合使用。「清除筛选」恢复完整清单。状态条的每一格对应一个条目，文字计数和分组说明加载结果。启用允许插件运行，加载成功还要有相应的运行记录。进入已启用且受信任的插件设置时加载该插件的面板、命令、设置与页面。离开设置即卸载界面，后台任务仍可运行。

点击插件主体，或用键盘聚焦后按回车，进入[设置](../../frontend/aureus-console/src/routes/plugins/plugin-detail.tsx)。用 `Tabs` 切换到「详情」，核对作者、版本、来源、摘要、权限和[包内说明](plugin-ui.md#插件说明)。README 卡片使用 `Markdown`。通过 `resources` 传入当前插件的链接和图片解析规则，通用组件负责排版与交互。原始 HTML 保留为文字。使用 `github-slugger` 为每篇说明单独生成标题标识。点击 README 目录锚点时在当前文档中滚动到对应标题并移交焦点，不改动路由。包内图片按插件来源和包摘要读取，网络图片由浏览器延迟加载。桌面窗口通过已有外链处理打开用户点击的网页链接。列表用 `PreviewCard` 的 `layout="row"` 排列图标、简介和操作，`footer` 显示权限或错误提示。启停、更新和卸载按钮独立于进入设置的按钮。`StatusStrip` 与文字计数配合展示不同状态。内置插件只读，用户安装的插件更新前需确认新包的权限和摘要。卸载会移除程序包、授权和插件数据，确认前请先备份。

插件使用[声明式界面](plugin-ui.md)。[市场](../../frontend/aureus-console/src/routes/plugins/marketplace.tsx)提供版本和权限预览。读取失败时保留仍有权查看的目录并暂停相关修改。访问被拒时，清除选择和相关视图。

1. [parseDescription](../../frontend/aureus-console/src/plugins/description.ts) 检查路由、面板、命令、设置、导航和引用。既有 React 或 iframe 界面只展示兼容性提示，不加载可执行入口。
2. 每次用户打开插件界面，[PluginManager](../../frontend/aureus-console/src/plugins/PluginManager.ts) 都会创建控制器和注册集合。[PluginRuntime](../../frontend/aureus-console/src/plugins/PluginRuntime.tsx) 跟踪登录会话和软件包列表。关闭界面、停用插件、退出登录、权限变更或更新软件包后，宿主取消旧请求并移除相关内容。
3. [PluginContributionView](../../frontend/aureus-console/src/plugins/PluginViews.tsx) 和 [PluginSections](../../frontend/aureus-console/src/plugins/PluginSections.tsx) 只渲染允许的内容与动作。`console.read` 当前只支持 `incremental_updates`。未收到布尔值时显示不可用。读取被拒绝后，恢复权限后需重新进入相应插件设置。

宿主管理 [SnowLuma](../../frontend/aureus-console/src/routes/plugins/snowluma.tsx)。列表和设置共享状态，只有在本机登录后才可更改开关。读取状态成功后，若 SnowLuma 已运行、没有待处理的写入且地址为有效的 `http://127.0.0.1:<端口>/`，页面才显示控制台链接。扫码和账号管理由 SnowLuma 控制台处理。详见[托管边界](backend.md#snowluma)。

## 构建与发布

按[开发指南](../11-dev-guide.md)安装 Python 依赖和两组锁定版本的前端依赖。在仓库根目录执行下列命令。

| 命令 | 作用 |
|---|---|
| `npm --prefix frontend/aureus-console run check` | TypeScript 类型检查、组件边界和 Vitest。 |
| `uv run --no-sync python scripts/export_openapi.py` | 更新 OpenAPI 和类型文件。加 `--check` 只核对差异。 |
| `uv run --no-sync python scripts/build_console.py` | 构建、验证并更新仓库中的 `aureus/web/static/console/`，让发布资源与源码保持一致。 |
| `uv run --no-sync python scripts/build_console.py --verify-only` | 只检查已有静态资源与清单。 |
| `uv run --no-sync python scripts/build_console.py --check` | 在临时目录重建，对比资源、压缩文件、清单与依赖声明，不覆盖原包。 |
| `uv run --no-sync python scripts/release_source.py --check-wheel` | 从本地 Git HEAD 临时构建并验证带配套源码的 wheel。`--wheel <新目录>` 保留产物。 |
| `uv run --no-sync python scripts/release_source.py --check aureus-source.zip` | 对照同一提交核验下载的配套源码。 |

[Vite 配置](../../frontend/aureus-console/vite.config.ts)用 `manualChunks` 为启动依赖和共享组件分块。改变分块后分别核对登录、主界面和目标页面加载的脚本与压缩体积。[构建脚本](../../scripts/build_console.py)负责资源一致性，[依赖声明](../../scripts/console_notices.py)和[配套源码](../../scripts/release_source.py)另行校验。打开控制台的[源码与许可证](../../frontend/aureus-console/src/SourceLicenseDialog.tsx)时，页面按需检查 `/console/source.zip` 与 `/console/notices.txt`。缺失附件返回 404。

桌面启动器可用 `powershell -NoProfile -File scripts/build-launcher.ps1 -OutputPath build/desktop/Aureus.exe` 单独编译，保留相对目录 `scripts/webview2/`。桌面运行还需要 Microsoft Edge WebView2 Runtime。参见[Windows 独立包](../windows-distribution.md)。浏览器交互按[界面验收](console-audit.md)检查，原生窗口与真实 QQ 登录需分开记录。
