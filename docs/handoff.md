# 会话交接

## 当前基线

- 3.210 模型级熔断已实现并复审通过（D346）。
- 3.218 人物画像召回、人际口径统一与自我回忆修复已实现并复审通过（D354），待实机验收。
- 3.219 伪 CLI 视口富化同步、大厅空闲唤醒解锁与主动进房后置记账修复已实现并复审通过（D355），待实机验收。
- 3.220 语言学习采样与在线表对齐、Worker 跨线程治理及运行期可靠性修复已实现并复审通过（D356），待实机验收。
- Planner 开启 subagent 时仍直接保留 `query_memory`；显式查询（含子代理）不再受群聊当前页窗口限制，自动启发式召回与回复器上下文仍按当前页收窄（D339 补充）。
- 3.221 中文错别字字频量纲与候选排序修复任务单已定稿（D357），待实现。
- 3.222 Planner 三次纠错机会与独白去限制任务单已定稿（D358），待实现：参数校验失败和语义失败不再消耗重复调用额度，保证初始 + 2 次纠错共 3 次机会；删除 `monologue` 的第一人称正则和 1–160 字限制，reply 的独白可缺失/空串/任意长度，缺失或 null 时按空串交接。
- 已知测试基线：3.220 已修复语言学习运行时在 f3d05f13 的 9 项失败（任务单八文件 175 passed）；channels 两个 replay 文件仍有 17 项既有失败，web 的 config API 与 console 审计各有 1 项既有失败。

## 待维护者实机验收

- 3.210：用根目录 `Aureus.exe` 重启，观察本地聊天模型连续失败时只出现该模型的 `model_circuit_skip`，其余本地嵌入/重排模型照常工作。
- 3.218：重启后观察人物画像召回、人际页全量联系人、群聊只带当前页发言人的资料、自我回忆（含跨平台关联账号）以及自动画像来源撤权后的隐藏与检索过滤。
- 3.219：重启后观察伪 CLI 视口页的图片/语音/表情/引用富化与机器人标记、首轮对话结束后的白天空闲唤醒，以及主动进房发消息后的日程承诺、`_last_conversation_at` 与关系账本更新。
- 3.220：重启后观察精选工作记忆下的语言样本积累、在线表达/黑话的使用统计与策展、Worker 终端断线重连、网页改主人称呼/QQ 号后的主人识别、普通好友私聊的可见性，以及主动联系在维护暂停/换人后的中断。
- 3.221 实现后：开启 `[chinese_typo]`，观察错字是否落在常用同音字上（如 `错→措`、`便→变`、`园→元/员`），调大 `min_freq` 后生僻字候选应消失。
- 3.222 实现后：观察 Planner 在参数校验/语义失败时仍能连续尝试三次；无第一人称、超长、空串或缺失独白不再被拒；回复器仍能收到非空独白；真正重复的成功查询仍被上限拦住。

## 下一步

1. 3.222 是实机日志暴露的 Planner 中断问题，优先实现；3.221 可随时插入。
2. 两项复审通过后合入本地 `main`，并提醒维护者用 `Aureus.exe` 重启验收。

## 坑

- `docs/10-decisions.md` 必须保持 CRLF；`docs/08-roadmap.md` 当前 420 行上限，新增步骤时先压缩空行或旧条目；修改后跑 `uv run python scripts/check_docs_hygiene.py`。
- 3.222：`_reply()` 用 `data.pop("monologue")`，改成可选后必须用 `data.pop("monologue", "")`，否则缺失/`None` 会 `KeyError`；`PlannerTool.definition()` 的 `anyOf` 扁平化依赖 `str | None`，不要把 reply 的字段改成裸 `str`。
- 3.222：现有测试里用“过长/无第一人称/缺独白”触发校验失败的用例（`test_validation_error_retries_without_leaking_input_and_succeeds`、`test_validation_log_does_not_include_chat_text`、`test_missing_or_invalid_tool_cannot_authorize_reply`、`test_unparsable_reply_tool_call_never_reaches_the_replyer`、`test_two_error_retries_succeed_on_third_attempt_and_three_fail`）必须改用其他非法字段触发，否则会变成成功路径、失去测试意义。
- 熔断状态不持久化，模型配置热切换后重建；在途旧器官沿用旧状态。
- 3.221 不要用 `tokenizer.FREQ` 的原始值当字频；按词条聚合后归一化到 0–1000，并过滤 `freq=0` 的前缀条目。
