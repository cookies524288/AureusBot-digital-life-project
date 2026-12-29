# 学习工作台迁移参考

Aureus 的学习页位于[主控制台](../aureus-console/src/routes/learning/index.tsx)的 `/learning`，可切换「文本学习」「表情包」「表达方式」和「黑话」。旧静态入口 `/learning-workbench/` 及其脚本和样式在登录前后均返回 404。

本目录保留基于 MaiBot 仪表盘改写的源码，供开发者核对上游来源、比对迁移前后的功能和运行浏览器回归测试。

## 上游来源

- MaiBot 仪表盘 1.9.9，固定上游提交 `062d45cf8bd4272ac57d7ec03fcf405e5a458211`，使用 [GNU AGPL-3.0-only](LICENSE)。[逐文件清单](upstream-files.json)记录原始路径与 SHA-256 摘要。
- [上游依赖声明](upstream-package.json)和[上游锁文件](upstream-package-lock.json)保留完整的依赖来源。该目录的适配版本使用精简后的 [package.json](package.json) 和 [package-lock.json](package-lock.json)。代码修改与第三方归属参见[仓库声明](../../THIRD_PARTY.md)。
- 历史发行包中的工作台代码块摘要为 `6337b1ad95901d1c7f980c337e951d8315a21f61b87d7783ffce60aad836001f`。该包没有源码映射。适配版本从固定的 TSX 源码构建，历史摘要只用于识别来源。
- 旧工作台使用的 Ark Pixel、Departure Mono 和 Jersey 20 字体遵循 SIL OFL 1.1。此目录不再分发这些字体。当前控制台自带的 Ark Pixel 字体另附[许可文件](../../aureus/web/static/ark-pixel-OFL.txt)。

## 适配内容

[旧版入口](src/main.tsx)、[宿主样式](src/host.css)和 [Vite 配置](vite.config.ts)保留内存路由、中文资源、Shadow DOM 挂载及主题适配。旧工作台的 [HTTP 客户端](src/lib/http/instances.ts)只连接同源服务。[批量黑话分类](src/lib/jargon-api.ts)将条目标识 `ids` 和分类结果 `is_jargon` 放在 JSON 请求体中。[图标组件](src/components/ui/streamline-icon.tsx)只解析本地登记的资源。

表达、黑话、表情和向量相关的组件与钩子可用于核对搜索、翻页、分类、审核和缩略图刷新。当前界面和可用 API 以[学习页源码](../aureus-console/src/routes/learning/index.tsx)和[接口手册](../../docs/handbook/http.md)为准。

## 隔离核验

常规控制台构建无需编译旧工作台，发行包也不包含旧工作台的构建产物。

如需复核旧工作台，请在独立副本中进入本目录，执行 `npm ci --ignore-scripts`，通过本地缓存或网络按锁文件安装依赖。随后运行 `npm run build`。该命令会运行 TypeScript 与 Vite，并**清空再生成** `aureus/web/static/learning-workbench/`。

在仓库根目录运行 `uv run --no-sync python -m pytest -q tests/web/test_learning_assets.py`，核对正式入口和旧资源的访问边界。[组件对照测试](../../tests/web/test_workbench_consistency.py)通过临时 Vite 入口加载参考组件，使用隔离的浏览器环境，不改写正式控制台。
