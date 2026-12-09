# 会话交接

## 当前基线

- 3.210 模型级熔断已实现并复审通过（D346）。
- 后端主链路三批修复任务单已定稿并落盘（均为「待实现」）：
  - 第一批 [3.218](tasks/3.218-people-profile-recall-and-memory-alignment.md)（D354）：人物画像召回、人际口径统一与自我回忆修复；
  - 第二批 [3.219](tasks/3.219-viewport-enrichment-lobby-wakeup-and-entered-delivery.md)（D355）：伪 CLI 视口富化同步、大厅空闲唤醒解锁与主动进房后置记账修复；
  - 第三批 [3.220](tasks/3.220-language-runtime-worker-bridge-and-reliability.md)（D356）：语言学习采样与在线表对齐、Worker 跨线程治理及运行期可靠性修复。
- 独立小修 [3.221](tasks/3.221-chinese-typo-frequency-scale-and-ranking.md)（D357）：中文错别字 `min_freq` 量纲与候选排序修复，可随时插入实现。
- 已知测试基线：语言学习运行时测试在返工前 f3d05f13 为 9 项失败、14 项通过（将在 3.220 中一并修复）。

## 待维护者实机验收

- 3.210：用根目录 `Aureus.exe` 重启，观察本地聊天模型连续失败时只出现该模型的 `model_circuit_skip`，其余本地嵌入/重排模型照常工作。
- 3.221 实现后：开启 `[chinese_typo]`，观察错字是否落在常用同音字上（如 `错→措`、`便→变`、`园→元/员`），调大 `min_freq` 后生僻字候选应消失。

## 下一步

1. 3.221 可先由实现者按任务单实现、自检并提交评审。
2. 再按 `3.218` → `3.219` → `3.220` 顺序逐批实现、自检并提交评审。
3. 主会话逐批复审后串行合入本地 `main`，全部合入后提醒维护者用 `Aureus.exe` 重启验收。

## 坑

- `docs/10-decisions.md`、`docs/08-roadmap.md` 必须保持 CRLF；修改后跑 `uv run python scripts/check_docs_hygiene.py`。
- `docs/08-roadmap.md` 已到 420 行上限，后续新增步骤前先压缩表格或归档旧步骤。
- 熔断状态不持久化，模型配置热切换后重建；在途旧器官沿用旧状态。
- 3.221 不要用 `tokenizer.FREQ` 的原始值当字频；按词条聚合后归一化到 0–1000，并过滤 `freq=0` 的前缀条目。
