# 嵌入器官抽屉实屏对照

2026-11-30，来自主工作区合成测试 `test_console_embedding_editor_appearance.py`。不含正式数据、不调用模型。两种器官、两种尺寸分别比较亮暗主题，原版为 `/legacy#organs`，新版为真实新壳 `/organs`。普通抽屉、嵌入抽屉、图板及操作三文件联合 24 passed（81.31 秒）。

| 器官 | 尺寸与主题 | 原版 | 新版 | 位置/样式测量 |
|---|---|---|---|---|
| 文字嵌入 | 390×844 亮 | [原](text_embedding/original-light-390.png) | [新](text_embedding/candidate-light-390.png) | [JSON](text_embedding/geometry-light-390.json) |
| 文字嵌入 | 390×844 暗 | [原](text_embedding/original-dark-390.png) | [新](text_embedding/candidate-dark-390.png) | [JSON](text_embedding/geometry-dark-390.json) |
| 文字嵌入 | 1280×800 亮 | [原](text_embedding/original-light-1280.png) | [新](text_embedding/candidate-light-1280.png) | [JSON](text_embedding/geometry-light-1280.json) |
| 文字嵌入 | 1280×800 暗 | [原](text_embedding/original-dark-1280.png) | [新](text_embedding/candidate-dark-1280.png) | [JSON](text_embedding/geometry-dark-1280.json) |
| 图片嵌入 | 390×844 亮 | [原](image_embedding/original-light-390.png) | [新](image_embedding/candidate-light-390.png) | [JSON](image_embedding/geometry-light-390.json) |
| 图片嵌入 | 390×844 暗 | [原](image_embedding/original-dark-390.png) | [新](image_embedding/candidate-dark-390.png) | [JSON](image_embedding/geometry-dark-390.json) |
| 图片嵌入 | 1280×800 亮 | [原](image_embedding/original-light-1280.png) | [新](image_embedding/candidate-light-1280.png) | [JSON](image_embedding/geometry-light-1280.json) |
| 图片嵌入 | 1280×800 暗 | [原](image_embedding/original-dark-1280.png) | [新](image_embedding/candidate-dark-1280.png) | [JSON](image_embedding/geometry-dark-1280.json) |

JSON 比较抽屉、标题、统计、控件和进度格的实际位置、颜色、0.53 秒缓动及首焦/关闭回焦；减少动态另有行为断言。图片统计使用合成的 7/20，十二格中填四格。新壳空绑定时“清空模型”禁用、QQ 设置链接指向当前实际分组；这两个语义差异保留。

只验收抽屉与已列操作；截图中的背后流程图文字、工具列表和完整提示词预览不在本次结论内，不据此宣称整页或全站完成。
