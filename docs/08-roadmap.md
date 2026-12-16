# 08 · 路线图
> 分两部分、若干阶段推进。每个阶段都交付一个能跑起来的东西，验收通过再进入下一阶段。不设固定工期，以验收为准。
### 第一部分：认知内核
| 阶段 | 名称 | 一句话 |
|---|---|---|
| Phase 0 | 地基 | 只有一个、一直在、重启不失忆的最小核心，自带实验能力和四层人设 |
| Phase 1 | 自我监控 | 身体信号上线，真实地调节行为；规划器和回复器分层；网页通道和观察台 |
| Phase 2 | 反馈驱动 | 预期对结果；自信、激素、心情和自主行为由反馈驱动；人设开始成长 |
| 延后 | 内核验证 | Phase 3 结束时复议，可延至 Phase 4 之后；E1–E7 通过后再定版 v1.0 |
### 第二部分：扩展
| 阶段 | 名称 | 一句话 |
|---|---|---|
| Phase 3 | 记忆与人际 | 长期记忆；接入 QQ；跨平台认人；信息边界完整 |
| Phase 4 | 双手 | 在自己的电脑上动手做事 |
| Phase 5 | 外包与成长 | 把专业工作交给其他 agent；自己写技能 |
| Phase 6 | 互联网生活 | 一起玩游戏；自己的账号；自己的项目 |

**MVP = 第一部分**：一个独立、连续、唯一、会自己行动、身体感受真实的认知内核，能在终端和网页上与人相处，并有一套可复现的实验证明它的机制有效。

---

## 工作方式

- 每个阶段开始前，先把这个阶段要做的事和验收方法写清楚；
- 代码主要由 AI 编写，维护者负责构思、设计取舍和验收（见 D27）；
- 每完成一个能运行的小步，就提交一次 git，方便回退；
- 遵守 [11-dev-guide.md](11-dev-guide.md) 的开发守则；新的决定记进 [10-decisions.md](10-decisions.md)。

---

## 第一部分：认知内核

### Phase 0 · 地基

**目标**：一个只有一个、一直在、重启不失忆的最小核心，从一开始就自带实验能力和四层人设。

**交付**：

- 项目初始化：git 仓库、uv 环境、目录结构、`.gitignore`、`.env` 模板
- 开发工具：ruff、pyright、import-linter、pytest，一条命令全部检查
- 可注入的时钟；器官接口和假器官；机制开关的配置框架
- 身份：身份事实和四层人设（仓库里放模板，用户的个人设定放在不进 git 的本地文件）；单实例锁
- 时间线：SQLite 只追加表，每条记录带序号、来源、可见范围
- 心跳循环：有事件立即跳，没有就定时跳
- 终端通道：在命令行里和它聊天
- 一个真实器官：调用一个云端模型，同时承担规划和回复，注入全部四层人设
- 账本：记录每次调用的 token 和费用；月度预算硬上限
- 命令行观察：查看时间线、今日花费

**步骤**：

| 步骤 | 内容 | 状态 |
|---|---|---|
| 0.1 | 环境与骨架：装好 uv；git 仓库；项目配置；开发工具和一条命令检查；身份配置模板 | 完成（2026-11-15） |
| 0.2 | 公共地基 `common`：时钟（真实时钟、可加速的时钟）、数据根目录与配置读取（见 14 号文档）、日志 | 完成（2026-11-15） |
| 0.3 | 身份 `identity`：读取身份事实和四层人设；单实例锁 | 完成（2026-11-16） |
| 0.4 | 时间线 `timeline`：只追加表（数据库层面禁止修改和删除）；追加和查询接口 | 完成（2026-11-16） |
| 0.5 | 生物模型 `core/biomodel`：激素、能量、情绪、稳态超载模型 | 完成（2026-11-16） |
| 0.6 | 认知透明层 `core/cognitive_layer`：CognitiveState、CognitiveObserver，实现"我思故我在"（见 D34） | 完成（2026-11-16） |
| 0.7 | 器官 `organs`：器官接口、假器官、一个真实器官（litellm 适配多个 LLM 服务商） | 完成（2026-11-16）：接口、假器官、真实器官 LLMOrgan（litellm）；费用已按配置价格算好，记账和预算上限在 0.8 |
| 0.7a | 密钥加密存放（D36，设计见 15 号文档第 7 节）：`common/vault.py` 主密钥文件加密的密钥库；`organs/api_keys.py` 改成三个来源（环境变量、加密文件、`.env`）；所有来源的密钥都接进日志过滤；最小的 `keys` 命令（set / list / remove / migrate）。验收：15 号文档 7.8 列的边界测试全部通过，检查全绿 | 完成（2026-11-16，34d022d）；导出不含密钥的测试等导出命令做出来再补 |
| 0.8 | 安全网关 `safety`（D39，设计见 06 号文档第 12 节）：账本（记录每次模型请求的 token，D37）；月度 token 预算硬上限；同一器官的失控拦截；用量未知时保守估算。权限检查移到 Phase 1。验收：超限、失控、读不了账本时拒绝调用；失败和估算的用量都进账本；拒绝和失败记进时间线 | 完成（2026-11-16）：`aureus/safety/`（账本、失控拦截、网关）；依赖方向见 D40；网关由 0.10 的核心组装接给心跳 |
| 0.9 | 心跳 `heartbeat` 与终端通道：主循环；终端聊天；启动时算出停机多久；每次心跳都广播认知状态（设计见 D41） | 完成（2026-11-17）：`aureus/heartbeat/`（主循环、停机时长、给器官的上下文）、`aureus/channels/terminal.py`；时间线 metadata 改成 JSON。能直接敲命令聊天的 `aureus chat` 在 0.10 组装时接上 |
| 0.9a | 修生物模型 `core/biomodel`（D41 第 2 条）：精力能恢复；结果不随心跳快慢变化（日周期调制改成与步长无关）；社交需求随时间上涨（04 号文档）。验收：同一段时间用不同心跳间隔模拟，结果一致；连续运行一天不会卡在极端值；修好后把 `advance_biomodel` 默认打开 | 完成（2026-11-17，D42）：`core/biomodel` 切小段加精确解，日周期调制基线、按本地时间算；精力向 1 回升；社交需求、新奇感随时间上涨，谈话后回落（心跳交付回复后调用 `on_conversation()`）；`advance_biomodel` 默认打开。参数放进 `aureus.toml` 的 `[biomodel]`，可调（D43） |
| 0.10 | 核心组装与命令行观察：`core` 的启动和关闭流程；查看时间线和花费的命令；可移植性相关命令（D38，14 号文档第 6 节）：初始化命令（源码检出默认使用项目根目录下的 `aureus_home/`；安装版回退系统目录时提示用户选位置）、`export` / `import`；日志、快照的保留期限和大小上限 | 完成（2026-11-17）：启动和关闭流程 `aureus/core/runtime.py` 的 `open_core`、`aureus chat`（`--fake` 用假器官）已完成；标准库日志转给 loguru，统一进文件、过密钥过滤。`aureus timeline`、`aureus usage`（只读，查看时间线和本月用量）、`aureus export` / `import`（D45）也已完成。`aureus init`（未指定位置时提示确认默认位置或选择位置）、快照总大小上限 `[snapshots] max_total_megabytes`（启动时从最旧的删，最新的永远保留）、`aureus/cli` 进 import-linter（D46）；日志已有 10 MB 滚动和 14 天保留 |
| 0.11 | 验收：逐条跑通下面 7 条验收，补齐测试 | 完成（2026-11-18）：新增 `tests/test_acceptance.py`，走 `open_core` 的完整组装路径验证第 1、3、4、5、7 条；第 2 条由 `tests/core/test_runtime.py` 覆盖，第 7 条的搬家、写入范围、写死盘符由 `tests/test_portability.py` 覆盖；第 6 条靠修好 `scripts/check.py`（改用 `python -m` 调 pyright、pytest、import-linter，绕开 Windows 的 uv trampoline 错误），一条命令全部通过（pytest 629 通过、1 跳过） |

**验收**：

1. 在终端聊几句 → 关掉 → 重启 → 它能说出刚才聊了什么、停机了多久；
2. 再启动一个实例 → 被拒绝；
3. 能查到每次调用用了多少 token；把预算上限调得很低 → 超限后拒绝调用；
4. 时间线里每条记录都有序号、来源和可见范围；
5. 换成加速时钟和假器官，不花一分钱跑完一段模拟，时间线上记录的是加速后的时间；
6. 一条命令跑完所有检查和测试，全部通过；
7. 可移植（D38）：整个数据根目录搬到别处后照样能读取，导出的文件在新位置导入后能继续运行；所有写入都在数据根目录之内（`tests/test_portability.py` 已覆盖搬家、写入范围和写死盘符三项，导出导入见 `tests/core/test_export_import.py`）。

**涉及的技术**：Python 基础、asyncio、SQLite、git、调用大模型 API、代码检查工具。

### Phase 1 · 自我监控

**目标**：身体信号上线，并真实地调节行为；规划器和回复器分层；有网页通道和观察台。

**交付**：

- 身体信号：精力、疲劳、压力、睡眠，以及各自的行为影响和开关（社交需求移到 Phase 2，和主动社交一起做，D53）
- 器官：规划器、回复器；按人设注入规则拼提示词；按精力自动选档（判断器官移到 Phase 2，D53）
- 状态呈现：把身体状态以事实摘要的形式放进上下文，让它能如实说出来
- 说话方式：借鉴 MaiBot 的拟人表达（口语、短句、分条）
- 注意力：收件箱、优先级、上下文组装（记忆完整，不按可见范围过滤，D218）
- 人际：按账号建档；识别用户
- 网页通道：用户的主通道，需要登录；默认只有本机能打开，局域网手动打开后手机可用；带人设设置页（D63）
- 观察台（网页版，Streamlit）：身体信号曲线、焦点、收件箱、花费、人设的历史版本
- 安全：权限等级的检查框架；急停
- 扮演模式（实验对照组）

**步骤**（先把自我监控的闭环在终端里跑通，再做界面，D53）：

| 步骤 | 内容 | 验收 | 状态 |
|---|---|---|---|
| 1.1 | 安全：权限等级检查框架和急停（06 号文档第 2、7 节）。每种行动登记一个等级，由代码检查；L3 在审批流程（Phase 2）上线前一律拒绝，L4 永远拒绝，检查出错当作不允许。急停用数据根目录里的一个标记文件：`aureus halt` / `aureus resume` 命令和终端的 `/halt` 都能设；心跳每拍检查，急停时照常记录收到的消息，但不调用器官、不回复，只发一条系统通知 | 急停后发消息：时间线有记录、账本没有新增、收到「急停中」通知；解除后恢复回复。没登记等级的行动被拒绝 | 完成（D54） |
| 1.2 | 「一天」和「一个月」（D53）：新增时区配置，默认用这台电脑的时区；一天从当地凌晨 4 点开始，每月 1 日凌晨 4 点算新的一个月；月度上限改用这个边界（改 D39 的 UTC 自然月） | 跨日、跨月、夏令时、换时区的边界测试；老账本照常能读 | 完成（D55） |
| 1.3 | 身体 `body` 和精力（04 号文档第 4 节）：每日额度 = 本月剩余 ÷ 本月剩余天数；15% 留给用户；精力档位（正常、节省、低电量、透支保护）；没设月度上限时精力记为「不限」，永远是正常档。删掉生物模型里模拟的精力、社交需求、新奇感和 90 分钟节律（D53），认知透明层改读身体信号；四种神经递质先不动 | 加速时钟加假器官模拟一个月：开着精力信号不超支、不断粮；关掉后前松后紧。档位阈值可配置 | 完成（2026-11-18，D56）：`aureus/body/` 按账本算每日额度和档位；可选调用用到额度 85% 就停、回应用户不受限；安全网关新增精力闸门；生物模型里模拟的精力、社交需求、新奇感、90 分钟节律已删，认知透明层读身体读数。测试里用假器官模拟一个月，开着精力月花费不超上限且每天都有额度，关掉后月底断粮 |
| 1.4 | 疲劳、压力、睡眠（04 号文档第 5 节）：疲劳来自最近 30 分钟的调用次数，高时把排队的消息攒几条一起回；压力来自最近的失败率、超时率和积压数，高时改走节省档并发一次自检通知；睡眠沿用停机时长，加上夜间时段配置，夜里定时拍放慢 | 每个信号单独关掉后，对应行为消失（04 号文档第 7 节的表） | 完成（2026-11-18，D57）：`Body` 读疲劳、压力、睡眠；疲劳高时回复前先等 20 秒攒消息，压力高时发一次自检通知（记进时间线），夜里定时拍放慢；三个信号在 `[body]` 里各有开关，测试逐个关掉验证行为消失。压力不改精力档位，与原文「改走节省档」不同，见 D57；2026-11-20 起压力偏高时回复做法降一档，见 D70 |
| 1.5 | 状态呈现（04 号文档第 6 节）：每次调用前把身体状态的事实摘要放进系统上下文，并告诉它可以如实说，不要夸大或编造 | 问它「你现在怎么样、为什么」，回答里的数字和原因与当时的身体状态一致（测试检查提示词内容；真实模型抽查几次） | 完成（2026-11-18，D58）：回复前把精力、疲劳、压力、夜间的事实摘要放进系统上下文，数字取自当时的读数，测试对照账本核对；`[body] state_in_prompt_enabled` 可关；关掉的信号不写。真实模型抽查已做（2026-11-18，经维护者授权）：问「精力具体是多少、用了多少、这个月还剩多少」，回答的 98%、今日已用 2516、日剩约 15 万、月剩约 199 万 token 与账本和 `/state` 一致，没有夸大或编造 |
| 1.6 | 规划器和回复器（03 号文档「器官」）：正常档先由规划器决定回不回、说什么、多长，再由回复器写成话；节省档合并成一次调用；档位越低，器官模型列表里越往后（越便宜）的模型先用（15 号文档第 5 节）。规划器只返回结构化建议，看不懂时回复器照常回复 | 不同档位的调用次数、所用模型、上下文长度符合预期；规划器返回乱码时不影响回复 | 完成（2026-11-18，D59）：正常档先调规划器再调回复器，节省档、低电量、透支保护合并成一次调用；档位越低，从模型列表越靠后的模型开始、带的对话越少、回复越短；规划器调用失败或返回乱码时合并成一次调用照常回复；规划器决定不回时记 reply_declined 并在终端提示一行；压力不改档位（当时沿用 D57）。测试用假器官覆盖；真实模型抽查已做（2026-11-18，经维护者授权，在 aureus_home 的副本里跑，约 3 次调用、7 千 token）：精力 76% 正常档时发「嗯嗯」，规划器判为不用回，时间线记 reply_declined、终端提示一行；月度上限调到 5 万后精力 35% 进节省档，只调一次回复器、规划器次数不变；精力 0% 时同样只调一次、回复一两句；对话条数只从 /state 的描述确认；本机每个器官只配了一个模型，所以换模型没有验证 |
| 1.7 | 说话方式：读 MaiBot 公开源码，借鉴口语、短句、分条的做法（GPL-3.0 可移植，登记 THIRD_PARTY.md）；一条回复可以拆成几条短消息发出 | 假器官和真实模型各跑一组对话，拆分规则有测试 | 完成（2026-11-18，D60）：移植 MaiBot 的分句逻辑（登记 THIRD_PARTY.md），改成确定性；回复在句号、感叹号、问号、分号和换行处拆成几条短消息，引号和颜文字不拆，条数超限时均匀合并；时间线里仍是完整一条；[heartbeat] split_reply_enabled、max_reply_messages、min_message_chars 可配置。拆分规则和发送流程有测试；真实模型抽查已做（2026-11-18，经维护者授权，在 aureus_home 的副本里跑，2 轮对话共 4 次调用、约 9 千 token）：正常档每轮先调规划器再调回复器；只有逗号的一句回复（摸摸头，……）按设计不拆，发出一条；带句号的一段回复拆成两条短消息发出，句末句号去掉；时间线里仍是完整一条。样本太少，感叹号、问号多句拆分和条数超限合并在真实模型下没碰到，默认值 max_reply_messages = 4、min_message_chars = 4 没调整 |
| 1.8 | 注意力和人际（03 号文档「注意力」，05 号文档第 8 节 Phase 1 行）：收件箱和优先级（用户最先）；人物档案按账号建，用户的账号来自身份配置；组装上下文使用完整记忆；D218 起不再按可见范围过滤。确认不了身份的消息仍然只记录、不回复（D41 第 3 条），另一个人只在测试里用模拟通道冒充（D53） | 模拟另一个人发消息：他看不到用户私聊的任何内容；同时有用户和别人的消息时先回用户 | 完成（2026-11-19，D61）：`aureus/people/` 按账号建人物档案（用户的账号来自身份配置加本机终端，新账号就是新的人，账号冲突启动时报错）；`aureus/attention/` 收件箱按优先级排队（用户最先，同一对话的消息一起回），正在回别人时用户的消息不打断；新增信任等级 VERIFIED_CONTACT，只有测试的模拟通道会给，真实通道仍只记录不回复；回复别人时按 D61 不隔开信息，靠规划器和回复器各自按系统上下文里的说明防套话（有意偏离 05 号文档第 6 节，风险和收紧办法见 D61）。验收有测试：模拟别人发消息能收到回复、同时有用户和别人的消息先回用户。没做真实模型抽查，别人只在测试里出现 |

> D218 起记忆与摘要不再按可见范围裁剪；本行验收里的「他看不到用户私聊的任何内容」不再作为约束。

| 1.9 | 人设存进数据库（03 号文档「身份」）：可变人格、行为风格、表达风格三层的当前版本和全部历史存进数据库；`identity.toml` 里这三层改了，启动时记成一次「用户修改」；锁定的层不能改。身份事实和不变人格仍然只认 `identity.toml` | 改配置后重启：时间线有「用户修改了我的设定」，历史能看到旧版本 | 完成（2026-11-19，D62）：表 identity_versions（只追加）存三层的当前版本和全部历史，身份事实和不变人格只存快照、用来发现改动；identity.toml 和上次来自配置文件的版本比，改了就记成一次用户修改，它自己改过的层在配置文件没动时保留；醒来后时间线记「用户修改了我的设定：……」，这次运行的系统上下文里说一句哪几层被改了（[heartbeat] identity_changes_in_prompt 可关）；锁定的层它自己不能改（接口留给 Phase 2）；新增只读命令 aureus persona 查看历史版本。验收有测试：改配置后重启，时间线有这条记录，历史能看到旧版本 |
| 1.10 | 网页通道和设置页（D16：FastAPI + WebSocket；D53）：默认只监听本机，在 `aureus.toml` 里打开后局域网可用；口令登录，只存口令的哈希；设置页能改五层（身份事实和不变人格要再输口令）、切换锁定、回退到最近版本、改口令、退出所有设备，改动写回 identity.toml；默认口令 admin，首次登录必须先改（D63）。局域网里是不加密的 HTTP，同一 Wi-Fi 下有人抓包能看到内容，写进文档；HTTPS 和外网访问留给 Q4。接网页时评估把写库挪进线程（D51） | 终端和网页同时说话：同一条时间线、同一个注意力；没登录什么都看不到；设置页改了表达风格，回复跟着变 | 完成（2026-11-19，D63）：网页服务和 `aureus chat` 在同一个进程、同一个事件循环里启动，网页和终端共用一条时间线和一个注意力；三条验收由 `tests/web/test_web_acceptance_flow.py` 覆盖，口令、设置页接口、WebSocket 等细节分别在 `tests/web/` 下的其他文件里测；完整检查 1208 通过、1 跳过，ruff、pyright、import-linter 全绿。真实模型抽查已做（2026-11-19，经维护者授权，在 aureus_home 的副本里跑，网页通道发话，约 3 轮真实对话，其中第一轮的脚本因打印 emoji 崩溃，没有多余调用）：先用默认口令 admin 登录并改口令，改风格前问「介绍一下你自己」，三次回复都没有「喵」；再通过设置页接口把表达风格改成「每句话结尾都加上喵」，时间线记了 identity_changed，接着问「今天心情怎么样」，回复的两句话末尾都带了「喵」。设置页改了表达风格后回复确实跟着变。样本很少，只验证了表达风格一层，行为风格和可变人格没有在真实模型下抽查 |
| 1.11 | 观察台（D16：Streamlit，只读）：身体信号曲线（身体子系统定时记一份样本，有保留期限）、焦点、收件箱、花费、人设的历史版本 | 观察台开着时调低预算，曲线随之变化；观察台对数据库只读（有测试：只读连接上任何写入都失败）；过期样本清理、关掉的信号存 NULL 有测试 | 完成（2026-11-19，D64）：身体子系统新增 body_samples 表，心跳每 [body] sample_interval_seconds（默认 60 秒）记一行（精力、疲劳、压力、夜间、积压条数、焦点），默认留 30 天，启动时清理；关掉的信号存 NULL；收件箱只存条数，不存内容；写样本失败只记日志、跳过。新增 aureus/monitor/（MonitorReader 用 mode=ro 加 query_only 的只读连接，不 import streamlit）和 `aureus monitor` 命令（Streamlit 放可选依赖组 monitor，只绑 127.0.0.1，默认端口 8766，不拿单实例锁，没装时给中文提示）；import-linter 加规则，别的子系统不许依赖 aureus.monitor。验收由 tests/test_monitor_acceptance.py 覆盖：预算从 100000 调到 100 后，精力比例和每日额度明显变低、档位不再是正常；只读连接上删除、修改、删表都被拒绝。页面用 Streamlit AppTest 做了冒烟测试（tests/monitor/test_monitor_page.py）。完整检查 1279 通过、1 跳过，ruff、pyright、import-linter 全绿。真实启动抽查已做（用 aureus chat --fake 加 aureus monitor，临时数据根目录，不花钱）：首页 200、健康检查 ok、只监听 127.0.0.1，样本每分钟左右增加一行；没有用浏览器看过页面的实际样子。没做：激素和心情曲线、待审批事项（Phase 2）、急停按钮 |
| 1.12 | 扮演模式（12 号文档第 5.3 节）：一个总开关，关掉所有身体信号机制，只在提示词里写一段「你有精力和心情」让模型自己演 | 开关前后，同样的输入走的是两条路径，有测试 | 完成（2026-11-19，D65）：新增 `[heartbeat] roleplay_mode`（默认关，严格布尔值）。开启时 open_core 不创建 Body 和身体信号样本存储，精力闸门、档位、疲劳攒消息、压力自检、夜间放慢、状态摘要、样本全部失效；系统上下文换成固定的「你有精力和心情」提示词（不含数字、不可配置），也不再告诉它停机了多久。月度上限、失控拦截、急停、权限检查照常。验收由 tests/test_roleplay_mode.py 覆盖：关着时有身体状态摘要和样本，开着时只有固定提示词、没有真实数字、不记样本；开着时没有 Body，月度上限照常拒绝。完整检查 1288 通过、1 跳过，ruff、pyright、import-linter 全绿。没做真实模型抽查（对照实验 E3、E6 要用真实模型，留到内核验证阶段） |
| 1.13 | 验收：逐条跑通下面的验收，补齐测试 | 见下 | 完成（2026-11-19）：8 条验收都有对应测试。第 1、4、5、8 条由 tests/test_phase1_acceptance.py 走 open_core 完整组装路径覆盖；第 2 条由 tests/heartbeat/test_body_behaviors.py 逐个信号开关覆盖；第 3、6 条由 tests/web/test_web_acceptance_flow.py 覆盖；第 7 条由 tests/test_monitor_acceptance.py 覆盖。完整检查 1292 通过、1 跳过，ruff、pyright、import-linter 全绿。第 4 条按 D61 回复别人时不隔开信息，所以验证的是防套话说明、不称呼对方为用户、确认不了身份的账号只记录不回复，不是请求里没有私聊内容。没做真实模型抽查；观察台页面没有人在浏览器里看过实际样子 |

**预计投入**：Phase 1 原计划在 1.5、1.7、1.10 和 1.13 进行真实模型抽查，每次预计几十次调用。

**验收**：

1. 预算降低时，它自动换便宜模型、回复变短，被问起时如实说明原因；
2. 每个身体信号（精力、疲劳、压力、睡眠）关掉后，行为都有可测的不同；
3. 同时在终端和网页跟它说话：同一条时间线、同一个注意力；
4. 用模拟通道冒充另一个人：它不会把用户私聊的内容说给这个人；
5. 用户的消息总是优先处理；
6. 在网页设置页改了可变的三层人设，它的说话方式随之变化，时间线里有"用户修改了我的设定"的记录；
7. 观察台上能实时看到身体信号的变化；
8. 急停后它不再调用模型、不再回复，但照常记录；解除后恢复。

**涉及的技术**：WebSocket、写一个简单网页、Streamlit、配置管理。

### Phase 2 · 反馈驱动

**目标**：做事有预期、有复盘；自信、激素、心情和自主行为由真实结果驱动；人设开始成长。

**交付**：

- 身体信号：社交需求（从 Phase 1 移来，和主动社交一起做，D53）
- 器官：判断（从 Phase 1 移来，D53）
- 反馈：给行动记录预期，收集结果，计算误差；按类别统计真实成功率，作为"自信"
- 激素：怒气、愉悦、低落、惊讶；由事件触发，按半衰期消退；回击守住边界
- 同理心（D44）：判断器官读出别人（人或动物）的情绪，激素里同种情绪上涨，好感越高越强；先判断再回复
- 心情：由激素的累积、行动成败和身体状态驱动，会回落，能说出原因
- 人设成长：睡眠整理（写完日记后）回顾当天的经历，按规则调整可变人格、行为风格、表达风格（D81）
- 日程：承诺和跟进、它自己的小事
- 空闲时的自主行为：推进日程、主动社交（受社交需求和打扰规则约束）、按兴趣小探索（联网只读）
- 记忆简易版：记忆接口 + 时间线全文检索
- 每日日记
- <del>审批流程：L3 行动请示用户</del>挪到第一个真实的 L3 行动上线那一步（D81 第 7 条）
- 实验台：模拟用户、模拟任务（成功率事先已知）、实验脚本

**步骤**（反馈先行，D66）：

| 步骤 | 内容 | 验收 | 状态 |
|---|---|---|---|
| 2.1 | 反馈 `feedback`：行动前记预期，行动后记结果，算误差；按类别统计真实成功率作为自信；没写预期记为冲动，结果不明标未知 | 模拟任务上，它说的把握逐渐接近真实成功率 | 完成（2026-11-19，见 D67：独立表 feedback_records，固定类别，最近 50 次；模拟任务上后期 ECE 都比前期小，20 个种子实测前 10 轮平均 0.16、后 100 轮平均 0.053；认知透明层的信心改读反馈，没有历史显示没有数据；真实回复的类别等 2.2 之后接） |
| 2.2 | 判断器官 `judge`：返回结构化建议（谁、哪种情绪、多强、几成把握），看不懂当作没判断出来；低电量和透支保护档不调用 | 返回乱码不影响回复；档位低时不调用 | 完成（2026-11-19，实现见 D68：一次报别人的情绪和冲着它来的事，任何一处不合格整次作废，低电量起不调用，用途算可选，先判断再规划和回复，结果只写时间线，开关默认关） |
| 2.3 | 激素 `hormones`：怒气、愉悦、低落、惊讶，事件触发、按半衰期消退，回击守住边界；删掉旧的四种神经递质（D66） | 被嘲笑是 AI 时生气并回击，过一阵平复，问得出原因（「连续失败后变谨慎」移到 2.6，D69） | 完成（D69，2026-11-19） |
| 2.4 | 关系印象和好感（D66）：满分 100，越高越难涨、越低越难跌，来源是初值、互动量、互动好坏 | 好感永远到不了 0 和 100；刷屏刷不动好感 | 完成（D71） |
| 2.5 | 同理心（D44）：先判断再回复，好感越高共情越强，限幅和递减 | 同一条难过的消息，好感高的人引起的低落比陌生人强；刷屏刷不出情绪 | 完成（D72） |
| 2.6 | 心情 `mood`：由激素累积、行动成败和身体状态驱动，会回落，能说出原因 | 问得出心情的原因；连续失败后变谨慎，成功后慢慢恢复（从 2.3 移来，D69） | 完成（D73） |
| 2.7 | 日程 `agenda`：承诺和跟进、它自己的小事（社交需求挪到 2.8，D74） | 到期的事由心跳提醒，承诺要么做完要么说明原因 | 完成（D74） |
| 2.8 | 社交需求（从 2.7 移来）和主动联系用户（默认关闭，D66、D74、D76）：社交需求偏高或有到期约定时，代码把关、规划器决定说不说 | 每次主动联系都能说出真实原因；对方不回应时退避，不刷屏 | 完成（2026-11-20，D76、D78；完整检查 1772 通过，Claude 复审通过，见 docs/tasks/2.8.md） |
| 2.8b | 按兴趣小探索（联网只读，从 2.8 拆出，D76）：需要先定兴趣种子（Q10）和联网工具的安全边界 | 探索有真实收获时记进日程，花费受可选额度限制 | 完成（2026-11-20，D79；Claude 复审通过，完整检查 1928 通过、1 跳过；真实搜索待接服务商） |
| 2.9 | 记忆简易版（记忆接口加时间线全文检索）和每日日记 | 一天不理它，晚上的日记和时间线里有它自己发起的事和结果 | 完成（2026-11-20，D80；Claude 评审通过，完整检查 2014 通过、1 跳过；见 docs/tasks/2.9.md） |
| 2.10 | 人设成长（睡眠整理）；审批流程挪后（D81 第 7 条） | 人设的每次变化都能追溯到真实经历；别人诱导它改人设无效 | 完成（2026-11-21，D81；复审通过，见 docs/tasks/2.10.md） |
| 2.11 | 实验台 `lab`：模拟用户、模拟任务、实验脚本 | 一条命令跑完一个实验，输出指标和图表 | 完成（D82，E4 置信度校准、E2 精力调节；其余实验留到收尾阶段，见 docs/tasks/2.11.md） |
| 2.12 | 界面设计（D66）：聊天页、设置页、观察台一次性做视觉设计（审批页随审批流程挪后，D81） | 维护者在浏览器里验收界面 | 完成（2026-11-22，第 4 轮复审通过） |
| 2.12b | 界面用的后端接口（D84）：时间线查询、模型配置和密钥、运行配置读写、状态、思考等级 | 页面上改的配置写回文件；模型/器官已按 D86 热生效，运行配置重启生效；密钥原文从不出现在响应里 | 完成（2026-11-22，第 2 轮复审通过，见 docs/tasks/2.12b.md） |
| 2.12c | 通用密钥库与独立页面（D87，维护者追加）：密码/API key/其他类型、可改名称、只写不读、模型按名称引用 | 旧库兼容；改名保留引用；网页修改刷新内存；原文不返回网页；不实现 Bot 授权或自动填充 | 完成（2026-11-22，实现与完整验收通过；维护者授权该轮直接发布；docs/tasks/2.12c.md） |
| 2.13 | 验收：逐条跑通下面的验收，补齐测试 | 见下 | 完成（见 [2.13 验收记录](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/2.13.md)） |

**验收**：

1. 一天不理它，晚上的日记和时间线里有它自己发起的事和结果；
2. 在模拟任务上，它说的"把握"会逐渐接近真实成功率；
3. 每次主动联系都能说出真实原因；对方不回应时会退避，不刷屏；
4. 连续失败后它会变谨慎，成功后慢慢恢复；
5. 被嘲笑是 AI 时会生气并回击（守住边界），过一阵子平复，问它为什么生气能说出原因；
6. 人设的每次变化都能追溯到真实经历；别人诱导它改人设无效；
7. 实验台一条命令跑完一个实验，输出指标和图表；
8. 同一条难过的消息，好感高的人引起的低落比陌生人强；连续刷屏刷不出情绪；问它为什么难过，能说出是因为谁的什么事（D44）。

**涉及的技术**：状态机、简单的统计、实验设计。

### Phase 2 验收后的公开发布

已完成（2026-11-22）：2.13 八项整体验收与公开发布整理均通过复审，随后进入 Phase 3。

- 盘点工作目录。确认已弃用且没有引用的文件移入系统回收站，保留项目资料、开发环境和用户数据。
- 通读公开项目文档，把会话指令和交接口吻改写为面向读者的项目说明、开发流程或历史记录，保留技术决策、出处与验收事实。
- 在中英文主页展示项目新 Logo，说明 Aureus 作为 MaiBot 衍生项目的定位，列明已移植的回复分段与记忆引用格式，并链接上游和第三方许可记录。
- 合并维护者已有项目改动，核对文档链接、图片路径与发布差异。发布提交由维护者授权，在复审通过后推送并核对远端提交号。详见[公开发布任务](tasks/supplemental.md#phase-2-release)。

### 收尾 · 内核验证

**排期**：按 D89 延至 Phase 3 或 Phase 4 之后。Phase 3 的群聊迁移验收和生化调参仍在本阶段完成。

**目标**：用验证实验证明各个机制有效，把第一部分定版。

**交付**：

- 验证实验 E1–E7，整理数据和图表
- 修复实验中发现的问题
- 第一部分定版 v1.0

**验收**：实验 E1–E7 全部跑通，结果可复现。实验设计见 [12-kernel.md](12-kernel.md) 第 7 节。

---

## 第二部分：扩展

### Phase 3 · 记忆与人际（完成）

**目标**：将测试 bot 的聊天、记忆、表达、黑话和人际资料迁入 Aureus，沿用既有身份和人格在 QQ 群交谈和学习。以实际启用的 MaiBot 功能逐项对照；移植兼容代码时登记源版本、文件、许可证和本地改动。

| 步骤 | 交付 | 通过条件 |
|---|---|---|
| 3.1 来源盘点（完成） | 只读扫描实际版本、数据库、插件数据和适配器；建立表、字段、功能与来源对照 | 三座活动库已实测，15 项专项通过，版本差异及行为入口见 [3.1 复审记录](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.1.md)和[部署基线](13-references-and-migration.md) |
| 3.2 导入基础（完成） | 一致性快照、版本化中间格式、来源 ID、说话人和时间、预演及独立目标目录 | 三座活动库实机导入 228682 条业务行，重跑新增为零；28 项专项通过，见 [3.2 复审](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.2.md) |
| 3.3 人际（离线完成） | 迁入账号、关系、印象及人物来源，群聊和私聊可指向同一人物 | 可查到原关系及依据，同名不同账号各自独立；导入前后目标身份文件与人格历史一致 |
| 3.4 表达、黑话与学习（离线完成） | 移植情景选择、黑话释义、证据和使用情景，接入回复及增量学习 | 导入的说法能在原场景使用，新样本能学习并在重启后复用，不同场合学到的表达可按人物和情景召回 |
| 3.5 长期记忆（离线完成） | 核对本机 A_Memorix 版本，接入记忆接口，迁入原始事实、关联和出处，重建所需索引；按累积量整理 | 一个月前的已知事件可召回并说明来源；同一查询可找到群聊、私聊和缺少会话编号的经历，删除派生索引后可重建 |
| [3.6 QQ 群聊（离线完成）](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.6.md) | 复用与本机部署匹配的适配协议，接入消息、提及、引用、群与私聊路由；验证码关联跨平台账号 | 模拟群可收发、重连去重，多个说话人不串线；网页与 QQ 完成验证后认作同一人；真实群验收见 3.9 |
| [3.6a Prompt 管理（离线完成）](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.6a.md) | 高级管理下统一管理最终注入 LLM 的提示词，布局与编辑操作参考 MaiBot；各器官详情底部可预览完整提示词 | 保存后预览与实际请求共用组装路径，逐器官核对消息角色、顺序、固定内容及动态占位；重启保留自定义内容 |
| [3.6b 设置逐项恢复（离线完成）](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.6b.md) | 各可编辑参数与模板逐项恢复当前项目默认值，后续开发直接更新默认值（D91） | 恢复单项后重启、升级，验证该项随版本更新、相邻自定义保留；只读生化参数在 TOML 按键恢复 |
| [Logo 资源更新（完成）](tasks/supplemental.md#phase3-logo) | 旧白底采用主页米色，旧外环改为米色圆盘 | 网页图标、预览及 Windows 启动器通过验收，圆外透明，中英文 GitHub 首页无 Logo |
| 3.7 行为对照（离线完成） | 对实际启用的 MaiBot 能力逐项运行同一组群聊场景；原有规划、学习由 Aureus 心跳、记忆、人际和安全网关协调 | 每项注明已复用、已等效或待补；主要使用场景中，模拟意识状态能改变是否发言、发言时机或回复方式，时间线能说明原因 |
| 3.8 生化调参（离线完成） | 保留现有情绪层，恢复有实际输入并影响行为的生理变量；按已有论文回查人群、测量部位、单位和范围，校准基线、衰减及适用的昼夜变化；网页只读，TOML 可改 | 每个变量有研究出处、事件输入、行为断言及独立开关；行为近似单列；假时钟验证曲线，后端拒绝网页写入，配置文件覆盖后生效 |
| [3.9 整体迁移验收（完成）](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.9.md) | 在独立数据根目录迁入测试 bot 的群聊、私聊及关联记忆，按 D93 正式接入指定群与维护者普通私聊 | 按来源逐表对账，原文和证据可取回；抽查历史记忆、黑话、表达及关系，沿用已有 Aureus 人设；重启后仍可用，新学习可跨通道召回，说话人和时间准确；记录切换和回切方法 |

端到端验收使用指定测试实例。原始对话、账号、私有人设和向量数据留在本机；发布材料只用模拟样本与汇总结果。真实模型调用、群内发送及实例切换分别按维护者授权执行。

**规划、回复与召回对照（3.4、3.5、3.7）**：沿部署版本的正常消息入口追踪 MaiBot Planner 的候选动作、目标消息与停止条件，记录 Replyer 实际接收的群聊上下文。分别核对记忆、黑话、表达的查询构造、候选筛选、排序、数量限制、空结果处理和注入位置。每条可复用规则记录上游路径、版本和对应行为测试。用相同的模拟消息序列检验点名、多人插话、应当沉默、命中与未命中、跨群同词异义和同一人跨通道回忆。Aureus 沿用心跳、精力档位和安全网关，保留可追溯的选材来源；验收按行为和证据判断，不要求逐字复现随机回复。

### 3.10 · 平台收件箱（完成）

按 D94 分三步交付：QQ 收件入库、心跳自主翻阅和特别关心、管理网页只读查阅。验收场景见 [3.10 任务文档](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.10.md)。

按 D95 完成[会话阅读](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.10a.md)、[驻留和流式防抖](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.10b.md)、[回复器再审](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.10-reply-review.md)。跨机制专项验证打断后的重规划、内部驳回、沉默和唯一回投。

### 3.11 · 有限工作记忆与资源管理（完成）

按 D96 验收[滚动摘要、近期焦点与时间线边界](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.11.md)。[资源管理](tasks/supplemental.md#resource-management)实现学习与长期记忆两个入口，窄屏浏览器覆盖记忆流与文字包往返。

### 3.12 · 回复分段与打字延迟（完成）

[分段与投递验收](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.12.md)覆盖快速模型切点、保护段、即时上下文和逐段投递。

### 3.13 · 资源页与桌面入口（实现中）

[专项验收](tasks/3.13.md)涵盖迁入数据、记忆事件、模型配置、默认浏览器和小尺寸图标。

### 3.14 · 表情库、收集与发送（实现中）

[专项验收](tasks/3.14.md)涵盖旧表情库登记、MaiBot 收集规则、Emoji Text Selector 和 QQ 实际发送链路。

### 3.15 · 规划驱动的会话与管理端对齐（实施中）

见 [3.15 实施台账](tasks/3.15.md)。先打通真实的 planner 工具与有条件的 replyer，随后接入分轮时间线、平台阅读和长期记忆。共情、滚动摘要和无依赖的界面修复可并行开发、串行合入；按 D104 提醒维护者自行重启，不等待重启才继续工作。功能验收以各项可观察结果为准，不用服务上线代替。

追加界面修复（同台账第 17、18 项）已分别合入 `9b3e3e9`、`9c29811`，可重启验收：右上及右下提示保留 5 秒；「观察」页只保留「仅用户可见」这一种可见性标签，不改变记录的实际权限。

本地已合入[学习与记忆页面分区](tasks/3.15-resource-console.md)、[表达质检、向量运维及展示授权](tasks/3.15-expression-quality.md)、[黑话与表情维护](tasks/3.15-learning-maintenance.md)、[平台历史的显式读取](tasks/3.15-history-actions.md)、[桌面收发、附件及头像](tasks/3.15-platform.md)及[会话输入提示与原图描述](tasks/3.15-live-conversation.md)。长期记忆的[派生事实召回](tasks/3.15-resource-lifecycle.md)和[资料包互通](tasks/3.15-bundles.md)已有隔离验证；非图形检修与最终公开检查仍在推进。

维护者随后将**关系图的新 UI 设计暂缓**：保留已合入的代码，不追加视觉改版。关系资料、后端授权及非图形管理仍在第 4 项范围；学习、检修、包互通和平台历史边界继续推进。

第 19 项按 D107 随实际嵌入路线自动启用；第 20 项按 [D109 的表达、黑话与默认值任务](tasks/3.15-language-policy.md)，将免审使用、持续学习和现用参数映射分别验收。 第 21 项按 [D110](https://github.com/cookies524288/AureusBot-digital-life-project/blob/9b0ff43b500f69c13411530a4f292c98ed05e120/docs/tasks/3.15-parallel-judge.md) 将判断与规划并行，延后的情绪更新由心跳独立收取，实际回复无需等待判断。

### 3.16–3.153 · 阶段 3 演进与收口里程碑（已完成）

> 阶段 3 后期交互对齐、性能整治、插件宿主与数据库迁移的详细过程记录已留存在 Git 历史与对应任务单中，此处仅保留结构化里程碑索引。

| 范围 | 主题 | 状态 |
|---|---|---|
| 3.15–3.100 | 学习工作台内联、QQ 通道、模型测速与视觉直连（D111–D153） | 已完成 |
| 3.101–3.137 | Windows 启动器托管、SQLite 写事务门闩与网页流畅度收口（D187–D253） | 已完成 |
| 3.138–3.146 | 控制台新壳与旧壳退役、插件 UI/后端宿主、Alembic 迁移、host/worker 与发布门禁（D263–D286） | 已完成（3.139/3.141/3.145 局部按后续批次持续迭代） |
| 3.148–3.153 | 模块复用与解耦、整体鲁棒性、前端深度审查、导航动效与全站复审（D288–D291） | 已完成 |

### 3.154–3.161 · 智能核心全面升级（已完成）

按维护者拍板（D293–D300），在严格守住「没有装饰」和「数字生命」原则前提下，拆成 8 份独立模块任务接续在 3.153 之后逐个实现、复审并串行合入：

| 步骤 | 决定 | 任务单 | 状态 |
|---|---|---|---|
| 3.154 | D293 | [本地重排序器官（Reranker）与表达选词方案 C](tasks/3.154-reranker-and-expression-selection.md) | 已合入，维护者确认实机验收通过 |
| 3.155 | D294/D301 | [长期记忆三路混合召回、语义印象预取、自动纠错与强化曲线](tasks/3.155-hybrid-memory-and-self-correction.md) | 已合入，维护者确认实机验收通过 |
| 3.156 | D295/D302 | [细粒度人际关系账本与独立预算](tasks/3.156-social-ledger-and-budget.md) | 已合入，维护者确认实机验收通过 |
| 3.157 | D296/D303 | [原生语料策展官、本地梗百科、对话反馈闭环与人设成长升级](tasks/3.157-curation-memes-feedback-persona.md) | 已合入，维护者确认实机验收通过 |
| 3.158 | D297 | [全局唯一 3 轮内心独白与 Planner 主流 Agent 四层工具链瘦身](tasks/3.158-inner-monologue-and-planner-slimming.md) | 原步骤已验收，D309 回复交接已合入，待实机复验 |
| 3.159 | D298 | [每会话独立开关、人工提示词与 Bot 自主「会话注意事项」](tasks/3.159-session-prompts-and-notes.md) | 已合入，维护者确认实机验收通过 |
| 3.160 | D299/D304 | [表达纯净化、闭环升级、错别字纠错与真实夜间沉淀](tasks/3.160-expression-polish-typo-and-nightly-reflection.md) | 已合入，维护者确认实机验收通过 |
| 3.161 | D300/D305/D306 | [QQ 空间独立平台通道与 QQ 名片点赞工具](tasks/3.161-qzone-platform-and-qq-like.md) | 已合入，维护者确认实机验收通过 |

### 3.162–3.165 · 前端架构重组、通用素材库与用户材质包（D310，已合入）

| 步骤 | 决定 | 任务单 | 状态 |
|---|---|---|---|
| 3.162 | D310 | [前端通用功能部件库、图标注册表、结构化动效库与部件预览画廊](tasks/3.162-frontend-ui-and-motion-kit.md) | 维护者确认验收收尾 |
| 3.163 | D310 | [全站控制台页面分批迁移至通用素材库与路由 CSS 瘦身](tasks/3.163-frontend-route-migration.md) | 维护者确认验收收尾 |
| 3.164 | D310 | [前端架构防退化门禁与开发规范更新](tasks/3.164-frontend-architecture-guardrails.md) | 维护者确认验收收尾 |
| 3.165 | D310 | [用户自定义材质包引擎、安全静态服务与设置页外观管理](tasks/3.165-user-theme-packs.md) | 维护者确认验收收尾 |

### 3.166–3.170 · 后端结构化治理与工程防膨胀门禁（D312，已合入）

| 步骤 | 决定 | 任务单 | 状态 |
|---|---|---|---|
| 3.166 | D312 | [Web 上下文收口与前端构建脚本规范](tasks/3.166-web-app-context-and-frontend-build-workflow.md) | 维护者确认验收收尾，接受一项首屏超时 |
| 3.167 | D312 | [Heartbeat 与 ConversationFlow 职责拆解](tasks/3.167-heartbeat-and-conversation-decomp.md) | 维护者确认验收收尾 |
| 3.168 | D312 | [SQLite 统一存储基类与大型存储/适配器拆分](tasks/3.168-sqlite-store-base-and-large-stores-split.md) | 维护者确认验收收尾 |
| 3.169 | D312 | [配置项元数据单一来源与设置页自动渲染](tasks/3.169-config-metadata-single-source.md) | 已实现，定向验收通过 |
| 3.170 | D312 | [后端架构规则补全（tools）与结构防膨胀门禁](tasks/3.170-backend-architecture-guardrails.md) | 源码验收通过 |

### 3.172 · MaiBot 迁入学习资料完整性修复

| 步骤 | 决定 | 任务单 | 状态 |
|---|---|---|---|
| 3.172 | D92、D109、D208、D210、D211 | [表情包、黑话与表达方式的迁入状态和统计](tasks/3.172-maibot-migration-learning-data-integrity.md) | 已完成，维护者确认实机验收通过 |

### 3.173–3.207 · 控制台收口、拟人行为四梯队、规划器子代理与平台 UI（D316–D344）

| 步骤 | 决定 | 任务单 | 状态 |
|---|---|---|---|
| 3.173–3.194 | D316–D334 | 前端排版/契约/学习工作台/像素材质与动效体系、人际/器官/会话设置重构（22 步已收口） | 全部实机验收通过 |
| 3.195 | D335 | [QQ 会话页布局重排](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.195-qq-conversation-layout.md) | 待实机验收 |
| 3.196 | D336 | [表达召回默认纯 Reranker 终选与低精力保留重排序](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.196-expression-rerank-direct-selection.md) | 待实机验收 |
| 3.197 | D337 | [会话级学习开关与整会话表达/黑话一键停用](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.197-session-learning-switch-and-disable.md) | 待实机验收 |
| 3.198 | D338 | [预期差激素闭环、断线修复与多目标主动发言解锁](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.198-feedback-expectation-gap-and-proactive-unlock.md) | 复审返工通过，待实机验收 |
| 3.199 | D338 | [会话厌倦值更名升级、社交电量与 24 小时昼夜活力曲线](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.199-weariness-social-battery-and-circadian.md) | 复审与前端验收通过 |
| 3.200 | D338 | [全局无聊值与自主找事/唠嗑驱动](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.200-global-boredom-drive.md) | 复审返工通过，待实机验收 |
| 3.201 | D339 | [Planner 子代理任务派发（主规划器瘦身与独立上下文工具执行）](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.201-planner-subagent-dispatch.md) | 复审通过，待实机验收 |
| 3.202 | D339 | [高级子代理（后台非阻塞运行、单轮并发派发与结果唤醒）](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.202-planner-async-subagent.md) | 复审返工通过，待实机验收 |
| 3.203 | D340 | [Planner 模拟平台前端 UI：大厅视图、会话导航与全平台可用会话目录](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.203-planner-platform-ui-lobby-and-navigation.md) | 返工复审通过（1 处轻边界并入 3.205），待实机验收 |
| 3.204 | D340 | [会话内人类原生平台工具解耦与群成员私聊（含群临时会话）](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.204-planner-session-native-platform-tools.md) | 返工复审通过，待实机验收 |
| 3.205 | D341 | [移除冗余社交电量、补充戳一戳提示词与无聊等待漏网修复](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.205-cleanup-social-battery-poke-hint-and-boredom-fix.md) | 主会话复审通过，待实机验收 |
| 3.206 | D342 | [拟人行为第三梯队：会话热情/心流与情绪动态表达耦合](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.206-flow-and-emotion-expression-coupling.md) | 主会话复审通过，待实机验收 |
| 3.207 | D343、D344 | [拟人行为第四梯队：自主未完之事（Open Loops）与空闲冲动竞争仲裁器](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.207-open-loops-and-impulse-arbiter.md) | 返工与 D344 离线复审通过，待实机验收 |
| 3.208 | D345 | [伪 CLI 分页视野、`focus` 器官精选工作记忆、Prompt 缓存分层排序与唤醒收口大厅](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.208-pseudo-cli-viewport-focus-memory-and-wakeup.md) | 二次返工完成，待实机验收 |
| 3.209 | D345 | [前端观察页「伪 CLI 窗口」实时快照与 `focus` 器官联动](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.209-monitor-pseudo-cli-window-and-focus-ui.md) | 二次返工完成，待实机验收 |

### 3.210–3.224 · 熔断隔离、回复延迟治理与收件箱原生视口解耦（D346–D360）

| 步骤 | 决定 | 任务单 | 状态 |
|---|---|---|---|
| 3.210 | D346 | [模型级熔断隔离](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.210-model-circuit-breaker.md) | 复审通过，待实机验收 |
| 3.211 | D347 | [收件箱去重查询改走表达式索引](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.211-inbox-dedup-indexed-lookup.md) | 复审通过，待实机验收 |
| 3.212 | D348 | [月度账本求和改走覆盖索引](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.212-ledger-month-budget-index.md) | 复审通过，待实机验收 |
| 3.213 | D349 | [回复再审哨兵只认完整包裹](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.213-reply-review-sentinel-strict.md) | 复审通过，待实机验收 |
| 3.214 | D350 | [表情选择取消等待加超时](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.214-emoji-cancel-bounded-wait.md) | 复审通过，待实机验收 |
| 3.215 | D351 | [回复链路端到端计时与网关等待计时](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.215-reply-chain-end-to-end-timing.md) | 复审通过，待实机验收 |
| 3.216 | D352 | [高优先级来信快速通道](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.216-priority-inbox-fast-path.md) | 复审通过，待实机验收 |
| 3.217 | D353 | [规划工具与再审的墙钟预算及群聊翻阅可配置](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.217-planner-review-budgets-and-idle-config.md) | 复审通过，待实机验收 |
| 3.218 | D354 | [人物画像召回、人际口径统一与自我回忆修复](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.218-people-profile-recall-and-memory-alignment.md) | 复审通过，待实机验收 |
| 3.219 | D355 | [伪 CLI 视口富化同步、大厅空闲唤醒解锁与主动进房后置记账修复](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.219-viewport-enrichment-lobby-wakeup-and-entered-delivery.md) | 复审通过，待实机验收 |
| 3.220 | D356 | [语言学习采样与在线表对齐、Worker 跨线程治理及运行期可靠性修复](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.220-language-runtime-worker-bridge-and-reliability.md) | 复审通过，待实机验收 |
| 3.221 | D357 | [中文错别字字频量纲与候选排序修复](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.221-chinese-typo-frequency-scale-and-ranking.md) | 复审通过，待实机验收 |
| 3.222 | D358 | [Planner 三次纠错机会与独白去限制](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.222-planner-retry-budget-and-free-monologue.md) | 复审通过，待实机验收 |
| 3.223 | D359 | [回复前检索热路径性能修复（表达索引缓存、画像批量枚举、单工具预算）](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.223-reply-retrieval-hot-path-performance.md) | 复审通过，待实机验收 |
| 3.224 | D360 | [收件箱原生视口翻页、时间线瘦身、旧消息时效治理与自动引用实时重算](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.224-inbox-native-viewport-and-timeline-slimming.md) | 待评审 |
| 3.226 | D145、D340、D345、D355、D360 | [大厅、收件箱和精选工作记忆行为修复](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.226-conversation-behavior-fixes.md) | 复审通过，待实机验收 |
| 3.227 | D362 | [后端架构复审与职责收口](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.227-backend-modularity.md) | 待实现 |
| 3.228 | D363 | [会话媒体与 QQ 头像持久化](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.228-persistent-media-cache.md) | 已实现，待实机验收 |
| 3.229 | — | [回复链路无声结束与收件箱实时活动刷新](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.229-reply-chain-silence-and-inbox-live-refresh.md) | 已合入，待实机验收 |
| 3.230 | D364 | [旧迁移语料与梗百科插件](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.230-language-and-meme-wiki.md) | 已合入，待实机验收 |
| 3.231 | D365 | [收件箱头像稳定地址与浏览器缓存](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.231-avatar-cache-by-account.md) | 待评审，待实机验收 |
| 3.232 | D366 | [视觉图片识别并行与规划器直传](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.232-parallel-vision-input.md) | 完成（维护者已验收） |
| 3.233 | D367 | [提高自动补发表情的默认语义门槛](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.233-emoji-followup-threshold.md) | 已完成 |
| 3.234 | D368 | [空闲活动与聊天疲劳](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.234-activity-and-fatigue.md) | 已完成 |
| 3.235 | D369 | [开发手册与公共资源复用](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.235-developer-handbook.md) | 已完成 |
| 3.236 | D370 | [QQ 聊天记录查询](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.236-qq-chat-history.md) | 已合入，待实机验收 |
| 3.237 | D371 | [QQ 合并转发阅读](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.237-qq-forward-reading.md) | 已完成，维护者已验收 |
| 3.238 | D372 | [长期记忆筛选与卡片维护](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.238-long-term-memory-filter-and-ui.md) | 已完成（维护者已验收） |
| 3.239 | D373 | [规划器回忆与长期记忆衰减](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.239-planner-memory-retention.md) | 验收通过 |
| 3.240 | D374 | [运行时重复告警与延迟修复](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.240-runtime-failures.md) | 验收通过 |
| 3.241、3.242 | D375–D377 | [空闲联想、内心独白与观察页待办事项](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.241-associative-thoughts.md)、[总览和观察页分区加载与焦点批读](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.242-responsive-console.md) | 验收通过 |
| 3.243、3.244 | D378、D379 | [高优先级跨会话插队与恢复](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.243-priority-session-stack.md)、[模型按配置重试](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.244-model-retry.md) | 用户验收通过 |
| 3.245 | D380 | [对话疲劳](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.245-chat-fatigue.md) | 离线验收通过，待实机验收 |
| 3.246 | D381–D392 | [架构治理与商业交付准备](tasks/3.246-governance.md)：状态归属、原件有效期、恢复演练、回执隔离、耐久采样与发布证据 | A–E 离线通过，F、G 进行中。D392 迁移强退和热日志恢复本机回归通过；`0191e19b` Windows 完整 pytest 6237 通过、2 跳过，严格发布门禁通过。`fd5ff5c9` 24 小时采样完整（1440 窗、8,818,697 请求、零非 2xx），但 74 窗写入超 250ms、峰值 10,084.2ms，耐久性能未通过。按用户决定，3.246 暂停至 Phase 3 其余功能完成，再继续长尾、耐久与总发布验收；其余缺口为 worker 健康、许可审查、净机升级回滚、未覆盖专项及维护者实机验收。 |
### Phase 4 · 双手
**目标**：在它自己的电脑上动手做事。
**交付**：
- <del>搭建它自己的电脑：Hyper-V 虚拟机</del>打算先让其操控本地主机
- 接入 Windows-MCP；"接口和命令行优先、图形界面兜底"的行动策略
- 看图器官（优先本地视觉模型）
- 权限等级和审批完整上线

**验收**：
1. 能在自己的电脑上完成一个多步骤任务，比如查资料并整理成笔记；
2. 高风险动作被拦截并请示；
3. 急停立即生效。

### Phase 5 · 外包与成长
| 步骤 | 交付 | 状态 |
|---|---|---|
| 5.1 | [本地技能目录](tasks/5.1.md) | CLI 源码验收通过 |

**目标**：把专业工作外包给其他 agent；自己写技能，让其他agent给自己写插件。
**交付**：

- 外包机制：派发、跟踪、验收、汇报
- 技能系统（SKILL.md 格式）
- 自我进化四级流程（四级走 git 分支 + 测试 + 用户审核）

**验收**：

1. 能把一个编程任务交给外部 agent，并验收结果；
2. 能从一次成功的经历中总结出技能，下次复用，并记录成功率。
### Phase 6 · 互联网生活
**目标**：像人一样参与互联网生活。

**候选内容**（到时逐个立项）：

- 和用户一起玩 Minecraft（Mindcraft）
- 它自己的平台账号（遵守平台规则，表明 AI 身份）
- 帮用户比价省钱（只出建议）
- 它自己的长期小项目

**验收**：逐个项目另定。
