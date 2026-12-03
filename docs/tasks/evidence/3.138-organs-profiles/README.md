# 器官板与画像表单实屏对照

以下文件来自同一份工作区源码的 Chromium 定向联验（74 过、1 项因 Windows 符号链接权限跳过）。页面只加载临时合成数据。`original` / `legacy` 表示保留的原页面，`candidate` / `console` 表示 React 新壳。

| 项目 | 390×844 | 1280×800 |
|---|---|---|
| 器官板亮色 | [旧](organs-original-light-390x844.png) / [新](organs-candidate-light-390x844.png) | [旧](organs-original-light-1280x800.png) / [新](organs-candidate-light-1280x800.png) |
| 器官板暗色 | [旧](organs-original-dark-390x844.png) / [新](organs-candidate-dark-390x844.png) | [旧](organs-original-dark-1280x800.png) / [新](organs-candidate-dark-1280x800.png) |
| 表单亮色 | 别名：[旧](profiles-legacy-alias-light-390x844.png) / [新](profiles-console-alias-light-390x844.png) | 检修：[旧](profiles-legacy-maintenance-light-1280x800.png) / [新](profiles-console-maintenance-light-1280x800.png) |
| 表单暗色 | 别名：[旧](profiles-legacy-alias-dark-390x844.png) / [新](profiles-console-alias-dark-390x844.png) | 检修：[旧](profiles-legacy-maintenance-dark-1280x800.png) / [新](profiles-console-maintenance-dark-1280x800.png) |

检修预览是后续整合后的单独一组 Chromium 专项（7 过）。预览只登记待确认计划，不改变生效画像。标题、旧/新画像文字、正文与按钮矩形及颜色逐项相等：

| 主题 | 390×844 | 1280×800 |
|---|---|---|
| 亮色 | [旧](profiles-legacy-preview-light-390x844.png) / [新](profiles-console-preview-light-390x844.png) | [旧](profiles-legacy-preview-light-1280x800.png) / [新](profiles-console-preview-light-1280x800.png) |
| 暗色 | [旧](profiles-legacy-preview-dark-390x844.png) / [新](profiles-console-preview-dark-390x844.png) | [旧](profiles-legacy-preview-dark-1280x800.png) / [新](profiles-console-preview-dark-1280x800.png) |

两份 `organs-*.json` 保存舞台及 13 个节点的位置和尺寸。四份 `profiles-*.json` 均包含别名和检修两个表单的新旧测量（含按钮、输入框、颜色和焦点）。截图用于查看外观，不代替动效、交互和送达回执的行为测试；器官配置弹窗不在这一组验收内。
