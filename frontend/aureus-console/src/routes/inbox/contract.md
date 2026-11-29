# 3.138 平台会话候选合同

本目录不注册路由、不生成产物、不替换 `/legacy#inbox`。独立候选包括平台桌面、分组会话目录、消息及媒体、输入中和活动摘要、历史清理确认。宿主集成需提供现有登录实时上下文和明确的 QQ 配置动作。浏览器 parity 未完成前不要挂载；旧页行为与入口不变。

| 行为 | API 合同 / parity 边界 |
| --- | --- |
| 桌面与会话目录 | `GET /api/inbox/conversations` → `enabled`、`conversations`、可缺省 `archives`。QQ 群聊在前、普通与临时私聊在后，各组保持服务端最近接收排序；历史分组为「原件」。完整键是 `platform/account_id/kind/recipient_id/temporary_group_id`。不能按名称、目标号或裸数字匹配。未读不读写确认水位；视觉数 >99 显示 `99+`。 |
| 入口 | 点击 QQ 进入该平台；存在时间线档案时另显示旧收件；迁入原件档案是独立来源。QQ 右键、触屏 500ms 长按或菜单键 / Shift+F10 进入 QQ 设置；新壳须由宿主显式提供配置动作，不能伪造映射链接。 |
| 最新消息两页 | 会话用 `GET /api/inbox/messages?` 完整键；原件用 `GET /api/inbox/uncategorized?source=timeline\|imported`。首屏各并发请求 50 条默认页及 50 条 `page=2`。API 返回新到旧，页面按旧到新呈现。切会话不允许短暂露出前一会话正文；回页缓存只内存并重取目录/当前最新消息。 |
| 向前分页 | `before_id` 与 `before_source=timeline` 表示复合游标；不与 `page` 同用。消息唯一标识是 `(source,id)`，两数据源相同整数不是同条消息。顶部 120px 自动读更早；距顶约 1.5 屏可以预取两页。只有当前线程、请求序号、会话缓存代号仍匹配时才追加；按列表高度差恢复滚动。失败停止自动读，显示错误和手动重试。 |
| 缺口 / 空结果 | 最新页与当前显示最近消息有可比较来源但断号时，重取最新两页，不仅拼接（编号跨来源不能比较）。最新页完整空结果胜过旧预取，清空当前会话可见消息和较早页请求。权限失效清理页面会话，普通网络错误保留旧快照等明确重试。 |
| 实时更新 | `inbox` → 仅完整键匹配的线程刷新；无键则全部。`timeline` / `round` 也能影响收件箱；仅当前页面刷新，去抖后更新目录、当前最新页、活动摘要，不刷新非选中线程。WebSocket `resync` 或重连补拉；`ping` 不更新。隐藏、离线、离页取消轮询及预取；新消息只按来源+ID增量写入 DOM，未改变的消息行不重建；贴底且没有选区才跟随滚动。 |
| 时间与类型 | 消息字段来自 `inbox_history.py`：`id/source/platform/conversation/sender_id/sender_name/direction/event_type/platform_message_id/visibility/quoted_message_id/mentioned/components/attachments/timestamp/content`。迁入项可能有 `source_reference/received_at`，但没有可投递会话。将 `timeline` 原件与 `imported` 文本分开标识，不合成附件、机器人发言或 QQ 回执。正文按纯文本显示；通知、戳一戳、@、引用等按 `components` 语义呈现。 |
| 图片与头像 | 只有可授权 `inbox` 原件按消息自身完整会话键访问头像及 `/api/inbox/messages/{id}/images/{position}`。图片 `view=description` 只呈现服务器返回的 `vlm` 或 `emoji_catalog` 说明，不读外部 URL、不从历史猜平台消息号。撤权、会话离开、注销、同源照片重验与在途取消必须防止迟到的对象 URL 或私图复活。旧媒体预算：头像 128 项/8MiB、图片 40 项/32MiB、30 秒私有权限缓存、并发 3、图片观察边距 400px。 |
| 输入中、活动摘要 | `/api/inbox/typing` 按完整键取值；在线优先 `round` 精确匹配，仅掉线轮询。线程活动读 `/api/timeline?hours=1&limit=60&conversation=<完整键JSON>`，轮次读 `/api/live-round?conversation=...`；事件展示来信、判断、规划、建议、投递、调用与并行图描述；活动面板背景轮询上限 5 秒、连续 3 次失败才展示状态，离页停止。 |
| 历史清理 | `GET/POST /api/inbox/history-cleanup` 仅 QQ 已授权线程。确认需要当前密码、同源请求及单次有效 `proposal_id`；409 重新预览。显示截止日、原件/旧时间线/图片向量计数和水位；POST 成功回读消息及预览，普通错误不伪造成功。 |
| QQ 操作 | `GET /api/inbox/operations`、`POST .../text`（明确 confirmed、可选本地引用/at）、`.../poke`（明确 confirmed、可选群成员原件号）、`.../file`（文件体与名称）。服务端每次同源、会话、停止状态复核。旧屏没有这些表单，本目录不因接口存在添加发送/戳一戳/上传。 |

合成证据：`npm exec vitest -- run src/routes/inbox` 覆盖目录、权限键、游标、并发冲突、追新/缺口、撤权迟到的私图；`npm exec tsc -- --noEmit` 检查候选。既有 `inbox` 会话事件受完整键约束；增量投递未启用时也接收真实 `timeline.reply_delivered`，只读当前线程，`round` 只更新输入中和活动。沉默线程无写入。未启用客户端路由或重新构建。

新壳挂载前仍需批准 QQ 设置的宿主跳转、窄屏/暗色和浏览器 parity，并对照既有 `tests/web/test_inbox_api.py`、`test_inbox_gap.py`、`test_inbox_empty_snapshot.py`、`test_inbox_prefetch.py`、`test_inbox_activity_polling.py`、`test_inbox_keyed_update.py`、`test_inbox_renamed_selection.py`、`test_inbox_retention.py`、`test_inbox_operations.py`。本轮没有运行旧前端、调用实际外发、读取正式数据或执行实际清理。
