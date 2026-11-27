# Aureus 回复流程审查与 MaiBot 对照（2026-11-27）

后续任务清单：[3.68–3.73 聊天健壮性与 MaiBot 活泼度](../3.68-3.73-chat-upgrade-plan.md)。

## 结论先行

- Aureus 的正常回复链路是**稳的**：单意识体串行思考、每段真实回执、发送前重复核对原件/权限/会话、失败不伪造成功，补图要等全部正文回执且新来信会取消。它比 MaiBot 的插件生态更保守、更集中、更容易追责。
- 但有 4 类边角会造成**消息丢失、读取循环停摆或提示词失控**：收件箱写入失败时静默丢消息；社交通知处理异常可能杀死 OneBot 读取/重连循环；活跃驻留批次绕过工作记忆容量上限；普通分段首段失败后仍会继续发后续段。另有两类可观测性/可用性问题：多条平台消息批次中的模型失败通知被静默吞掉；动作去重和冷却在发送成功前就记账，失败后无法重试。
- MaiBot 1.4.8 的核心是**每会话 runtime + 防抖/查看概率/轮数额度 + Planner 工具循环 + Replyer + 平台 IO 回执**；QQ 的原生表情、贴表情、戳、撤回在核心里大多没有，靠本机插件补。它的“补发表情”实际有两层：核心 `reply_supplement` 是**发送前的富文本编排**（主要是 passive replyer 实验路径），本机 `better-post-processing` 插件才是**回复后概率补一张**。Aureus 的 `emoji_followups` 更接近后者，但触发更确定、检查更严。

---

## 1. 审查范围与方法

### 1.1 Aureus

静态阅读以下链路（未重启、未连接真实 QQ、未调用真实模型）：

- 入站：`aureus/channels/qq.py`、`aureus/channels/onebot.py`、`aureus/channels/onebot_transport.py`
- 收件箱/注意力：`aureus/heartbeat/inbox_store.py`、`aureus/heartbeat/inbox_attention.py`、`aureus/heartbeat/debounce.py`
- 心跳与规划：`aureus/heartbeat/main_loop.py`、`aureus/heartbeat/conversation.py`、`aureus/heartbeat/planner_tools.py`、`aureus/heartbeat/planning.py`
- 回复生成与投递：`aureus/heartbeat/reply_segments.py`、`aureus/heartbeat/reply_outbox.py`、`aureus/heartbeat/emoji_selection.py`、`aureus/heartbeat/emoji_followups.py`、`aureus/heartbeat/reply_records.py`
- 聊天扩展：`aureus/heartbeat/chat_plugins.py`、`aureus/heartbeat/chat_play.py`、`aureus/heartbeat/chat_assets.py`
- 相关任务/决定：`docs/tasks/3.65-chat-parity.md`、`docs/maibot-chat-parity-plan.md`、D147–D153

### 1.2 MaiBot 参考架构

`E:\WorkShopE\Projects\参考架构(勿删)MaiBot-1.4.8`，重点：

- `src/chat/message_receive/`、`src/chat/debounce/`、`src/chat/heart_flow/`
- `src/maisaka/runtime.py`、`reasoning_engine.py`、`chat_loop_service.py`、`turn_trigger/`、`scenes/`
- `src/maisaka/builtin_tool/reply.py`、`wait.py`、`reply_supplement.py`
- `src/maisaka/context/post_processor.py`、`src/emoji_system/`
- `src/services/send_service.py`、`src/platform_io/`

### 1.3 本机 MaiBot 插件

`E:\WorkShopE\XiaoDou\Profile\modules\MaiBot\plugins\`（73 个含 `_manifest.json` 的目录）。

**隐私边界**：只读插件源码和 `_manifest.json`，没有打开 `config/`、`data/`、`logs/`、`*.db`、账号名单或聊天记录。下文只写安装版本和源码默认行为，**不声明任何插件实际启用**。

### 1.4 证据口径

- 【源码】直接读到，附 `文件:行号`。
- 【推导】由源码路径推出、未实际运行复现。
- 本次没有跑全量测试；项目本身的离线回放测试可作为后续复现基础。

---

## 2. Aureus 回复流程（一条 QQ 消息从进来到结束）

### 2.1 入站与去重

1. OneBot 适配器收到消息，`QQChannel._receive()` 解码（`aureus/channels/qq.py:160`）。
2. 做路由检查（账号、允许的群/私聊、临时会话限制，`qq.py:144-158`）。
3. 正文没有结构化内容时归档；否则用 `(ConversationKey, message_id)` 做内存去重（`qq.py:208-213`）。
4. 有收件箱时 `_save_inbox()` 写入 `inbox_messages`，并回调 `Heartbeat.on_inbox_message()`（`qq.py:498-548`；`main_loop.py:797`）。
5. `on_inbox_message()` 做三件事：按会话喂防抖、重要来信唤醒心跳、绑定用户来信立即抢占（`main_loop.py:797-829`）。

关键点：**平台消息先落收件箱，再由心跳按优先级读取**；不是每条消息直接进思考。

### 2.2 收件箱、优先级与驻留

- 未读消息按完整会话路由存放；`InboxAttention` 负责“先看谁”。
- 优先级：绑定用户 > 提及/特别关心/引用机器人旧消息 > 普通联系人（`inbox_attention.py:231-276`；`main_loop.py:2490-2501`）。
- 每拍先拉优先来信（最多 20 条/会话），提交后把该会话未读水位推到快照上界（`main_loop.py:2343-2364`）。这是 D145 的“不追积压”策略。
- 进入一个平台会话后默认驻留 5 分钟；同会话新消息、成功排队/投递、规划器 `stay_in_conversation=true` 都会续期（`inbox_attention.py:155-176`；`main_loop.py:1588-1593`）。
- 没有驻留时，空闲 5 分钟后才自主浏览未读会话（`inbox_attention.py:341-360`）。
- 绑定用户消息可以强制抢占；提及/特别关心只排队，不打断当前思考（D149，`main_loop.py:2366-2396`）。

### 2.3 防抖与批次

- 每个平台会话一个 `MessageDebouncer`（`debounce.py`，移植自 MaiBot 1.3.15）。
- 档位 `fast/natural/steady`；按“安静/活跃开批、同人续发、换人”取等待时间；整批上限 8 秒，提及上限 1 秒；裸图至少等 4 秒；纯表情包可提前结束但不能延长已有批次（`debounce.py:25-38`、`57-137`）。
- 已到期但模型忙、尚未消费的批次，不会被新消息重新延长（`debounce.py:103-106`）。
- `_maybe_start_thought()` 在拍里取同一会话的全部待回复消息，按时间线序号排序；防抖未到期就等下一拍（`main_loop.py:2750-2857`）。
- 活跃会话在思考期间仍会补读新未读，交给下一批（`main_loop.py:2450-2460`）。
- 工作记忆开启时，非驻留批次只保留最新 `working_memory_capacity` 条，更早的丢弃出上下文（`main_loop.py:2801-2811`）。

### 2.4 规划（Planner）

`ConversationFlow._plan()` 调用规划器官，工具目录由 `planner_tools()` 按会话能力生成（`conversation.py:1756-1987`；`planner_tools.py:311-515`）：

- `reply`：提交回复方向、目标记录、引用、表情意图、QQ 动作、续话/等待、承诺/日程等。
- `stop`：不回复。
- `wait`：等几秒再回看一次。
- `query_memory`：检索长期记忆。
- `read_platform_history` / `propose_platform_history_cleanup`：读旧消息/提出清理。
- `inbox_attention`：翻阅收件箱、设置特别关心、留在当前会话。
- `chat_lookup`：群名单、梗、授权素材、提醒、主人叮嘱。

规划器只能从本批真实候选记录中选目标；目标、引用、动作来源都在运行时二次核对（`conversation.py:1069-1124`、`1286-1366`）。规划失败/读不懂时返回 `None`，本轮不发言（`conversation.py:1977-1984`）。

### 2.5 回复生成、分段与表情

- 如果规划器选择 `reply_mode=sticker/repeat/sticker_duel`，走 `_play_reply()`，不生成文字（`conversation.py:1368-1433`）。
- 普通文字：`_reply()` 调回复器，生成正文；`_finish_reply()` 做净化、分段、长度控制（`conversation.py:2130-2248`、`1435-1490`）。
- 分段：`natural` 可由快速模型建议切点，`explicit` 只认标记；保护代码块、URL、引用；最多 `max_reply_messages` 条（默认 4）（`reply_segments.py`）。
- 表情选择：规划器给 `select_emoji` 时，`_start_emoji_selection()` 与回复器并行；正文就绪后最多再等 0.8 秒，超时就只发文字（`conversation.py:1492-1523`）。
- 补发表情：正文全部成功回执后，若本轮还没有表情、没有动作、原消息仍在、没有新来信，`StickerFollowups` 在 15 秒窗口内最多补一张（`main_loop.py:1706-1744`；`emoji_followups.py:28-94`）。
- 正文再审：回复器可以返回内部标记要求重新规划一次；第二次仍被驳回就沉默（`conversation.py:1264-1284`）。

### 2.6 投递、回执与后续

- `_collect_outcome()` 是“收结果”的唯一入口：核对目标、来源、历史版本、轮次、权限，再写内部回复记录（`main_loop.py:1447-1780`）。
- `ReplyOutbox` 按会话维护发送队列；第一段立即发，后续段按打字时间延迟；同一会话串行，不同会话可并行（`reply_outbox.py`）。
- QQ 通道 `show()` 为每条消息创建发送任务，同一会话用 `previous` 串行等待；`_send()` 做最终授权、目标/成员/原图/素材核对，调用 OneBot，收到平台消息 ID 才确认（`qq.py:564-881`）。
- 平台回执/失败通过 `delivery_callbacks` 追加 `reply_delivered` / `reply_delivery_failed`；内部草稿在全部段结清后从历史投影中隐藏（`reply_records.py`；`chat_history.py:142-193`）。
- 动作：`face/at/react/poke/recall/resend_image/send_asset` 都从 Planner 动作变成 `QQChatAction`，由通道按真实原件/成员/素材复核后发送（`conversation.py:1286-1366`；`qq.py:666-881`）。
- 撤回通知：只有目标是机器人自己发出的消息时才进入“看见别人贴表情/跟撤”路径；跟撤默认关闭，按 `source_message_id` 找直接对应的己方消息（`qq.py:293-369`；`main_loop.py:742-786`）。
- 等待/续话/提醒：`chat_pending` 表 + `_maybe_recheck_chat()`，到期只给一次重看机会；新来信会取消等待/续话（`chat_plugins.py`；`main_loop.py:2678-2728`）。

### 2.7 一句话概括

Aureus 是“**收件箱 → 单意识体选一批 → Planner 决定说不说/对谁说 → Replyer 写正文 → Outbox 逐段真实回执 → 补图/续话/动作**”的串行链路。所有状态写入集中在心跳拍里，器官只给建议。

---

## 3. 审查结论：稳定性与漏洞

### 3.1 做得好的地方

1. **不伪造成功**：QQ 只有拿到 `message_id` 或动作成功回执才确认；失败写 `reply_delivery_failed`，不会把草稿当已说（`qq.py:845-881`；`reply_records.py`）。
2. **发送前多重复核**：目标原件、可见性、信任级别、会话权限、群成员、原图位置、素材授权、表情登记都在发送前再查一次（`main_loop.py:1690-1698`；`qq.py:685-839`）。
3. **补图条件严格**：等全部正文平台回执、有截止时间、新来信取消、本轮至多一张、不伪造空文本气泡（`emoji_followups.py`；`reply_outbox.py:259-302`）。
4. **单意识体避免并发写状态**：同一时刻只有一个 thought；`_beat_lock` 保证拍内串行；不同会话的 outbox 可并行但共享一个决策核心。
5. **离线可回放**：3.65 的假器官/假时钟/回环 OneBot 测试覆盖了多数用户可见动作，不依赖真实模型或真实 QQ。

### 3.2 高优先级问题

#### A1. 收件箱写入失败时，消息被静默丢弃

**证据**

- `QQChannel._receive()` 在 `qq.py:208-213` 先写 `_seen`。
- `_receive_message()` 在 `qq.py:230-245` 调用 `_save_inbox()`，但**忽略返回值**。
- `_save_inbox()` 在 `qq.py:517-533` 捕获 `SQLiteError`，只记日志并返回 `False`。
- SQLite 忙等上限只有 1 秒（`aureus/common/sqlite.py:10`）。

**触发场景**

心跳正在写时间线/清理/索引，收件箱写锁被占用超过 1 秒；或磁盘满、数据库损坏。QQ 读取任务已经把这消息记入 `_seen`，但没落库、没提交给心跳，平台即使重发也会被 `_seen` 拦住。

**影响**

用户看到机器人完全没收到这句话；日志里只有一条“QQ 收件箱写入失败”，没有失败时间线、没有重试、没有用户可见提示。

**建议**

- 只有 `_save_inbox()` 成功后才写 `_seen`；失败时不要把它当已处理。
- 让失败向上暴露到通道监督层（记录、告警、按平台重连策略处理），不要把“没写进去”当成“处理完了”。
- 如保留直接提交路径，必须和收件箱/未读语义一起设计，不能悄悄绕过 D145。

#### A2. 社交通知处理异常可能杀死 OneBot 读取/重连循环

**证据**

- `_receive()` 在 `qq.py:160-180` 同步调用 `_receive_notice()`，没有 try。
- `_receive_notice()` 在 `qq.py:293-369` 调用 `store.mark_recalled()`（`qq.py:317`）和 `on_social_notice()`（`qq.py:331/343/362`）。
- `on_social_notice()` 在 `main_loop.py:764` 同步 `timeline.append()` 写时间线，没有 try。
- `OneBotTransport._read()` 在 `onebot_transport.py:155-189` 调 `_receive()`，没有 try。
- `OneBotTransport.run()` 在 `onebot_transport.py:126-138` 只捕获 `OSError/TimeoutError/WebSocketException/OneBotError`，**不捕获 `sqlite3.Error`**。

**触发场景**

撤回/贴表情/戳通知到达时，SQLite 正好被心跳写锁占用超过 1 秒，`mark_recalled()` 或 `timeline.append()` 抛 `sqlite3.OperationalError`。读取任务结束，`_serve()` 关闭 socket，`run()` 因异常类型不在捕获列表而退出——**不会自动重连**。

**影响**

机器人停止接收 QQ 消息，直到进程重启；这比单条消息丢失更严重。

**建议**

- 像 `on_inbox_message()` 一样，在 `_receive()` / `_receive_notice()` 边界隔离单条通知的异常：记录上下文、保留连接、继续读下一条。
- 如果通知处理确实需要写时间线，把同步写改为已有的异步/延迟写路径，避免在读取任务里阻塞。
- `run()` 的异常捕获应按“可恢复/不可恢复”分层，不能让一条 SQLite 错误静默结束整个通道任务。

#### A3. 活跃驻留批次绕过工作记忆容量上限

**证据**

- `_take_active_inbox()` 每拍读取当前驻留会话最新 `inbox_read_limit` 条未读并提交（`main_loop.py:2450-2460`；`inbox_attention.py:401-417`）。
- `_maybe_start_thought()` 把同一会话的全部 `_unanswered` 取成一批（`main_loop.py:2782-2789`）。
- 容量截断只在 `residence is None` 时执行（`main_loop.py:2801-2811`）。

**触发场景**

一个活跃群持续来消息，机器人在思考（默认单轮时限 180 秒，可配到 900 秒；tick 默认 60 秒，最小 1 秒）。每拍补读 15 条，队列会累积；下一轮 `_reply_job` 把整批消息全部放进 Planner/Replyer 提示词。极端配置下可累积数百条。

**影响**

提示词/token 暴涨、模型变慢或超上下文、回复更滞后，进一步加剧堆积；D146 的容量保护对最需要保护的活跃会话反而失效。

**建议**

- 对平台批次统一执行 `working_memory_capacity` 截断，或给 `_unanswered` 增加每会话硬上限；超出只丢弃出上下文，不删除时间线/收件箱原件。
- 增加“活跃驻留 + 长思考 + 高频消息”的离线回放，断言 Planner 请求里的新消息条数不超过容量。

#### A4. 普通分段首段失败后，后续段仍会继续发

**证据**

- `ReplyOutbox._deliver_due()` 在 `reply_outbox.py:259-302` 发送每一段；`delivered=False` 时只记录失败，没有 `break`。
- 只有 `AtReplyPart` 且还有后续段时会设置 `mention_confirmed=None`，等首段回执；普通文字段没有这个闸门（`reply_outbox.py:276-278`）。
- 测试覆盖了 @ 首段失败停止后续（`tests/channels/test_native_chat_actions.py:383-418`），但没有覆盖普通首段失败。

**触发场景**

第一段被 QQ 拒绝（编码、连接、权限、平台错误），第二段在打字延迟后仍然发出。

**影响**

用户看到半句话；历史里第一段是失败、第二段是成功，和“首段未确认则后段不发”的 @ 语义不一致。

**建议**

- 明确策略：普通文字段也应在某段失败后停止剩余段，或明确允许“后续段独立发送”。无论选哪种，写进任务单并补测试。
- 如果选择停止，`_Reply.fail()`/`on_failed` 应能清空剩余段并记录一次“本轮部分失败”。

### 3.3 中优先级问题

#### A5. 多条平台消息批次中的模型失败通知被静默吞掉

**证据**

`main_loop.py:1543-1546`：

```python
elif (
    outcome.notice and len(thought.replying_to) > 1 and _platform_key(selected) is not None
):
    return
```

该分支在 `_record_reply_reference()` 之前，直接返回。

**触发场景**

一个 QQ 群批次有两条以上消息，Planner/Replyer 调用被网关拒绝、模型失败或返回空；`outcome.notice` 非空。

**影响**

没有回复、没有系统通知、没有 `reply_reference`、没有失败时间线；用户和排查者都只能看到沉默。单条消息批次至少会走 `_deliver(notice)`（QQ 的 NOTICE 本身会被通道丢弃，但至少有路径）。

**建议**

- 至少写一条 `EVENT_PLANNING_INTERRUPTED` 或 `EVENT_REPLY_DELIVERY_FAILED`，保留原因和轮次。
- 是否向群里发通知可以另设策略；但“没有记录”不应该发生。

#### A6. 动作去重/冷却在发送成功前就记账，失败后无法重试

**证据**

- `qq.py:742-748`：`_recent_actions` 在真正调用 OneBot 之前写入。
- `qq.py:776-777`：`poke` 的 `_cooldown` 在发送前写入。

**触发场景**

贴表情/戳/撤回因平台瞬时错误失败；下一轮 Planner 再次选择同一原件、同一动作，会被“同一原件的相同动作已处理”或“戳一戳仍在冷却”拒绝。

**影响**

用户看到一次失败后，短时间内无法重试；错误被“去重”掩盖。

**建议**

- 成功回执后再记去重/冷却；失败时移除或回滚条目。
- 保留“并发重复请求”防护：可以在发送中占位，但失败要释放。

#### A7. 硬崩溃后未结清的回复草稿没有启动时收尾

**证据**

- 内部回复记录在投递前写入（`main_loop.py:1677-1683`），带 `outbox_internal`。
- `chat_history.project()` 对未结清草稿只显示“另有 N 段回复待确认”（`chat_history.py:152-170`）。
- 启动流程没有扫描并收尾这些草稿；只有回执回调才会写 `reply_delivered` / `reply_delivery_failed`。

**触发场景**

进程在“内部草稿已写、部分段已发、部分段未发”时被强杀/断电。

**影响**

重启后该草稿永远处于“待确认”状态，直到被新历史挤出；没有失败记录，也不会补发。用户可能以为机器人发过，实际没有。

**建议**

- 启动时对超过一定时间、没有对应投递记录的内部草稿追加终态失败/放弃记录；或者明确在产品文档中说明“硬崩溃不补发，只保留待确认”。
- 这与 D41“时间线是唯一经历记录”一致，属于可观测性修复，不是重试机制。

#### A8. 非文本回复不会触发 `_after_reply_delivery`

**证据**

`main_loop.py:1748-1757` 的 `after_receipt()` 只在 `accepted and segment is not None` 时更新 `_last_conversation_at` 和执行 `_after_reply_delivery()`。纯表情/纯 QQ 动作的 `segment` 是 `None`（`reply_outbox.py:270-274`）。

**影响**

- 只发一张表情或只贴表情/戳的回复，不被计为“用户说了、它实际回了”，可能影响主动联系的社交需求计时。
- 若 Planner 在动作型回复里同时给了 `commit`，承诺不会写入日程（`_after_reply_delivery` 才应用）。

**建议**

- 区分“文本段”和“非文本动作”的确认：非文本成功也应至少更新 `_last_conversation_at`；是否应用日程承诺可单独判断。
- 如果这是有意的“只有文字才算说出口”，在 D74/任务文档中写明，并加测试。

#### A9. `_debouncers` 按会话只增不减

**证据**

`main_loop.py:548` 创建字典；`_debouncer_for()` 在 `main_loop.py:2314-2320` 只创建不删除。

**影响**

长期运行、进过很多群的实例会积累小对象；不是当前主要风险，但属于无界状态。

**建议**

在会话长期无消息或失去授权时清理；或使用有界 LRU。

### 3.4 设计取舍（不是 bug，但要知道）

1. **优先来信会清掉同会话更早/同时段的普通未读**（D145，`main_loop.py:2351-2364`）。群里有人 @ 后紧接着问的普通问题可能只进历史，不进本轮回复队列。这是“不追积压”的代价。
2. **`read_selection()` / `active_messages()` / `debounce_messages()` 先清未读再复核权限**（`inbox_attention.py:384-426`）。权限在读取后失效时，消息会被标已读但不提交；朝安全方向倒，但会丢出回复队列。
3. **`ChatPluginTools.take_due()` 先删到期项再校验来源**（`chat_plugins.py:420-441`）。来源被撤回/清理/失权时，提醒会静默消失；这是“到期只给一次机会”的取舍。
4. **补图窗口从 `_collect_outcome` 开始算 15 秒**（`main_loop.py:1716`），不是从最后一段发出开始算。长分段/慢打字可能让补图窗口提前耗尽；MaiBot bpp 是从最后一条出站静默 4 秒开始算，并另有 90 秒轮次窗口。
5. **QQ NOTICE 不会真正发到 QQ**（`qq.py:564-568` 只处理 `REPLY`）。失败/停机通知在 QQ 上只会被记录，不会显示给群友；这是有意的“不替它编系统话”，但排查时要看时间线/日志。
6. **补发表情只覆盖“有文字”的轮次**；纯表情/纯动作回复不会进入 `StickerFollowups`（`main_loop.py:1706-1714` 要求 `segments` 非空）。这符合“至多补一张”的设计，但和“只回一张表情”是两条不同路径。

---

## 4. MaiBot 1.4.8 核心回复流程

### 4.1 入站

1. 适配器插件通过消息网关上报，`platform_io/manager.py` 做路由和去重（默认 TTL 300 秒、最多 10000 条）。
2. `chat/message_receive/bot.py` 构造 `SessionMessage`，命令/过滤词先处理，然后进入 `HeartFCMessageReceiver`。
3. `chat/heart_flow/heartflow_message_processor.py` 按 `session_id` 取/建 `MaisakaHeartFlowChatting`，写入会话数据库和消息缓存。
4. 每个会话一个 runtime；活跃 runtime 上限 100，超过 24 小时无消息才可淘汰（`heartflow_manager.py`）。

### 4.2 防抖与“要不要看这一批”

- 每会话一个 `MessageDebouncer`（`src/chat/debounce/controller.py`）。
- 1.4.8 的档位有**群聊专用**参数：natural 群聊安静 2.5s/活跃 6s/同人 2.5s/换人 1s/整批 10s/提及 2s；steady 群聊 5/9/5/3/12/3.5（`controller.py:20-33`）。Aureus 的 `debounce.py` 只移植了 1.3.15 的通用档位（natural 2/5/2/0.5，整批 8，提及 1），没有群/私差异。
- `MessageTurnScheduler` 依次检查：防抖未结束 → 延迟；处于 wait → 私聊新消息唤醒/群聊按场景；查看频率为 0 或私聊暂停 → 静默消费；场景判定（`turn_trigger/scheduler.py:65-115`）。
- 群聊：@/提及强制触发；否则按 `random.random() < effective_reply_frequency` 抽样；同一批只判定一次；未放行也会 `consume()` 防抖批次，消息留作上下文（`scenes/group/scheduling.py:72-94`）。
- 群聊有轮数额度：`MAX_INTERNAL_ROUNDS=16`，每逻辑回合额度 `ceil(frequency*16)`；低频率单回合最多 8 轮；欠债会阻止定时唤醒（`group/scheduling.py:96-115`）。
- 私聊：有新外部消息就 trigger，不做概率门控（`scenes/private/scheduling.py:26-37`）。
- Focus：同组共享一个 Planner；普通防抖不生效，消息进共享组队列（`focus/group_runtime.py`）。

### 4.3 Planner 与工具

- Planner 是 LLM 工具循环，最多 16 轮；工具包括 `reply`、`wait`、`schedule`、`view_forward_message`、`query_memory`、`query_image_memory`、`query_person_profile`、`tool_search`、`subagent`、`read_tool_result`（`src/maisaka/builtin_tool/__init__.py:93-127`）。
- `reply` 参数（`builtin_tool/reply.py:138-289`）：
  - `chat_anlyze`（必填）：给 Replyer 的对话局面/事实转述。
  - `msg_id`：回复目标；省略表示主动发言。
  - `after_reply`：`continue` / `wait`；`wait_seconds` 定时再判断。
  - `reply_style`：短/正常/长。
  - `attach_pic`（多张）、`attach_emoji`（一张，语义或上下文引用）、`attach_at`（多人）、`attach_voice`、`plugin_options`。
- 1.4.8 核心**没有** `send_emoji`、`poke`、QQ `react`、QQ `recall` 内置工具；QQ 原生表情/贴表情/戳/撤回由适配器或插件补。`builtin_tool` 里只剩 `send_emoji` 的显示标签残留。
- 无工具调用但只有正文时，`planner_action_judge.py` 可用 fast_model 补成 `reply`/`wait`；passive replyer 模式下 Planner 正文会直接作为指导进入回复补充器。

### 4.4 回复生成与富文本

- Replyer 只接收真实聊天消息，构建人设/表达/目标消息/附件提示；失败或格式异常最多重生成 3 次（`maisaka_generator_base.py`）。
- 普通 `reply` 路径：`attach_emoji`/`attach_pic`/`attach_at` 在发送前解析；图片和表情作为**独立消息**追加在文字段后，@ 作为第一段文字前缀（`builtin_tool/context.py:469-478`）。
- passive replyer 路径：`generate_reply_supplement()` 复用 Planner 请求快照，另起一次 LLM 生成 `ReplySupplementPlan`，最多 16 个节点、必须且只有一个 `reply` 占位符，可含多个 at/pic/emoji；失败重生成一次，再失败本次回复失败（`reply_supplement.py:247-335`）。
- **注意**：`reply_supplement` 只在 `experimental.passive_replyer` 的 Planner 正文路径启动（`reasoning_engine.py:482-535`）；普通 `reply` 工具路径不会启动它。它不是“回复后补一张表情”，而是“发送前把文字和附件编排好”。
- 补充器没有 `asyncio.wait_for`，慢请求会拖住整条回复；表情/图片解析失败只跳过该附件，不阻断文字。

### 4.5 发送与回执

- `reply.py:844-910` 逐段 `send_service._send_to_target_with_message()`；第一段可引用，后续段可选 `quote_previous`；`typing=index>0`。
- **发送失败立即 `break`，不会继续发后续段**（`reply.py:887-897`）；已成功的段记录在 `sent_message_ids` / `send_results`。
- `send_service` 同步等待 `platform_io_manager.send_message()`，拿到 `DeliveryReceipt` 后才写历史/数据库/after_send Hook（`send_service.py:852-980`）。
- `platform_io_manager` 对同一路由命中的**全部驱动广播**；至少一个 SENT 即成功；多驱动只取第一个成功回执的 external ID（`platform_io/manager.py:525-613`）。
- 发送失败不自动重试；模型层有重试，发送层没有。

### 4.6 稳定性设计

- 会话 runtime 创建锁、入站 ingest 锁、数据库写线程锁、表情保存锁、Focus 锁。
- 上下文按条数/Token 裁切，保留最近真实聊天和工具轮次；摘要滚动（`context/post_processor.py`、`compaction.py`）。
- 入站去重、出站跟踪 TTL、Focus 已见消息上限、插件 RPC 60 秒超时、Replyer 重生成上限。
- 风险点（源码可证）：未处理消息缓存无上限；runtime 上限不是硬上限；多驱动广播可能重复发送；发送失败无重试；补充器无超时；迟到回执只更新数据库不更新内存历史；通知消息仍可能触发查看；重复回复只有提示没有硬拦截。

---

## 5. 本机 MaiBot 插件带来的聊天能力

> 只列安装版本和源码默认行为，不代表实际启用。完整清单见插件目录 `_manifest.json`。

### 5.1 与回复直接相关的插件

| 插件（安装版本） | 主要挂钩 | 带来的能力 |
|---|---|---|
| `github_cateye_better-post-processing` 1.1.3 | reply 后处理、send 前后、planner 前后、emoji 选择 | 分段接管、错字纠正、引用/@抽取、回复后补表情、表情跟风、空回复兜底 |
| `cookies_post-processing` 3.0.0 | reply.before_post_process、send.after_send | 只按 `@@` 分气泡，后续气泡按打字速度补发 |
| `cooki_split-control` 1.0.0 | replyer.before_request、send.before_send | 注入分段提示，`||`/`!!` 标记，快速模型自动分段 |
| `cookies_self-talk` 1.0.0 | planner.before_request / after_response、chat.receive | 续话规则，让 Planner 自己决定是否连发 |
| `cooki_reply-sanitizer` 1.1.0 | replyer.after_response、chat.receive.before_process | 剥离思考块/报错文案，撤回消息从上下文剔除 |
| `cooki_send-failure-gloss` 1.0.0 | send.before_send | 把插件失败提示换成口语 |
| `com_0-hz_maibot-corpus-callosum` 1.3.5 | replyer.before/after | Replyer 内部再审，可驳回发送 |
| `hsd221_emoji-text-selector` 2.1.0 | planner.before_request | 提供 `select_emoji` 工具，语义/LLM 选图，默认移除核心 `send_emoji` |
| `juzi865_emoji2face` 1.0.0 | 无 | 空壳；原生 face 实际在 SnowLuma 适配器 |
| `davidblackcn_maibot-message-react-plugin` 2.1.1 | chat.receive.after_process | 主动/工具贴表情，LLM 选允许的表情 ID，直连 NapCat HTTP |
| `TAIY2020_smart_poke_plugin` 1.11.1 | chat.receive.before_process | 戳一戳四档反应/回戳/主动戳/跟风戳/暴戳限流 |
| `github_cateye_maimai-recall` 0.1.3 | send.after_send | 撤回工具/命令/自动复盘 |
| `github_ZhaoCang-QWQ_recall-follow` 0.5.0 | send.before_send / after_send | 另开 WS 收撤回通知，账本 + 幽灵拦截 + 跟撤 |
| `cooki_attention-focus` 1.0.0 | planner.before_request、chat.receive、replyer.after_response | 一次只处理一个会话，切换补窗 |
| `cooki_continuity` 1.0.0 | chat.receive、planner、replyer | 跨重启短期记忆、生活流注入 |
| `cooki_planner-slim` 1.0.0 | planner.before_request | 折叠旧工具链、裁剪低频工具 schema |
| `snowluma-adapter` 1.1.8 | 网关 + 工具 + API | face/图片/表情/poke/react/recall/禁言/转发；严格回执校验 |

### 5.2 “补发表情”实际有三套

#### A. 核心 `reply` 的 `attach_emoji`

- Planner 在 `reply` 里直接给 `attach_emoji`；只一张；语义（emotion/content）或上下文引用（msg_id+index）。
- 表情解析失败只跳过表情，文字照发；表情作为独立消息追加在文字后。
- 这是“发送前决定”，不是“发送后补”。

#### B. 核心 `reply_supplement`（passive replyer 实验路径）

- 与 Replyer 并行生成一份 JSON 编排，`parts` 最多 16 个节点，必须有一个 `reply` 占位符，可含多个 at/pic/emoji。
- 发送前 `compose()` 展开：文字分段 + 独立图片/表情消息，相邻 at 拼进正文。
- 失败重生成一次；无超时；没有“已发图跳过”或跨轮去重。

#### C. bpp 插件 `emoji_after_reply`（真正的“回复后补一张”）

- 触发：一轮回复结束后，按概率 `0.2`；要求本轮没有表情、planner 本轮不再有在途请求、距离本轮开始不超过 90 秒。
- 等待：最后一条出站消息静默 4 秒（最少 0.5 秒），轮询期间若 planner 还在跑就继续等；到 90 秒上界放行。
- 检查：本轮开始前 15 秒内该会话是否已有表情（`had_emoji`）；planner 是否已计划表情；180 秒全来源表情冷却；`planned_emoji`。
- **不检查**本轮是否发过图片（只看 emoji 组件），也**没有话题判断**。
- 最多一张；从宿主表情库随机/按情绪取；发送失败只记 warning，不重试、不降级。
- 另有“表情跟风”：连续 2 条不同群友的表情包后按 0.4 概率跟一张，和补发共用 180 秒冷却。

### 5.3 “贴表情”实际有两套

#### A. `davidblackcn_maibot-message-react-plugin`

- 主动路径：`chat.receive.after_process` 观察入站群消息；满足长度、非自己、冷却 180 秒、概率 0.35（关键词 0.75）时，用 LLM 从允许的 QQ face ID 集合里选一个，直接 `POST /set_msg_emoji_like` 到 NapCat HTTP。
- 工具路径：`msg_react` 工具；优先 `target_message_id`，没有就取“最近一条”；LLM 选 ID，校验必须在允许集合内。
- 失败只返回 `{"success": false}`，不重试；工具路径没有冷却/限流；`http.client` 同步调用最长阻塞事件循环 10 秒；`_reacted_message_ids` 无上限。
- 风险：不给目标时可能贴到“触发消息之后别人发的消息”；找不到目标信息时仍继续贴；自消息判断在字段缺失时 fail-open。

#### B. SnowLuma 适配器 `react_emoji`

- `@Tool("react_emoji")`，源码默认 `enabled=False`；走 `set_message_emoji_like`，失败抛 `RuntimeError` 再转 `success=false`。
- 另有公开 API `adapter.napcat.message.set_msg_emoji_like` 供其他插件调用。
- 入站方向可把群消息表情回应通知转给宿主。

### 5.4 戳、撤回、跟撤

- **戳**：`smart_poke` 支持四档反应（poke/emoji/text/llm）及失败级联（emoji→回戳→文字，llm→回复池→回戳），主动戳、跟风戳、暴戳计数、每分钟上限、自戳回声过滤、连戳间隔、防自戳死循环；本地改动让它不再吞事件，放行给 Planner 正常回复，插件只保留轻反应。
- **撤回**：`maimai-recall` 提供工具/命令/自动复盘；只撤本会话/本账号可撤消息，检查冷却和时限；`status=async` 视为“已受理但结果未知”，不报成功。
- **跟撤**：`recall-follow` 因宿主 300 秒消息去重会误杀撤回通知，自己另开 NapCat WS；用账本记录“被回复消息→己方消息 ID”，撤回时幽灵拦截 + 逐条 `delete_msg`，有 `asyncio.Lock`、账本 TTL、ghost TTL 和 90 秒假死重连。

### 5.5 插件生态的风险

- 分段器三套（bpp 接管 / cookies `@@` / split-control），靠隐式“让位”约定，没有中央开关。
- 表情两套（bpp 补发 / hsd221 选图），`select_emoji` 不在 bpp 的 planner 工具名单里，存在“两张表情”的窗口。
- 贴表情两套（插件直连 NapCat HTTP / 适配器原生工具），前者在纯 SnowLuma 部署下可能不可用，且同步 HTTP 阻塞事件循环。
- 撤回两套 + 同名 `recall_message` 工具，默认关闭的适配器工具一旦启用可能冲突。
- 回复文本改写者过多（replyer.after_response 上至少 7 个），顺序和最终否决权不明确；sanitizer 的“阻止发送”和 bpp 的“空回复兜底补一句”语义冲突。
- 部分插件直接读写宿主数据库/写死本机绝对路径（attention-focus、continuity），与可移植原则冲突。

---

## 6. 两项目回复流程异同

### 6.1 相同点

1. 都是消息驱动 + 防抖合批 + Planner/Replyer 分工 + 工具调用决策。
2. 都有目标消息、引用、@、图片/表情附件、分段发送、打字延迟、真实平台回执。
3. 都支持 `wait`/续话/定时回看，都有记忆召回、表达/人设、表情选择。
4. 都不把“通道接手”当“平台送达”；失败不自动重试，记录部分成功。
5. 都有会话/权限/路由检查，避免把 A 群的话发到 B 群。

### 6.2 关键差异

| 维度 | Aureus | MaiBot 1.4.8 核心 |
|---|---|---|
| 并发模型 | 单意识体、全局一个 thought；不同会话只并行 outbox，不并行思考 | 每会话一个 runtime/Planner 循环；最多 100 活跃会话；Focus 同组共享 Planner |
| 谁决定回复 | Planner 显式 `reply`/`stop`/`wait`；收件箱注意力决定先看谁 | 先过 turn_trigger 门控（防抖、wait、静默、群聊查看概率/轮数额度），再由 Planner 工具决定 |
| 群聊“要不要说” | 没有随机发言概率；Planner 说回就回 | 有查看概率、强制提及、轮数额度/欠债；可静默消费整批 |
| 防抖 | 1.3.15 通用档位；群/私相同；整批 8 秒、提及 1 秒 | 1.4.8 群聊专用档位；整批 10–12 秒、提及 2–3.5 秒 |
| 收件箱/注意力 | 独立 InboxStore + 优先级 + 5 分钟驻留 + 空闲浏览 | 每会话消息缓存 + turn scheduler；没有统一的跨会话收件箱；注意力靠插件 |
| 目标/引用 | Planner 只能从本批真实候选选；引用/动作来源运行时复核 | `reply.msg_id` 选历史消息；引用按场景频率抽样；重复回复只有提示 |
| 回复生成 | 一次 Replyer + 可选再审一次；natural/explicit 分段，最多 4 段 | Replyer 最多重生成 3 次；插件可再审/改写；默认最多 3 段/512 字 |
| 富文本 | 表情选择 + 补图 + QQ 动作；没有“多图/多表情编排” | `attach_pic`/`attach_emoji`/`attach_at`；passive 补充器最多 16 节点 |
| 补发表情 | 内置 `emoji_followups`：等全部正文回执、15 秒窗口、新来信取消、至多一张；触发由 Planner 或文本情绪标记决定 | 核心 `attach_emoji` 发送前决定；bpp 插件回复后 4 秒静默 + planner 空闲 + 0.2 概率 + 180 秒冷却 + 至多一张；不检查图片/话题 |
| 贴表情 | 内置 Planner 动作；仅群聊；目标必须是本批/引用/历史原件；异步 OneBot；失败记录；无主动/随机 | 核心无 QQ react；插件主动/工具两套；可 LLM 选 ID；直连 NapCat HTTP；有冷却/概率但工具路径无冷却 |
| 戳一戳 | 内置 Planner 动作 + 收到戳通知；群内主动戳，私聊只回戳；冷却 | 核心无 poke 工具；smart_poke 插件四档反应/主动/跟风/限流/防循环 |
| 撤回/跟撤 | Planner 撤回 + 内置跟撤；同连接通知；按 `source_message_id` 找己方消息；无自动复盘 | 核心无 QQ recall；maimai-recall 自动复盘/工具；recall-follow 另开 WS + 账本 + 幽灵拦截 |
| 发送失败 | Outbox 继续后续段（@ 首段例外）；动作去重/冷却先记后发 | 逐段 await，首段失败立即 break；发送层不重试；多驱动广播 |
| 安全 | 集中权限/急停/路由/素材/原件复核；动作走同一通道 | 插件 runtime 能力模型；本机插件可直连 NapCat/宿主 DB，部分 fail-open |
| 状态/历史 | 时间线追加 + 内部草稿投影 + 收件箱独立；无启动收尾 | 会话 DB + 内存 message cache + 上下文压缩；迟到回执只更新 DB |
| 扩展性 | 内置 chat_plugins 能力，不做通用插件运行时 | 完整插件运行时 + 73 个本机插件；能力强但重复/冲突多 |

### 6.3 “补发表情”对照

| 项目 | 触发 | 等待/时序 | 检查 | 上限 | 失败 |
|---|---|---|---|---|---|
| Aureus `emoji_followups` | Planner `select_emoji` 慢选，或正文有明确轻松情绪标记 | 正文全部平台回执后；15 秒窗口；选图与回复器并行 | 本轮无表情、无动作、原件仍可见、无新来信、权限/驻留仍有效 | 1 张 | 不发，记录投递失败；不重试 |
| MaiBot 核心 `attach_emoji` | Planner 在 `reply` 里显式给 | 发送前解析；文字后独立消息 | 语义/上下文引用；解析失败只跳过表情 | 1 张 | 文字照发，无补发 |
| MaiBot 核心 `reply_supplement` | passive replyer 的 Planner 正文路径 | 与 Replyer 并行；发送前必须等补充器 | 最多 16 节点；一个 reply 占位符；无“已发图跳过” | 可多个 emoji/pic | 重生成一次；再失败整条回复失败 |
| bpp 插件 | 整轮回复后按概率 0.2 | 最后一条出站静默 4 秒，且 planner 无在途；90 秒轮次上界 | 本轮无表情、planner 未计划表情、180 秒冷却；不检查图片/话题 | 1 张 | 只记 warning，不重试/不降级 |
| hsd221 | Planner 调 `select_emoji` | 选图时 | 语义/LLM；默认移除核心 `send_emoji` | 1 张 | 返回失败，无随机兜底 |

**一句话**：Aureus 的“补发”是**确定性、回执驱动、强校验**；MaiBot 核心的 `reply_supplement` 是**发送前富文本编排**；本机 bpp 的“补发”是**概率性、静默驱动、弱校验**。三者不是同一个东西。

### 6.4 “贴表情”对照

| 项目 | 触发 | 目标 | 表情 ID | 平台路径 | 失败/限流 |
|---|---|---|---|---|---|
| Aureus | Planner 显式 `qq_action=react` | 本批选中/引用/历史原件，群聊，可见性/信任复核 | 模型给数字 ID，正则校验，平台拒绝即失败 | 同一 OneBot `set_msg_emoji_like`，异步 | 记录失败；无主动/概率；去重先记后发 |
| MaiBot 核心 | 无 QQ react 工具 | — | — | — | — |
| davidblackcn 插件 | 主动（概率/关键词/冷却）+ `msg_react` 工具 | 主动用入站消息；工具优先参数，否则最近一条 | LLM 从允许集合选 | 直连 NapCat HTTP，同步 10 秒 | 主动有 180 秒冷却；工具无冷却；失败不重试；可能误贴 |
| SnowLuma 适配器 | `react_emoji` 工具，默认关闭 | 调用方给 message_id | 调用方给 emoji_id | `set_msg_emoji_like` | 抛错转 `success=false` |

**一句话**：Aureus 更安全、更可审计，但不会“自己看到好玩的就贴一个”；MaiBot 插件更活泼，但目标/失败/阻塞风险更高。

### 6.5 其他动作对照

- **戳**：Aureus 是 Planner 决策 + 冷却；MaiBot smart_poke 是四档反应 + 级联回退 + 主动/跟风 + 限流。
- **撤回**：Aureus 是 Planner 决策 + 内置跟撤；MaiBot 是插件自动复盘 + 独立 WS 跟撤账本。
- **@**：Aureus 只允许 @ 所选原件的发言者，且验证群成员；MaiBot `attach_at` 可多人和 user_id，按场景开关。
- **引用**：Aureus 由 Planner 显式 `quote_source`；MaiBot 按场景引用频率抽样，支持“引用上一段”。
- **等待/续话**：Aureus 有 `wait`/`followup_seconds`，到期一次；MaiBot 有 `wait`/`after_reply=continue` 和插件 self-talk。

---

## 7. 建议的修复顺序

### P0（先修，避免丢消息/停摆）

1. **A1 收件箱写入失败**：先 `_seen` 后落库的竞态；失败不要当已处理。
2. **A2 通知处理杀死读取循环**：隔离 `_receive_notice`/`on_social_notice` 异常，`run()` 捕获分层。
3. **A3 活跃驻留容量**：给平台批次统一加 `working_memory_capacity` 截断或每会话上限。

### P1（用户可见的正确性/可观测性）

4. **A4 普通分段失败语义**：首段失败是否停止后续，统一并补测试。
5. **A5 多消息批次失败通知**：至少写失败/中断时间线，不要静默 return。
6. **A6 动作去重/冷却**：成功后再记账，失败可重试。

### P2（长期运行/一致性）

7. **A7 硬崩溃草稿收尾**：启动时扫描未结清内部草稿，写终态。
8. **A8 非文本回复的 after_delivery**：纯表情/动作是否计入“实际回复”，明确并测试。
9. **A9 `_debouncers` 清理**：有界 LRU 或失权清理。

### 如果目标是“更像 MaiBot 的活泼度”

在不放松安全的前提下，可以按开关逐步考虑：

- 可选的“回复后概率补图”（类似 bpp），但保留 Aureus 的“全部正文回执 + 新来信取消 + 至多一张 + 冷却”。
- 可选的“主动贴表情/戳”（类似 smart_poke/react 插件），但只允许群聊、真实成员、明确目标、平台回执，且默认关闭。
- 可选的“自动复盘撤回”（类似 maimai-recall），但必须只撤本账号本会话、有冷却和人工可关。

---

## 8. 审查限制

- 本次是静态源码审查，没有重启正式实例、没有连接真实 QQ、没有调用真实模型，也没有跑全量测试。
- 本机 MaiBot 只读插件源码和 manifest，没有读取配置/数据库/日志/聊天记录；插件是否实际启用未知。
- 行号基于当前工作树；后续改动可能移动。
- 标注【推导】的竞态/影响需要离线回放或真实试聊确认；A1–A6 的代码路径本身可直接复核。
