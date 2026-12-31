# Windows x64 独立包

公开测试版标识为 `v0.0.2alpha`。Python 安装元数据和插件兼容性判断使用 `0.0.2`。内置插件的最低兼容版本仍为 `0.0.1`。报告问题时请同时注明发行包名称和文件摘要。

## 首次试用

请选择 Windows x64 发行 ZIP，完整解压到新的可写目录。路径尽量简短，并为数据、索引和更新预留空间。发行包自带 Python 和运行依赖，桌面还需要 Windows .NET Framework 和 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。GitHub 自动生成的源码 ZIP 需另行安装运行环境。

音视频片段采样使用 FFmpeg，PDF 文本提取使用 Poppler 的 `pdftotext`。两项外部工具均未随包提供。需要这些能力时请单独安装，并确保启动器可在 `PATH` 找到它们。

首次试用时先关闭外部通道。双击 `Aureus.exe`，若还没配置模型，在提示框中选择试运行。也可在 PowerShell 中运行 `.\Aureus.exe --fake`。模拟模式只替换模型，已接通的 QQ 仍会真实收发消息。

启动器只在空数据目录中写入示例身份，已有的人设保持原样。先在本机检查身份和绑定账号。完成[模型配置](15-model-management.md)后，从托盘退出再重新打开。

数据目录依次由 `AUREUS_HOME`、启动器旁的 `aureus-home.txt` 和同级 `aureus_home/` 决定。使用随包命令行时显式指定同一目录，例如 `.\runtime\python.exe -m aureus --home ./aureus_home usage`。更新前停机备份，将新包解压到其他位置，再指向已确认的目录。[切换目录](default-home-cutover.md)

## 发布构建

请在独立检出的 Windows x64 工作目录中构建。先确认 Git 工作树干净、HEAD 指向候选提交、控制台资源与源码一致，并为临时文件预留足够空间。

构建需要 Windows PowerShell、.NET Framework x64 编译器和 uv 托管的 CPython 3.13。普通系统 Python 可用于开发。打包时，脚本会解析 uv 的目录联接，核对实际解释器目录中的完整版本号和平台。以下命令按离线模式运行，请提前备好该解释器、与锁文件匹配的 Windows 依赖和完整的构建缓存。

```powershell
uv sync --locked --offline --managed-python --python 3.13 --all-extras
uv run --offline --no-sync python scripts/release_source.py
uv run --offline --no-sync python scripts/build_windows.py dist/Aureus-win-x64.zip
Get-FileHash ./dist/Aureus-win-x64.zip -Algorithm SHA256
```

每次构建都要指定新的输出文件名，脚本会拒绝覆盖已有文件。构建器从当前提交生成配套源码与 wheel，再从通过核验的包内源码取得启动器源码、配置示例、控制台资源、依赖锁和公开资料。候选提交有变化时，重新构建并核对配套源码。

解释器许可位于 `runtime/LICENSE.txt`，WebView2 加载器声明位于 `scripts/webview2/`，依赖许可位于 `runtime/Lib/site-packages/`。发行包附带公开文档。查看源码链接和运行完整测试时，请检出对应的仓库版本。用户数据和 SnowLuma 均不随包分发。QQ 支持范围见[接入指南](13-references-and-migration.md)。

## 验收范围

构建器将候选包解压到另一个含中文的路径，再用随包解释器运行[自动核验](../scripts/verify_windows.py)。核验脚本检查 Host、工作进程和依赖的导入位置，确认 Python 的搜索路径限于随包环境。随后加载示例身份，初始化并迁移空数据库，核对控制台资源摘要，在内存中测试 HTTP 接口。整个过程不打开桌面，也不访问真实外部服务。

桌面实机验收仍待完成。请在没有系统 Python、uv 和 Node 的全新 Windows x64 环境中检查首次启动、WebView2 缺失时的提示、试用消息、插件入口、配套源码下载、托盘退出和目录迁移。再次打开后，检查身份和设置是否保留。

在验收记录中注明系统、运行时版本、包摘要和未验证项。SnowLuma 还需单独实测登录、断线重连和消息投递。
