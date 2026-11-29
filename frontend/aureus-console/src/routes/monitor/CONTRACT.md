# 3.138 观察页候选合同

- 不注册生产入口；候选路径 `/monitor` 为状态，`/monitor/logs` 为日志。切线时旧书签 `/#monitor/logs` 必须直达后者。状态与日志互斥按需读取，不能预取另一视图。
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
