# 控制台界面验收

[开发手册](README.md) · [构建与发布](frontend.md#构建与发布) · [巡检脚本](../../scripts/audit_console.py)

使用正式构建的静态资源、合成数据、隔离的浏览器配置和本机测试服务。禁止复用真实会话或调用外部模型。截图、报告和差异图保存在本机构建目录。

## 单项交互检查

1. 找出调用该组件的页面和已有浏览器测试。在最窄窗口和常用桌面尺寸下，分别测试普通内容、超长内容、空内容和加载失败。记录屏幕缩放比例与主题。
2. 先保留正常动效。用鼠标悬停、按下和切换选项，用键盘移动焦点。展开、滚动和收起列表，调整窗口大小。检查首尾条目、失败重试和中途打断操作时的表现，再开启「减少动态效果」复测。
3. 量出卡片圆角、背景的不透明区域、按钮阴影与相邻控件的间距，以及最近滚动容器的裁剪边界。对比滚动条出现前后的右边缘。`button-shadow-clipped` 只检查按钮底部实色阴影和嵌套容器的可滚动距离，透明层、内描边与柔和阴影要看截图。
4. 确认用例在修改前能复现问题，重新构建后用相同数据复测。并排查看截图，核对留白、文字和重点内容是否清晰。记录未覆盖的状态。仓库只收录可复现的测试和合成数据。

在仓库根目录运行以下命令。第一组检查高密度布局下的分页按钮与键盘焦点，第二组检查记忆卡片、筛选间距、设置定位与总览详情边缘。

```powershell
uv run --no-sync python -m pytest -q tests/web/test_console_people_profiles.py::test_pager_paint_inside_scroll_boundaries
uv run --no-sync python -m pytest -q tests/web/test_console_memory_cards.py tests/web/test_console_filter_spacing.py tests/web/test_config_activation_browser.py::test_settings_destination_alignment tests/web/test_live_round_browser.py::test_overview_disclosure_keeps_call_edges
```

## 首次读取与刷新

在页面跳转前让测试服务暂缓返回数据。此时目标页应先显示标题、已有工具和页面框架，只有等待数据的区域显示加载点。恢复响应，检查页面是否完整，再保留缓存重访。导航预加载只应获取路由模块。

用模拟时钟让请求分别等待超过 3 秒和 60 秒。请求仍在等待时，页面不应弹出保存提示或成功、失败通知。另让测试服务返回错误，核对失败提示。

[布局稳定性测试](../../tests/web/test_console_layout_stability.py)从控件可操作时开始，持续测量同一 DOM 节点，直到请求完成后的下一帧。横坐标、纵坐标、宽度和高度的偏差都应在半个 CSS 像素以内。中途卸载再挂载控件也会影响焦点，比较首尾截图很容易漏掉这种变化。主动滚动、展开、指针反馈和响应式布局单独测试。

```powershell
uv run --no-sync python -m pytest -q tests/web/test_console_layout_stability.py
```

- 打开原生对话框，在两个显示通知的角落用 `elementFromPoint` 检查点击落在哪个元素上。关闭通知卡片后检查下层控件。每个角落加入第四条通知时，最早的一条应只退出一次。
- 刷新总览时，卡片尺寸没变就应保持原位，内容高度改变时再重新排列。底部快捷操作应横跨两列。
- 分别测试单独读取、翻页、更改筛选条件、撤销权限、表单校验和写入回执。页码应与当前可见行一致。撤销权限后，旧内容应立即消失。

## 批量巡检

安装开发依赖和 Chromium 后，在仓库根目录运行 `uv run --no-sync python scripts/audit_console.py`。可按需追加下列参数。

| 选择 | 覆盖范围 |
|---|---|
| 默认 | 用五组尺寸检查固定视图，另在 `narrow`、`normal`、`small` 检查深层交互。 |
| `--smoke` | 七个代表页面，默认窄屏。 |
| `--full` | 五组尺寸、双主题、全部固定页和深层交互。不可与 `--smoke`、`--scope`、`--profile`、`--theme` 混用。 |
| `--scope pages` | 注册页面、学习标签、扩展页及未知路径。 |
| `--scope deep --profile small --theme both` | 在较矮的窗口中用两种主题检查深层交互。 |

| 预设 | CSS 像素 | 设备像素倍率 | 默认主题 |
|---|---|---|---|
| `narrow` | 390 × 844 | 1 | 浅色 |
| `normal` | 1280 × 800 | 1.25 | 深色 |
| `small` | 640 × 480 | 1 | 浅色 |
| `large` | 1600 × 1000 | 1.5 | 浅色 |
| `hidpi` | 960 × 640 | 2 | 深色 |

用 `--profile` 选尺寸，`--theme` 接受 `light`、`dark` 或 `both`。深层检查覆盖长列表、空列表、加载失败、嵌套参数编辑、模型选择、器官排序、对话框、插件恢复、提示、键盘搜索和无效设置。截图流程[默认减少动态效果](../../tests/web/audit_pages.py)，正常动效仍需单独验证。

## 解读结果与扩展用例

脚本在第一行输出结果目录，默认在 `build/ui-audit/` 下新建。也可以用 `--output build/ui-audit/candidate` 指定尚不存在的目录。先读 `index.md`，再按尺寸和主题查看 `report.json`、单页截图、`sheet-*.png` 总览和 `diff/`。核对场景数、失败步骤和测量值，标出缺失或执行出错的场景。

页面溢出、可滚动表单塌陷和对话框越界会使检查失败。控件交叠、文字裁剪、选项截断与目标遮挡等提示需要人工复核，即使退出码为零也要查看。对照截图检查滚动边界，并确认悬浮元素是否按设计覆盖内容。

保留已审核的目录，按相同参数另选一个输出目录，加上 `--reference build/ui-audit/candidate` 逐像素比较。基准缺失或像素变化会使比较失败，脚本会保留原基准。对照原图排查字体、浏览器版本、相对时间和抗锯齿等差异。

新增页面时，在[固定视图](../../tests/web/audit_pages.py)中补充合成数据和内容就绪条件，在[交互场景](../../tests/web/audit_scenarios.py)中添加操作。修改[检测脚本](../../tests/web/audit_probe.js)时，一并补充[违规和合法对照](../../tests/web/test_console_audit_probe.py)。

浏览器的设备像素倍率只影响渲染密度。可先运行 `uv run --no-sync python -m pytest -q tests/cli/test_desktop_window.py` 单独检查 WebView2 适配层，再到 Windows 桌面检查原生 DPI、窗口边框、最大化与点击区域。
