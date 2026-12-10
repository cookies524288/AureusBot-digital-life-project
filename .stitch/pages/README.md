# 控制台全页面快照与 Stitch 上传记录

## 范围

除已单独精修的 `/overview` 外，本次把控制台其余 24 个主路由全部渲染为自包含 HTML，并上传到同一个 Stitch 项目：

- 项目：https://stitch.withgoogle.com/projects/771746680713710818
- 设计系统：`assets/094fca1253d245538636a947c89cceac`（Solarized Light / Tango Dark）
- 屏幕 ID 清单：`.stitch/pages/screens.json`
- 总览拼图：`.stitch/pages/contact-sheet-all.png`

路由清单：

`/auth`、`/timeline`、`/chat`、`/people`、`/memory`、`/memory/profiles`、`/memory/images`、`/memory/text`、`/memory/graph`、`/memory/transfer`、`/memory/flow`、`/memory/operations`、`/memory/inspection`、`/monitor`、`/monitor/logs`、`/inbox`、`/config`、`/persona`、`/keys`、`/prompts`、`/models`、`/organs`、`/learning`、`/plugins`

## 渲染方式

- 后端：`python -m aureus --home E:/Temp/aureus-pages-20261210 chat --fake`，端口 `18792`
- 数据：假器官 + 临时数据根，不连接真实模型，不读写 `aureus_home/`
- 登录：临时实例默认密码首次登录后改为测试密码；登录脚本只在该临时实例上执行
- 快照：Puppeteer 1440×1600 视口，等待 3.5 秒，内联 CSS、字体、图标与九宫格贴图
- 上传：`upload-to-stitch` 脚本逐页上传，屏幕标题即路由路径

## 已知边界

- 快照是各路由的**默认状态**；弹窗、抽屉、标签页切换、空/错/加载等局部状态没有单独成屏。
- 临时实例没有真实聊天与长期记忆数据，`/timeline`、`/chat`、`/people`、`/memory`、`/inbox` 等页面会显示空状态或少量假数据；布局与设计系统仍是完整的。
- `/overview` 没有重复上传，项目里保留的是之前那版精修屏。
- Stitch 自动生成的 M3 主题清单里 `background` 为冷白 `#f1fbff`，但所有快照页面实际使用暖纸 token（`--bg: #fdf6e3`）；后续新建屏幕时建议在提示词中显式写 `warm rice paper #fdf6e3`。
