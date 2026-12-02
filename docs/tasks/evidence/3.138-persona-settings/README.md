# 3.138 人设编辑器：主题样式与同包验收

在 `9bcf9bc4` 加插件依赖 `4456875e`、`f77c8de1` 的隔离树中，只改人设编辑器和锁定/设定卡，保留原生控件、既有保存及读回协议。未改设置/QQ 产品代码、`/people` 或共享页面样式。

## 如何核对

- `tests/web/test_console_persona_source_parity.py`：相同合成人设、Chromium 的 1280×800 与 390×844、亮/暗主题。比较 11 个代表元素的 RGBA 前景/背景/边框、圆角、字体族、字号、字重、行高；另检验实际 Ark Pixel 字体已载入。`*-styles.json` 为逐项实测，PNG 为同一视口新旧首屏，`*-geometry.json` 包含屏外卡片的矩形。
- 可在测试时设 `AUREUS_SETTINGS_TEST_BUNDLE` 为已经构建的绝对目录。fixture 将合成 HTTP 服务挂到该目录并校验 `/config` HTML 与指定文件字节完全相同，不调用 Vite。未指定时使用开发源码。证据输出可分别设 `AUREUS_PERSONA_EVIDENCE`、`AUREUS_QQ_EVIDENCE`。
- 此轮独立构建一次至 `E:/Temp/aureus-settings-surfaces-20261202/bundle`，63 文件 SHA-256 清单的散列是 `14780808A962120F6D34017166F164BC9EBDFF12C908931ECC3B9B664C9CED7C`。清单在本目录 `bundle.sha256`；测试后逐项未变化，主树及本隔离树仓库内的 static 清单也未变。

## 结果

| 验证对象 | 同一构建产物的结果 |
|---|---|
| 11 元素 × 四组样式 | 44 对完全一致；正文/设定编辑框底色亮 `#fffaeb`、暗 `#373d3f`，密码和文字框圆角 `11px`，历史标题亮 `#556970`、暗 `#babdb6`。 |
| 锁定与设定交互 | 1 项通过：空格切换、键盘焦点、减少动态、保存前取消不写、三项锁定保存及单项恢复、密码确认、服务器读回。 |
| 设置与 QQ | 8 项通过：四组控件、手势入口、固定底栏与滚动、跨区保存及读回、受保护字段、丢弃草稿、账号挑战、非 QQ 字段与读取错误。不是对所有非 QQ 分区逐字段的视觉证明。 |
| 全页几何 | 4 项未通过；每项均在样式断言通过后到达几何断言。桌面锁卡高 `+12px`、设定卡高 `+8px`、内部字段下移 `16.81px`；手机设定卡高 `−4px`、内部部分字段横移 `±4px` 且宽 `+8px`。历史标题下移 `3.59–9.81px`。详见各视口 JSON。这些差异没有新增写入或权限语义；未为逐点对齐再改共享 CSS 或重建。 |

整体命令：`pytest -q tests/web/test_console_persona_source_parity.py tests/web/test_console_qq_settings_appearance.py` **9 passed、4 failed（38.11 秒）**。源码的同一人设矩阵和交互共 5 passed（18.73 秒），另有 5 项人设 Vitest、TSC、定向 Ruff 通过。源码结果不代替发布包几何检查。
