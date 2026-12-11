# 会话交接

## 当前基线

- 3.228 已实现并提交 `a981cb3c`、`a4d43757`、`cdbca1fd`、`32668262`，待维护者用 `Aureus.exe` 重启验收。普通会话图片入箱后归档到 `data/media/inbox`，QQ 头像归档到 `data/avatar/remote`，网页历史读取本地优先。
- 3.227 已实现并本地提交，详见 `docs/tasks/3.227-backend-modularity.md`。

## 待维护者决定

暂无。

## 复审与实机验收

- 3.228 专项组合 57 passed，迁移测试 117 passed，相关 Ruff、Python 3.13 编译检查和文档卫生通过。
- 重启 `Aureus.exe` 后观察已收到的普通图片在 QQ 断线或网页刷新后仍可显示，头像在跨进程后仍可显示，导出导入后媒体仍可读取。
- 现有 3.210–3.227 的实机观察项继续按任务单执行。

## 下一步

1. 维护者重启 `Aureus.exe` 验收 3.228。
2. 若实机发现媒体目录权限、平台回执或清理策略问题，再按任务单返工。

## 坑

- `docs/10-decisions.md`、`docs/08-roadmap.md` 是 CRLF；新增核心文档后运行 `uv run python scripts/check_docs_hygiene.py`。
- 测试使用临时 SQLite、假时钟和 MockTransport，不读取真实 `aureus_home/`，不连接真实 QQ。
- 工作树保留历史任务文档删除状态，未纳入本次 3.228 提交。
