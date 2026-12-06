# 3.138 观察页合同

- `/monitor` 为状态，`/monitor/logs` 为日志。生产意向接线将旧书签 `/#monitor` 和 `/#monitor/logs` 分别指向两者。状态与日志互斥按需读取，不能预取另一视图。
- 状态：沿用 `/api/overview` 的 thinking/current_task/energy_level/energy_tier/state_text；能量为空显示不限，零值显示 0%。三组时间线分别使用 `hours=72&limit=10&types=hormone_triggered,judgment`、`hours=24&limit=12`、`hours=720&limit=6&types=persona_changed,identity_changed`，保持最新在前、正文/元数据可展开、两类私人可见范围均标仅用户可见。没有曲线和花费 API，不制造数据。
- 日志：只读 `/api/monitor/issues`；hours 为 1/24/168，level 为空/warn/error，source 为空/model/channel/background/startup。保留服务端顺序，按 key 复用卡片，详情展开不被轮询关闭。显示标题、级别、来源、次数、首次/最近时间、影响、建议、类别/module/function；不显示 samples 或原始异常。
- 两视图可见时每 10 秒后台刷新；离开/文档隐藏不轮询，首次无缓存与主动刷新按 D213 显示 3/60 秒等待，缓存后台刷新不显示等待。内存保留日志筛选和已取内容，退出会话由壳清理。
- 普通失败显示真实原因并保留已有内容；401 交认证会话层，403 清对应观察缓存而不全局退出。旧筛选和已离开页面的迟到结果不能改写当前视图。
- 候选通过专属前端测试和使用回环合成服务的独立 Chromium 合同后交复审；生产入口、全壳书签/认证回跳与性能由后续串行接线验证。

## 候选验证

- `npm test -- src/routes/monitor`：7 项；`tsc --noEmit`：通过。
- `test_console_monitor_candidate.py`：3 项（390/1280px 日志与手机状态），真实同源 API、临时库、独立 Chrome；只替换 10 秒计时器以驱动可见性/离页轮询，不替换接口响应。错误状态由合成服务中间件控制。
- `test_monitor_issues.py`、`test_log_digest.py`：5 项；上述 8 项合计 9.50 秒。专属 Python Ruff、格式及 Pyright 通过。
- 未运行旧壳浏览器测试，未切生产路由，未据此宣称整壳刷新/切页性能达标。

## 生产意向接线验证（2026-11-30）

- 固定基准为发布 `93ac2a7c` 加观察候选 `82186c8a`，本树候选提交为 `bfae779f`。源码接线提交 `81d1c4d9`，仅增加已知页面注册、按需路由、主导航和总览快捷入口、旧书签及认证目的地；其他未迁页面继续走 `/legacy#对应页`。本记录不是已发布声明。
- `test_console_monitor.py` 使用实际发布构建、真实同源 API、临时数据库和合成日志、独立 Chromium；覆盖主导航和总览快捷入口、旧日志书签、日志筛选与空态、403 清卡但不退出会话、状态和日志各自 401 重登录准确回跳。断言观察模块独立构建，旧日志书签刷新直接打开日志。
- 两尺寸指标均在同一最终构建测量。首屏从新文档加载开始，到标题、主数据与刷新按钮可操作。预热总览、状态和日志后，按 D313 固定缓存时钟执行总览→状态→日志 20 次，断言有效期内额外 GET 为零，并以真实时间测量进入状态和日志的 p95。将缓存时钟推进至 10 秒有效期后，再进入状态与日志，分别断言状态汇总及其三条时间线请求、当前日志筛选请求各刷新一次，再次切页复用新的缓存。候选合同另行驱动 10 秒后台轮询、可见性和离页行为。

| 宽度 | 状态刷新首屏 | 旧日志书签刷新首屏 | 状态缓存 p95（20 次） | 日志缓存 p95（20 次） | 额外 GET |
| --- | --- | --- | --- | --- | --- |
| 390px | 45.8ms | 38.5ms | 25.3ms | 25.5ms | 0 |
| 1280px | 37.2ms | 74.5ms | 25.2ms | 26.2ms | 0 |

- `npm test`：17 文件、80 项通过；`npm run build`：TypeScript 通过，202 模块构建通过。
- `python -m pytest -qs --tb=short tests/web/test_console_monitor.py tests/web/test_console_monitor_candidate.py tests/web/test_console_assets.py tests/web/test_console_browser.py tests/web/test_monitor_issues.py tests/web/test_log_digest.py`：最终整轮 31 项通过，45.19 秒。包含既有新壳登录/强制改密/退出/启动器回执/未迁书签与四组总览时间线性能合同，未运行旧壳浏览器测试。
- 五个改动 Python 文件 Ruff 检查、格式检查与 Pyright 均通过。390/1280px 暗色日志截图人工查看，无横向溢出。
- 复验前曾遇既有 Chrome 调试端口文件短暂锁定，单独复跑已过；缓存预热等待动态不充分的问题已按真实 DOM 修正并整轮通过。构建仍提示已有 `/assets/ark-pixel.woff2` 运行时解析，候选构建有依赖 `use client` 提示，pytest 有已有异步夹具配置弃用提示。
- 未操作正式实例，未推送。公共测试监听端口 helper 不在此基准复制；后续在已含该 helper 的主会话集成检出中引用并重建，再串行验收。

## 人际与画像联合基线复验

- 基于 `0c57c003` 合入观察接线，保留 `/people`、`/memory/profiles` 与未迁入口回退。观察合成服务复用已有回环端口 helper。总览私聊、观察两张卡均在 Chrome 实际点击后打开对应新页；未迁人设卡保持 `/legacy#persona`。
- 390px：状态/旧日志首屏 47.6/36.1ms，20 次缓存 p95 25.1/25.1ms。1280px：首屏 38.0/38.0ms，20 次缓存 p95 18.2/25.1ms。两组均零额外 GET，状态与日志分别准确 401 回跳。
- 离线安装 119 包、前端 84 项、TypeScript 及 211 模块构建通过；含观察两套合同、静态入口、壳、端口、私聊、人际、画像及日志接口的联合回归 55 项通过（114.25 秒）；五个改动 Python 文件 Ruff/格式/Pyright 通过。未运行旧壳、未操作正式实例、未推送。
