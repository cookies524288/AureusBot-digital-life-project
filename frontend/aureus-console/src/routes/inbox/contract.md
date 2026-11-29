# 3.138 平台会话候选合同

本目录不注册公共路由、不生成产物、不替换 `/legacy#inbox`。独立候选包括平台桌面、分组会话目录、消息及媒体、输入中和活动摘要、历史清理确认，以及复用既有接口的 QQ 设置子分区。宿主集成提供现有登录实时上下文；`InboxBrowserCandidate` 是无 props 的接线组件，在平台桌面与 QQ 设置之间切换。独立检出已按真实登录壳接入 `/inbox` 作合成验收；公共主树未接线，生产切换仍由主会话串行处理。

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

活动读取遵循公共 `live-query` 的在途不取消原则：在途新增事件置脏，完成后合并补刷；后台普通失败不覆盖后续读取的 401/403。离页清理订阅、定时和待刷集合。历史清理明确保留其他原件仍使用的媒体；近期收到及缺少本地收录日期、只有平台时间的记录不清理。

## QQ 设置子分区

`qq-settings/` 复用实际 `/api/config` schema、readonly、no_default、password_sections；只呈现旧 `CFG_FIELDS` 中已经存在并仍由当前 schema 提供的 QQ、heartbeat、web 字段，真实节名不变。按连接与账号、会话范围、聊天动作、表情、聊天工具、高级与排障六组呈现。搜索包含字段名、说明、真实路径和组名，定位后滚动并聚焦。草稿和绑定挑战只存在当前登录会话内存缓存，密码不缓存。

| 旧页行为 / 既有 API | 候选行为与差异 |
| --- | --- |
| `openQQConfig → showPage('config', () => focusConfigSection('qq'))` | 桌面右键、菜单键/Shift+F10、手机 500ms 长按直接进入真正 QQ 设置子分区，含明确返回平台桌面；不使用仅打开默认设置的 `/legacy#config`。既有整页设置入口保持旧版，未来统一设置路由可复用本组件。 |
| `/api/config` 动态 schema | 连接、机器人账号、允许群和超时等实际 readonly 字段仍只读；词典显示服务端条数。不以示例配置、移除字段或未定字段补齐控件。当前 API 有 `heartbeat.qq_emoji_followup_threshold`，旧 UI 元数据却仍列已移除的 `qq_emoji_followup_probability`；本轮保持旧页 schema 交集，不自行增加旧 UI 未呈现的字段。 |
| `PUT /api/config` `{changes:{节:{字段:值}},password?}` | 按真实节跨组保存；数字遵循整数/区间和排他边界，贴表情数组遵循旧数字 ID 格式，未保存计数、放弃确认和重启回执保留。web 写入需当前密码；密码403仅显示操作失败，不作为读取撤权清空表单。 |
| `POST /api/config/restore-default` `{field,password?}` | 只对允许恢复且有默认值的单字段开放；保护节仍要求当前密码；采用服务器返回值，不计算假默认结果。 |
| `POST /api/config/restore-defaults` `{password}` | 按旧真实范围恢复**全部**可恢复运行设置，包含非 QQ 字段；确认中明确告知范围不限 QQ、重启生效、浏览器字体立即恢复默认、丢弃草稿，以及保留项。取消不发送写入；仅成功回执后更新内存、清草稿和字体。 |
| `GET /api/qq/status` | 复用既有真实运行状态接口，独立于配置开关；错误明确展示，不把文件开关推断成已连接。不增加后台/协议。 |
| `/api/status.qq_link` 与 `/api/qq-link`、`/confirm` | 按现有能力开放生成、到 QQ 私聊发送命令、网页确认、撤销流程；服务端仍控制同源、会话、挑战与过期。切回平台再进入保留原挑战，退出登录清内存。没有新增外发表单。 |

`tests/web/test_inbox_candidate_browser.py` 仅在独立接线检出运行：真实 cookie 登录壳、临时目录的真实 ConfigService/AccountLink、临时库与合成回环收件箱 API。4 项 Chromium 用例覆盖 375px 触屏长按与 1280px 右键、两组主题无横向溢出、跨三节保存及密码错误、单项恢复、全局恢复取消/确认与真实非 QQ 范围、生成/保留/确认/撤销挑战、图片及说明授权/撤权、历史清理取消/确认、401 返回和旧入口。补充前端专项 20 项、TypeScript/Vite 构建、Python Ruff/格式/Pyright。截图在该次唯一 pytest 临时目录；构建产物不随候选提交。本轮未运行旧前端、连接真实 QQ/模型或读取和清理正式数据。
