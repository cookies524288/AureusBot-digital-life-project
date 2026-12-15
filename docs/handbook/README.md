# Aureus 开发手册

从要做的事情找入口，再顺着条目的源码链接看签名和调用方。机制页解释谁持有状态、谁能写入；参考表供按代码名搜索。

| 要做什么 | 去哪里 | 可直接搜索的名字 |
|---|---|---|
| 查会话旧消息、调整聊天节奏、扩展规划工具 | [后端 · 行为与活动](behavior.md) | `EffectiveActivity`、`stimulus_action`、`relieve` |
| 核对会话便笺的来信证据与执行权限 | [后端 · 行为与活动](behavior.md) | `PlannerSessionNotes`、`note_evidence_ref`、`SessionSettingsStore.bot_change` |
| 调整高优先级消息跨会话插队 | [后端 · 来信与投递](behavior.md#来信与投递) | `priority_handoff_enabled`、`is_priority` |
| 核对临时跨会话后驻留恢复和原始时限 | [后端 · 来信与投递](behavior.md#来信与投递) | `InboxAttention.has_suspended`、`resume_suspended` |
| 读 QQ 合并转发、接入通道、模型、插件或后台任务 | [后端 · 运行与扩展](backend.md#运行与扩展) | `open_core`、`SafetyGateway`、`PluginContext`、`register_handler` |
| 查找消息、人物与长期记忆的写入和筛选入口 | [后端 · 状态与原件](backend.md#状态与原件) | `ConversationKey`、`TimelineQuery`、`PeopleDirectory`、`MemoryIndex` |
| 批量读取时间线、复核精选记忆中的平台原件及滚动摘要 | [后端 · 状态与原件](backend.md#状态与原件) | `TimelineDatabase.get_many`、`ChatHistory.project_many`、`FocusMemory`、`global_history_revision` |
| 查当轮 QQ 通知和撤回后的规划中断 | [后端 · 来信与投递](behavior.md#来信与投递) | `viewport_messages`、`sync_viewport_page`、`qq_recall` |
| 按 QQ 收件箱原件结算真实对话反馈 | [后端 · 来信与投递](behavior.md#来信与投递) | `DialogueFeedback`、`message_high_water`、`has_dialogue_response` |
| 排查自动索引未启动、取消与失败，维护人物概览 | [后端 · 运行与扩展](backend.md#运行与扩展) | `IndexLifecycle`、`IndexSupervisor`、`PeopleDirectory.overview` |
| 排查思考任务占用、取消、维护移交与结果收集 | [后端 · 运行与扩展](backend.md#运行与扩展) | `thought_slot.start`、`Heartbeat.is_thinking`、`thought_slot.cancel`、`thought_slot.take_finished`、`cancel_maintenance_task` |
| 增加观察指标、显示联想待办或通知页面刷新 | [后端 · 网页与观测](backend.md#网页与观测)、[前端手册](frontend.md) | `WebAppContext`、`thought_todos`、`LiveEvent`、`useConsoleLive` |
| 找页面、分区加载、公共组件、图标、材质和动效 | [前端 · 控制台开发](frontend.md) | `consoleDestinations`、`monitorKeys`、`src/ui`、`tokens.css` |
| 比对当前源码和待发控制台资源 | [前端 · 控制台开发](frontend.md) | `build_console.py --check`、`--verify-only` |
| 制作带源码的发行安装包、核对第三方通知 | [验证和发布](frontend.md#验证和发布) | `release_source.py --wheel`、`console_notices.py`、`/console/source.zip` |
| 排查写入超限、核对候选环境及压测数据、运行分层检查 | [后端 · 网页与观测](backend.md#网页与观测)、[开发守则](../11-dev-guide.md) | `WriteTiming`、`max_held_sample`、`bench-state.json`、`check_aureus_source`、`scripts.check_soak`、`max_window`、`peak_requests`、`loop_delay` |
| 查运行参数名、默认值、范围和生效方式 | [运行配置参考表](config.md) | `body`、`heartbeat`、`qzone` 等配置节 |
| 查 HTTP 方法、路径及输入输出 | [HTTP 接口参考表](http.md) | 方法、路径、请求参数和响应模型 |
| 查既有时间线事件及落盘字符串 | [时间线事件标签](events.md) | `EVENT_REPLY_DELIVERED`、`EVENT_BOREDOM_RELIEVED` |

## 接入示例

- **增加一种能解闷的活动**：先在行为页查现有标签及完成凭据，找到实际产生回执的执行入口。成功一次只结算一次。可从现有翻群、空间或回复送达的路径对照实现。
- **给控制台增加一个可调参数**：查配置表选择所属节，在字段声明补齐类型、默认值、约束和界面元数据；从现有设置页查看消费方式。到该机制的执行处核实开关或数值确实改变行为，再更新手册。
- **显示后台状态的变化**：从 HTTP 表找读接口，从后端实时主题找变更通知，再在前端沿用查询键和实时订阅。重新拉取数据时仍由读接口核验会话权限。

## 维护方式

1. 在本次改动里更新受影响的机制说明、源码链接和目录。一个功能跨前后端时，两侧各写自己的职责，并链接另一侧。
2. HTTP 契约变化先执行 `uv run python scripts/export_openapi.py`；随后用 `uv run python scripts/export_handbook.py` 更新参考页。复核可运行 `uv run python scripts/export_openapi.py --check`、`uv run python scripts/export_handbook.py --check` 和 `uv run python scripts/check_docs_hygiene.py`。
3. 架构理由查[决策主题索引](../10-decisions.md)，实现约定查[开发守则](../11-dev-guide.md)，里程碑和规划中的能力查[路线图](../08-roadmap.md)。模型路由表、人设文件和运行配置是三个不同的入口，分别见[模型管理](../15-model-management.md)、[身份示例](../../config/identity.example.toml)和[运行配置](config.md)。
