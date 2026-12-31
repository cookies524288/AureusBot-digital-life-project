# Aureus 开发手册

[项目首页](../../README.md) · [架构总览](../02-architecture.md) · [子系统职责](../03-subsystems.md) · [开发环境](../11-dev-guide.md) · [当前进度](../08-roadmap.md)

| 开发问题 | 阅读入口 |
|---|---|
| 确定阅读范围和验收方式 | [按影响阅读](../11-dev-guide.md#阅读范围与任务记录) · [分层检查](../11-dev-guide.md#分层检查) · [QQ 回归](../11-dev-guide.md#qq-回归检查) |
| 服务如何启动，谁保存和更新数据 | [后端开发手册](backend.md) |
| bot 怎样处理来信，如何确认动作已完成 | [心跳、行为与行动回执](behavior.md) |
| 页面、组件、请求和缓存如何协作 | [控制台开发手册](frontend.md) |
| 如何在 VS Code 微调样式并实时预览 | [组件开发预览](frontend.md#组件开发预览) |
| 如何边改源码边看正在运行的控制台 | [真实页面热更新](frontend.md#真实页面热更新) |
| 如何复现页面问题，批量检查布局与交互 | [控制台界面验收](console-audit.md) |
| 用两个 JSON 文件创建插件页面 | [插件界面开发指南](plugin-ui.md) |
| 运行参数的默认值、范围、依赖和生效方式 | [参数表](config.md) · [顶层字段](config.md#顶层字段) |
| 接口的路径、方法、参数、请求体与响应类型 | [HTTP 接口表](http.md) |
| 时间线中保存的事件名称 | [事件表](events.md) |

## 运行与维护

| 要解决的问题 | 阅读入口 | 检索线索 |
|---|---|---|
| 更换数据目录、检查启动和退出顺序 | [进程边界](backend.md#启动与进程边界) · [数据目录](../14-user-data.md) | `resolve_home`、`AureusPaths`、`open_core` |
| 窗口已打开，服务仍未就绪 | [宿主与核心](backend.md#启动与进程边界) | `GET /api/health`、`WorkerSupervisor`、`on_started` |
| 在隔离环境重现时间或预算问题 | [时钟与装配](backend.md#启动与进程边界) · [时间参数](config.md#time) | `ManualClock`、`BudgetCalendar`、`fake_organs` |
| 查找负责写入数据表的模块，添加迁移 | [存储与事务](backend.md#数据归属与事务) | `SqliteStoreBase`、`DatabaseWriteQueue`、`prepare_database` |
| 查看后台任务、索引、前台思考与快照的运行状态 | [调度与停机](backend.md#后台任务与停止) | `start_background`、`JobQueue`、`IndexSupervisor`、`thought_slot` |
| 哪些设置即时生效，哪些还需要重启 | [运行配置](backend.md#运行设置何时生效) · [参数表](config.md) · [控制台设置](frontend.md#设置与授权) | `effect`、`pending_runtime`、`restart_required`、`qq_reconnect_required` |
| 确认某个模型是否可用、哪个绑定已生效 | [模型路由](backend.md#配置与模型路由) · [模型诊断](frontend.md#模型诊断) · [模型管理](../15-model-management.md) | `ModelsConfig.routes_for`、`eligible_models`、`applied_organs` |
| 排查操作被拒、预算消耗与调用失败 | [权限与模型调用](backend.md#配置与模型路由) · [安全设计](../06-safety.md) | `SafetyGateway`、`OrganBus`、`Ledger` |
| 添加路由和状态快照，跟踪实时请求 | [Web 接口](backend.md#web-接口与数据迁移) · [实时通知](frontend.md#实时通知) | `create_app`、`WebCoreDeps`、`WebServiceDeps`、`CoreBridge`、`LiveEventHub.publish` |
| 区分整机备份、记忆资料包和待恢复项目 | [数据迁移](backend.md#web-接口与数据迁移) | `queue_import`、`installed_plugins`、`/api/data-management/inspect` |
| 排查写入延迟或持续运行中的积压 | [采样与长时检查](backend.md#性能与实验) | `pending_snapshot`、`gate_held_seconds`、`check_soak.py` |

## 对话与行为

| 要解决的问题 | 阅读入口 | 检索线索 |
|---|---|---|
| 定位消息处理停在哪一步 | [一轮对话](behavior.md#一轮对话从哪里开始) | `Heartbeat.from_deps`、`Perception`、`InboxAttention` |
| 复核会话选择、翻页、切换与恢复 | [路由与注意力](behavior.md#路由与注意力) | `ConversationKey`、`window_generation`、`PlannerNavigation` |
| 检查发给规划器和回复器的内容 | [上下文与预算](behavior.md#上下文与预算) · [观察台](frontend.md#读取轮次与送达) | `PlannerBudget.fit`、`PackedRecall`、`build_reply_request` |
| 定义新动作，核实工具为何不可见 | [工具目录与执行](behavior.md#规划器工具) | `planning_permissions`、`planner_tool_definitions`、`planner_tool_activity` |
| 检查查梗、委派、历史搜索和结果分页的权限 | [工具授权](behavior.md#规划器工具) | `query_meme`、`subagent`、`read_tool_result` |
| 查找分段、延迟回复、错字修正、送达后复查与显式结束 | [送达与反馈](behavior.md#送达与反馈) | `ReplyOutbox`、`DeliveryStamp`、`PlannerContinuation`、`DialogueFeedback` |
| 确认聊天指令的身份要求和清理范围 | [用户指令](behavior.md#用户指令) | `/help`、`/梗`、`/clear_soft`、`/clear_hard` |
| 检查精力、疲劳、压力和情绪如何影响行为 | [行为调节](behavior.md#行为调节) · [身体信号](../04-body-signals.md) | `Body`、`ConversationFlowState`、`FeedbackStore` |
| 核对主动发言资格、等待回应与超时 | [主动联系](behavior.md#主动联系与-qq-空间) · [相关开关](config.md#initiative) | `InitiativeTracker`、`initiative_answer_window_hours` |
| 确认什么活动会缓解无聊，何时写日记或反思 | [有效活动与反思](behavior.md#有效活动与反思) | `EffectiveActivity`、`STIMULATION_EVENTS`、`ReflectionTracker` |

## 记忆、人物与学习

| 要解决的问题 | 阅读入口 | 检索线索 |
|---|---|---|
| 追溯聊天记录、工作记忆和滚动摘要 | [从原件到工作区](backend.md#从原件到工作区) | `ChatHistory`、`FocusMemory`、`WorkingMemory` |
| 查明摘要为何暂停，预览待补处理的历史记录 | [摘要与事实版本](backend.md#摘要与事实版本) | `reserve_window`、`settle_partial`、`/api/resources/memory/backfill/preview` |
| 追查个人事实的来源和更正所影响的记录 | [证据与版本](backend.md#摘要与事实版本) | `person_work`、`fact_supports`、`fact_dependencies` |
| 检查时间、人物、关键词、图谱与向量筛选 | [召回与撤回](backend.md#召回与撤回) · [记忆参数](config.md#memory) | `RecallConstraints`、`ConversationMemorySearch`、`ConversationRecall` |
| 验证停用或撤回后，未发出的草稿能否采用 | [来源复核](backend.md#召回与撤回) · [送达](behavior.md#送达与反馈) | `MemoryIndex.watch_resource_hits`、`ResourceWatch.claim` |
| 核对账号归属、人物画像、称呼和关系 | [人物与学习](backend.md#人物与学习) · [人物设计](../05-people.md) | `PeopleDirectory.sync_user`、`AccountLink`、`ProfileRefresh` |
| 检查会话中的表达、黑话和表情学习开关是否生效 | [学习来源](backend.md#人物与学习) · [学习页](frontend.md#记忆与学习) | `SessionSettings`、`language_runner`、`learningResourceKeys` |
| 查看记忆流、纠正记录、比较本地预览与实际召回 | [记忆工作台](frontend.md#记忆与学习) | `key_only`、`recall_dispatches`、`X-Aureus-Graph-Revision` |

## QQ、图片与表情

| 要解决的问题 | 阅读入口 | 检索线索 |
|---|---|---|
| 查找 SnowLuma 控制台、启动条件和自动连接范围 | [适配器设置](frontend.md#插件与宿主) · [托管与备份](backend.md#snowluma) | `SnowLumaSettings`、`SnowLumaStatus`、`read_binding` |
| 核实 OneBot 账号、引用和合并转发 | [QQ 消息与原生动作](behavior.md#qq-消息与原生动作) · [QQ 设置](config.md#qq) | `OneBotTransport`、`QQHeartbeatCallbacks`、`should_quote`、`read_merged_forward` |
| 复核好友申请、群邀请和群管理授权 | [QQ 权限](behavior.md#qq-消息与原生动作) | `qq_requests`、`qq_group_ban`、`qq_group_kick` |
| 核实空间访问、评论和删除的条件 | [QQ 空间](behavior.md#主动联系与-qq-空间) · [空间参数](config.md#qzone) | `visit_qzone`、`qzone_browse_feeds`、`qzone_delete_post` |
| 检查原图是否进入某次规划或回复 | [选图与提交](backend.md#实时聊天图片) · [视觉参数](config.md#vision) | `VisionInventory`、`bind_vision`、`MediaUpdate.verify_dispatch` |
| 追踪表情审核与移除状态 | [人物与学习](backend.md#人物与学习) | `EmojiCatalogStore.workbench_entry`、`review_catalog` |
| 排查说明延迟、表情识别与动图丢帧 | [图片与表情](behavior.md#图片与表情) | `VisionConfig`、`ImageDescriptionWorker`、`MediaWaitBudget`、`gif_normalize` |
| 确认本轮为何补图或只发文字 | [正文后的表情](behavior.md#正文后的表情) | `select_emoji`、`allow_sticker_followup`、`StickerFollowups` |
| 从图片出现记录追查描述和事实来源 | [图片记忆](backend.md#图片记忆) | `ImageMemorySource`、`record_occurrence`、`verified_image_positions` |
| 追查历史图片自动召回与显式检索 | [图片证据](backend.md#图片记忆) · [实际输入](frontend.md#读取轮次与送达) | `ImageRecall`、`query_image_memory`、`ImageHandles` |
| 预览历史图片任务，更正、停用或移除记录 | [管理接口](backend.md#图片记忆) · [图片工作台](frontend.md#记忆与学习) | `ImageSession`、`ImageMaintenance`、`/api/resources/image-memory` |

## 控制台与插件

| 要解决的问题 | 阅读入口 | 检索线索 |
|---|---|---|
| 新增页面、书签、导航或桌面窗口操作 | [从入口到页面](frontend.md#从入口到页面) | `ConsoleShell`、`consoleDestinations`、`CONSOLE_PAGE_PATHS` |
| 增加请求、分页、刷新与权限失效处理 | [请求与缓存](frontend.md#请求与缓存) · [实时通知](frontend.md#实时通知) | `typedGet`、`queryKeys`、`usePageQuery`、`createConsoleLive` |
| 核对每轮耗时和各片段的送达情况 | [读取轮次与送达](frontend.md#读取轮次与送达) | `RoundFlow`、`deliverySummaries`、`total_first_token_ms` |
| 组合页面模板，从基础设置末尾进入部件与动效预览 | [页面模板](frontend.md#页面模板与共享组件) · [组件预览](frontend.md#组件预览) | `Templates.tsx`、`SettingsLayout`、`DesignGallery` |
| 查找目录、编辑器、媒体、弹窗与消息列表控件 | [按操作选择控件](frontend.md#按操作选择控件) | `DirectoryEditor`、`MediaGrid`、`Dialog`、`MessageFeed` |
| 处理异步结果、重试与通知 | [异步反馈](frontend.md#异步反馈) | `FeedbackPhase`、`ReceiptAction`、`ToastHost` |
| 调整图标、主题、动效和用户偏好 | [主题与动效](frontend.md#主题与动效) · [组件边界检查](frontend.md#组件边界检查) | `applyActiveThemePack`、`watchMotionPreset`、`check:ui` |
| 重现等待期间按钮移位、遮挡和滚动问题 | [单项交互](console-audit.md#单项交互检查) · [首次读取与刷新](console-audit.md#首次读取与刷新) | `test_console_layout_stability.py`、`elementFromPoint` |
| 检查设置、账号验证、容量预览和恢复 | [设置与授权](frontend.md#设置与授权) | `RuntimeSettings`、`OwnerVerification`、`CapacityReview`、`ResetPreview` |
| 查找插件、核对加载状态、管理适配器、预览说明图片、跳转到目录标题、复用 Markdown 组件 | [插件与宿主](frontend.md#插件与宿主) · [插件说明](plugin-ui.md#插件说明) · [SnowLuma](backend.md#snowluma) | `StatusStrip`、`PreviewCard`、`PluginDetail`、`Markdown`、`MediaPreview`、`readme-image`、`backend_state` |
| 创建插件界面 | [阅读清单示例](plugin-ui.md#创建阅读清单) · [字段契约](plugin-ui.md#描述文件契约) | `manifest.json`、`entry.json`、`schemaVersion` |
| 为插件添加只读状态，处理升级和关闭 | [只读状态](plugin-ui.md#添加只读状态) · [兼容性](plugin-ui.md#兼容性与故障排查) | `console.read`、`incremental_updates`、`PluginManager` |
| 检查插件后端权限、运行方式与技能目录 | [插件运行与授权](backend.md#插件运行与授权) | `PluginBackendHost`、`PluginPermissions`、`read_catalog` |

## 测试与发布

- 运行 [audit_console.py](../../scripts/audit_console.py) 做[批量巡检](console-audit.md#批量巡检)，按[报告说明](console-audit.md#解读结果与扩展用例)核对场景、失败步骤和测量结果。
- 前端资源、配套源码与依赖许可按[构建与发布](frontend.md#构建与发布)核对。另见[第三方声明](../../THIRD_PARTY.md)和 [Windows 独立包说明](../windows-distribution.md)。
- 采样与合成回放见[性能与实验](backend.md#性能与实验)。实机验收和 E1–E7 对照、消融实验的进度见[路线图](../08-roadmap.md)。

## 手册维护

修改公开接口、参数、事件、组件或共享资源时，同步更新对应章节和索引。三张参考表由[手册导出器](../../scripts/export_handbook.py)生成。HTTP 接口变化时先更新 [OpenAPI 与前端类型](../../scripts/export_openapi.py)，再更新手册。安装开发依赖后，在仓库根目录运行以下检查。

```powershell
uv run --no-sync python scripts/export_openapi.py --check
uv run --no-sync python scripts/export_handbook.py --check
uv run --no-sync python scripts/check_docs_hygiene.py
```

重新生成文件时，去掉相应导出命令的 `--check`，再核对差异。手册校验会检查相对路径和章节链接。示例请使用合成数据，协议名、字段名和代码标识沿用源码拼写。
