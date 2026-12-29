# 时间线「全部经历」摘要测试契约

[浏览器测试](test_console_timeline_all_summary.py)在临时目录启动本机测试服务，使用合成心跳和 Chromium 访问 `/timeline`。测试同时核对 `/api/timeline` 返回的 `summary` 和[时间线页面](../../frontend/aureus-console/src/routes/timeline.tsx)实际呈现的标题、来源与正文。

| 合成响应 | 页面结果 |
| --- | --- |
| `all` 和旧式 JSON 来源键同时存在 | `all` 对应「全部经历」。其他来源保持独立标题和原顺序。群聊示例需显示群名，并保留平台、账号及临时群信息。 |
| `{"all": ""}` | 摘要键存在，保留「全部经历」标题和正文节点，正文为空。 |
| `{}` | 隐藏整张摘要卡片，不显示「暂无滚动摘要」或额外占位。 |

[来源解析](../../frontend/aureus-console/src/routes/timeline-data.ts)区分合并摘要与按来源记录的旧数据。测试分别检查响应里有哪些键，以及浏览器实际渲染了哪些节点。

准备好控制台资源和本地 Chromium 后，在仓库根目录运行以下命令。测试仅使用合成数据，无需登录真实账号或调用外部模型。

```powershell
uv run --offline --no-sync python -m pytest -q tests/web/test_console_timeline_all_summary.py
```
