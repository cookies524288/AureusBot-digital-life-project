# 新壳时间线「全部经历」合同

基线为已发布 `37b8bf0b`。这是 3.130 的 React 新壳专属 Chromium 合同，只读真实回环 API 和合成 `FakeHeartbeat`，不修改时间线生产代码、旧壳、后端或静态产物。

- `/timeline` 首屏读取 `/api/timeline` 的真实 `summary` 字段；`{"all": "…"}` 必须显示标题「全部经历」和摘要正文。
- 同一回执可带一个旧式 JSON 来源键，标题按现有来源语义显示平台、账号、群/私聊、临时群；不把它误合并到「全部经历」或丢掉。
- `{"all": ""}` 保留「全部经历」标题和空正文，不误显示「暂无滚动摘要」；空对象才显示摘要空态。
- 接口返回空值、其它来源和 API 形状均由浏览器实际检查，不通过源码字符串断言。

复验：

```powershell
uv run --offline python -m ruff check tests/web/test_console_timeline_all_summary.py
uv run --offline python -m ruff format --check tests/web/test_console_timeline_all_summary.py
uv run --offline python -m pyright tests/web/test_console_timeline_all_summary.py
uv run --offline pytest -q -s tests/web/test_console_timeline_all_summary.py --basetemp E:/Temp/aureus-timeline-all-contract-check3-37b8bf0b
```

本合同不包含旧前端、门闩、全量构建或真实模型调用。
