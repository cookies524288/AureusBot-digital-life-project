# 13 · 参考项目、数据迁移与 QQ 接入

AureusBot 可以独立运行。已有 MaiBot 数据的用户可以按需迁移历史资料。导入历史后仍需在平台上单独登录并授权。只想连接 QQ 的读者可跳到「首次接入 QQ」。

## 实现参考

| 来源 | 涉及的设计 | 如何核对 |
| --- | --- | --- |
| [MaiBot](https://github.com/Mai-with-u/MaiBot) | 表达学习、黑话、回复分段、视觉输入和记忆写回 | 逐文件注明上游版本、许可和修改。不同版本、前端与后端的许可记录分开查阅 |
| A_Memorix | 事实合并、段落、稀疏检索、图关联、图片和经历检索 | 本地实现维护自己的存储和索引，沿用上游的部分算法和可复现测试 |
| OpenClaw、VCPToolBox | 主动行动与工具组织 | 仅供设计参考，运行时无需安装 |
| Hermes Agent | 技能目录与后续演化方向 | 本版可列出本地技能说明书，自动编写技能仍在规划中 |
| digital-life-core | 状态调节与情绪表达 | 设计参考。现行变量和计算见[调节模型](17-neuroscience-optimization.md) |

来源、具体许可和保留声明以[第三方清单](../THIRD_PARTY.md)及各文件头为准。对应测试基准包括[长期记忆](../tests/memory/sources/memory.md)、[即时媒体](../tests/memory/sources/media.md)、[图片记忆](../tests/memory/sources/images.md)和[视觉请求](../tests/memory/sources/vision.md)。换用其他上游版本，或发现来源含本地补丁时，请重新比对文件。

## 从 MaiBot 迁移

原始消息、图片、人物关系和表达样例可能包含其他参与者的信息。迁移前，向参与者说明用途、保存范围和退出方式，只处理已获授权的资料。保留源文件，另建目录暂存迁移结果。禁止向仓库提交真实迁移包或预览输出。

[迁移命令](../aureus/cli/maibot_command.py)先检查来源，将数据写入暂存库，核对无误后再按类别发布。先查看当前版本的帮助，禁止直接操作运行中的主库。

```powershell
uv run aureus migrate-maibot --help
uv run aureus migrate-maibot inspect --help
uv run aureus migrate-maibot preview --help
uv run aureus migrate-maibot publish-memory --help
```

| 步骤 | 目的 | 应核对的内容 |
| --- | --- | --- |
| `inspect`、`export` | 只读盘点 SQLite 结构，按来源生成私有备份包 | 数据库类型、表、条数与稳定的逻辑实例名。移动源文件后应沿用相同来源标识 |
| `preview`、`import` | 先对账，再写入独立暂存库 | 摘要、缺失行、冲突和重复数据。导入后仍须单独发布 |
| `restore` | 验证暂存结果能够还原源快照 | 在新的输出位置比对源结构和记录，保留原件 |
| `publish-language`、`publish-people` | 分别发布表达、黑话与人际资料 | 会话归属、人工审核、账号与人物对应。不要从昵称推导管理员权限 |
| `publish-memory`、`publish-memory-events` | 发布主库与记忆库关联的资料，按需追加对应记忆事件 | 事实、段落、原件引用、撤回及时间。确认来自同一快照，避免重复发布 |
| `publish-emoji` | 恢复表情目录与使用统计 | 文件可用性、手工状态和场景说明，避免误触发重新识别 |

分别核对原始资料与派生索引。复用文本或图片向量前，确认模型、维度和输入处理方式兼容。重新生成说明、计算向量或补处理历史资料都可能消耗模型额度，需另行确认范围。导入后先核对条数，再抽样检索几条记录，沿来源追到原件，检查最终请求引用了哪些证据。

## 首次接入 QQ

**先限制会话范围，再启用插件或手动连接。** `--fake` 只模拟模型，接通 QQ 后仍会真实收发消息。

在数据目录的 `config/aureus.toml` 中找到或新建 `[qq]`，将 `allowed_group_id` 设为获准测试的群号，群号用引号括起。按「手动 OneBot 连接」一节中的表格核对私聊和临时会话范围，重启 AureusBot 使限制生效，再开启插件。托管模式保留此限制，手动连接参数留空即可。

## 托管 SnowLuma

AureusBot 提供 OneBot v11 客户端。Windows x64 发行包不含 SnowLuma，也不会从非官方镜像下载程序。已有其他手动连接时可以继续沿用。

1. 自行准备可信的 SnowLuma 2.1.1 Windows x64 安装目录，内含 `release.json`、`node.exe` 和 `index.mjs`。放在启动器旁的 `SnowLuma/`，或将 `AUREUS_SNOWLUMA_DIR` 设为该目录的绝对路径。
2. 退出单独运行的 SnowLuma，在本机控制台进入「插件 → SnowLuma」并开启。开关默认关闭，保存在当前数据目录的 `snowluma.enabled`。
3. 托管进程开始监听本机控制台端口后，点击「打开 SnowLuma 控制台」。在该控制台完成扫码或授权，按提示重启 AureusBot。
4. 核对 QQ 页面显示的连接状态和开放范围。在测试环境先验证账号匹配、断线重连和一条获准消息的回执。

未配置手动连接时，AureusBot 从 SnowLuma 的 `config/onebot_<uin>.json` 识别账号。只有一个账号时，优先使用现有的本机 Universal 正向 WebSocket 连接。若有多个账号或多条可用连接，请手动指定。

缺少本机连接时，程序会先确认桥接端已停止，在原文件旁备份原始内容，再添加一条带独立凭据的本机连接。其他设置保持原样。请妥善保管配置和备份。查看状态不会修改文件。关闭开关后，本实例启动的 SnowLuma 进程停止，安装文件、账号及连接配置保留。

## 手动 OneBot 连接

QQ 通道默认关闭。手动接入时，在当前数据目录的 `config/aureus.toml` 中编辑 `[qq]`。填写启用开关 `enabled`、正向 WebSocket 地址 `endpoint` 和 bot 账号 `account_id`。需要认证时，通过 `keys set AUREUS_KEY_QQ_ONEBOT` 录入凭据，`token_key` 只填该名称。

建议使用回环地址。握手时的查询参数可能含有认证信息，请勿公开代理日志或调试日志。重启后，检查 [get_login_info](../aureus/channels/onebot_transport.py) 返回的账号是否与配置一致。

| 范围限制 | 可进入的会话 |
| --- | --- |
| 省略 `allowed_group_id` | 该字段本身不限制群、普通私聊或临时会话。上线前检查其他策略 |
| 填写字符串形式的群 ID | 指定群、来自该群的临时会话，以及已绑定管理员的普通私聊 |
| 另用 `chat --qq-test-group` | 进一步限制为测试群及来自该群的临时会话，普通私聊也不会通过 |

绑定管理员账号时，登录控制台并通过普通 QQ 私聊完成验证，见[人物与账号](05-people.md)。好友请求和群邀请各有开关，默认均关闭。收到桥接端的成功回执后，仍要在 QQ 核对好友关系或群成员状态。各项实机验证进度见[QQ 兼容性](03-subsystems.md#qq-兼容性)。
