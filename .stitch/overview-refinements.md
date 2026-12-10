# 总览页 Stitch 精修记录

## 来源与产物

- 源页面：`frontend/aureus-console/src/routes/overview.tsx`、`overview.css`、`overview-tile.css`、`overview-motion.tsx`
- 设计系统：`.stitch/DESIGN.md`（Solarized Light / Tango Dark）
- 静态快照：`.stitch/overview.html`（1440×1600，合成数据，已内联字体、图标与贴图）
- 原始预览：`.stitch/overview-preview.png`
- Stitch 精修稿：`.stitch/stitch-applied.html`、`.stitch/stitch-applied-decoded.png`
- Stitch 项目：https://stitch.withgoogle.com/projects/771746680713710818
- 设计系统资产：`assets/094fca1253d245538636a947c89cceac`
- 精修屏：`projects/771746680713710818/screens/2723606a3d7245afa666297ff5b7742f`（画布实例 `9387780331923857658`）

## 精修方向

1. **视觉层级**：让「运行状态 + 正在想」成为首屏最强读数；区块标题保持金色小标签；元信息、模型名与耗时退到次级灰。
2. **留白**：卡片内边距统一 16px、卡片间距 14px、区块间距 24px；状态卡与调用详情卡之间增加呼吸感，右列不再贴顶。
3. **对齐**：左右两列的卡片边缘、标题基线、数值基线对齐；右列能量、调用详情、聊天界面的顶部与左列状态、状态摘要、最近动态形成更稳定的节奏。
4. **表面与描边**：保持 1px 米灰描边、16px 面板圆角、顶部 1px 内高光和低扩散纸面投影；去掉多余的重阴影与玻璃感，金色只用于关键读数与当前状态。

## 保留项

- 左侧 56px 图标导航轨道与品牌标记
- 缝线页头与「关于」入口
- 两列卡片网格、生命节律与活力全宽面板、正在惦记的事、后台子代理、常用页面链接
- Solarized Light 暖纸色板（`#fdf6e3` / `#fef8ea` / `#f4eedb`）、陈金 `#866400`、青灰墨 `#4a5f66`
- Ark Pixel 点阵字体、16×16 像素图标、2px/4px 硬偏移投影语言

## 已知取舍

- 「调用详情」仍保留内部滚动（`max-height: min(42dvh, 360px)`），避免长流程把整列撑高；Stitch 截图中只显示首屏部分。
- Stitch 自动生成的 M3 主题清单里 `background` 显示为冷白 `#f1fbff`，但精修屏实际仍使用源快照的暖纸 token（`--bg: #fdf6e3`）。后续若在 Stitch 里新建屏幕，建议在提示词中显式写「warm rice paper #fdf6e3」或使用 named colors `warm-rice-paper` / `eggshell` / `aged-gold`。
- 本次 `generate_variants` 与 `edit_screens` 的 MCP 调用在客户端超时；精修屏由 `apply_design_system` 的 polish 代理生成，内容与结构均已核对。
