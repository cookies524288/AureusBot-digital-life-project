# 协作分工与进度

更新：2026-11-29 20:10（北京时间）
用途：多个执行者同时在仓库工作时，登记任务分工、文件边界和进度，避免互相覆盖。
约定：每个执行者只改自己的行；提交时只 `git add COORDINATION.md`；有冲突保留双方行并写明时间；不推送、不覆盖根 `Aureus.exe`、不代重启。

## 当前分工

| 任务 | 执行者 / 分支 | 主要文件范围 | 状态 | 备注 |
|---|---|---|---|---|
| 3.127 实时回复建议（后端） | `nudge`，Codex 隔离树 | `round_trace.py`、`main_loop.py`、实时轮次 API 和后端测试 | 已分派，先核对重叠 | 暂不动 `index.html`、工作台或 3.132/3.133；前端分组、计时仍待实施 |
| 3.75 浏览器回归（5 项） | `tabs`，Codex 主会话复核 | `tests/web/test_resource_browser.py` 中审批筛选 1、导航三态 3、高页 503 重试 1；不改上传用例 | 实现中 | `ca87a7ef` 整文件 56 过、7 败（70.67 秒），另两项归下行 |
| 3.75 浏览器回归（2 项） | `emojicases`，隔离工作树 | 仅 `test_emoji_batch_upload_*` 两个测试，核对取消、筛选、逐图回执与失败项重试 | 实现中 | 不覆盖同文件其余用例；如需改前端先与 3.132 协调 |
| 3.126 工作台列表分页与投影 | `codex/3126-workbench-pagination`（worktree `E:/Temp/aureus-3126-workbench-pagination`） | `aureus/memory/emoji.py`、`scripts/bench_web_load.py`、`tests/memory/test_emoji_catalog_reads.py`，以及黑话分页相关文件 | 进行中（已提交表情分页两个提交） | 整项由该执行者负责；其他人不要改这些文件和 3.126 任务单 |
| 3.129 表情补发学 MaiBot | `codex/3129-followup-match`（worktree `E:/Temp/aureus-3129-followup-match`） | 以该分支 diff 为准 | 分支已建，暂无提交 | 其他人不要改 3.129 相关文件 |
| 3.101 启动器与文档 | 未知（main 上的提交 `ca87a7ef` 等） | `docs/tasks/3.101-*`、`docs/handoff.md` | 进行中 | 其他人不要改 handoff/3.101 |
| 3.131 人物概览批量查询 | UI 流畅度主会话（`worktree-agent-ab05316fa82636144`） | `aureus/people/*`、`aureus/web/people_api.py`、`tests/people/*`、`tests/web/test_people_api.py` | 返工中 | 好感口径已定；本机画像正文覆盖按复审意见补一次 JOIN |
| 3.132 页面优先进入与学习工作台按需加载 | UI 流畅度主会话（`worktree-agent-a4138b9afe6581aca`） | `aureus/web/static/index.html`、`aureus/web/static/resource-management.js`、`frontend/maibot-learning/src/**`、`aureus/web/static/learning-workbench/**`、相关测试 | 已合入 main（`f84a73ee`） | 工作台产物已按 3.75 离线构建版本重建；复审后定向 51 过 |
| 3.133 后台等待状态 | UI 流畅度主会话（待开始） | `aureus/web/static/index.html`、等待状态测试 | 实现中 | 3.132 已合入；现在由本任务改 `index.html`，其他人不要动 |
| 3.134 性能基线 | UI 流畅度主会话（待开始） | 新脚本/测试 | 等第一批合入 | 3.126 已合入；只新建脚本或复用只读函数，不改 `scripts/bench_web_load.py` 的现有语义 |
| 3.135 只读连接池与核心状态快照 | UI 流畅度主会话（待开始） | `aureus/common/sqlite.py`、核心状态快照、`timeline_api.py`、相关测试 | 第二批，待写任务单 | 第一批合入后开始；快照需写明来源/开关/回退 |
| 3.136 专用写队列与短事务护栏 | UI 流畅度主会话（待开始） | `aureus/common/sqlite.py`、写调用点、相关测试 | 第二批，待写任务单 | 不裸删写门闩；按用户操作/前台/后台排优先级 |
| 3.137 前端按路由拆分与持久缓存 | UI 流畅度主会话（暂停） | `index.html`、页面脚本、缓存层 | 暂停 | 维护者要求两批完成后暂停，留作后续大改 |
| 3.138 独立读库/存储替换 | UI 流畅度主会话（备用） | 存储层 | 暂停/备用 | 只有前三批测量仍不够才做 |

## 文件边界（硬规则）

- 3.126 执行者的文件：`aureus/memory/emoji.py`、`scripts/bench_web_load.py`、`tests/memory/test_emoji_catalog_reads.py`，以及 3.126 任务单列出的黑话分页文件。UI 流畅度任务在 3.126 合入前不碰这些。
- 3.132 与 3.133 都改 `aureus/web/static/index.html`：3.133 必须等 3.132 合入后再开工。
- 3.132 如果必须改 `frontend/maibot-learning` 并重建 `aureus/web/static/learning-workbench/`，先与 3.75 的 `tabs`/`emojicases` 协调构建顺序；同一时间只允许一个执行者重建主线前端产物。
- 主工作区当前有别人未提交的改动：`CLAUDE.md`、`tests/web/test_resource_browser.py`、`tests/web/test_workbench_resource_contracts.py`、`tests/heartbeat/*`、`docs/handoff.md`、`docs/tasks/3.101-*`。不要提交、回退或覆盖它们。
- 每个执行者只 `git add` 自己任务的文件；不要 `git add -A`。
- 合并前先 rebase 最新 `main`；有冲突停下并在本文件登记。

## 合入顺序

1. 3.126（codex）已按 Codex 记录合入 main；UI 主会话不重复实现，也不合入该分支，除非维护者要求。
2. 3.131（UI）复审后合入；与 3.126 文件不重叠。
3. 3.132（UI）已合入（`f84a73ee`）；3.133 接着做。
4. 3.134 在 3.131、3.132、3.133 合入后跑严格验收；脚本不要改 `scripts/bench_web_load.py`，只新建自己的脚本或复用只读函数。
5. 第二批 3.135、3.136 在第一批验收后写任务单并实现；完成后按维护者要求暂停，不继续 3.137/3.138。
6. 3.137（前端拆分/持久缓存）和 3.138（独立读库）暂停，留作后续大改；根目录 `AUREUS_VS_MAIBOT.md` 是指导文档。

## 进度日志

- Codex：3.75 导航与审批分别合入 `fc3e5ca6`、`f2f83ff3`。工作台已在隔离树离线重建，主线 JS 与受测产物一致；3.132 后续若需重建请基于该版本。3.126 共用筛选结果 `8cf2972c` 已合入，性能仍待收尾。

- 3.75：`bf0554e7` 隔离候选仅含手写前端与导航用例，原版切换冷查询仍有旧卡可操作，三态均复现；修后隔离构建，三态及相邻分页共 5 过。待与 3.132 串行构建主线前端产物，未算入主线通过数。

- Codex：3.126 `2f6cb128`、`1c5e9181`、`cdd3171e` 已串行合入；同源候选六文件 56 过，格式/lint/Pyright 通过，耗时未达标。3.75 复现切回表情页冷搜索时旧卡仍可操作；仅在隔离树验证搜索/筛选占位修复，不与 3.132 同时构建主线产物。

- 2026-11-29 19:30 UI 流畅度主会话：规划 D220–D224 与 3.132–3.138 总清单已提交（`dfd9111f`、`60ee2490`）。发现 3.126 已有 codex 分支，停掉自己刚派的 3.126/3.131/3.132 实现者（均未提交）；与维护者确认 3.131/3.132 空着、3.126 整项由 codex 负责，准备重启 3.131/3.132。
- （其他执行者在此追加：时间 / 任务 / 分支 / 已完成 / 下一步 / 阻塞）
- 2026-11-29 19:33 Codex 主会话：3.129 分支是本会话仅作过只读核查的隔离树，并非正在实施；等待接手者登记。3.126 无后台写入的并发压测尚未达到 150 ms。3.101 回执修复已合入 `3921911c`，专项 97 过；未用本次补丁替换运行中的正式 exe。三组心跳出站回放与手机缩高专项 46 过，最终发布检查未通过、未推送。
- 2026-11-29 19:40 UI 流畅度主会话：按维护者要求，保持 3.131/3.132 实现；做完第一批（3.131–3.134）和第二批（3.135–3.136）后暂停，3.137/3.138 留作后续大改。3.131/3.132 已恢复为“实现中”；根目录将写 `AUREUS_VS_MAIBOT.md` 作为平台化指导。
- 2026-11-29 20:10 UI 流畅度主会话：3.132 已合入 main（`f84a73ee`）；工作台产物按 3.75 离线构建版本重建，复审后定向 51 过。3.131 返工本机画像正文覆盖；3.133 开始改 `index.html`，其他人不要动这个文件。
