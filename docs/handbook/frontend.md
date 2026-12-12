# 前端开发手册

[手册目录](README.md) · [页面和路由](#页面和路由) · [请求和缓存](#请求和缓存) · [实时事件](#实时事件) · [组件](#组件) · [图标材质与动效](#图标材质与动效) · [插件扩展点](#插件扩展点) · [验证和发布](#验证和发布)

## 页面和路由

主控制台使用 React、TanStack Router 和 TanStack Query。`main.tsx` 初始化主题、登录状态、查询客户端和路由，`ConsoleShell` 提供导航、页面版心、通知和登录后的实时连接。页面通过 `lazyRouteComponent` 按需加载。[启动](../../frontend/aureus-console/src/main.tsx) · [壳](../../frontend/aureus-console/src/Shell.tsx) · [路由树](../../frontend/aureus-console/src/router.tsx)

| 路径 | 功能与复用入口 |
| --- | --- |
| `/`、`/auth` | 根路径进入总览，旧哈希书签由 `resolveRootBookmark` 解释。登录、改密和同源 `next` 回跳使用 `useAuth`、`resolveAuthNext`。[认证](../../frontend/aureus-console/src/lib/auth.ts) · [书签](../../frontend/aureus-console/src/lib/bookmarks.ts) |
| `/overview` | 总览显示运行快照、轮次、规划器视口和子代理进度。状态摘要读取 `state_text`，疲劳、无聊和最近有效活动使用后端快照。[总览](../../frontend/aureus-console/src/routes/overview.tsx) |
| `/monitor`、`/monitor/logs` | 状态与日志共用懒加载组件。观察页的「待办事项」卡片随 `monitorKeys.status` 刷新，从总览的 `thought_todos` 读取当前允许查看的想说、想问事项，按重要度显示前三项，展开可看其余事项、来源独白、创建时间和适用范围。`pseudoCli` 用于规划器当前视口；`monitorKeys.logs(filter)` 按 `hours`、`level`、`source` 缓存日志。[观察页卡片](../../frontend/aureus-console/src/routes/monitor/monitor-view.tsx) · [取数](../../frontend/aureus-console/src/routes/monitor/monitor-data.ts) |
| `/timeline`、`/chat` | 时间线查看事件和轮次；网页私聊通过实时连接接收消息与回执。二者使用全宽布局。[时间线](../../frontend/aureus-console/src/routes/timeline.tsx) · [聊天](../../frontend/aureus-console/src/routes/chat/index.tsx) |
| `/inbox` | QQ 合并转发在聊天详情内显示节点文本和图片，图片沿用本条消息的附件权限。平台目录、聊天详情、活动和会话设置共用 `ConversationKey`。通过 `conversationId(entry)` 生成前端标识，通过 `conversationScope(key)` 编码会话范围。[收件箱](../../frontend/aureus-console/src/routes/inbox/index.tsx) · [会话数据](../../frontend/aureus-console/src/routes/inbox/inbox-data.ts) |
| `/people`、`/memory/profiles` | 人际页通过 `peopleTab=special/robots/others` 浏览和维护人物；画像页仅列已建档人物，默认显示每人最近三份画像。[人际](../../frontend/aureus-console/src/routes/people/index.tsx) · [画像](../../frontend/aureus-console/src/routes/memory/profiles.tsx) |
| `/memory`、`/memory/text` | 记忆主页和文字页共用段落、情景记忆与事实的查询和缓存。卡片使用像素编辑、删除按钮与启停开关。新文字查询能力从 `text-data.ts` 和既有编辑器接入。[主页](../../frontend/aureus-console/src/routes/memory/home.tsx) · [文字数据](../../frontend/aureus-console/src/routes/memory/text-data.ts) |
| `/memory/images`、`/memory/graph` | 图片记忆浏览媒体；关系图展示实体及关联，从文字详情进入图谱时共用内存交接。[图片](../../frontend/aureus-console/src/routes/memory/pictures.tsx) · [图谱交接](../../frontend/aureus-console/src/routes/memory/graph-handoff.ts) |
| `/memory/transfer`、`/memory/flow` | 迁移页提供预览、导入导出和语料完整性检查；记忆流按时间筛选和分页，可展开纠错与语料报告。[迁移](../../frontend/aureus-console/src/routes/memory/transfer.tsx) · [记忆流](../../frontend/aureus-console/src/routes/memory/flow.tsx) |
| `/learning` | 原生学习工作台的 `tab` 为 `overview/emoji/expression/jargon`。`useLearningSearchParams()` 保存页签和筛选；子页按需加载。`frontend/maibot-learning` 留存上游适配源码。[工作台](../../frontend/aureus-console/src/routes/learning/index.tsx) · [查询串](../../frontend/aureus-console/src/routes/learning/learning-search.ts) |
| `/config`、`/persona`、`/prompts` | 设置页通过 `focus` 定位配置项，含外观和登记的插件设置；人设页编辑身份，Prompt 页管理提示词。[设置](../../frontend/aureus-console/src/routes/config/index.tsx) · [人设](../../frontend/aureus-console/src/routes/persona/index.tsx) · [Prompt](../../frontend/aureus-console/src/routes/prompts/index.tsx) |
| `/models`、`/organs`、`/keys` | 分别管理模型及服务商、查看器官调用工作流、维护密钥。接口实现位于对应的页面目录。[模型](../../frontend/aureus-console/src/routes/models) · [器官](../../frontend/aureus-console/src/routes/organs) · [密钥](../../frontend/aureus-console/src/routes/keys) |
| `/plugins`、`/extensions/$` | 管理扩展包、启停和命令；扩展页按 `/extensions/<插件 ID>/…` 路径查找组件。[管理](../../frontend/aureus-console/src/routes/plugins/index.tsx) · [扩展页](../../frontend/aureus-console/src/routes/plugins/extension.tsx) |

新增静态页面时，在路由树注册懒加载组件，在 `consoleDestinations` 加入导航目的地名册以支持书签和认证回跳，并把直达 URL 加入服务端 `CONSOLE_PAGE_PATHS`，确保刷新直达地址也能获得控制台外壳。独立一级导航由 `Shell.tsx` 的 `sections` 决定。常量从已有路径模块导入。[路径常量](../../frontend/aureus-console/src/routes/memory/paths.ts) · [服务端直达路由](../../aureus/web/console_assets.py)

## 请求和缓存

`/overview` 和 `/monitor` 在路由组件就绪后入场。总览快照、近期记录分别加载，观察页用 `monitorKeys.status` 读取总览，用 `monitorKeys.feed(id)` 分开读取三组时间线。局部重试只刷新失败区域。`/monitor/logs` 等页面仍等待首次读取完成。[入场控制](../../frontend/aureus-console/src/Shell.tsx) · [观察页数据](../../frontend/aureus-console/src/routes/monitor/monitor-data.ts)

| 机制 | 入口和参数 |
| --- | --- |
| HTTP 契约 | 契约齐全的 JSON 接口优先 `typedGet(path, options)`、`typedPost/Put/Patch(path, body, options)`、`typedDelete(path, options)`；`options.path` 提供模板参数，`options.query` 提供查询字段，`signal` 取消过期页面请求。响应和请求体类型通过 `EndpointResponse<'GET /…'>` 与 `EndpointBody<'POST /…'>` 获取。[类型化请求](../../frontend/aureus-console/src/lib/typed-api.ts) · [生成类型](../../frontend/aureus-console/src/lib/generated/api-types.ts) |
| 传输状态 | 表单文件使用 `typedPostForm`；需分辨状态码、响应头时使用 `typedGetResponse`、`typedPostResponse`。其余同源 `/api/` 使用 `api`、`apiData`、`apiFile`。`ApiError.status` 表示状态码。401 交认证层处理，查询收到 403 后清除受限资源的缓存数据。[传输层](../../frontend/aureus-console/src/lib/api.ts) · [查询客户端](../../frontend/aureus-console/src/lib/query.ts) |
| 页面缓存键 | `queryKeys` 提供 `overview/timeline/inbox/monitor/config/models/organs/keys/persona/prompts/people/plugins/learning` 和 `profiles/pictures/textMemory/memoryFlow/memoryOperations`。分页、筛选及会话标识追加在相应类别下方。[公共键](../../frontend/aureus-console/src/lib/query.ts) |
| 学习资源缓存 | `learningResourceKeys.emoji/expression/jargon` 在工作台与实时刷新间共用。后台索引整理用 `workbenchIdsKey`；成功后使三个资源键失效。禁用会话语言操作会同时失效表达和黑话键。[查询键](../../frontend/aureus-console/src/lib/query.ts) · [工作台接口](../../frontend/aureus-console/src/routes/learning/api.ts) |
| 等待状态 | `useInitialReadWait(isFetching, hasData)` 将首次读取与后台更新区别处理，显式操作用 `runActiveRequest(request, kind)`。`useStartupPage(ready)` 通知启动壳页面已准备好。[等待](../../frontend/aureus-console/src/lib/wait.ts) · [启动交接](../../frontend/aureus-console/src/lib/startup.ts) |

例如总览从查询函数取得 `signal`，并以 `typedGet('/api/overview', { signal })` 请求契约化快照。为已有快照补字段沿用同一查询；只在状态源确实独立时建立额外缓存。[实际调用](../../frontend/aureus-console/src/routes/overview.tsx)

## 实时事件

`createConsoleLive()` 管理登录后打开的 `/ws?events=1`。页面调用 `useConsoleLive().subscribe({ onConnection, onEvent, onChat })`，卸载时调用取消订阅函数。私聊使用 `sendChat({ text, request_id })`；`accepted` 给出 `message_key`，之后会到达 `reply`、`notice` 或 `error`。连接层负责结构校验、断线、探活及重连。[协议](../../frontend/aureus-console/src/lib/ws.ts) · [壳内订阅](../../frontend/aureus-console/src/lib/console-live.ts)

| `LiveEvent.topic` | 刷新范围 |
| --- | --- |
| `timeline`、`inbox`、`round`、`viewport` | 依主题刷新时间线、总览、收件箱及观察台的对应子查询。收件箱活动面板额外检查会话身份。[失效映射](../../frontend/aureus-console/src/lib/live-query.ts) · [活动刷新](../../frontend/aureus-console/src/routes/inbox/inbox-activity-refresh.ts) |
| `resources` | `data.resource=language` 刷新黑话和表达，`expression` 或 `emoji` 刷新单一学习资源。其它资源沿用记忆查询键分组。 |
| `console` | `data.section` 为 `power/config/models/organs/keys/persona/prompts/people/plugins/recall_tuning` 时，刷新相应设置及必要的总览。 |
| `resync` | 重连后使跨页缓存重新和服务器同步。刷新合并窗口为 250 毫秒、最长等待 2 秒；读请求在执行中接到变更时会等读取完成再刷新，避免覆盖较新的结果。 |

事件到公共查询的映射统一写在 `lib/live-query.ts`。新增会话事件时沿用活动面板现有的会话范围和订阅清理方式。

## 组件

公共积木从 `src/ui/index.ts` 导入，属性使用同名 `…Props` 类型。设置页的外观面板载入 `DesignGallery`，能核对主题、密度和动效下的实际效果。[公共导出](../../frontend/aureus-console/src/ui/index.ts) · [图库](../../frontend/aureus-console/src/ui/gallery/DesignGallery.tsx)

| 用途 | 组件和常用参数 |
| --- | --- |
| 页面与布局 | `PageFrame(width, bleed)` 版心 `standard/wide/full`；路由通过 `staticData.layout` 通知壳。`PageHeader(title, subtitle, actions, headingId)` 定义页面标题；`Stack(gap, align)` 纵排、`Inline(gap, align, justify, wrap)` 横排、`Grid(columns, minItemWidth, gap)` 网格。 |
| 容器与列表 | `Card`、`Panel`、`Section`、`Divider(variant=plain/stitch)`；`ListRow` 表示列表条目，`NavItem(active)` 表示当前导航，`Disclosure(summary)` 展开局部内容。 |
| 控件 | `Button(variant, size, loading, iconOnly)` 变体 `default/primary/danger/ghost`；`ButtonGroup` 组织一组操作。`Input`、`Textarea`、`Select`、`Switch`、`SearchField`、`FilePicker` 保留原生输入属性。图标按钮使用 `aria-label` 标明功能。 |
| 表单 | `Field(label, description, error)` 将标签、辅助文字和校验结果与控件关联。`FormRow` 使用稳定的两列标签与表单布局，属性包含 `label/htmlFor/description/error`。 |
| 页签分页 | `Tabs(items, value/defaultValue, onValueChange)` 条目字段 `id/label/content/disabled`；`Pager(page, onPageChange, totalPages)` 支持按页码跳转，游标翻页可用 `hasPrev/hasNext`。 |
| 弹层 | `Dialog`、`Drawer` 共用 `open/title/onOpenChange/headerAction/actions/dismissible` 和原生焦点管理。危险确认或长操作使用 `ConfirmDialog(open, title, onConfirm, onCancel, danger, pending)`。[对话框](../../frontend/aureus-console/src/ui/Dialog.tsx) |
| 反馈 | `Badge(tone)`、`NoticeSurface(tone)` 共享 `neutral/ok/warn/danger/info/accent`。`Progress(value,max)` 显示进度；`EmptyState(title,description,action,icon)` 显示无内容。`pushToast(message,kind,category)` 加入全局通知队列，其中 `kind` 为 `''/ok/error`；`dismissNotices(category)` 关闭该类通知。[队列](../../frontend/aureus-console/src/notices/toast.ts) |

## 图标材质与动效

| 资源 | 复用入口 |
| --- | --- |
| 像素图标 | `Icon(name, label?, className?)` 读取统一 16×16 像素路径注册表。`IconName` 和 `ICON_NAMES` 是名字的类型与完整清单，可查 `settings/search/refresh/warning`；导航用 `ShellIcon`，品牌标记用 `BrandMark/LoginMark`。材质包图标覆盖形式为 `IconOverride`，字段 `src`、`mode`（`mask` 或 `image`）。[注册表](../../frontend/aureus-console/src/ui/icons/registry.ts) · [渲染器](../../frontend/aureus-console/src/ui/icons/Icon.tsx) · [品牌标记](../../frontend/aureus-console/src/ui/icons/marks.tsx) |
| 色彩和版式 | `tokens.css` 定义 CSS 自定义属性。背景与表面用 `--bg/--surface`，文字用 `--text/--text-2`；间距、圆角、层级分别用 `--space-md`、`--radius-panel`、`--layer-dialog`。页面与卡片尺寸用 `--layout-*`，如 `--layout-page-x`、`--layout-card-pad`。通用表面质感在 `surfaces.css`。[标尺](../../frontend/aureus-console/src/ui/tokens.css) · [表面](../../frontend/aureus-console/src/ui/surfaces.css) |
| 全局偏好 | `applyTheme(light/dark)` 管主题；`applyFont(mixed/pixel/system, restore)` 管字体；`applyDensity(compact/comfortable/spacious, restore)` 管密度。偏好经同模块初始化，避免各页直接写根元素或浏览器存储。[主题](../../frontend/aureus-console/src/lib/theme.ts) · [字体](../../frontend/aureus-console/src/lib/font.ts) · [密度](../../frontend/aureus-console/src/lib/density.ts) |
| 用户材质包 | `applyActiveThemePack` 和 `refreshThemePack` 协调材质 CSS、图标覆盖、动效预设及初始化；资源路径用 `packAsset` 校验包目录与 revision。[材质加载](../../frontend/aureus-console/src/lib/theme-pack.ts) |
| 动效 | 从 `motion/controller` 导入 `startRouteEntrance`、`revealReadyRoute`，从 `motion/smooth-scroll` 导入 `useSmoothScrolling`；默认方案和扩展位在 `MOTION_SLOTS`，以 `motionPresetAttributes` 声明 `data-motion-*`。`applyMotionPresets` 适用用户材质包，保留 `prefers-reduced-motion` 的访问偏好。[预设](../../frontend/aureus-console/src/ui/motion/presets.ts) · [控制器](../../frontend/aureus-console/src/ui/motion/controller.ts) · [滚动](../../frontend/aureus-console/src/ui/motion/smooth-scroll.ts) |

## 插件扩展点

`PluginContext` 提供 React/Router/Query 运行时、受限只读 API、插件存储、locale 和 theme，以及 route、navigation、panel、settings、command 五类登记方法。manifest 的 `ui.permissions` 当前只接受 `console.read`；其读取权限目前只准 `/api/status`。路由必须在插件自己的 `/extensions/<插件 ID>/` 命名空间中，核心页面和跨插件目标不能被占用。[上下文类型](../../frontend/aureus-console/src/plugins/plugin-types.ts) · [能力和权限](../../frontend/aureus-console/src/plugins/permissions.ts) · [名册校验](../../frontend/aureus-console/src/plugins/registries.ts) · [接入说明](../../frontend/aureus-console/src/plugins/PluginHost.ts)

面板槽须与已挂载位置匹配：`plugins` 在插件管理页为每个插件渲染，只读开发示例的 `overview.cards` 演示槽当前没有消费方。已登记的命令由管理页集中显示，设置项显示在 `/config`。Iframe 宿主类型存在，但运行时当前会明确报告尚未支持，不能当作可运行的隔离宿主。[实际挂载](../../frontend/aureus-console/src/routes/plugins/index.tsx) · [设置挂载](../../frontend/aureus-console/src/routes/config/index.tsx) · [示例插件](../../frontend/aureus-console/src/plugins/example-readonly.tsx)

## 验证和发布

发行前按[开发守则](../11-dev-guide.md)安装全部 Python 可选依赖和两个锁定前端。`uv run --no-sync python scripts/build_console.py --check` 先离线比对 [npm 运行依赖通知](../../scripts/console_notices.py)。用 `uv run --no-sync python scripts/release_source.py --wheel dist-candidate` 在新目录制作带配套源码的发行包，`--check-wheel` 只临时演练。二者只从当前 Git 提交选取发布内容，不收集开发机上的修改。[源码归档](../../scripts/release_source.py) · [安装包核对](../../scripts/check_wheel.py)

控制台“源码与许可”按需探测并提供 `/console/source.zip` 和 `/console/notices.txt`。这两个固定静态附件支持 GET/HEAD，不是业务接口；缺失返回 404。开发包没有源码附件，不能用于远程交付。正式包下载后用同一提交的 `uv run --no-sync python scripts/release_source.py --check aureus-source.zip` 核对。[静态下载](../../aureus/web/console_assets.py)

在 `frontend/aureus-console` 下运行 `npm run check`，完成 TypeScript、UI 架构门禁和 Vitest。界面资源源文件变更后从仓库根目录运行 `uv run python scripts/build_console.py` 更新并验证 `aureus/web/static/console`，控制台交付需纳入该跟踪的发布目录。[构建实现](../../scripts/build_console.py) · [样式门禁](../../frontend/aureus-console/scripts/check-ui-guardrails.mjs)

修改后端接口后，从根目录运行 `uv run python scripts/export_openapi.py` 生成类型，使用 `--check` 验证契约未漂移。`uv run python scripts/build_console.py --verify-only` 只核对现有发布包；发行时用 `uv run python scripts/build_console.py --check` 在临时目录重建并比对资源和清单，不替换原包。[契约导出](../../scripts/export_openapi.py)
