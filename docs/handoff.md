# 会话交接

## 当前基线

- 3.210 模型级熔断已实现并复审通过（D346，部分取代 D148 第四条的「服务商熔断」范围）。熔断键从服务商名改为模型配置名：同一模型跨器官共享，不同模型即使同服务商也互不影响；日志事件改为 `model_circuit_skip`，原因文案为「模型熔断冷却中」「模型熔断探测在途」。模块 `provider_breaker.py` 已改名 `model_breaker.py`，类改为 `ModelCircuitBreaker` / `ModelCircuitOpenError` / `ModelAttempt`。
- 定向验证：pyright 0 errors；ruff check / format 通过；熔断 3 项、重排 10 项、索引构建 20 项、表达向量运行时 2 项测试通过。
- 已知测试基线：语言学习运行时在返工前 f3d05f13 与本轮结果相同，均为 9 项失败、14 项通过；本次未跑全量套件。
- 回复链路延迟治理的七份任务单已写好，状态「待实现」；设计见 D347–D353，任务见 3.211–3.217。

## 本批任务与优先级

- **P0 3.211 收件箱去重查询改走表达式索引（D347）**：`_take_in_perceptions` 等三处按 `inbox_message_id` 查重时改用 `TimelineDatabase.find_inbox_message`，走 `idx_timeline_message_inbox_id`。合成 12 万条 message 记录实测 101ms→0.01ms；该查询发生在 `_Heard.queued_at` 之前，原计时完全看不到。
- **P0 3.212 月度账本求和改走覆盖索引（D348）**：新增 `idx_ledger_month_tokens`（新库 + Alembic `0016`）。合成账本月内 3.5 万条约 100ms→3ms；网关每次器官调用都会同步查一次，可选调用还会经精力闸门再查一次。
- **P0 3.213 回复再审哨兵只认完整包裹（D349）**：正文里零散出现 `reply_review_` 或 `{sentinel}` 时清理后照常回复，不再静默不回；合法包裹仍走重审。
- **P1 3.214 表情选择取消等待加超时（D350）**：取消后最多等 `emoji_selection_cancel_wait_seconds`（默认 1.0 秒），不再无限 `await` 拖住正文投递。
- **P1 3.215 回复链路端到端计时与网关等待计时（D351）**：新增 `channel_wait_ms`、`total_end_to_end_ms`、`gateway_wait_ms`、`bookkeeping_ms`；后两者是阶段子集，不要相加。
- **P2 3.216 高优先级来信快速通道（D352）**：绑定用户跳过疲劳合并；@/特别关心可取消非回复类后台思考；同会话新来信把上一条剩余分段打字延迟压到 `typing_hurry_seconds`。三个开关默认开。
- **P2 3.217 规划工具与再审的墙钟预算及群聊翻阅可配置（D353）**：`planner_tool_budget_seconds` 默认 20 秒，预算用完用终止工具再调用一次做最终决定；再审窗口默认 300→60 秒；`inbox_idle_before_reading_seconds` 默认 300 秒。

## 待维护者实机验收

- 3.210：用根目录 `Aureus.exe` 重启，让新的熔断逻辑生效。观察点：本地聊天模型连续失败时，日志只出现该模型的 `model_circuit_skip`（provider 仍记录为 `local_embedding`），bge-m3、chinese-clip 和 qwen3-reranker 仍继续工作；恢复后该模型只放一次半开探测。
- 3.211–3.217：待 GPT 按任务单实现；完成后由主会话按各任务「自检清单」和「验收意见」复审。

## 实测证据（合成数据，本机）

- 收件箱去重：12 万条 message 记录，当前通用 metadata 查询约 101ms/次；加 `latest=True` 约 1.1ms；按表达式索引直查约 0.01ms。
- 月度账本：月内约 3.5 万条，当前 SUM 约 100ms/次；覆盖索引 `(timestamp, prompt_tokens, completion_tokens, organ_id)` 后约 3ms/次；月内 6.7 万条约 200–330ms/次。
- 真实 `aureus_home/data/aureus.db` 文件大小约 812MB（只看了文件大小，没有打开内容）；按行扫描的查询会随记录数继续变慢。

## 坑

- `docs/10-decisions.md`、`docs/08-roadmap.md`、`docs/15-model-management.md` 必须保持 CRLF；修改后跑 `uv run python scripts/check_docs_hygiene.py`。
- 工作区有未跟踪的 `node_modules/` 和已修改的 `AGENTS.md`，都不属于本批任务；提交时只 `git add` 指定文件。
- 3.216、3.217 会改变默认行为或默认值；任务单已写明独立开关和回退，实现时不要扩大范围。
- 3.215 的 `gateway_wait_ms`/`bookkeeping_ms` 是 `planner_ms`/`replyer_ms`/`context_ms` 的子集，前端与文档要标「其中」，不要加进总用时。
- 3.211 的性能验收用查询计划断言 + 自检记录，不写固定毫秒断言。
- 3.212 的迁移 revision 必须接在 `0015_working_memory_focus` 之后，不改已有迁移。
