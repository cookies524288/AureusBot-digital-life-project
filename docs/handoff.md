# 会话交接

## 当前基线

- 3.210 模型级熔断已实现并复审通过（D346，部分取代 D148 第四条的「服务商熔断」范围）。熔断键从服务商名改为模型配置名：同一模型跨器官共享，不同模型即使同服务商也互不影响；日志事件改为 `model_circuit_skip`，原因文案为「模型熔断冷却中」「模型熔断探测在途」。模块 `provider_breaker.py` 已改名 `model_breaker.py`，类改为 `ModelCircuitBreaker` / `ModelCircuitOpenError` / `ModelAttempt`。
- 定向验证：pyright 0 errors；ruff check / format 通过；熔断 3 项、重排 10 项、索引构建 20 项、表达向量运行时 2 项测试通过。
- 已知测试基线：语言学习运行时在返工前 f3d05f13 与本轮结果相同，均为 9 项失败、14 项通过；本次未跑全量套件。

## 待维护者实机验收

用根目录 `Aureus.exe` 重启，让新的熔断逻辑生效。观察点：本地聊天模型连续失败时，日志只出现该模型的 `model_circuit_skip`（provider 仍记录为 `local_embedding`），bge-m3、chinese-clip 和 qwen3-reranker 仍继续工作；恢复后该模型只放一次半开探测。

## 坑

- `docs/10-decisions.md` 必须保持全文件 CRLF；修改后跑 `uv run python scripts/check_docs_hygiene.py`。
- 熔断状态不持久化，模型配置热切换后重建；在途旧器官沿用旧状态。
- 同一模型名被多个器官引用时共用熔断状态，这是 D346 的预期行为。
