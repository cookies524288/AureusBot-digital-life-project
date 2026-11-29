# 长期记忆主页接管合同

本候选属于 3.138 的长期记忆主页，不包含尚未决定宿主的学习工作台。基线为 `3bacf4b6`，同时保留已经接通的模型、器官、检修和学习语料。旧入口只读作行为来源，不运行旧壳测试。

## 实际入口与读取

| 旧页可达行为 | 新壳目标与行为 |
| --- | --- |
| `/#memory` 首次文字查询 | `/memory`。嵌入同一套文字查询与维护组件，首次为空搜索、第一页、仅参与召回项；共享 `/memory/text` 的 Query 缓存，不再实现另一份查询。 |
| 图片记忆、`/#images` | `/memory/images`；旧图片书签精确到图片页，不经过主页。 |
| 记忆流 | `/memory/flow`，保留真实时间筛选和分页子页。 |
| 导入导出 | `/memory/transfer`，保留文字包与 MaiBot 记忆包的预览、确认、取消、安装记录和真实回执。 |
| 人物画像、关系图 | `/memory/profiles`、`/memory/graph`；保留各自字段、授权与维护。文字详情中的图谱动作继续经原有内存交接，关键词不进入网址。 |
| 记忆检修 | `/memory/inspection`，只读扫描在点击后执行；维护文字与画像分别打开原生搜索焦点，原始聊天进入 `/inbox`。 |
| 检修中的学习语料 | 沿 `/memory/inspection` 的同一个 `CorpusMaintenance`。表达方式和黑话导入/导出、素材集导入、独立登记选项、完整性预览均可达。没有另加占位页或复制协议。 |
| 记忆移除 | `/memory/operations`；选择与恢复仍在实际文字原件上操作，操作摘要不变成恢复目标。 |
| 学习工作台 | 保留 `/legacy#learning`，本候选不选择宿主或宣称已迁移。 |

主页只加载文字查询。聚焦或悬停各子入口不会预取资料；图片、图谱、流、交换、检修和语料只在用户进入或执行动作时读取。主页与已迁子页均在原有登录壳下，重登精确回 `/memory`；`/legacy` 仍可访问。

## 已验证的边界

- 使用独占临时 SQLite、合成记录和回环 HTTP；不读取正式个人资料、配置或密钥，不连接 QQ、厂商或真实模型。
- 新生产路由合同覆盖首次默认参数、实际子页点击、检修维护焦点、语料打开及取消、浏览器历史返回、旧图片书签、手机暗色与不横向溢出。主页查询锚点保留当前查询草稿；主页文字详情打开图谱时仍传原首词，图谱返回文字，不把交接词写入网址或浏览器历史。
- 搜索、空态和原生分页仍使用真实文字 API。500 显示错误并允许手动重试；后台 403 清除已显示资料与编辑草稿，切出重进不复活旧缓存，后续事件不自动重试。真实会话撤销后 401 清资料，登录后精确返回主页。
- 页面打开的资源事件刷新共享查询；离页事件仅标旧，不读取非活动页面。缓存性能的计数在子页主动启动请求全部完成后取基线，统计所有 `/api/` GET，不把点击启动的请求混作后台读取。
- 390px、1280px 各测 5 次禁用 HTTP 缓存的首屏和 20 次文字子页往返；最终联合轮最大首屏分别为 223.9/176.7 ms，缓存返回 p95 为 31.5/30.5 ms，额外 API GET 为 0。每项门限由合同断言首屏不超过 1 秒、缓存 p95 不超过 300 ms。

主页默认文字行为及图片/图谱/流/移除/交换各自操作由对应的新壳真实合同共同验证；不以链接存在代替子页操作通过。

最终联合验收：29 个前端测试文件的 121 项单测通过；下面列出的 14 个新壳接口/实屏合同文件共 71 项通过（161.29 秒）。TypeScript、改动 Python 文件的 Ruff 检查/格式及 Pyright 均通过。实屏后再由相同源码重建 55 个发布文件，文件名及每个 SHA256 均与受测产物一致。两尺寸暗色首屏截图已经人工查看。

首次联合检查的三个失败只涉及失效的入口断言，已修正并完整重跑：`/memory` 移入已知页面测试，未知子路径继续返回 404；旧回退样本从已迁移的 `#models` 改为仍未迁移的 `#learning`，启动器回执及其它回退检查保留。

## 复验

在本候选仓库根目录运行后端命令，在 `frontend/aureus-console` 运行前端命令：

```powershell
npm ci --offline --ignore-scripts
npm test
npm run build
```

```powershell
uv run --offline pytest -q -s tests/web/test_console_memory_home.py tests/web/test_console_memory_home_candidate.py tests/web/test_console_memory_inspection.py tests/web/test_console_memory_corpus.py
uv run --offline pytest -q tests/web/test_console_assets.py tests/web/test_console_browser.py tests/web/test_console_memory_graph.py tests/web/test_console_memory_transfer.py tests/web/test_console_memory_audit.py tests/web/test_console_memory_pictures.py tests/web/test_console_people_profiles.py tests/web/test_console_monitor.py tests/web/test_console_models_candidate.py tests/web/test_console_organs_candidate.py
uv run --offline python -m ruff check aureus/web/console_assets.py tests/web/test_console_memory_home.py
uv run --offline python -m ruff format --check aureus/web/console_assets.py tests/web/test_console_memory_home.py
uv run --offline python -m pyright aureus/web/console_assets.py tests/web/test_console_memory_home.py tests/web/test_console_assets.py
```

统一产物由当前联合源码重新构建，不能摘取旧主页或旧语料候选的静态资源。源码、接线、合同和产物各自固定，主会话复审后再串行接入；本树不推送。
