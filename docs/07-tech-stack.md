# 07 · 技术选型

AureusBot 面向一台长期运行的个人电脑。SQLite 把数据留在本地，模型网关负责切换服务商，控制台和离线测试便于追踪一次行动的来龙去脉。各组件的版本约束见 [pyproject.toml](../pyproject.toml)、[uv.lock](../uv.lock) 和[控制台清单](../frontend/aureus-console/package.json)为准。

| 层次 | 当前实现 | 选择依据与代价 |
| --- | --- | --- |
| 后端 | Python 3.12+、asyncio、uv | 模型、媒体和数据工具可以共用 Python。耗时的同步计算要移出事件循环，同时管理线程、队列和任务取消 |
| 存储 | SQLite、FTS5、Alembic、SQLAlchemy | 本地全文检索，备份和迁移方便。写事务逐个执行，频繁写入时要测量持锁和排队时间 |
| 检索 | jieba、拼音处理、稀疏检索、可选向量与重排 | 关键词命中便于回查，语义检索能关联不同措辞。更换向量模型前要检查新旧向量的兼容性，估算重建索引的费用 |
| 模型 | LiteLLM、HTTPX、tiktoken、角色路由 | 对接多个协议并估算上下文。服务商在流式事件、用量、图像和工具调用方面存在差别 |
| 图像与文件 | Pillow、附件原件与派生图分开保存 | 控制尺寸、字节和输入预算。缩略图及 GIF 采样可能损失文字或动作细节 |
| 服务与消息 | FastAPI、Uvicorn、WebSocket、OneBot v11 | HTTP 负责读写，WebSocket 推送实时通知。断线重连后要重新核对会话、账号和目标 |
| 控制台 | React 19、TypeScript、Vite、TanStack Router 与 Query | 按路由加载页面，复用组件和操作反馈。访问权限或资源标识变化时，要同步更新查询缓存 |
| 桌面 | C# 启动器、.NET Framework、WebView2 | 复用控制台页面及本机服务。Windows 桌面仍依赖宿主运行时 |
| 配置与凭据 | TOML、tomlkit、参数模型、Argon2、cryptography | 配置可审阅，口令校验与 API 密钥保管分开。需同时保护主密钥与密钥库 |
| 验证 | Ruff、Pyright、import-linter、pytest、Vitest、浏览器用例 | 检查格式、类型、依赖边界、行为和页面布局。平台登录与投递另做实机测试 |

## 为什么要区分三个交付物

1. **源码检出**保留测试、工具、控制台源文件、生成资源和锁文件，适合开发与复核。
2. **Python wheel**包含运行包、迁移及必要的静态资源。发布构建会核对当前提交和配套源码。开发工具与可选实验依赖有独立的安装范围。
3. **Windows x64 独立包**另带解释器、运行依赖和专用启动器，使用现有 WebView2。SnowLuma 需单独获取。

依赖来源、移植代码和许可材料见[第三方清单](../THIRD_PARTY.md)。安装与复核方法见[开发指南](11-dev-guide.md)与[打包说明](windows-distribution.md)。
