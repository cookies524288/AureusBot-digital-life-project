---
name: Aureus Console (Solarized Light / Tango Dark)
description: 'Solarized Light / Tango Dark retro pixel-paper console design system for AureusBot.'
title: 'Aureus Console'
version: 1.0.0
colors:
  background: '#fdf6e3'
  surface: '#fef8ea'
  surface-container: '#f4eedb'
  surface-container-low: '#fef8ea'
  surface-container-high: '#f4eedb'
  console-frame: '#eee8d5'
  on-background: '#4a5f66'
  on-surface: '#4a5f66'
  on-surface-variant: '#54696f'
  text-primary: '#4a5f66'
  text-secondary: '#54696f'
  text-muted: '#54696f'
  border: '#d6cfb8'
  border-subtle: '#e2dac2'
  accent: '#b58900'
  neutral: '#eee8d5'
  surface-dim: '#eee8d5'
  outline: '#d6cfb8'
  primary: '#866400'
  primary-hover: '#6b5000'
  on-primary: '#fdf6e3'
  primary-container: '#f8f0d4'
  on-primary-container: '#4a5f66'
  primary-strong: '#b58900'
  on-primary-strong: '#002b36'
  secondary: '#f4eedb'
  secondary-container: '#eee8d5'
  error: '#b62927'
  on-error: '#ffffff'
  error-container: '#f9decd'
  success: '#5f6e00'
  success-container: '#efebc8'
  warning: '#b23d0e'
  warning-container: '#f7e2ca'
  info: '#3d6b62'
  info-container: '#e4ecda'
  background-dark: '#292e30'
  surface-dark: '#363c3f'
  surface-container-dark: '#41484b'
  console-frame-dark: '#1f2325'
  on-background-dark: '#eeeeec'
  on-surface-dark: '#eeeeec'
  on-surface-variant-dark: '#b9bdb6'
  text-primary-dark: '#eeeeec'
  text-secondary-dark: '#b9bdb6'
  text-muted-dark: '#b9bdb6'
  border-dark: '#4f5452'
  border-subtle-dark: '#41484b'
  accent-dark: '#edd400'
  neutral-dark: '#1f2325'
  surface-dim-dark: '#1f2325'
  outline-dark: '#4f5452'
  primary-dark: '#edd400'
  primary-hover-dark: '#fff09a'
  on-primary-dark: '#292e30'
  primary-container-dark: '#48421f'
  on-primary-container-dark: '#eeeeec'
  primary-strong-dark: '#edd400'
  on-primary-strong-dark: '#2e3436'
  secondary-dark: '#41484b'
  secondary-container-dark: '#1f2325'
  error-dark: '#f7a0a0'
  on-error-dark: '#292e30'
  error-container-dark: '#4d2828'
  success-dark: '#8ae234'
  success-container-dark: '#303f23'
  warning-dark: '#fcaf3e'
  warning-container-dark: '#493521'
  info-dark: '#8bd5c8'
  info-container-dark: '#293a37'
typography:
  display-title:
    fontFamily: Ark Pixel
    fontSize: clamp(28px, 3.1vw, 44px)
    fontWeight: '700'
    lineHeight: '1.25'
    letterSpacing: '0'
  readout:
    fontFamily: Ark Pixel
    fontSize: 30px
    fontWeight: '700'
    lineHeight: '1.3'
    letterSpacing: '0'
  headline-lg:
    fontFamily: Ark Pixel
    fontSize: 24px
    fontWeight: '600'
    lineHeight: '1.3'
    letterSpacing: '0'
  headline-md:
    fontFamily: Ark Pixel
    fontSize: 20px
    fontWeight: '600'
    lineHeight: '1.3'
    letterSpacing: '0'
  headline-sm:
    fontFamily: Ark Pixel
    fontSize: 16px
    fontWeight: '600'
    lineHeight: '1.3'
    letterSpacing: '0'
  body-base:
    fontFamily: Ark Pixel
    fontSize: 16px
    fontWeight: '400'
    lineHeight: '1.7'
    letterSpacing: '0'
  label:
    fontFamily: Ark Pixel
    fontSize: 14px
    fontWeight: '400'
    lineHeight: '1.4'
    letterSpacing: '0'
  caption:
    fontFamily: Ark Pixel
    fontSize: 13px
    fontWeight: '400'
    lineHeight: '1.55'
    letterSpacing: '0'
  meta:
    fontFamily: Ark Pixel
    fontSize: 12px
    fontWeight: '400'
    lineHeight: '1.4'
    letterSpacing: '0'
rounded:
  marker: 3px
  badge: 5px
  xs: 6px
  inset: 8px
  sm: 10px
  control: 11px
  group: 12px
  panel: 16px
  bubble: 20px
  full: 999px
spacing:
  unit: 2px
  xxs: 4px
  xs: 6px
  xs-plus: 8px
  sm: 10px
  md: 16px
  lg: 24px
  page-y: 28px
  page-x: clamp(20px, 2.5vw, 36px)
  section-gap: 24px
  card-gap: 14px
  card-pad: 16px
  stack-gap: 12px
  inline-gap: 10px
  row-pad-y: 10px
  row-pad-x: 12px
  label-col: 180px
---

# Design System: Aureus Console（Solarized Light / Tango Dark）

## 1. Visual Theme & Atmosphere

Aureus 控制台沿用 **Solarized Light / Tango Dark** 两套暖纸主题：浅色像一张铺在桌面上的 Solarized 暖色纸，纸面压着极低对比的经纬格纹，边缘用缝线收口，按钮有 2px 硬质底边和顶部高光，按下时「陷进纸里」；深色换成夜石板底、炭灰面板和硫磺金强调。它刻意避开常见 SaaS 的光滑玻璃与大面积渐变——没有漂浮的彩色光斑，没有圆润的塑料质感；取而代之的是 1px 米灰描边、4px 硬偏移投影、16×16 单色像素图标和点阵字体带来的工坊感、桌面感与可触摸感。强调色是克制的陈金，只出现在主操作、当前导航、焦点环和生命体征的关键读数上。

这次从 Stitch 导出的精修版没有替换色板或字体，而是重新组织了总览页的层级：把「调用详情」放到左列主位，把「状态摘要」移到右列，左右两列各自纵向堆叠；「生命节律与活力」「正在惦记的事」「常用页面」保留为全宽区块。页面密度仍为紧凑 / 舒适 / 宽松三档，间距、卡片内边距与行高随密度整体呼吸。整体气质安静、信息密集但不拥挤，像一台可以长期停留的私人仪器。

## 2. Color Palette & Roles

对比度约束（D289）：正文与徽章文字相对各自底色按 WCAG 计算 ≥ 4.5:1；浅色主题的 `--text-2` 虽然更浅，仍保持达标。

### Primary Foundation（底层表面）

| 名称 | 浅色 | 深色 | 角色 |
|:---|:---|:---|:---|
| **Solarized 暖白 Solarized Cream** | `#fdf6e3` | `#292e30` | 页面底色、主按钮文字反白 |
| **蛋壳暖白 Eggshell** | `#fef8ea` | `#363c3f` | 卡片、面板、输入框、通知卡表面 |
| **亚麻纸 Linen** | `#f4eedb` | `#41484b` | 次级表面、表头、轨道、悬停底 |
| **米灰缝线 Taupe Rule** | `#d6cfb8` | `#4f5452` | 1px 边框、分隔、硬偏移投影 |
| **桌面垫纸 Desk Mat** | `#eee8d5` | `#1f2325` | 壳层外框、登录页背景 |

### Accent & Interactive（强调与交互）

| 名称 | 浅色 | 深色 | 角色 |
|:---|:---|:---|:---|
| **陈金 Aged Gold** | `#866400` | `#edd400` | 主操作、链接、进度、焦点环、当前导航 |
| **深金 Deep Gold** | `#6b5000` | `#fff09a` | 主按钮悬停 |
| **金箔晕 Gold Wash** | `#f8f0d4` | `#48421f` | 选中底、导航当前项、accent 徽章底 |
| **日光金 Solar Gold** | `#b58900` | `#edd400` | 壳层强调、星盘、图表信号 |
| **墨青反白 Ink on Accent** | `#002b36` | `#2e3436` | 金底之上的反白文字 |
| **焦点柔环 Soft Ring** | `rgb(134 100 0 / 24%)` | `rgb(237 212 0 / 28%)` | 输入聚焦 3px 外环 |

### Typography & Text Hierarchy（文字层级）

| 名称 | 浅色 | 深色 | 角色 |
|:---|:---|:---|:---|
| **青灰墨 Teal Ink** | `#4a5f66` | `#eeeeec` | 正文、标题、表单值 |
| **淡青灰 Muted Slate** | `#54696f` | `#b9bdb6` | 副标题、说明、元信息、时间戳 |

### Functional States（功能状态）

| 名称 | 浅色（底 / 软底） | 深色（底 / 软底） | 用途 |
|:---|:---|:---|:---|
| **朱砂 Cinnabar** | `#b62927` / `#f9decd` | `#f7a0a0` / `#4d2828` | 危险、删除、错误、断连 |
| **橄榄 Olive** | `#5f6e00` / `#efebc8` | `#8ae234` / `#303f23` | 成功、在线、已保存 |
| **赤陶 Terracotta** | `#b23d0e` / `#f7e2ca` | `#fcaf3e` / `#493521` | 警告、未配置、待处理 |
| **松石青 Pine Teal** | `#3d6b62` / `#e4ecda` | `#8bd5c8` / `#293a37` | 信息、提示、回程连线 |

事件色：浅色 **事件蓝** `#268bd2`、**事件橙** `#cb4b16`、**事件绿** `#859900`；深色 `#6fb8e8`、`#fcaf3e`、`#b8d84a`。器官连线为黄铜 `#a77e2f`、松石青回程、紫藤 `#6c71c4` 中继；深色对应 `#d3b65e`、`#86b8a8`、`#ad9ac6`。

## 3. Typography Rules

默认字体是 **Ark Pixel**（12px 点阵像素体，OFL 授权，本地 `ark-pixel.woff2`）；正文、等宽、多行输入全部使用它，设置里可切换到系统混合。像素体不做灰度抗锯齿，只有系统字体模式才开启 `-webkit-font-smoothing: antialiased`。

字号保留 12 / 14 / 16 / 20 / 24 五档核心档位，另有页面大标题与仪表读数：

| 档位 | 字号 | 字重 | 行高 | 用途 |
|:---|:---|:---|:---|:---|
| 页面大标题 | `clamp(28px, 3.1vw, 44px)` | 700 | 1.25 | 总览生命体征读数、关键状态数字 |
| 仪表读数 Readout | 30px | 700 | 1.3 | 监控卡片、能量读数 |
| H1 | 24px | 600–700 | 1.3 | 页头标题 |
| H2 | 20px | 600 | 1.3 | 区块/弹窗标题 |
| H3 | 16px | 600 | 1.3 | 卡片标题、小节标题 |
| 正文 Body | 16px | 400 | 1.7 | 页面正文、聊天、记录内容 |
| 标签 Label | 14px | 400–600 | 1.4–1.5 | 表单标签、按钮、导航项 |
| 说明 Caption | 13px | 400 | 1.55 | 列表摘要、次级说明 |
| 元信息 Meta | 12px | 400 | 1.4 | 时间戳、计数、徽章、键名 |

字距：品牌字标 `0.3px`；导航分组与英文小标签 `0.5px`；元信息/器官代码 `0.05–0.08em`；正文与标题保持 0。价格、耗时、页码、计数统一 `font-variant-numeric: tabular-nums`。长文本行高 1.6–1.7。

### Spacing Principles

间距以 **2px** 为最小节奏，常用 4 / 6 / 8 / 10 / 16 / 24px 六档。页面级几何：页边距纵向 28px、横向 `clamp(20px, 2.5vw, 36px)`；页头下留 20px、区块之间 24px；卡片内边距 16px、卡片间距 14px、纵向堆叠 12px、横向行内 10px；行内边距 10×12px；表单标签列 180px。紧凑 / 宽松密度只改这套布局变量；窄屏（≤820px）页边距降到 18px / 16px。

## 4. Component Stylings

### Buttons

统一类 `.ui-btn`：高 36px（触屏 44px），内边距 `.45rem .9rem`，圆角 **11px**，1px 边框，14px 显示字体。立体感来自 `0 2px 0 <edge>` 硬底边 + `inset 0 1px 0 <highlight>` 顶部内高光；悬停底边加厚到 3px 并上浮 1px，按下下压 1px 并换成 `inset 0 2px 3px` 内阴影。变体：**primary** 陈金底 + 暖纸反白字；**danger** 朱砂软底 + 朱砂字，悬停实底反白；**ghost** 透明底，悬停浅表面与缝线边框；**sm** 12px 字号；**iconOnly** 最小 36×36 方形。

### Cards & Containers

- **Card**：`--surface` 底、1px 米灰描边、16px 圆角，投影为顶部 1px 内高光 + `0 1px 2px` 与 `0 6px 18px` 两层柔和暖灰阴影。
- **Panel**：与 Card 同形，投影改为 `inset 0 1px 2px` 内凹，用于工具与数据面板。
- **Section**：透明底、无边框、无投影，只负责分组。
- **Divider**：1px 实线；`variant="stitch"` 改为虚线缝线。
- **页头缝线**：`PageHeader` 底部用 2px 金色短划线 + 渐隐 1px 实线收尾。
- 可交互卡片悬停上浮 2px；触屏或不支持 hover 时不触发。

### Navigation

桌面端 56px 图标轨道，悬停/聚焦展开到 224px，背景模糊遮罩，右缘渐变模糊；当前项金箔晕底 + 左侧 3px 金标 + 600 字重。移动端（≤820px）底部横向标签条，44px 触控高度，仅当前项显示文字。滚动条 12px 圆头，滑块用 `--text-2`。

### Inputs & Forms

输入框、下拉框、多行框、文件选择：36px 最小高度（触屏 44px）、11px 圆角、1px 米灰边框、`--surface` 底、`inset 0 1px 2px` 内阴影；悬停 `--surface-2`；聚焦边框转陈金并加 3px 柔金环；错误边框转朱砂。`FormRow` 180px 标签列，≤820px 折叠。开关 42×24 胶囊轨道 + 18px 圆钮，选中金底纸色钮。

### Icon System

- 图标统一为 16×16 整数网格、`shape-rendering="crispEdges"`、单色 `currentColor`；应用内按 16px 渲染，设计画廊按 32px 渲染。
- 当前注册表共 **44 个**图标：原有 43 个 + 新增 `restart`。路径表与名称表在 `src/ui/icons/registry.ts`，外壳通过 `Icon` / `ShellIcon` 使用。
- 本次按 Stitch 导出更新了 `people`、`learning`、`key`、`refresh` 的像素路径；新增 `restart`，外壳重启按钮改用 `restart`，不再复用 `refresh`。
- 品牌标记（`BrandMark` 的 base64 PNG）和 favicon（`aureus.ico`）与导出资源字节一致，未改动；登录页 `LoginMark` 保持原样。
- 图标扩展继续走既有注册表和主题包覆写契约，不新建独立图标文件或“魔法素材”。

### Feedback, Overlays & Motion

- **Dialog**：480px 宽（92vw 上限）、16px 圆角、16px 内边距、深色双层浮层投影；入场 240ms 淡入 + 7px 上移 + 0.985 缩放，退场 140ms 加速曲线。
- **Drawer**：520px 宽、贴右侧、16px 圆角、全高；从右滑入 12px。
- **Toast**：右下角，宽 `min(92vw, 420px)`；普通提示 8 秒自动消失，错误/断连持久驻留。
- **Motion**：fast 120ms / base 200ms / slow 260ms / route 400ms / dialog 240ms；主缓动 `cubic-bezier(0.2, 0, 0, 1)`，退场 `cubic-bezier(0.3, 0, 0.8, 0.15)`；减少动态效果时关闭位移、模糊和循环动画。
- **精修 details 展开**：总览内的 `details:not(.ov-about)` 使用 `interpolate-size: allow-keywords` 与 `::details-content` 的 `block-size` / `opacity` / `content-visibility` 过渡，时长取 `--motion-control-time`；`[open]` 时 `block-size:auto; opacity:1`；`prefers-reduced-motion` 下关闭。

### Domain-Specific Components

- **聊天气泡**：用户金底暖纸反白字，助手亚麻纸底；圆角 20px，靠近头像一角 8px；最大宽度 78%（640px 上限）。
- **总览星盘与器官磁贴**：160px 像素星盘 SVG，金色星体带高光/暗边/暂停三套色；卡片使用 `organ-tile.png` 九宫格贴图（切片 `7 7 11`，`image-rendering: pixelated`），连线分调用（黄铜实线）、回程（松石青实线）、中继（紫藤虚线）。
- **时间线**：左侧 2px 竖轨 + 10px 圆环节点，当前上下文节点填充金色；上下文边界金色虚线。
- **监控卡**：亚麻纸标题条 + 30px 读数 + 8px 金色渐变计量条。

## 5. Layout Principles

### Refined Overview Layout（本次 Stitch 精修）

总览页不再使用单层 dense grid，而是：

- `.ov-cols` 固定两列：`minmax(0, 1.55fr) minmax(0, 1fr)`，列间距 `--layout-header-gap`（20px）。
- **左列**（`.ov-col`）：运行状态 → 调用详情 → 最近动态；三项纵向堆叠，间距 20px。
- **右列**（`.ov-col`）：精力 → 状态摘要 → 聊天界面 → 后台子代理；纵向堆叠，间距 20px。
- **全宽区块**：生命节律与活力 → 正在惦记的事 → 常用页面链接，位于 `.ov-cols` 之后。
- ≤640px 时 `.ov-cols` 收为单列，列/卡片间距降到 `--layout-card-gap`（14px）。
- 该结构直接写在现有 `overview.tsx` 与 `overview.css`，复用现有 `OverviewTile` 与 `.ov-slot` 材质，没有新增组件或独立样式包。

### Grid & Structure

- 壳层「左侧 56px 轨道 + 右侧主区」；主区是带 8–12px 外边距的独立纸卡：`--bg` 底、1px 缝线、16px 圆角、卡片投影，表面叠加 12px 交叉 + 6px 经纬的低对比纸纹。
- 版心三档：standard 1280px、wide 1400px、full 不限；时间线、插件页收敛到 1120px。
- 常见双栏：设置 220px 侧栏 + 主区；模型库 200–240px + 主区；学习 `minmax(13rem,.82fr)` + `3fr`；收件箱 `clamp(15rem,25%,19rem)` + 主区；记忆图谱 2fr / 1fr。
- 自适应网格 `repeat(auto-fit, minmax(min(100%, <最小条目宽>), 1fr))`，默认最小 16em；显式 1–4 列在 ≤820px 收为单列。
- 层级：sticky 1、局部浮层 2、tooltip 8、下拉 10、遮罩 25、导航 30、抽屉 100、弹窗 200、Toast 900。

### Whitespace Strategy

页面 28px、区块 24px、卡片内 16px、行 10×12px；信息密集列表用 1px 分隔线与 10px 行距；卡片之间 14px。三档密度整体缩放这套变量。长文本容器限制在 640–1120px，正文行高 1.6–1.7。

### Responsive Behavior & Touch

≤1100px 模型库/图谱折叠为单栏；≤820px 设置侧栏、学习工作台、收件箱三栏收为单列，导航变底部标签条，网格/表单行收单列，页边距 18/16px，按钮/输入最小 44px；≤640px 进一步收紧内边距、弹窗与抽屉贴边。粗指针设备即使宽屏也启用 44px 热区；固定底部元素考虑 `env(safe-area-inset-*)`。

## 6. Design System Notes for Stitch Generation

### Language to Use

描述界面时使用：**Solarized Light / Tango Dark、暖纸底、低对比纸纹、缝线分隔、立体按压按钮、16×16 像素图标、陈金强调、硬边偏移投影、凹槽面板、仪器读数、安静的控制台**。避免：玻璃拟态、霓虹渐变、大圆角塑料卡片、彩色光斑、无边框悬浮块。

### Color References

浅色：Solarized 暖白 `#fdf6e3`、蛋壳暖白 `#fef8ea`、亚麻纸 `#f4eedb`、米灰缝线 `#d6cfb8`、青灰墨 `#4a5f66`、淡青灰 `#54696f`、陈金 `#866400`、金箔晕 `#f8f0d4`、朱砂 `#b62927`、橄榄 `#5f6e00`、赤陶 `#b23d0e`、松石青 `#3d6b62`。
深色：夜石板 `#292e30`、炭灰面板 `#363c3f`、石墨面 `#41484b`、铁灰缝线 `#4f5452`、月光白 `#eeeeec`、雾灰 `#b9bdb6`、硫磺金 `#edd400`、暗金箔 `#48421f`、淡珊瑚 `#f7a0a0`、酸橙绿 `#8ae234`、琥珀橙 `#fcaf3e`、海沫青 `#8bd5c8`。

### Component Prompts

1. 「做一个 Solarized Light 暖纸控制台总览页：暖宣纸底、顶部缝线页头、左侧 56px 图标轨道；主体是两列：左列运行状态、调用详情、最近动态，右列精力、状态摘要、聊天界面、后台子代理；下方全宽放生命节律、正在惦记的事和常用页面；卡片用 1px 米灰描边、16px 圆角和硬偏移投影；中央金色像素星盘、30px 读数、金色分段计量条。」
2. 「设计一个 Solarized Light 像素风聊天页：顶部缝线页头，中部消息流，用户气泡陈金实底、暖纸反白字、20px 圆角，助手气泡亚麻纸底；日期用两段虚线缝线夹住 12px 灰字；输入区纸面凹槽，聚焦金边与柔和金光。」
3. 「画一个 Tango Dark 深色主题的长期记忆页：夜石板底、炭灰面板、铁灰 1px 描边；左栏 220px 记忆导航，右栏节点图；节点蛋壳色圆点、2px 墨色描边，选中时暗金箔底 + 金色描边；下方列表 1px 分隔线、12px 雾灰元信息、金色当前项。」

### Incremental Iteration

- 先定主题与密度，再排页面骨架；间距只用 4/6/8/10/16/24 这一套。
- 1px 米灰/铁灰描边；投影优先 2px/4px 硬偏移，柔和阴影只用于卡片与浮层。
- 金色稀缺：主操作、当前项、焦点、生命信号各一次即可。
- 图标只画 16×16 整数网格，显示 16 或 32px；像素图不开抗锯齿。
- 深色主题单独调，不靠反色。
- 总览页的两列结构直接改现有 `overview.tsx` / `overview.css`，复用 `.ov-slot` 材质，不为单页新建组件或样式包。

## 7. Source & Sync Notes

- Stitch 项目：`6355547546924724625`（标题 **AureusBot**），设计系统资产：`assets/canvas_node_node_assets_094fca1253d245538636a947c89cceac`。
- 当前 DESIGN.md 以应用现有实现为准：`src/ui/tokens.css`、`src/ui/surfaces.css`、`src/ui/ui.css`、`src/styles.css`、`src/routes/overview.tsx` / `overview.css`、`src/ui/icons/registry.ts`。
- 精修总览布局来自用户导出的 `stitch_aureusbot.zip` → `code.html`：两列 `.ov-cols` / `.ov-col`，左列运行状态/调用详情/最近动态，右列精力/状态摘要/聊天界面/后台子代理，全宽生命节律/正在惦记的事/常用页面；总览内 `details` 使用 scoped `::details-content` 过渡。
- 图标按导出同步：`people`、`learning`、`key`、`refresh` 路径更新，新增 `restart`；品牌图与 favicon 与导出字节一致，未改。
- 云端 Design System 已改为暖纸色板，但旧的 spacing/radius/surface 规则仍是自动迁移的 8px / 2–12px / soft shadow；当前应用实际使用 2px / 16px / 硬偏移，本文件以应用为准。
- 当前 MCP 对 V2 canvas 设计系统只暴露 V1 update/upload 接口：`update_design_system` 返回 invalid argument，上传的 DESIGN.md 只生成了未注册的设计系统实例；云端仍保留旧文档。需要在 Stitch UI 中手动替换云端 DESIGN.md，或改用 V2 `file_save` / `canvas_add`。
- 本次没有新建主题包、独立组件或“魔法素材”；总览两列和 details 过渡都写在现有 `overview.tsx` / `overview.css`。
- 落地后的浅色/深色总览截图：`.stitch/refined-overview-light.png`、`.stitch/refined-overview-dark.png`。
