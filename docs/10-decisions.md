# 10 · 决策记录与待定问题

> 记录做过的决定和理由，以及还没定的事。
> 推翻旧决定时，不删原条目，而是追加新条目，并注明"取代 Dxx"。
> 早期决策 D1–D200 已无损归档至 [decisions-archive-d1-d200.md](decisions-archive-d1-d200.md)，D201–D300 已无损归档至 [decisions-archive-d201-d300.md](decisions-archive-d201-d300.md)；按 D311 规则，活跃决策每满 100 条归档一卷。

## 快速索引与常驻底线

| 主题 | 关键决定 | 归属位置 |
|---|---|---|
| 运行时并发与故障定位 | D374 | 本页 |
| 联想独白与待办事项 | D375、D376 | 本页 |
| 总览与观察页分区加载 | D377 | 本页 |
| 高优先级跨会话插队与恢复 | D378 | 本页 |
| 模型重试与熔断计数 | D379 | 本页 |
| 对话疲劳 | D380 | 本页 |
| 架构治理与商业交付证据 | D381, D383, D384, D385, D386, D387, D388, D389, D390, D391, D392 | 本页 |
| 分段回执、耐久采样与发布数据有效性 | D382 | 本页 |
| 空闲活动与疲劳 | D368 | 本页 |
| 核心原则（独立进程/无装饰/器官只给建议/时钟/数据根目录） | D1, D5, D6, D26, D28, D31, D38 | [归档 D1–D200](decisions-archive-d1-d200.md) |
| 开发与交付流程（设计-实现-复审/不兜底/小步合入/模型分工） | D75, D77, D78, D102–D104, D112 | [归档 D1–D200](decisions-archive-d1-d200.md) |
| 记忆与学习（工作记忆边界/Reranker/混合召回/语料策展/`focus` 精选工作记忆/在线学习对齐） | D125, D218, D293, D294, D296, D336, D337, D345, D356, D359, D360, D372, D373 | 归档 + 本页 |
| 人际、独白与表达（社交账本/内心独白/会话提示/语气纠错/画像召回与人际口径/错字字频） | D295, D297–D299, D301–D304, D309, D320, D354, D357, D358 | 本页 |
| 拟人行为与活跃内驱（预期差/多目标/厌倦/昼夜/全局无聊/心流耦合/唤醒极简收口大厅） | D338, D341–D345 | 本页 |
| 规划器子代理与后台非阻塞派发（主规划器瘦身/单轮并发+等待/依赖开关） | D339 | 本页 |
| 规划器模拟平台前端 UI（伪 CLI 分页视野/全平台目录/原生动作/观察页伪 CLI 窗口/视口同步与唤醒） | D340, D345, D355, D360 | 本页 |
| 平台与 QQ 空间（QZone 通道/预授权/Gallery 图库/表情与动图发送/头像缓存身份） | D300, D305, D306, D331, D363, D365, D367, D370, D371 | 本页 |
| 主机、迁移与并发（Alembic/WAL 备份/host-worker/门闩） | D246–D248, D272–D273 | 本页 |
| 插件宿主与安全边界（UI 扩展点/后端能力/摘要绑定） | D263–D268, D364 | 本页 |
| 前端体系、材质包与排版几何（像素暖纸/动效/通用素材库/布局标尺） | D288–D291, D307, D308, D310, D316, D318, D319, D321–D330, D332–D335 | 本页 |
| 开发手册、文档卫生、后端治理与接口契约 | D311, D312, D317, D362, D369 | 本页 |
| 验收口径、Phase 4 双手沙箱与 Manual/Auto/Bypass、Phase 5 技能审核 | D313, D314, D315 | 本页 |
| 模型管理与熔断（三层配置/思考等级/按模型熔断） | D30, D148, D346 | 归档 + 本页 |
| 回复链路延迟治理（去重索引/账本索引/端到端计时/快速通道/预算/检索热路径） | D347–D353, D359, D361 | 本页 |
| 视觉请求与后台图片描述并发 | D185（归档）, D366 | 归档 + 本页 |

---

## 待定

| 编号 | 问题 | 什么时候定 |
|---|---|---|
| Q1 | 行为风格和表达风格的初稿 | 随时，在 `config/identity.toml` 里填写 |
| Q2 | 各器官用哪家的模型、哪个 API key | Phase 0 步骤 0.5 时用 `aureus keys set` 录入（D36） |
| Q3 | QQ 官方机器人的接入细节：开发者认证、消息回调是否需要公网地址 | Phase 3 |
| Q4 | 手机在外面时，怎么安全地访问网页通道 | Phase 1 先只用局域网，Phase 3 评估 |
| Q5 | 核心长期放在哪台机器：笔记本（有显卡，但会合盖睡眠），还是常开的小主机（24 小时在线，但没显卡）？ | Phase 2 之后 |
| Q6 | 要不要开启"用户状态"信号（涉及隐私） | Phase 2 之后 |
| Q7 | 它自己的电脑用 Hyper-V 虚拟机，还是一台旧电脑 | Phase 4 |
| Q8 | 外包用哪个 agent，费用怎么算 | Phase 5 |
| Q9 | 数据备份放哪里（另一块硬盘、加密网盘……） | Phase 1 |
| Q10 | 兴趣种子：它一开始对什么感兴趣（影响闲时探索）（已定，见 D79：用户在 identity.toml 写起始兴趣，它从和用户的聊天里按规则增删改，每次留痕） | 已解决 |
| Q11 | 好感 `affinity` 从哪里来（已定，见 D66：初值 + 互动量 + 互动好坏，满分 100，越高越难涨、越低越难跌）；动物由用户手动建档（D44） | 已解决 |

---

## 活跃决策（D301 起）

### D301 · 3.155 记忆纠错后自动画像刷新的分层发布规则（2026-12-05）

维护者拍板 3.155 方案 A：记忆纠错标脏受影响人物后，后台消费 `memory_stale_marks` 由 `summarizer` 基于最新有效事实重新生成该人物的自动画像：一、对**无人工覆盖正文**的人物，新自动画像直接生效发布，同时保留旧版快照与审计链支持一键回退；二、对**已有维护者人工覆盖正文**的人物，绝不覆写人工正文，仅保存待确认草稿并在控制台人物详情/检修处提醒维护者审核采用或忽略；三、受 `OVERDRAFT` 与可选预算约束，生成失败保留标脏等待后续重试，不静默清除标脏。实现见 [3.155](tasks/3.155-hybrid-memory-and-self-correction.md)。

### D302 · 3.156 QQ 多人批次初次规划的关系块选人与预算分配（2026-12-05）

维护者拍板 3.156 方案 A 并明确优先级：在 QQ 多人批次初次 Planner 尚未选定回复对象时，从本批已认识的候选发言人中**按好感度（`affinity`）从高到低优先选取最多 2 位**，平分独立 350 字关系预算（每人最多约 175 字，整条裁剪），每人提供 1 行精简版（关系温度/冷落摘要 + 最多 1 条临期线头）供 Planner 选人与拿捏态度；同好感按最近发言时间决胜。选定回复对象后，仍向 Replyer 组装该单人的完整 350 字关系块。实现见 [3.156](tasks/3.156-social-ledger-and-budget.md)。

### D303 · 3.157 `self_talk_continuation` 续话反馈的真实对外行动锚点（2026-12-05）

维护者拍板 3.157 方案 A：`self_talk_continuation` 反馈专门绑定在既有 `followup_seconds` 定时回看触发后，由 Planner 在未收到新消息的情况下**主动追发「续一句回复」的真实平台投递回执**上（私密内心独白不触发）。追发段确认送达后登记预期，在 `dialogue_feedback_window_seconds` 窗口内收到同会话对方真实接话则自动结算 `SUCCESS`，超时无回应结算 `FAILURE`，真实汇入 `FeedbackStore` 自信与心情调节。实现见 [3.157](tasks/3.157-curation-memes-feedback-persona.md)。

### D304 · 3.160 夜间沉淀笔记读取近 24 小时旧记忆正文的边界（2026-12-05）

维护者拍板 3.160 方案 A：遵循 D218「记忆完整性优先」，夜间沉淀生成允许读取近 24 小时内有效且未撤权的 3.155 旧摘要与旧事实正文作为输入材料（不限于计数），要求 `summarizer` 提炼高层次抽象收获、不照抄原始聊天逐字稿。沉淀记录留存引用的来源 ID 列表；次日白天首拍注入工作记忆前重核关联来源是否已被撤权或移除，若来源已全部撤权则不注入该段沉淀（不删除只追加时间线原件）。实现见 [3.160](tasks/3.160-expression-polish-typo-and-nightly-reflection.md)。

### D305 · 3.161 QQ 空间公开写入采用「开关 + 冷却即预授权」（2026-12-05）

维护者拍板 3.161 方案 A：QQ 空间的公开发说说、评论与删除己方说说，不再做逐条控制台人工弹窗审批，改用「显式开关 + 每日上限与冷却即预授权」模式——维护者显式打开 `qzone.enabled` 以及对应的 `qzone.post_enabled` / `qzone.comment_enabled` 并配置每日上限与冷却后，即可向 Planner 开放 `qzone_post`、`qzone_comment`、`qzone_delete_post` 运行时工具入口。所有公开写入必须基于真实经历、受每日上限/冷却/预算/急停硬约束，并完整写入 `qzone_action_ledger` 与时间线审计；未开对应开关时仍硬拒绝。实现见 [3.161](tasks/3.161-qzone-platform-and-qq-like.md)。

### D306 · 3.161 Bot 个人工作目录与 `Gallery` 公开空间图库（2026-12-05）

维护者拍板 3.161 QQ 空间公开发帖的图片素材授权规则：严禁把私聊或群聊中的聊天图片授权延伸至公开空间；改为由用户在设置中显式为 Bot 开辟一块「个人工作目录」（用户自选本机路径，留空表示未开辟），配置生效后在其下自动创建 `Gallery/` 子目录作为 Bot 维护的公开图库。决定：一、当前阶段仅允许用户手动向 `Gallery/` 目录投放图片文件（做好路径边界校验，禁止越界读取目录外文件）；二、`Gallery/` 目录下的合法图片均视为已获公开空间发布授权的素材，可供 `qzone_post` 在发说说时按需选用配图，仍受既有的每日配额、冷却、预算与急停约束；三、后续阶段（Phase 4 联网与双手能力上线后）计划进一步允许 Bot 自主从网络收集图片素材存入 `Gallery/`。实现见 [3.161](tasks/3.161-qzone-platform-and-qq-like.md)。

### D307 · 3.151 恢复模型测速右上角通知（2026-12-05）

维护者要求恢复模型库右上角悬浮卡片、淡入淡出与消失进度条。模型测速沿用 3.151 之前的 React 控制台时长，通过 5 秒、失败 8 秒。已打开的测速详情独立保留。此处修订 3.151 的页内结果与报告驻留行为。详见 [模型测速通知实机跟进](tasks/3.151-model-probe-notice-followup.md)。

### D308 · 3.153 切页首屏就绪后自上而下模糊淡入（2026-12-05）

维护者要求切换页面时先显示原有背景，等待新路由及首屏数据就绪并渲染稳定，再从上到下逐渐模糊淡入。沿用 1500ms 与 5px 模糊，保留减少动态效果设置。详见 [切页入场实机跟进](tasks/3.153-route-entrance-followup.md)。

2026-12-05 修订：内容就绪后先用约 200ms 整体淡入骨架屏，再用约 500ms 自上而下揭示内容。模糊跟随揭示边缘，只覆盖新出现的约三行，越靠近边缘越模糊。详见 [切页骨架屏与逐行揭示](tasks/3.153-route-skeleton-followup.md)。

2026-12-05 再修订：整块遮罩会让背景一起被拉下。维持背景与页面坐标，保留约 200ms 骨架入场，实际内容分组按纵向位置在原位错峰模糊淡入，约 500ms 完成。详见 [切页内容原位模糊淡入](tasks/3.153-route-content-fade-followup.md)。

### D309 · 3.158 以内心独白交接回复方向（2026-12-05）

维护者要求用内心独白完全取代回复参考，并同步「调用详情」。Planner 选择回复时，用本次 `reply` 的第一人称独白说清想表达的意思。Replyer 以这条独白为当前表达方向，可重新组织措辞；最近独白继续作为语境。回复交接不再输入旧 `reply_reference`，也不再把 `intent`、`reason` 当成另一套写作方向。是否对 Bot 发言、篇幅、引用等控制字段沿用原协议。关闭内心独白开关时只使用本次回复的独白，不保留独白历史或写入私有独白事件。控制台通过实时快照和当前轮已授权的私有独白事件展示独白，旧时间线事件保留原样。实现见 [3.158](tasks/3.158-inner-monologue-and-planner-slimming.md#d309-回复交接跟进)。

### D310 · 3.162–3.165 前端架构重组、通用功能素材库、结构化动效与用户自定义材质包（2026-12-05）

维护者拍板对控制台前端进行整体架构重组，建立按功能分类的通用素材库与结构化动效体系，使业务页面只负责排版与交互、同类部件关联到同一份素材，并支持用户自定义完整级材质包。决定：

1. **三层解耦架构**：将 `frontend/aureus-console` 明确分为「材质包层（设计变量、表面材质槽位、九宫格贴图、图标、字体、动效预设/关键帧）」→「通用功能素材库层 `src/ui/`（按功能分类的 6 大类部件、语义图标注册表、结构化动效预设库）」→「页面布局层 `src/routes/`（只写排版与业务逻辑，严禁写控件皮肤、硬编码色值或散落 `@keyframes`）」。
2. **内置默认材质包**：保持现有「暖纸像素手作 + 立体按钮」观感（承接 D288/D289/D290/D291/D307/D308）作为内置不可删除默认包 `builtin-warm-paper`，作为全部缺省槽位与安全回退基线。
3. **完整级材质包自由度与安全边界**：支持覆写颜色、字体、圆角/阴影、九宫格切片贴图（`9-slice` / `border-image`）、背景纹理、图标集以及动效预设/参数/CSS `@keyframes`（始终强制遵守 `prefers-reduced-motion`）。材质包只允许声明式静态资源（`.json` / `.css` / 图片 / 字体），严禁携带或执行任何 JS，严禁外链 CSS/SVG 资源、危险协议与路径穿越。
4. **三大专属可视化页面纳入范围**：总览状态盘（`/overview`）、器官连接板（`/organs`）、关系图谱（`/memory/graph`）的外围壳体、按钮、抽屉与表单全部收口至 `src/ui/`；核心专属画布保留各自布局，但将配色、字体、九宫格贴图（如 `organ-tile.png`）与动效参数接入材质槽位，随材质包联动换肤。
5. **学习工作台边界**：`frontend/maibot-learning` 本批不重写内部组件，仅保持既有 Shadow DOM `--workbench-*` 变量映射不回归，留待后续独立重写。
6. **材质包存放、全局持久化与管理方式**：用户材质包存放于 `<数据根目录>/themes/<pack_id>/`（遵循 D28/D31/D38，随 `aureus export` / `import` 携带）；激活包 ID 通过 `[web] theme_pack` 全局持久化，跨浏览器/设备同步且未登录 `/auth` 页同样生效；单模式材质包遇到不支持的亮/暗模式时自动回退默认包对应模式而不强锁主题；支持手动放目录与设置页 `.zip` 上传安装、默认模板导出、切换、删除、损坏包明示报错与一键恢复默认；设置页常驻「部件与动效实时预览画廊」。
7. **四步接续实施**：拆分为 [3.162](tasks/3.162-frontend-ui-and-motion-kit.md)、[3.163](tasks/3.163-frontend-route-migration.md)、[3.164](tasks/3.164-frontend-architecture-guardrails.md)、[3.165](tasks/3.165-user-theme-packs.md) 逐项实现、复审并串行合入本地 `main`。

### D311 · 核心工程文档防膨胀规则与检查门禁（2026-12-05）

针对交接文档、路线图与决策记录随迭代持续膨胀、拖慢新会话上下文加载的问题，确立防膨胀硬约束：

1. **`docs/handoff.md` 必须重写而非追加**：只保留当前主线基线、待实机验收观察点、下一步实施队列与当前已知坑，总行数上限 **120 行**；历史记录留在 Git 历史中。
2. **`docs/08-roadmap.md` 只保留结构化阶段表**：只维护各阶段目标、步骤状态表与验收标准，禁止在正文插入日期流水账段落，总行数上限 **420 行**。
3. **`docs/10-decisions.md` 分卷归档与顶部索引**：顶部维护按主题分类速查索引，活跃决策每满 100 条归档一卷（如 `docs/decisions-archive-d1-d200.md`），主文件活跃条目上限 **130 条**并保持纯 CRLF 换行。
4. **自动化门禁**：新增 `scripts/check_docs_hygiene.py` 校验上述规则，并在 `AGENTS.md` 登记为文档修改必跑项。

### D312 · 后端结构化治理、配置单一来源、SQLite 基类与防膨胀门禁（2026-12-05）

在前端架构重组（3.162–3.165）完成后，按序执行 5 项后端结构化治理与工程提质任务（3.166–3.170），为 Phase 4（双手与工具审批）清理中枢拥堵：

1. **[3.166](tasks/3.166-web-app-context-and-frontend-build-workflow.md)**：将 `web/server.py` `create_app` 的 64 个零散参数收口为分组上下文 `WebAppContext`；同时落地 `scripts/build_console.py`，明确日常源码提交不混入 `static/console` 哈希构建产物。
2. **[3.167](tasks/3.167-heartbeat-and-conversation-decomp.md)**：将 `Heartbeat`（5,565 行 / 50 参数）拆分为调度核心与夜间、主动社交、空闲行为、画像记忆四个协作器及分组依赖包；将 `ConversationFlow`（2,669 行 / 29 参数）拆分为规划、回复投递、反馈记账三块协作模块。
3. **[3.168](tasks/3.168-sqlite-store-base-and-large-stores-split.md)**：基于 `aureus/common/sqlite.py` 抽象 `SqliteStoreBase` 统一连接、只读与写事务规范；并按存储层/策略层拆解 `llm_adapter.py`、`language.py`、`emoji.py`、`index.py` 四大肥文件。
4. **[3.169](tasks/3.169-config-metadata-single-source.md)**：在后端 `config.py` 通过 `ConfigFieldMeta` 统一声明配置项中文标题、提示、分组、生效方式与枚举标签，通过 Schema 接口下发前端设置页自动渲染，消除“加配置改四处”的维护税。
5. **[3.170](tasks/3.170-backend-architecture-guardrails.md)**：在 `pyproject.toml` 为 `aureus.tools` 补齐 `import-linter` 架构规则；新增带棘轮基线的 AST 结构防膨胀门禁 `scripts/check_backend_guardrails.py`（限制单文件行数、单类方法数、函数参数数），并将文档与后端门禁接入 `scripts/check.py`。

### D313 · 控制台浏览器验收口径与嵌套 Escape 行为收口（2026-12-06，修订 D257）

维护者对 3.166 遗留的三项待设计问题拍板（均选推荐方案）：

1. **设置页首屏计时**：「登录回跳」与「已登录直达设置页」拆成两条独立验收。已登录直达设置页以「首屏内容可见 ≤ 1,000 ms」为主门槛；含 D308 切页揭示解除 `inert` 的「可交互时间」另设门槛 ≤ 1,500 ms。登录回跳只验功能正确，不套 1 秒首屏门槛。
2. **观察页缓存零请求**：`/monitor` 的「20 轮切页零额外 GET」验收限定在 10 秒缓存有效期内（测试用固定时钟验证缓存期内 0 额外请求，另验证超过 10 秒后会正常刷新一次），缓存 TTL 保持 10 秒不变，不为凑测试拉长数据陈旧时间。
3. **嵌套 Prompt 预览 `Escape`（取代 D257）**：正式采用 3.151 的逐层关闭——按一次 `Escape` 只关闭最顶层的 Prompt 预览弹窗，保留父级器官编辑器抽屉及未保存草稿；再按一次才关闭抽屉。旧测试断言同步更新。

### D314 · Phase 4「双手」本地主机受限沙箱与三级自动放行策略（2026-12-06）

维护者拍板 Phase 4 的执行环境、权限边界与自动放行模式：

1. **执行环境**：Phase 4 优先采用**本地主机受限沙箱**，不再强制先搭 Hyper-V 虚拟机或独立电脑（同步修订 `docs/02-architecture.md` 第 7 节与 `docs/06-safety.md` 第 4 节）；保留日后迁入独立主机或虚拟机的扩展位。
2. **权限分级与首个真实 L3**（沿用 `06-safety.md` 的 L0–L4，数字越大风险越高）：
   - **L2（只读感知）**：读白名单目录、窗口与屏幕只读截图感知、联网只读检索；
   - **L3（受控写入与本机操控）**：首个真实 L3 动作为「在 Bot 个人工作目录内写文件，或执行受限白名单命令、受控 MCP 动作」；
   - **L4（永远拒绝）**：访问系统关键目录，读写密钥、凭据与私人聊天库，未授权删除或覆盖用户数据，绕过权限与安全网关。
3. **三级自动放行策略**（仿主流 Agent 软件），在控制台设置页配置执行策略 `Manual` / `Auto` / `Bypass`：
   - `Manual`：所有 L2、L3 行动都需网页人工确认；
   - `Auto`（默认）：L2 只读与白名单行动自动放行并留痕，L3 行动逐次网页弹窗审批；
   - `Bypass`：自动放行 L2 与 L3、免去逐次弹窗；切入 `Bypass` 必须再输一次当前网页密码并显示明确风险提示。
   - 无论哪一级，都**不得绕过** L4 永远拒绝、急停、月度预算硬上限和时间线完整留痕；未登记等级的行动一律拒绝。
4. **急停生效点**：急停触发时立即终止正在运行的命令子进程并取消后续 MCP 步骤，在时间线记录中止事实；已发生的不可逆本机结果如实报告，不伪造回滚。

### D315 · Phase 5 技能系统审核机制、独立成功率口径与风险编号统一（2026-12-06）

维护者拍板 5.1 遗留的技能系统规则，实施排在 Phase 4 核心闭环跑通之后：

1. **风险编号唯一标准**：全项目只用 `06-safety.md` 的 L0–L4（L4 永远禁止）。`16-organ-architecture.md` §7.4、§7.6 里反向的 L0–L3 编号和「未经审核热装载执行 Python 代码」的旧草稿作废。
2. **技能生命周期**：草稿 → 维护者显式审核并登记来源后启用 → 版本只追加，不静默覆写历史版本；未审核草稿不对 Planner 开放执行。
3. **独立成功率口径**：技能成功率不复用 `FeedbackStore.confidence()` 的带先验滑动窗口，单设执行成功与失败计数和最近成功率账本。
4. **排期**：先做 Phase 4，技能执行与外包留到双手跑通之后。

### D316 · 前端全局排版几何体系、通用布局积木与间距/字号门禁（2026-12-06）

在 `3.162–3.165` 统一「材质与控件零件」之后，进一步统一控制台 `frontend/aureus-console/` 的「排版几何」（页边距、版心宽度、区块间距、标签对齐与字号档位），避免各路由手写像素造成页面切换时对齐与留白不一致：

1. **语义化布局标尺与全局密度**：在 `frontend/aureus-console/src/ui/tokens.css` 新增层级化布局 CSS 变量（`--layout-page-x/y`、`--layout-width-standard/wide/full`、`--layout-header-gap`、`--layout-section-gap`、`--layout-card-pad`、`--layout-card-gap`、`--layout-stack-gap`、`--layout-inline-gap`、`--layout-row-pad-y/x`、`--layout-label-col`），并提供三档全局密度（`compact` / `comfortable` 默认 / `spacious`，由 `localStorage` 持久化并在设置页外观区切换、`DesignGallery` 预览）。
2. **外壳收敛**：清除 `shell.css` 中按 `[data-page='...']` 散落的硬编码宽度与页边距补丁，统一改为 `data-layout-width="standard|wide|full"` 与 `data-layout-bleed="true"`，并让骨架屏共用同一套 `--layout-*` 标尺以消除切页跳动。
3. **通用布局积木**：在 `src/ui/` 新增 `PageFrame`、`Stack`、`Inline`、`Grid`、`FormRow`（经 `src/ui/index.ts` 导出），与现有 `ui.css` 容器一起消费 `--layout-*` 变量。
4. **路由清零与护栏升级**：将 `src/routes/` 的硬编码间距和字号迁移到全局布局/字号变量；在 `scripts/check-ui-guardrails.mjs` 新增 `no-hardcoded-spacing` 与 `no-hardcoded-font-size` 两条门禁（精确豁免 `0`、`auto`、`1px`/`2px` 边框或像素对齐微调及登记在 `check-ui-guardrails.config.json` 的极少数图形例外）。`frontend/maibot-learning/` 仍按 D310 暂不动。详情见 [3.173](tasks/3.173-frontend-layout-geometry-and-guardrails.md)。

### D317 · 前后端接口契约单一真相源（OpenAPI 自动生成 TypeScript 类型与漂移门禁）（2026-12-06）

为消除后端 200+ 路由与前端手写请求类型之间的隐性漂移风险，建立从后端 Pydantic 模型到前端 TypeScript 类型的单向自动化契约管道：

1. **离线确定性生成与校验**：新增 `scripts/export_openapi.py`（不启动网络服务、不触碰 `aureus_home/` 或密钥），从 FastAPI `app.openapi()` 导出标准化 `frontend/aureus-console/src/lib/generated/openapi.json`，并用零外网依赖的内置生成器生成 `frontend/aureus-console/src/lib/generated/api-types.ts`；支持 `--check` 漂移检测，重复执行产物字节级一致。
2. **首批核心路由试点**：先为 4 组高频核心接口（认证会话、概览/健康状态、配置 Schema 与材质包、监控与器官读接口）补齐后端 Pydantic `response_model` 与请求体模型（保持现有 JSON 字段名与状态码完全向后兼容）；前端新增 `src/lib/typed-api.ts` 基于现有 `apiData` 封装零运行时开销的类型安全调用助手并迁移上述 4 组调用。
3. **长期演进约束与门禁**：后续所有新增后端 API 路由（含 Phase 4/5）必须声明 Pydantic `response_model` 与请求体模型；`scripts/check.py` 接入 `export_openapi.py --check`，防止修改后端接口后忘记同步前端契约。详情见 [3.174](tasks/3.174-api-contract-openapi-ts-codegen.md)。

### D318 · 主控制台前端深度收口（积木普及、圆角/层级/阴影门禁、断点与旧样式清理）（2026-12-06）

在 `3.173` 统一全局排版标尺之后，对主控制台 `frontend/aureus-console/` 进行最后一次全站结构性收干，使新页面开发完全摆脱手写布局与散落样式规则：

1. **布局积木普及**：将 `3.173` 新增的 `PageFrame`、`Stack`、`Inline`、`Grid`、`FormRow` 推广到高频路由页面（设置、器官、模型、总览、监控、插件、人设、密钥等），压缩路由 CSS 中重复的 flex/grid 壳子与行对齐样式。
2. **圆角、层级与阴影 Token 化与门禁**：在 `src/ui/tokens.css` 补齐语义化 `--radius-*`、`--layer-*`、`--shadow-*` 变量；清零全站路由与外壳中手写的 `border-radius`、`z-index` 与 `box-shadow`；并在 `scripts/check-ui-guardrails.mjs` 新增 `no-hardcoded-radius` 与 `no-hardcoded-z-index` 门禁。
3. **响应式断点收敛**：全站 `@media` 宽度断点统一收口为 `820px`（移动端/窄屏）与 `640px`（小屏，宽屏多栏折行统一 `1100px`），清除 `680px`、`600px`、`1101px` 等散落阈值。
4. **旧壳残余样式清理**：移除 `routes/console-pages.css` 中与路由 CSS 重复定义、靠加载顺序覆盖的旧规则（如重复的 `.console-timeline-*`），清理 `styles.css` 中已无调用的旧按钮/旧表单兜底规则。详情见 [3.175](tasks/3.175-frontend-console-deep-unification.md)。

### D319 · 学习工作台功能等价重写并入主控制台架构（修订 D310 暂缓条款）（2026-12-06）

修订 D310 中关于 `frontend/maibot-learning/` 暂缓处理的决定，将学习工作台完整并入主控制台 `frontend/aureus-console/`，彻底消除两套前端并存的架构割裂：

1. **功能 100% 等价迁移**：将原 `maibot-learning` 的四大业务子域（学习总览/文本学习、表情包管理与审批、表达方式与质检/向量/聚类、黑话管理）完整重写为 `frontend/aureus-console/src/routes/learning/` 原生路由模块，后端接口保持完全兼容。
2. **架构与素材库完全统一**：统一采用主控制台的 `src/ui/` 部件与布局积木、`tokens.css` 语义变量、`lib/api.ts`、`@tanstack/react-query` 与三档排版密度，严格通过 `3.175` 升级后的全部 `check:ui` 门禁，严禁搬运旧 `index.css` 或行内 `style={{}}`。
3. **UI 设计解耦**：本阶段只追求「功能齐全 + 架构与素材统一 + 数据 hook 与展示层解耦」，不做复杂定制视觉，为维护者后续交由专业 UI 设计 AI 调整版面提供干净底座；验收后下线 `learning-host.tsx` 外挂加载与旧构建产物依赖。详情见 [3.176](tasks/3.176-learning-workbench-console-rewrite.md)。

### D320 · Planner 工具参数归一化补全与 2 次纠错重试机制（2026-12-06）

针对 Planner 调用工具时因参数格式差异或缺少第一人称 `monologue` 导致单次校验失败即中断整轮规划的问题，补全显式归一化与有界纠错重试：

1. **全量工具参数归一化补全**：在 `aureus/heartbeat/planner_arguments.py` 为 3.158/3.159/3.161 新增的 9 个工具与既有工具补全 `_KNOWN_FIELDS`（含 `monologue`）及 `_INT_FIELDS`；新增空白可选字段清理、`reply.target_record_id` `"m123"` 前缀转换、`manage_session_notes.evidence_ref` 编号补全、QQ/空间 ID 整数转字符串及 `unlike` 布尔字符串转换，同时保持 Pydantic 严格校验与安全边界不变。
2. **Schema 说明与 2 次纠错重试**：在 `aureus/heartbeat/planner_tools.py` 明确 `monologue` 须为 1–160 字第一人称自白；`PlannerToolLoopConfig` 新增 `max_error_retries: int = 2`（`legacy_mode` 保持 `0`）；对 `ValidationError`、`tool.handle()` 返回 `None`、合法 `call_id` 的未启用工具及 `tool_calls_invalid`（非 `legacy_mode`）回填不含聊天原文的脱敏纠错提示并重试，第 3 次失败终止；安全拒绝、失权、取消与轮数/调用上限仍立即终止或抛出。详情见 [3.177](tasks/3.177-planner-tool-arg-validation-and-retry.md)。

### D321 · 默认内置材质与 16×16 像素图标视觉打磨（2026-12-06）

在 `3.173` / `3.175` / `3.176` 完成前端结构、布局标尺与学习工作台统一后，面向高审美前端模型（MiniMax）立项默认内置视觉材质与像素图标的整体打磨，严格限定只改统一皮肤与图标表、不改架构与布局：

1. **默认内置材质双模式打磨**：直接升级默认内置材质（`src/ui/tokens.css` 语义色/投影/纹理、`src/ui/surfaces.css` `--mat-*` 材质槽位、`src/ui/ui.css` 与 `src/shell.css` 壳层与通用控件质感），浅色暖纸与深色暗夜两套主题同步打磨，保持 WCAG AA ≥ 4.5:1 对比度（D289）与外部材质包覆写机制完全兼容。
2. **42 个 16×16 单色像素图标全量重绘**：在 `src/ui/icons/registry.ts` 重绘全部 42 个内置像素图标，保持 `16×16` 像素网格、`crispEdges`、单色 `currentColor` 及全部 `ICON_NAMES` 键名不变；`src/ui/icons/marks.tsx` 中的左上角 `BrandMark` 与登录页 `LoginMark` 属于品牌标志，只读锁定不改动。
3. **首页状态星高门槛审慎微调**：首页 `StatusEmitter`（`src/routes/overview-motion.tsx` / `src/routes/overview.css`）当前形状与四态动效已获维护者认可，默认保留原样，仅在确有明显更佳质感或动效细节提升且不破坏核心轮廓与四态语义时允许审慎微调。
4. **架构与复用红线**：本步不改页面布局与组件架构，新增变量或通用样式须具备全站代表性与可复用性、同步提供明暗双模式定义并可被外部材质包覆写，严格通过 `npm run check`（含 8 条 `check:ui` 门禁 0 例外）。详情见 [3.178](tasks/3.178-default-material-and-pixel-icons-polish.md)。

**维护者补充决定（2026-12-06）**：再次调整 3.178 的视觉方向。42 个内置图标统一改为更普通、简约、卡通的像素画法，避免当前图标显得繁复；控制台主内容区与登录页恢复低对比、弱存在感的格纹背景。图标键名、16×16 网格、明暗材质、外部材质包覆写和页面布局约束继续沿用本条原决定。范围与验收记录见 [3.178 返工任务单](tasks/3.178-default-material-and-pixel-icons-polish.md)。

### D322 · 学习工作台 UI 体验升级与表情包矩阵审批（2026-12-06）

在 `3.176` 完成学习工作台功能等价迁入主控制台与 `3.178` 统一默认材质/像素图标之后，面向高审美前端模型（MiniMax）立项学习工作台整体 UI 设计升级，在保持后端接口、数据逻辑与全部既有功能完整不变的前提下提升视觉观感与操作效率：

1. **表情包矩阵排布与卡片快捷审批**：表情包页面默认采用响应式图片矩阵排布；每张表情包卡片保留**极简状态角标**与**右上角勾选框**（批量选择），**图片右下角固定提供「编辑」「拒绝」「通过」三个快捷操作按钮**（其中「拒绝」对应现有审批拒绝操作 `review = 'rejected'`，即弃用；「编辑」直接打开编辑弹窗；「通过」执行审批通过 `review = 'approved'`），点击图片仍可查看详情。
2. **其余三子页美观易用排布**：总览与文本学习、表达方式、黑话三个子页保留 100% 既有功能（含筛选、质检、向量/聚类、导入导出、批量操作与弹窗），交由实现者在 `src/ui/` 通用组件与统一布局标尺内优化信息层次、工具栏分区与操作体验。
3. **架构与门禁红线**：严格复用 `src/ui/` 部件、图标与材质 token，不改动后端接口、不破坏既有数据 hook 与测试契约，完整兼容明暗双模式与三档排版密度，全量通过 `npm run check`（含 8 条 `check:ui` 门禁 0 例外）。详情见 [3.179](tasks/3.179-learning-workbench-ui-polish.md)。

### D323 · 会话设置独立 Modal 化与像素齿轮触发入口（2026-12-06）

面向高审美前端模型（MiniMax）立项收件箱与私聊页「会话设置」交互升级，释放消息阅读区并统一复用弹窗与图标资源：

1. **会话设置独立 Modal 化**：将原平铺在收件箱消息流与私聊页上方的折叠式 `SessionSettingsPanel` 升级为基于通用 `src/ui/Dialog` 的独立模态对话框（`SessionSettingsDialog`），完整保留自动回复开关、锁定 Bot 修改开关、人工固定提示词、会话注意事项增删改与修改历史回滚等全部既有能力。
2. **新增可复用像素齿轮图标**：在 `src/ui/icons/registry.ts` 新增全站可复用的 `16×16` 单色像素风格齿轮图标（`settings`），遵循整数网格、`crispEdges`、`currentColor` 与外部材质包覆写契约，并自动纳入设计画廊检视。
3. **会话标签最右侧像素齿轮触发**：在收件箱会话列表（`InboxCatalog.tsx`）每个非归档会话标签（Anchor）最右侧放置像素齿轮按钮，按下后直接打开对应会话的设置 Modal（点击齿轮不误触切换会话，且禁止 `<button>` 内嵌 `<button>`）；私聊页（`routes/chat/index.tsx`）的网页/终端私聊设置同步收口为齿轮触发 Modal。
4. **复用与门禁红线**：Modal 内部严格复用 `src/ui/` 通用表单、列表、反馈与布局积木及材质 token，切换会话时清理局部草稿与编辑态，兼容明暗双模式与三档排版密度，全量通过 `npm run check`（8 条 `check:ui` 门禁 0 例外）。详情见 [3.180](tasks/3.180-session-settings-modal-and-gear-trigger.md)。

### D324 · 人际页面 UI 重构与三类用户分标签分页浏览（2026-12-06）

面向高审美前端模型（MiniMax）立项人际页面（`/people`）整体 UI 重构，在保持后端 `/api/people/*` 接口与全部业务功能不变的前提下，提升空间利用、浏览效率与视觉辨识度：

1. **三类用户分设独立子页面**：将原先同屏并列堆叠的「特别关心（`special`）」「机器人（`robots`）」「其他用户（`others`）」拆分至 `src/ui/Tabs` 管理的三个独立子页面（带实时人数统计并支持 URL 查询参数同步），彻底消除长列表互相挤压。
2. **学习工作台式「滚动 + 翻页」浏览体验**：在不修改后端 `/api/people/overview` 接口契约的前提下，在各子页内提供「自然滚动 + `src/ui/Pager` 翻页 + 每页条数切换（及可选前端排序）」双操作体验；搜索或切换子页自动回到第 1 页，数据变更导致页码越界时自动夹紧。
3. **人物卡片与详情弹窗高辨识度重塑**：最大化复用 `src/ui/` 既有素材（`Card`、`Badge`、`Progress`、`Icon`、`Dialog`、`ConfirmDialog`、`Disclosure`、`EmptyState`、`NoticeSurface`、布局积木与材质 token），完整保留全部既有业务功能，全量通过 `npm run check`（8 条 `check:ui` 门禁 0 例外）。详情见 [3.181](tasks/3.181-people-page-ui-redesign.md)。

### D325 · 器官页「一轮来信处理」细化工作流图重构（2026-12-06）

立项器官页（`/organs`）底部「一轮来信处理」流程说明的视觉与结构升级，将其从折叠文字列表重构为忠实反映后端真实管线的可视化工作流图：

1. **补齐真实管线全貌与四大召回**：完整呈现 5 个阶段（来信接入与防抖预取、上下文准备与按需判断、按会话规划、语言参考召回与回复生成、风格核查分段投递与后台沉淀），重点清晰展示**启发式召回**（入队异步预取并在规划前合入记忆、独立配额事实与人物画像简报）、**记忆召回**（规划器主动调用 `query_memory` 含全文/向量/图谱/重排）、**黑话召回**（规划侧与回复侧）以及**表达方式召回**（文本嵌入向量优先/关键词回退），并包含流式重开、驳回重审单次回路与表情包并行选图。
2. **真实性与拓扑隔离红线**：工作流图作为真实管线的结构化可视化说明，严禁假造实时调用计数或模拟流量动画；不动后端代码与顶部 `FlowBoard` 器官配置拓扑及保存队列，保留兼容测试的「一轮来信处理」标题。
3. **复用与门禁红线**：严格复用 `src/ui/` 部件、像素图标与 `tokens.css`/`surfaces.css` 变量（含 `--mat-organ-cable-*`），不引入 mermaid/reactflow 等重型图库，兼容明暗双主题、三档排版密度与窄屏适配，全量通过 `npm run check`（8 条 `check:ui` 门禁 0 例外）。详情见 [3.182](tasks/3.182-organs-round-workflow-diagram.md)。

### D326 · 会话界面整体 UI 优化、双向实时同步、智能贴底与戳一戳前后端文案统一（2026-12-06）

立项会话界面（`/inbox`）与私聊页（`/chat`）的整体体验升级及前后端联动修复：

1. **信息流精简与视觉优化**：取消每条消息的独立时间与技术 ID（收发账号、会话、消息 ID、发件人旁 `QQ <id>`）噪声，参考 QQ 客户端仅在间隔超过 5 分钟时居中显示时间分隔标签；适度放大头像并与聊天气泡对齐；显著缩短底部「调用详情」高度，释放消息阅读空间。
2. **双向实时同步与智能贴底**：修复后端 `publish_timeline_event` 排除 `VisibilityScope.PRIVATE` 及部分落库路径漏发 `TOPIC_INBOX` 的问题，确保 Bot 回复与来信均实时同步；修复前端贴底逻辑的焦点误拦截与首次定位问题，并引入 `ResizeObserver` 在底部附近自动跟随最新消息。
3. **「更早的消息」翻顶显示（`/inbox` 与 `/chat` 同步）**：取消自动触顶加载，默认收起「更早的消息」按钮，仅当存在更早记录且用户翻到最顶部（或内容未满屏）时显示供点击。
4. **戳一戳前后端文案统一**：将原本的 `[戳一戳]` 与 `群戳：id → id` 统一改为 `{发送者}戳了戳{目标}`（或含 QQ 自定义 `action` / `suffix` 的自然文案），同步写入后端 `Perception.content` 进入大模型上下文并优化前端显示。详情见 [3.183](tasks/3.183-inbox-ui-sync-scroll-and-poke-format.md)。

### D327 · QQ 平台专属设置迁入收件箱右键菜单与跨平台设置边界切分（2026-12-06）

立项设置项边界切分重构，把 QQ 平台特有配置与跨平台可复用能力明确分离，为后续扩展其他平台留出干净结构：

1. **QQ 专属配置移出 `/config`、收口至收件箱右键 QQ 图标菜单**：将 `qq.*`（连接、允许群、原生动作、戳一戳与跟撤）、`qzone.*`（QQ 空间全部 14 项）、`web.qq_avatars_enabled`、`heartbeat.chat_group_lookup_enabled` 与 `heartbeat.qq_reaction_*`（QQ 原生贴表情）移出通用设置页（`/config`），统一收口在收件箱平台桌面右键 QQ 图标进入的 QQ 平台设置中。
2. **跨平台可复用设置保留在 `/config`**：表情收集/发送/补发/斗图（新增通用 `emoji` 分区，保留 `heartbeat.qq_emoji_*` 物理键名以零风险兼容旧配置）、自动引用（`heartbeat.quote_*`）、通用聊天工具（提醒/叮嘱/回看/通用梗/受托素材）、聊天视觉（`vision`）、回复流程（`heartbeat`）、语气守卫、发言规则与中文错别字全部保留在 `/config` 供后续平台复用。
3. **零键名破坏与跨页兼容**：严禁重命名 `aureus.toml` 物理键名；同步更新器官页 `IndexProgressRow` 对 `qq.enabled` 的引导提示以避免 `undefined`，全量通过 `npm run check`（8 条 `check:ui` 门禁 0 例外）与相关配置/浏览器合同测试。详情见 [3.184](tasks/3.184-qq-platform-settings-separation.md)。

### D328 · 简约风格启动 Splash 重构（2026-12-06）

立项 `scripts/LauncherPage.cs` 启动页重构：移除原有复杂的跳动像素吉祥物、闪烁四角星芒与 12 格跑马灯动画，替换为简约克制、留白充足的现代 Splash 风格；保持 `loading` / `ready` / `waiting` / `crashloop` / `failed` 五种模式及所有本地控制按钮、安全转义、内联零外链、双系统配色与 `prefers-reduced-motion` 兼容，不改动进程守护逻辑。详情见 [3.185](tasks/3.185-minimal-launcher-splash.md)。

### D329 · 全局平滑滚动与手感优化（2026-12-06）

立项全站全局平滑滚动基础设施：在架构层结合 CSS 基础平滑行为与轻量级 `requestAnimationFrame` 全局滚轮阻尼控制器（不引入第三方滚动库），覆盖主视口与各内部可滚动容器；精准跳过高精度触控板原生滚动、缩放手势与拖拽画布，严格保持路由复位、私聊/会话「更早的消息」位置锁定与贴底自动跟随不拉扯，完整支持 `prefers-reduced-motion: reduce` 与 `check:ui` 0 例外。详情见 [3.186](tasks/3.186-global-smooth-scrolling.md)。

### D330 · 架构内可复用动效体系优化与扩展（2026-12-06）

立项在 `D310` 统一动效架构（`src/ui/motion/`）内调优既有 10 个动效槽位的手感与节奏，并新增覆盖卡片表面微交互、标签/视图切换、折叠与表单控件反馈及列表/消息轻入场的高代表性可复用动效；所有关键帧与槽位严格收口于 `src/ui/motion/` 并纳入 `DesignGallery` 与材质包覆写契约，确保跨页面多处复用、GPU 合成优先、`prefers-reduced-motion` 兼容与 `check:ui` 0 例外。详情见 [3.187](tasks/3.187-unified-motion-system-polish.md)。

### D331 · 表情选择宽池随机抽样强去重与动图发送前并行规范化（2026-12-06）

维护者反馈两项表情包实际问题：每次发送的表情总是同一批（未达到 MaiBot 的多样性），且部分 GIF 发到 QQ 后变成静态图。维护者拍板：保留「向量语义匹配 + 宽池随机抽样 + 强去重」，并在发送前自动将动态 WebP 转为标准 GIF 及规范化超规格/缺循环 GIF，额外处理在后台线程异步执行不阻塞回复链路。

决定：
1. **修复近期使用惩罚失效与全路径记录**：修复 `EmojiSelector._sample()` 中 `_recent_sends` 为空时 `recent_recovery` 退化为 `0` 导致所有候选冷却系数同被压成 `0.2` 的 Bug；在 `heartbeat_delivery._after_sticker_receipt()` 成功回执时补调 `record_sent()`，使晚到计划表情、正文后自动补图、自动斗图均计入近期发送窗口。
2. **宽池随机抽样与强去重**：将向量候选池放宽至 30 张、分差窗口放宽至 0.20、softmax 温度放宽至 0.15；引入最近 5 次发送的硬去重窗口（池中仍有其他候选时直接排除，全池均在窗口内时才退回）与 16 次渐进恢复权重。回退视觉/文字模型选图且 `ranked` 非空时，将硬去重窗口内候选后置并在 `2 * limit` 范围内随机抽样，避免模型固定挑选前几张。
3. **双轴联合检索与移除固定补发查询词**：移除 `conversation_delivery._choose_after_text()` 中的固定兜底字符串 `"与正文语气自然衔接"`，无显式情绪关键词时传空情绪意图；`_tag_semantic()` 取最新尾部对话 `dialogue[-_QUERY_CONTEXT_CHARS:]`，有情绪意图时联合查询 `emotion`（0.65）与 `content`（0.35）双轴，无情绪意图时查 `content` 轴并以 `emotion` 轴补充缺失项。
4. **QQ 动图发送前并行规范化**：新增 `aureus/channels/gif_normalize.py` 与按 `digest` 的 LRU 缓存 `AnimatedMediaCache`。静态图及合规小 GIF（≤ 1 MB、宽高 ≤ 400px、≤ 120 帧、`loop == 0`、帧延迟 ≥ 20 ms）原样零转码放行；动态 WebP 自动转码为标准 GIF（`loop=0, disposal=2`）；超规格、缺循环或存在 `duration=0` 帧的 GIF 自动缩放/抽帧/重编码规范化（仍超 1 MB 时二次压缩至 280px/60 帧）。规范化与读取原件同在 `QQChannel._send()` 的 `asyncio.to_thread` 中异步完成，不阻塞事件循环与文字回复。详情见 [3.188](tasks/3.188-emoji-diversity-and-gif-normalization.md)。

### D332 · 16×16 像素图标全量重绘与整数倍显示尺寸（2026-12-07）

维护者要求「重绘一遍所有图标，16×16 像素风格，画得普通、简单一点，别画歪，要让用户能一眼看出各个图标的含义」。在 D321/D323 的图标契约上立项 3.189：

1. **43 个内置图标全量重绘**：`registry.ts` 的 43 条 path 全部按新点阵重画；键名、顺序、16×16 网格、`crispEdges`、单色 `currentColor` 与外部材质包覆写契约不变；`marks.tsx` 品牌标志只读锁定。
2. **像素画法规范**：四周留 1 格空边（绘制区 1..14）；主笔画 2 格宽且横竖起点落在奇数坐标（实测 16px@100% 与 150% 下均为 2 设备像素）；细节用 1 格线；能对称的图形沿 7.5 镜像；45° 斜线用 2 格宽阶梯；单色实心，不用灰度、渐变、阴影、圆角。
3. **显示尺寸整数倍**：注册表图标只在 16 的整数倍尺寸渲染——应用内 16px、设计画廊 32px；修正 `.ui-icon`（`1em`→16px）、侧栏 `.shell-item .shell-icon`（20→16px，图标在既有 20px 网格列内居中）、总览刷新与链接箭头（14/12→16px）、画廊（20→32px）。依据：12/14/20px 无法把 16 网格映射到整数设备像素（实测 20px@100% 的 2 格线为 2/3px 混合），必然发虚，与「别画歪」直接冲突；此条是对 D321「不改架构与布局」在图标渲染尺寸上的细化，不涉及页面结构与路由。
4. **复用与门禁**：模型页内联加号与垃圾桶改用注册表 `plus`/`trash`；其余内联像素图标（发送、返回、排序）保留；不改页面布局、路由、后端接口与图标键名；`npm run check`（8 条 `check:ui` 门禁 0 例外）全量通过。详情见 [3.189](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.189-pixel-icon-redraw.md)。

### D333 · 启动页像素中缝与控制台交接（2026-12-07）

调整 D328 的正常启动画面。启动器、等待核心和进入控制台共用暖纸背景、`AureusBot` 像素字标和非对称中缝；百分比表达启动阶段，控制台就绪后才到 100%。启动时字标静止展示两秒后淡出，留白片刻。随后仅循环小方块：从点旋转放大并淡入，反向旋转一圈，再换向旋转缩小为点并淡出，留白后重复。各段用贝塞尔曲线缓动，跨阶段沿用同一开场时序。开壳前上方图形与下方文字先淡出，两片外壳随后打开，主内容沿用切页动效。异常详情与控制操作保留。

### D334 · 新默认收敛动效体系与启动交接打磨（2026-12-07）

维护者拍板以参考 Material 3 Emphasized Motion / Google AI Studio 的「收敛、丝滑、有焦点」新动效体系直接取代当前控制台默认动效预设，同时保留 Aureus 暖纸像素身份与数字生命像素点缀（`ambient-orbit`、`status-pulse`、`activity-blink`），零新增第三方动画依赖，严格遵守 `prefers-reduced-motion` 与 `check:ui` 零例外。分三步接续实施：

1. **[3.191](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.191-fluid-motion-curves-focus-reveal-and-startup-handoff.md)（取代 D308 的 SVG 纵向拉丝模糊池）**：全站统一采用强调减速/加速收敛曲线（进场 `cubic-bezier(0.2, 0, 0, 1)`、退场 `cubic-bezier(0.3, 0, 0.8, 0.15)`）与更紧凑时长（切页 `400ms`、弹窗 `240ms`、常规微交互 `200ms`）；切页入场改为两层 GPU 原生对焦揭示——仅页面主标题/核心头图使用各向同性高斯模糊（`8px -> 0`）+ 微缩（`0.985 -> 1`）+ 错开透明度/模糊节奏，其余模块卡片与正文分组保持清晰锐利、仅作 `6px` 轻浮错峰入场，移除 120 元素 SVG 纵向模糊池；同步对齐 `startup-shell.html` 开壳曲线以顺滑衔接首屏对焦。
2. **[3.192](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.192-composer-toolbar-reveal-focus-halo-and-shimmer.md)**：聊天/收件箱输入框与页头操作栏实现外框稳住、框内右侧控件从右到左裁切展开与轻推错峰；输入框聚焦采用跟随当前主题色的克制边缘微光（方案 ①）；思考中状态补齐柔和文字流光。
3. **[3.193](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.193-sliding-tabs-smooth-disclosure-and-dialog-exit.md)**：`Tabs` 升级滑动高亮胶囊，`Disclosure` 升级平滑高度展开，弹窗与抽屉补齐利落退场动画，并同步外观设计画廊实时预览。

### D335 · QQ 会话页双栏布局与居中通知（2026-12-07）

根据维护者提供的 QQ 截图，`/inbox` 用窄会话目录和宽消息区重排，保留主题配色。目录行显示头像、会话名、最近可见消息摘要、时间、未读和独立的设置齿轮。私聊头像沿用已授权的媒体服务。群头像参考 MaiBot 的 QQ 群头像服务，由后端用已授权会话中的群号访问固定 QQ 头像来源，经过验证、限量缓存后走同源返回。缓存跨路由，重新读取时校验登录和会话权限。

右栏显示会话名，来信与 Bot 回复分别沿两侧排布，头像旁显示平台提供的发件人名称。沿用 D326 时间间隔、实时及滚动行为，时间和戳一戳等已识别通知呈居中胶囊，底部调用详情约占四分之一。QQ 群名片沿用入箱优先选用并传入 Bot 历史的行为。群头衔和等级采用入站消息携带的独立字段，在名称前用徽标显示。Bot 继续按通道和账号 ID 识别人。见 [3.195](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.195-qq-conversation-layout.md)。

### D336 · 3.196 表达召回默认纯 Reranker 终选与低精力保留重排序（2026-12-07，修订 D293）

维护者确认当前 Reranker 使用本地模型 `qwen3-reranker-0.6b`，而 `fast_model` 单次表达选择耗时约 10 秒，拍板默认关闭 `fast_model` 二次终选、改为纯 Reranker 直接筛选，同时保留开关与未配置 Reranker 时的旧路径回退，且低精力档位不再跳过 Reranker。

决定：
1. **新增二次选择开关（默认关闭）**：新增 `[language] expression_selector_enabled`（默认 `False`）。当使用 Reranker 精排成功且该开关关闭时，不再调用 `fast_model`，直接由 Reranker 分数阈值与轻量向量去重从精排结果中选出 0–5 条；开启该开关时恢复 D293 方案 C（Reranker 15 → `fast_model` 终选 0–5）。
2. **纯 Reranker 质量护栏**：新增 `[language] expression_rerank_min_score`（默认 `0.25`，范围 `-10.0`–`10.0`）与 `expression_rerank_dedup_similarity`（默认 `0.85`，范围 `0.5`–`1.0`，仅配置文件）。精排结果按分数降序过滤，低于阈值直接剔除，全不达标时返回 0 条（保留否决权，不硬塞）；入选时计算与已入选条目向量的余弦相似度，高于去重上限则跳过以防同质化，最多选 5 条。
3. **未配置或失败回退老办法**：未配置 Reranker、关闭 `expression_rerank_enabled` 或 Reranker 调用失败回退时，仍走原路径（Embedding 20 + `fast_model` 选 0–5）。
4. **低精力不跳过 Reranker**：`EnergyTier.LOW` 与 `EnergyTier.OVERDRAFT` 不再跳过表达重排序（本地或廉价重排序不因精力档位禁用）。实现见 [3.196](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.196-expression-rerank-direct-selection.md)。

### D337 · 3.197 会话级学习开关与整会话表达/黑话一键停用（2026-12-07）

维护者要求为每个会话增加独立的学习开关（默认全关闭，避免未授权会话污染语料），并在学习工作台提供将整个会话学来的表达方式与黑话一键停用的按钮（带二次确认）。

决定：
1. **`session_settings` 新增 `learning_enabled`（默认 `0`）**：`session_settings` 表通过迁移 `0011_session_learning_switch` 新增 `learning_enabled INTEGER NOT NULL DEFAULT 0`；未显式开启的会话默认不收集学习样本、不触发该会话的表达方式与黑话学习及词频合并，不影响既有已学表达与黑话的召回。本机 2 元组范围键（如 `["web","local"]`）与会话设置 5 元组范围键（如 `["web","","local","local",""]`）通过 `normalize_session_scope` 统一匹配。
2. **会话设置 Modal 增加学习开关**：`SessionSettingsDialog` 新增「允许学习表达与黑话」开关，与自动回复开关、锁定 Bot 修改开关并列保存至 `PUT /api/sessions/{scope_key}/settings`。
3. **学习工作台整会话一键停用（非硬删除）**：表达方式页与黑话页在选中具体会话时提供「停用本会话表达与黑话」危险按钮，点击弹出二次确认弹窗，确认后调用 `POST /api/webui/session/disable-language`，在同一写事务内将该会话下所有处于启用状态的表达方式与黑话统一写入 `language_edits.is_enabled = 0`（保留原件与既有编辑，不触碰 `language_removed`，不再参与召回，后续可逐条恢复）。实现见 [3.197](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.197-session-learning-switch-and-disable.md)。

### D338 · 3.198–3.200 拟人活跃行为内核升级（第一、二梯队：预期差闭环、多目标主动、厌倦/社交电量/昼夜活力与全局无聊驱动）（2026-12-07，修订 D250）

维护者拍板以「最大程度拟人、更活跃、会因无聊自主发言或找事干」为目标推进第一、二梯队行为内核升级，严格守住「没有装饰」「大模型是器官」「时钟唯一来源」与「配置单一来源」原则，拆分为三份可独立实施与验收的任务单串行合入：

1. **[3.198](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.198-feedback-expectation-gap-and-proactive-unlock.md)（第一梯队：预期差激素闭环与多目标主动发言解锁）**：将既有但未接线的 `make_triggers_from_feedback()` 接入全部反馈结算点（主动联系、承诺、对话续话/待续话题/表情补发），使预期差真实触发愉悦/低落/惊讶激素；接通 `HormoneEffects.must_reply`；启动时从时间线恢复用户最近活跃通道，解决重启后主动联系永久失效问题；将 `ProactiveCoordinator` 扩展为多目标主动发言（绑定用户私聊、高好感已授权私聊好友、已授权活跃群聊），并允许探索新发现、昨晚夜间沉淀、临期待续话题与到期日程独立触发主动分享。
2. **[3.199](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.199-weariness-social-battery-and-circadian.md)（第二梯队前半：会话厌倦值更名升级、社交电量与 24 小时昼夜活力曲线）**：修订 D250，将原会话级「无聊值」（`conversation_boredom_*` / `boredom.py`）正式更名为「会话厌倦值」（`conversation_weariness_*` / `weariness.py`，向后兼容旧 TOML 键名），并从仅限群聊扩展至同时覆盖群聊（驻留 + 冷落 + 连聊）与私聊（高频对话饱和）；在 `aureus/body/` 新增与 Token 预算解耦的「社交电量」（`social_battery`）与「24 小时连续昼夜活力曲线」（`circadian_vitality`），渐变调节打字延迟、防抖等待、回复篇幅与主动倾向；控制台 `/monitor` 与 `/overview` 同步新增「生命节律与活力」面板。
3. **[3.200](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.200-global-boredom-drive.md)（第二梯队后半：全局无聊值与自主找事/唠嗑驱动）**：将「无聊值」（`boredom`）重建为独立的全局状态，基于距上次有效刺激事件的时长与昼夜活力持续累积（重启从时间线精确恢复）；达到阈值且空闲时由无聊驱动调度器自主选择「找人唠嗑」（私聊或群聊冒泡）或「自己找事干」（兴趣探索、逛 QQ 空间、翻阅未读收件箱、旧记忆反刍），动作真实完成后记录事件并立即将全局无聊值清零；控制台与设置页同步展示与配置。

补充（2026-12-10，3.198–3.200 遗留问题拍板）：一、3.198 单次惊讶不越过疲劳跳过门槛，保留 D69 的 `0.4` 单次上升上限与 `0.5` 浓度门槛，两次累计可以跳过；探索发现和夜间沉淀仍只向绑定用户分享，不向好友或群聊跨范围分享；多人混批未选定回复对象时保持 `must_reply=False`，规划器选中目标后由 `target_builder` 按该目标重算 `effects`，回复元数据以选中对象为准，不额外强制。二、3.199 昼夜活力下限统一为默认 `0.25`、允许配置到 `0.1`，任务单原固定 `0.2` 的表述作废；会话厌倦值只追踪有明确会话路由的会话，终端等无路由通道暂不追踪；社交电量的低电量门槛与恢复半衰期问题随 D341 移除社交电量而关闭。三、3.200 夜间许可只打开无聊调度入口，不覆盖各动作已有的夜间权限；无聊驱动的找人唠嗑只经大厅导航，沿用平台会话授权与可见范围，不额外建立好友授权关联，也不直接私聊未授权好友。

### D339 · 3.201–3.202 Planner 子代理任务派发与高级后台子代理（2026-12-07）

维护者拍板在进入第三、四梯队前，穿插实现 Planner 子代理体系，以保持主 Planner 上下文干净、工具列表精简，并支持主聊天非阻塞地并行处理查资料/整理类任务。拆分为两步串行实现：

1. **[3.201](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.201-planner-subagent-dispatch.md)（子代理任务派发）**：新增 `[heartbeat] planner_subagent_enabled`（默认 `True`）。开启后，向主 Planner 提供 `subagent` 工具，把自包含的查询或整理任务用自然语言交给子代理；子代理在独立上下文与有界工具循环中多轮调用被授权的更丰富工具集（包括既有记忆检索、平台历史、QQ 会话插件、会话笔记、已授权平台动作，以及本次一并开放给子代理的现有 `web_search` / `web_read` 联网查资料工具，均严格继承当前会话可见范围、权限与安全网关检查），完成后仅将精炼结论交还主 Planner。子代理禁止递归调用 `subagent`，也不拥有对外 `reply` 能力（守住「大模型是器官、状态与对外发言走主流程」原则）。子代理器官默认复用 `planner`，并允许高级用户在配置里通过 `planner_subagent_organ` 可选指定其他器官（留空即复用 `planner`）。
2. **[3.202](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.202-planner-async-subagent.md)（高级子代理与单轮并发派发）**：新增 `[heartbeat] planner_subagent_async_enabled`（默认 `True`，依赖 `planner_subagent_enabled`）。开启后，子代理改为在后台异步运行：派发后立刻返回 `task_id`，不阻塞主思考槽与当前聊天；子代理结束时将结论封装为内部回调消息送回原会话并唤醒 Planner，由 Planner 自主决定继续回复、追派任务还是 `stop`。同时支持 Planner 在**同一轮决策中并发组合调用多个 `subagent` + `reply` + `wait`**（先执行本轮所有非终止工具，再合并处理 `reply` 与 `wait` 意愿），并提供 `subagent_status`、`subagent_cancel` 工具。同步为 `ConfigFieldMeta` 新增通用的 `depends_on` 依赖开关元数据，设置页自动联动置灰未满足前置条件的开关，控制台复用既有积木展示后台子代理状态。

补充（2026-12-09）：记忆召回改为主 Planner 直连。开启 `planner_subagent_enabled` 时，主 Planner 仍保留 `query_memory` 工具与召回说明，不再把长期记忆检索整体交给子代理；`subagent` 用于多步查询、整理大量资料或执行获准操作，子代理自身仍保留记忆工具。显式 `query_memory`（含子代理查询）不再受群聊当前页窗口限制；自动启发式召回与回复器人物上下文仍按当前页收窄。

### D340 · 3.203–3.204 Planner 模拟平台前端 UI：大厅视图、会话导航与人类原生平台动作（2026-12-07）

维护者指出当前小豆无法主动选择进入某个会话发言，拍板向 Planner 提供**模拟聊天软件前端 UI 的完整状态化交互界面**：根据 Planner 当前处于「会话外（大厅）」还是「会话内（聊天窗口）」，动态注入对应的未读角标与平台原生操作工具；所有记忆检索、历史翻查、网页搜索、会话笔记等后台查询整理继续完全留在 `subagent`。拆分为两步串行实现：

1. **[3.203](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.203-planner-platform-ui-lobby-and-navigation.md)（大厅视图、全平台可用会话目录与会话导航）**：
   - **全平台可用会话目录**：在 OneBot 传输层补齐 `get_friend_list`（与既有 `get_group_list` 同享短缓存），合并 `InboxStore` 历史与实时好友/群列表，经既有白名单与会话启用策略过滤后，产出按平台分列的可用会话目录（包含 0 未读会话的账号/群号、主名称、类型、未读条数、最近消息预览与特别关心/@提及标记）。
   - **状态驱动的视图与未读角标**：会话外（大厅态）上下文展示各已接入平台的总未读与优先提醒摘要，并按已启用平台暴露会话列表工具（如 `qq_list_conversations`、`web_list_conversations`）与 `enter_conversation`；会话内（聊天窗口态）上下文顶部始终展示当前会话信息及「其他会话未读红点汇总」，并暴露显式的 `leave_conversation(open_lobby=...)` 退出按钮，单轮活跃期内限制连续空转换房上限（默认最多 3 跳）防止死循环刷调用。
   - **统一闲时/无聊入口**：空闲收件箱巡检与 `3.200` 全局无聊驱力的 `READ_INBOX` / `CHAT_OUTREACH` 统一改由 Planner 进入大厅视图自主查看列表并决定进房或退出，取代旧的单次 JSON `select_conversations()` 选会话器。控制台总览与器官页同步呈现当前界面状态（大厅/会话中）与分态工具目录。
2. **[3.204](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.204-planner-session-native-platform-tools.md)（会话内人类原生平台动作解耦与群成员私聊）**：
   - **独立原生互动工具（按平台与会话类型裁剪）**：将原绑在 `reply.qq_action` 的动作拆分为独立、可单独执行也可与 `reply`/`wait` 同轮并发的会话内原生工具——QQ 群聊开放 `qq_poke`、`qq_react`、`qq_recall`、`qq_send_face`、`qq_send_asset`、`qq_resend_image`、`qq_send_like` 及群聊专属 `qq_open_private_chat`，并在 `reply` 上提供清晰的群 `@` 参数；QQ 私聊自动隐藏群聊专属工具；Web 控制台会话不暴露任何 QQ 专属工具。同时从 `reply` 移除旧的 `qq_action` / `stay_in_conversation` / `read_inbox` 杂项字段，使主 Planner 聚焦于拟人对话与界面交互。
   - **群成员私聊与群临时会话策略**：维护者明确拍板 `qq_open_private_chat` **好友与群临时会话均允许**——查好友列表确认目标已是好友时进入普通 `private` 会话；非好友时直接进入带 `temporary_group_id` 的群临时私聊，同步放宽 `QQChannel._allows_route` 与发送门禁对群临时会话的拦截。
3. **现阶段最大自由度原则**：维护者拍板当前阶段优先把 Bot 能力做宽，先全面放开隐私遮蔽与白名单等额外收窄策略（除用户显式设置的会话禁言/停用与密钥安全/急停底线外，不再对大厅会话列表、跨会话预览、群成员私聊、群临时会话或群列表查询施加额外白名单与隐私限制），后续再按需补加细粒度限制。

### D341 · 移除冗余社交电量、补充戳一戳弱提醒提示与无聊等待漏网修复（2026-12-07，部分取代 D338）

维护者拍板：项目已有基于器官调用衰减的「疲劳值（`fatigue`）」与会话级「厌倦值（`weariness`）」，「社交电量（`social_battery`）」功能重叠，直接从配置、Body 引擎、Heartbeat、OpenAPI 与前端生命节律面板彻底移除（配置加载层通过 `drop_legacy_keys` 兼容忽略旧 `social_battery_*` 键，历史 SQLite 迁移保留不动）；同时在入站戳一戳渲染给模型的提示词行尾追加「（这是一种友好的弱提醒方式，你通常喜欢戳回去，啥也不说）」并同步呼应 `qq_poke` 工具描述（不污染收件箱与时间线原文）；并顺手补修 `3.203` 复审发现的无聊进有未读 QQ 会话走 `chat.recheck` 漏调 `rest_navigation()` 的单行边界。实现见 [3.205](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.205-cleanup-social-battery-poke-hint-and-boredom-fix.md)。

### D342 · 拟人行为第三梯队：会话热情/心流与情绪动态表达耦合（2026-12-07）

引入独立可关闭的会话级「热情/心流（`flow`）」纯计算模块（由连续快节奏互动与正向情绪/激素推升、按注入时钟半衰期回落、受高厌倦/高疲劳/负向激素抑制，不由大模型直写），并将心流、长期心情与短期激素统一动态耦合到 4 大外显参数：防抖时长与打字延迟（经 `_conversation_pace`）、表情追发灵敏度与冷却、分段气泡上限及 Replyer 极简节拍提示；前端生命节律面板以「当前兴致（心流）」自然填补移除社交电量后的展示位。实现见 [3.206](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.206-flow-and-emotion-expression-coupling.md)。

### D343 · 拟人行为第四梯队：自主未完之事（Open Loops）与空闲冲动竞争仲裁器（2026-12-07）

在 `agenda` 子系统下新增带容量上限与时钟衰减的轻量 `open_loops` 表（来源为探索发现、夜间反思与子代理 `manage_open_loops`，不暴露给主 Planner），为小豆提供跨时段惦记未完小事的持续内驱；并用统一的「空闲冲动竞争仲裁器（`ImpulseArbiter`）」取代 `heartbeat_rounds` 原有硬编码串行优先级，按真实内部状态（无聊、社交需求、疲劳、昼夜活力、Open Loop 热情与重复惩罚）对 6 类空闲冲动打分择优触发，留痕可观测且支持独立开关无损回退。实现见 [3.207](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.207-open-loops-and-impulse-arbiter.md)。

### D344 · 好奇类未完之事（`curiosity` Open Loop）按 `kind` 分流并绑定探索任务 `open_loop_id`（2026-12-08）

维护者拍板 3.207 探索关联方案 A：一、当空闲冲动仲裁器选中 `OPEN_LOOP` 且该条目为无特定会话归属（`target_scope is None`）的 `kind="curiosity"` 时，`OpenLoopRuntime.start()` 直接携带可核验的 `open_loop_id` 与该条目标题作为检索主题派发给 `ExplorationTracker` 执行后台探索，无需先打开聊天大厅；二、探索完成后由 `ExplorationTracker.finish()` 凭借绑定的 `open_loop_id` 自动将该 `curiosity` 条目标记为 `done` 并触发解闷回执，若查到值得分享的新发现则照常生成 `kind="share"` 念头；三、普通兴趣探索（`EXPLORE_INTEREST`）保持 `open_loop_id=None`，绝不猜测或误结算无关的未完之事。随 [3.207](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.207-open-loops-and-impulse-arbiter.md) 返工一并落地。

### D345 · 3.208–3.209 伪 CLI 分页视野、`focus` 器官精选工作记忆、心跳自然唤醒收口、Prompt 缓存分层排序与观察页伪 CLI 窗口（2026-12-08，部分取代 D338、D340、D343、D344）

维护者拍板彻底重构工作记忆、消息阅读视野与空闲唤醒机制，使数字生命拥有更拟人的选择性注意与完整连续轨迹，并同步优化 Prompt Prefix 缓存命中率与前端可观测性。拆分为两大步串行实施：

1. **伪 CLI 纯文字视野与分页阅读（[3.208](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.208-pseudo-cli-viewport-focus-memory-and-wakeup.md)）**：
   - **视野与记忆解耦**：Planner 与 Replyer 共享「眼前屏幕（Viewport）」——在大厅展示会话列表、未读角标与顶栏状态；进入会话后仅将**当前这一页消息**（默认每页 `25` 条，支持 `10–50` 配置）放入眼前上下文，切走会话后原会话消息立刻离屏不再占用上下文。
   - **自主翻页与防死循环**：新增会话内 `scroll_page(direction="older"|"newer"|"latest")` 翻页工具，在伪 CLI 状态栏标明当前页码/时间范围与刚执行的翻页动作，并设单轮连翻上限（默认 3 次）；翻旧页时若有新消息到达，在底栏给出非侵入式新消息提示而非强拉画面。
   - **工具分栏呈现**：伪 CLI 底部按 `[发声与互动]`、`[窗口与翻页]`、`[记忆与助手]`、`[大厅行动]` 清晰分栏展示当前可用工具。
2. **专职 `focus` 器官并行精选工作记忆 + 自我轨迹 + 保留三条独白（[3.208](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.208-pseudo-cli-viewport-focus-memory-and-wakeup.md)）**：
   - **新增内置器官 `focus`**（`ORGAN_DEFINITIONS` 注册，默认回退 `fast_model` → `utils`，支持模型管理独立配置）：每当阅读新的一页消息，后台 `asyncio.create_task` 并行将本页**尚未审过**的消息交给 `focus`，仅返回值得记住的 `record_id` 与极简理由标签（不改写原话、不阻塞主思考）。
   - **双通道入池与复用压缩**：Bot 自己发的消息、自己回复过的原消息、`@`/回复/戳自己的消息由硬规则 0 延迟自动入池，与 `focus` 精选结果按 `record_id` 去重写入独立工作记忆缓冲（原始 `timeline` 仍保持只追加完整留痕，夜间长期记忆沉淀不受影响）；缓冲达到容量上限时直接复用现有 `working_memory_summary` 滚动压缩（压旧留新）。
   - **自我行为轨迹与三条独白**：工具调用、页面切换/翻页、自身状态变化（醒来/停机/人设/探索等）单独结构化注入工作记忆上下文，防止切页或跨会话后失忆；最近 3 条内心独白完整保留（承接 D309）。
3. **Prompt Prefix 缓存命中率分层排序（[3.208](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.208-pseudo-cli-viewport-focus-memory-and-wakeup.md)）**：
   - Planner 与 Replyer 的上下文严格按变化频率从低到高分为 4 层：Layer 1（最稳定：系统基础指令、身份与四层人设、伪 CLI 规约、稳定工具定义）→ Layer 2（低频：夜间沉淀、工作记忆滚动摘要）→ Layer 3（中频：精选工作记忆条目、自我行为与翻页轨迹、最近 3 条内心独白、Open Loops 与人际/会话笔记）→ Layer 4（高频每轮变：当前时间、体感软状态、伪 CLI 当前画面、本轮分类工具栏与触发原因）。严禁在 Layer 1 混入精确时间戳破坏前缀缓存。
4. **唤醒与冲动极简化收口到大厅（[3.208](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.208-pseudo-cli-viewport-focus-memory-and-wakeup.md)）**：
   - 彻底停用白日随机群聊/私聊硬唤醒（`ProactiveCoordinator`）、无聊硬唤醒（`BoredomDrive`）与 6 路独立后台冲动硬唤醒（`ImpulseArbiter` 后台抢占）；夜间离线例行维护（记忆整理、夜间反思、日记）保持原状。
   - 白日唤醒源收敛为三类：① 新来信/`@`；② 自设 `wait`/定时回看到期；③ 心跳空闲定期自然醒来进大厅。无聊值、社交需求与 Open Loops 降级为软性体感提示注入；在大厅向 Planner 提供全部自主行动工具（进会话、触发兴趣探索、逛 QQ 空间、派发子代理、或 `stop` 发呆），由其自主决策。
5. **无隐私遮蔽原则（强化 D340）**：当前阶段不做任何以隐私保护为目的的记忆遮蔽、跨会话工作记忆隔离或私聊 Open Loops 隐藏，保持数字生命完整连续记忆（仍保留显式会话静音/停用、测试群白名单、急停与密钥安全边界）。
6. **前端观察页「伪 CLI 窗口」与实时推送（[3.209](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.209-monitor-pseudo-cli-window-and-focus-ui.md)）**：后端将喂给模型的同一份伪 CLI 视图、分类可用工具、翻页轨迹与精选工作记忆快照经 `LiveEventHub` + `/ws?events=1` 实时推送；前端 `/monitor` 观察页新增「伪 CLI 终端窗口」实现所见即所得观察，并同步更新器官连接板与模型管理中的 `focus` 器官展示。

补充（2026-12-10）：不做 Focus 精选归档与旧工作记忆检查点之间的摘要迁移；两套水位继续分别记账，切换模式不补历史摘要，避免关闭 Focus 后旧工作记忆跨过未处理经历。

### D346 · 熔断状态按模型隔离，不再按服务商共用（2026-12-09，部分取代 D148 第四条的「服务商熔断」范围）

维护者拍板：模型熔断的隔离粒度从服务商改为模型。一、熔断键取模型配置里的唯一名字（`route.model.name`）；同一模型被多个器官引用时仍共用同一份连续失败数、冷却截止和半开探测状态，不同模型即使挂在同一服务商下也互不影响。二、`[circuit_breaker]` 仍是全局开关与门槛（`enabled`、`failure_threshold`、`cooldown_seconds`），不新增按服务商或按模型的独立配置；状态仍不持久化，热切换后新器官用新状态。三、日志事件改为 `model_circuit_skip`，跳过原因改为「模型熔断冷却中」「模型熔断探测在途」，仍同时记录器官、服务商和模型名便于排查；跳过不写用量账本、不累计安全网关连续失败的规则不变。四、手动测速不受熔断影响。五、实现见 [3.210](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.210-model-circuit-breaker.md)。

理由：本机 `local_embedding` 服务商同时提供文本嵌入、图片嵌入、重排和聊天模型；按服务商共用时，聊天模型连续失败会把嵌入与重排一起停掉，而它们其实是独立模型、故障互不相关。按模型隔离后，单个慢模型或坏模型只停自己，其它器官照常工作。

### D347 · 收件箱去重查询改走表达式索引（2026-12-09）

维护者要求治理回复链路的总耗时。核查：`_take_in_perceptions` 每条来信按 `metadata={"inbox_message_id": ...}` 查重，通用 metadata 过滤用 `json_each`，走 `idx_timeline_event_type` 从 id 小到大逐行扫描，用不上已有的 `idx_timeline_message_inbox_id`；合成 12 万条 message 记录实测单次约 101ms，直查表达式索引约 0.01ms。决定：新增 `TimelineDatabase.find_inbox_message(inbox_message_id)`，用 `event_type='message' AND json_extract(metadata,'$.inbox_message_id')=? LIMIT 1` 直查；`_take_in_perceptions`、`_maybe_recheck_chat`、`heartbeat_social` 三处改用；不改通用 `TimelineQuery.metadata` 语义、表结构或写入逻辑。实现见 [3.211](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.211-inbox-dedup-indexed-lookup.md)。

### D348 · 月度账本求和改走覆盖索引（2026-12-09）

核查：安全网关每次放行器官调用前同步执行 `ledger.tokens_used_in_month()`，在事件循环上、持着调用许可；可选调用还会经 `_check_energy` 再查一次；查询按月内行数线性扫描，账本只增不减。合成账本月内约 3.5 万条实测单次约 100ms，加覆盖索引 `(timestamp, prompt_tokens, completion_tokens, organ_id)` 后约 3ms。决定：新增 `idx_ledger_month_tokens` 覆盖索引，新库在 `Ledger._init_schema` 建，已有库用 Alembic `0016_ledger_budget_index` 迁移；不引入缓存/聚合表，不改网关检查顺序、账本写入或触发器。实现见 [3.212](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.212-ledger-month-budget-index.md)。

### D349 · 再审哨兵只认完整包裹（2026-12-09）

核查：回复器正文只要出现 `reply_review_` 或 `{sentinel}` 就被当作驳回；不是完整包裹时走「驳回格式无效，不发言」，本地模型复述或夹带标记会造成静默不回；完整包裹夹在正文里也会误触发。决定：只有 strip 后整段恰好是 `<sentinel>理由</sentinel>` 才触发再审；正文中零散标记片段、开闭标签和字面 `{sentinel}` 整段移除后照常回复；清理后为空按空回复处理；合法包裹的空理由仍按「驳回格式无效，不发言」。不改再审协议、驳回上限、窗口或 planner 重审流程。实现见 [3.213](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.213-reply-review-sentinel-strict.md)。

### D350 · 表情选择取消等待加超时（2026-12-09）

核查：`_stop_emoji_selection` 取消任务后无限 `await`；任务若不响应取消，`_finish_reply` 的 finally 会一直等，可能超过「正文就绪后最多等 0.8 秒」的宽限并拖住正文投递。`EmojiSelector.select` 只读，不写状态。决定：取消后最多等 `emoji_selection_cancel_wait_seconds`（默认 1.0 秒，范围 0.1–5.0），超时记 warning 并继续发文字；不取未完成任务的 result；不改 select 算法或宽限默认值。实现见 [3.214](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.214-emoji-cancel-bounded-wait.md)。

### D351 · 回复链路端到端计时与网关等待计时（2026-12-09）

核查：现有 `RoundTiming` 从 `_Heard.queued_at`（消息已写入时间线之后）开始，频道→收件箱→去重→写入时间线不计入；`total_first_token_ms` 也不含防抖/疲劳/占槽/群聊翻阅；单次调用耗时只包 `bus.send`，不含许可等待、`_admit` 预算读和账本写入。决定：新增 `channel_wait_ms`（`InboxMessage.received_at` 到入队，重启前消息按醒来时间截断）和 `total_end_to_end_ms`（channel wait + 首次投递）；新增 `gateway_wait_ms`（许可等待 + `_admit`）与 `bookkeeping_ms`（账本/审计收尾），标明是阶段子集；现有字段语义不变。实现见 [3.215](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.215-reply-chain-end-to-end-timing.md)。

### D352 · 高优先级来信快速通道（2026-12-09，部分取代 D94/D149、D190 与 3.12 的默认行为）

维护者要求回复链路优先照顾绑定用户、@ 和特别关心。决定：一、绑定用户来信不受疲劳合并等待（疲劳照常计算）；二、@ 或特别关心来信可取消非回复类后台思考（日记、探索、记忆整理、工作记忆摘要、语言学习、人设审阅、夜间沉淀、大厅/选会话、qzone、无聊回想等），不取消回复、主动联系与子代理回调；三、同一会话有新来信时，把上一条回复尚未发出的后续分段延迟压到最多 `typing_hurry_seconds`（默认 0.5 秒），顺序与内容不变；四、三个行为各有独立开关，默认开启，关闭即完全回到原行为；绑定用户的现有抢占与 `_bound_arrivals` 规则不变。实现见 [3.216](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.216-priority-inbox-fast-path.md)。

补充（2026-12-10）：纯引用机器人消息只参与 `is_priority()` 的优先唤醒，不触发后台抢占；后台抢占仍只限提及和特别关心，绑定用户沿用现有 `_preempt_inbox` 规则。

### D353 · 规划工具与再审的墙钟预算及群聊翻阅可配置（2026-12-09，补充 D158、D103）

决定：一、`planner_tool_budget_seconds` 默认 20 秒（0 关闭）；预算用完时停止继续查询，用现有终止工具（reply/wait/stop）再调用一次做最终决定，仍受单轮思考时限；二、再审窗口默认从 300 秒改为 60 秒，显式配置与范围不变；三、群聊空闲翻阅阈值从常量改为 `inbox_idle_before_reading_seconds`（默认 300 秒，0 表示不设门槛），默认行为不变；四、不改变 D158 的轮数/每轮工具数/总工具数上限，不改变 D103 的驳回上限与协议，不改变防抖档位、驻留或夜间心跳。实现见 [3.217](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.217-planner-review-budgets-and-idle-config.md)。

### D354 · 人物画像召回、人际口径统一与自我回忆修复（2026-12-09，补充 D192、D294、D301）

核查：上线排查发现人物画像长期无法召回、人际页与人物画像页用户不一致、以及“你还记得我喜欢什么吗”类自我回忆跳过全部运行时长期记忆。决定如下：
1. **取消已持久化 `person_profile_snapshots` 的 6 小时硬 TTL 过期过滤**：AureusBot 不会重新生成 `person_profile_snapshots`，已入库快照不再因 `expires_at` 或 `occurred_at + 6h` 被隐藏或判定失效，仍受 `pending_reason IS NULL`、`NOT bundle_disabled` 与归属校验约束；保留原件 `expires_at` 字段，不改表结构。
2. **记忆包（Bundle）画像补齐 `historical_person_keys` 归属**：`bundle_profiles.publish()` 在绑定到 `person_id` 时同事务 `INSERT OR IGNORE` 写入 `historical_person_keys(instance, person_key, person_id)`；并在 `history.init_schema()` 幂等回填已有库中已绑定（`person_id IS NOT NULL`）但缺键的 `amembundle:%` 画像记录，使 `_EDITABLE_PROFILE` 保持单一严格口径且存量记忆包立刻生效。
3. **D301 自动画像刷新（`people_profile_refresh_versions`）接入消费链路**：在 `aureus/people/profile_refresh.py` 提供只读查询接口，把当前生效（`publish`/`adopt` 或 `rollback` 指向版本）的自动刷新画像接入四处：人际页概览摘要（`latest_profile_summaries`）、对话启发式召回与回复上下文（`platform_profiles` / `recall_group`）、长期记忆知识向量索引（`recall_profile_summaries`）、人物画像页浏览（`browse_profile_resources`）；若存在更新的人工正文覆盖（`local_profile_content` 或 `person_profile_overrides`）仍以人工覆盖优先。
4. **人际页与人物画像页统一核心用户口径**：移除 `aureus/web/people_api.py` 中对无好感记录且无迁入历史的普通联系人的静默丢弃；`PeopleDirectory.overview()` 支持 `limit: int | None = None` 全量单快照读取，人际页概览不再被 500 人硬截断；未绑定账号的游离画像（`person_id IS NULL`）仍仅留在人物画像页便于排查，不在人际页伪造联系人。
5. **迁入历史人物建档透传昵称**：`PeopleDirectory.publish_history` 与 `history.publish_in_transaction` / `_bind_account` 将 `record.name` 透传给 `_meet_id(..., display_name)`，遵守 D130 不覆盖用户手工改过的名字，仅替换空名或临时占位名（如 `QQ <账号>`）。
6. **自我回忆（`_self_recall`）恢复运行时长期记忆召回**：`memory/summary_store.py` 的 `search_summaries` / `search_authorized_summaries` 支持可选 `person_ids: frozenset[int] | None` + `person_for_claim` 按人过滤，`MemoryIndex.search` 从 `person_keys` 提取 `aureus:<id>` 传入并去掉 `and person_keys is None` 的阻断；`knowledge_summaries` 为可解析出 `person_id` 的 `fact` 附上 `person_key=f"aureus:{person_id}"`，`MemorySummaryIndex.search_knowledge_vectors` 支持可选 `person_keys: Sequence[str] | None` 过滤，`ConversationRecall._vector_recall` 去掉 `or person_keys is not None` 提前返回并透传 `person_keys`；关系图 `_graph_recall` 因图节点未按人归属，暂保持自指查询时跳过以避免张冠李戴。
7. **跨平台关联组展开**：`PeopleDirectory.memory_person_keys(person_id)` 复用 `linked_person_ids(person_id)` 返回整组所有成员的 `aureus:{pid}` 及 `maibot:{instance}:{key}`（有序去重）。

实现见 [3.218](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.218-people-profile-recall-and-memory-alignment.md)。

补充（2026-12-09 复审确认）：一、群聊自动启发式召回、回复及翻页只带当前页发言人的人物资料，自我回忆沿用提问者的关联组；显式 `query_memory`（含子代理查询）可查询页面外人物（D339 补充）；二、自动画像在人际概览、画像浏览、群聊上下文和知识检索消费前复用人物详情的来源复核，已建向量与预取结果在使用时重核，撤权后不可见、不可检索。

### D355 · 伪 CLI 视口富化同步、大厅空闲唤醒解锁与主动进房后置记账修复（2026-12-09，补充 D340、D345）

核查：伪 CLI 视口模式、大厅空闲唤醒与主动进房投递存在三处主链路断层。决定如下：
1. **伪 CLI 视口模式同步多媒体/引用/机器人富化，并消除 Replyer 历史重复与单目标丢失**：在 `ConversationFlow._generate_reply` 完成引用原文还原（`chat_history.references`）、缓存媒体描述（`inbox_media.cached_descriptions`）与实时看图/语音/表情富化（`inbox_media.enrich`），以及在视口构造阶段完成机器人发言人标记（`prompt_speakers`）后，按 `record.id > 0` 将富化后的 `TimelineRecord` 同步回 `job.viewport_page.messages` 并刷新 `job.viewport.snapshot`；在 `ConversationDelivery._reply()` 处于视口模式（`job.viewport is not None`）时，向 `build_reply_request` 传入 `history=()` 避免重复注入历史，并在多人批次锁定单目标（`plan.target_record_id` 或 `job.messages` 为子集）时在 `messages` 中保留当前已富化视口文本并明确标出本轮锁定回复的目标消息。
2. **会话结束与 `rest()` 释放 `PlannerNavigation.current`，解锁 `natural_lobby_wakeup()`**：`PlannerNavigation.rest()` 同步清空 `self.current = None` 及翻页瞬态字段（`page_index`、`page_hops`、`pending_newer_count`、`page_anchor`、`last_scroll_note`）；自然聊天在 `_collect_outcome()` 正常结束（回复已投递或沉默/无回复收尾）且不存在活跃会话内等待（`conversation_wait is None`）或待执行换房/大厅导航（`pending_entry is None`、`pending_lobby is None`）时释放 `current`，避免首条对话后白天空闲主动行为永久停摆。
3. **拆分 `ENTERED_TASK` 与 `CALLBACK_TASK`，恢复主动进房后置记账**：在 `heartbeat_outcomes.py` 中不再将 `ENTERED_TASK` 归入 `callback`；`allows_subagent` 校验与跳过 `_after_reply_delivery()` 仅针对子代理回调 `CALLBACK_TASK`。`ENTERED_TASK` 投递确认后正常执行 `_after_reply_delivery()`（日程承诺与结项、`_last_conversation_at`、`SocialLedger`、兴趣变更）、`_weariness.record_reply()` 与 `chat.consume_nudge()`；仅在 `selected.record.id > 0` 时写入 `metadata["in_reply_to"]`，无外部来信对象时不向外部发送系统 notice。

实现见 [3.219](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.219-viewport-enrichment-lobby-wakeup-and-entered-delivery.md)。

### D356 · 语言学习采样与在线表对齐、Worker 跨线程治理及运行期可靠性修复（2026-12-09，补充 D203、D241、D337、D345）

核查：开启 `focus_working_memory_enabled` 后语言学习样本饥饿、在线学习表与统计/策展链路割裂，以及 Worker 终端重连、跨线程操作、人设账号热同步、桌面私聊可见性与连接句柄泄漏等问题影响长期运行稳定性。决定如下：
1. **精选工作记忆模式下恢复日常消息语言学习采样**：在 `focus_working_memory_enabled=True` 时，来自已开启 `learning_source_allowed(scope)` 的外部人类来信（`record.id > 0`）进入回复批次处理时直接送入 `_collect_trimmed_learning()`（经 `PendingLearningBuffer` 按 `source_key` 去重），不再仅依赖精选工作记忆被容量淘汰时才收集样本；`tests/test_language_runtime.py` 中依赖会话学习开关或旧工作记忆裁切的用例显式配置前置开关以对齐 D337/D345 语义。
2. **在线语言学习表 `language_online_terms`（`online:<id>`）接入使用统计、策展、去重与读模型**：`LanguageStore.record_usage` 支持解析 `online:<id>` 键并校验 `language_online_terms` 对应 `kind` 后写入 `language_usage`；`LanguageCuration._entries`、`language_workbench_store.py`（`curate_expression`、`deduplicate`、`disable_unused`）与 `LanguageStatsReadModel` 同步纳入 `language_online_terms` 与 `language_online_evidence`。
3. **Worker 终端通道可重连且跨线程调用统一走 `CoreBridge`**：`Heartbeat` 提供 `detach_channel(name)` 并在 `_TerminalBridge.serve` 的 `finally` 中卸载 `"terminal"`；`_TerminalBridge`、`/control/shutdown`、`/control/restart` 与 `session_settings_api` 触发核心回调时统一经 `CoreBridge`（或 `core_loop`）投递回核心事件循环执行，不在 `aureus-web` 线程跨循环取消任务或调用 `_wake.set()`。
4. **运行期状态与资源收口**：`Heartbeat.apply_identity_edit` 在用户称呼或账号变更时同步调用 `self._people.ensure_user(...)`，使重启前 QQ 主人识别立即生效；`QQDesktop._visibility(key)` 按是否为主人账号区分 `USER_ONLY` 与 `PRIVATE`；`FocusMemoryStore` 只读方法改用 `closing(self._connection())` 关闭 SQLite 连接；`heartbeat_delivery._collect_initiative` 在 `can_deliver` 闭包内实时比对 `self._initiative_handoff_generation == handoff_generation`。

补充（2026-12-09）：旧 `language_entries` 与在线 `language_online_terms` 条目重复时，自动去重与策展只停用重复项，两份原件各自保留原有来源和证据片段，不跨表合并证据。

实现见 [3.220](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.220-language-runtime-worker-bridge-and-reliability.md)。

### D357 · 中文错别字字频量纲与候选排序修复（2026-12-09，补充 D299）

核查：`ChineseTypoGenerator.from_dictionaries` 把结巴 `Tokenizer.FREQ` 的原始词条频次（0–约 36 万）直接当作算法里的字频，而 BPP/MaiBot 原实现要求的是「把词典中所有含该字的词频累加后归一化到 0–1000」的汉字使用频率。实测 26703 个汉字中，原始量纲下 `min_freq=9` 放过 8854 个（含大量生僻字）；`min_freq=5000` 仍放过 678 个，且 `影→硬`（`硬` 归一化字频仅 10.2）仍会出现。第二个原因是候选排序 `sorted((权重, 候选字), reverse=True)` 在权重并列时按 Unicode 码点从大到小取前五，系统性偏向码点更高、通常更生僻的字；实测 `园` 的同音候选前五正是 `院/远/袁/缘/愿`，更常用的 `元/原/员` 排不进去；整词路径存在同样问题。

决定：一、恢复上游字频口径：从结巴默认词典的「词→频次」表按字累加，归一化到 0–1000，作为 `character_frequency`；原始词频单独作为 `word_frequency` 供整词路径使用；字频表缓存到数据根目录 `cache/char_frequency.json`，缓存带 jieba 版本，升级后重建。二、`min_freq` 与 `_MAX_FREQUENCY_DROP=200` 只作用于归一化字频；`min_freq` 范围收紧为 0–1000，配置说明改为归一化字频。三、候选排序只按权重（稳定排序，并列保持拼音字典顺序），不再用候选字作第二排序键；整词路径同样按分数稳定排序。四、整词候选对齐上游：候选词必须在词频表中，且词频不低于原词频的 0.1，组合分数 `词频×0.7+归一化字频均值×0.3` 不低于 `min_freq`。不改其他错字参数、纠错权重、投递与撤回流程、配置键名。

实现见 [3.221](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.221-chinese-typo-frequency-scale-and-ranking.md)。

补充（2026-12-10）：保留本条的过滤、排序和错声调规则，接受「影→硬」这类低概率替换；不为单个词新增黑名单或特判，验收示例按实际候选修正。默认阈值 9 下「硬」归一化字频约 10.17，从「影」第三声抽到第四声时它是排除原字后的唯一候选，因此仍可能出现。

### D358 · Planner 三次纠错机会与独白去限制（2026-12-10，取代 D297、D320 中独白硬校验部分）

核查：2026-12-10 00:15 的 planner 日志中，deepseek-4.1-flash 两次 `reply` 因 `monologue` 缺少第一人称被 `validate_monologue` 拒绝（`value_error`，长度并未越界）；第三次 `reply` 在参数校验前被“重复工具调用超过上限”拒绝。原因是重复检查先于参数校验，校验失败的调用也计入 `seen_calls`，且重复比较键排除 `monologue`；模型只改独白时，第三次尝试被提前挡掉。D320 设计的“初始 + 2 次纠错、第 3 次失败才终止”实际只有 2 次可用。

决定：一、参数校验失败和 `tool.handle()` 返回 `None` 的语义失败都不消耗重复调用额度；重复计数只在调用通过参数校验后计入，语义失败在回填纠错前撤回本次计数。这样 2 次纠错重试对两类错误都真正可用；通过校验并形成结果的重复调用仍按 `planner_duplicate_call_limit` 拒绝。二、删除 `monologue` 的强制性第一人称正则和 1–160 字限制，不增加任何替代校验：`reply.monologue` 缺失、为 `null`、空串或任意长度字符串都按原样接受，缺失或 `null` 时按空串交接；工具 schema 仍把 `monologue` 列在 `required` 中作为对模型的提示，但运行时不再因独白内容或存在性拒绝调用。其他工具的 `monologue` 仍可省略或为 `null`。三、同步删除 `validate_monologue`、`_FIRST_PERSON`、`MONOLOGUE_MAX_CHARS`，并修改工具字段说明和 Planner 提示词中“1–160 字第一人称”的硬性措辞，改为不带强制要求的角色自白说明。四、日志仍只记录字段路径、错误类型和说明，不记录独白原文；长独白进入时间线和回复器上下文时不额外截断，若后续需要控制体积另立决定。

理由：独白是给回复器的表达方向参考，文体、长度和是否存在不应由代码强制；模型反复写无主语中文独白导致校验失败和整轮无回复，违背 D320 减少无谓中断的初衷。D297 的全局独白机制、存储、注入和开关不变，仅其“第一人称”硬校验和 D320 的“1–160 字第一人称”硬校验由本条取代。

实现见 [3.222](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.222-planner-retry-budget-and-free-monologue.md)。

### D359 · 回复前检索热路径的性能修复（2026-12-10，补充 D351、D353、D354）

核查：按 3.215 的新口径回放最近 245 轮，`replyer_ms` 为 15–24 秒而回复器调用只有 4–11 秒，差额稳定在 10–14 秒；账本时间戳显示 planner 完成后约 7–8 秒才发出表达 embedding，再过 3–4 秒才 rerank。只读实测（同一份 aureus.db）：`LanguageStore.entries(EXPRESSION)` 7112 条约 0.28 秒，`ExpressionVectorIndex.indexed` 7109 条向量约 1.95 秒（逐条 JSON 解码），`rank_expressions` 约 0.94 秒，`_current_fingerprints` 又把候选完整重读 3 次；planner 的 `query_memory` 工具实测 18–29 秒，其中 `PeopleDirectory.recall_profile_summaries()` 对 1051 个联系人逐个打开只读连接并查画像，单次 6.8–11.3 秒；知识向量扫描本身 10681×1024 维约 0.18 秒，不是主因。D353 的 20 秒工具预算只在轮次/工具之间检查，单个 `query_memory` 可以跑满 28 秒；D351 只拆出了网关等待/记账，表达索引与画像枚举仍混在 `replyer_ms`/`planner_ms` 里。

决定：
1. **表达向量快照缓存**：`ExpressionVectorIndex.indexed()` 在进程内按 `(space, active_version, generation)` 缓存活动快照的已解码向量（`array('d')`，保留 float64 精度），只保留当前空间；版本链或发布代号变化时整体重建。条目仍每次从 `LanguageStore` 现读，指纹过滤规则不变；`_candidates` 在 `reference()` 内只加载一次，供 `indexed` 和第一次指纹核对使用，重排后与终选后仍各做一次现读复核，保持中途变更的现有语义。缓存只省重复读取与解码，不改变候选、阈值、评分和最终入选。
2. **画像摘要批量枚举**：`PeopleDirectory.recall_profile_summaries(person_ids: Sequence[int] | None = None)` 用一个只读连接完成整批联系人的摘要读取，新增 `history.visible_profile_sections_many()` 在同一事务里逐人复用连接；`person_ids=None` 保持全量，传入时按 id 过滤，空序列返回空。画像正文不做跨调用缓存，来源授权和撤权复核仍每次现读，避免 `recheck_profile_hits` 拿到过期正文。`MemorySummaryIndex._knowledge_items` 接受 `profile_person_ids`，`search_knowledge_vectors` 从 `person_keys` 的 `aureus:<id>` 提取并下传；`recheck_profile_hits` 只枚举命中项涉及的人。
3. **墙钟预算约束单个工具**：补充 D353，`planner_tool_budget_seconds > 0` 时，工具执行使用剩余预算作为 `asyncio.timeout`；超时把该工具记为 `failed`（原因“工具时间预算已用完”），不伪造结果，结束本轮查询并进入既有的最终终止调用路径。线程中的底层查询被取消等待后可能继续跑完，但不再阻塞规划器；不新增配置。
4. **观测子阶段**：补充 D351，新增 `expression_recall_ms`（`replyer_ms` 子集）和 `memory_recall_ms`（`context_ms`/`planner_ms` 子集），只用于观察，不加入任何总用时。
5. **不改召回语义**：候选池、过滤、阈值、评分权重、`expression_selector` 开关、D158 的轮数/工具数上限、D103 的再审协议、防抖与打字延迟均不变。

理由：这两段是当前 30 秒以上回复里未被任何任务覆盖的主要耗时；根因是重复的全量读取与 N+1 连接，而不是模型本身。先修根因，D353 的预算只作为兜底；观测子阶段用于重启后验证收益。

实现见 [3.223](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.223-reply-retrieval-hot-path-performance.md)。

补充（2026-12-10）：真实库性能验收改为一次只读探针，只记录耗时与计数，不打印内容、不落盘，也不写成易碎测试；实测 1051 人画像摘要 0.594 秒，7112 条表达条目、7109 条命中向量，`indexed()` 冷读 2.354 秒、热读 0.035 秒，结果记入任务单自检清单。
补充（2026-12-10）：保持表达候选的复用口径。第一次指纹核对复用 `reference()` 开头的候选读取，因此嵌入与粗排窗口内被停用、移除或修改的条目，其旧正文仍可能进入本次重排或终选请求；重排后与终选后的两次现读复核会将其从最终回复中剔除。保证口径为“最终回复不含已停用或已修改的条目”，不要求下游器官完全看不到旧正文；不恢复嵌入后的全量现读，也不新增按 `entry_key` 复核入围条目的接口。

### D360 · 收件箱作为平台聊天唯一真相源、时间线瘦身、旧消息时效治理与自动引用实时重算（2026-12-10，部分取代 D345、D156 实现口径）

核查：此前虽然在上下文层面实现了伪 CLI 分页视口与 `focus` 精选工作记忆（D345），但底层仍存在结构性耦合：`_take_in_perceptions` 将读到的平台入站消息以 `clock.now()` 逐条抄写进 `timeline`，`conversation_page` 翻页查的是 `timeline` 而非 `inbox_messages`，`refresh_latest_page` 被迫混入负编号假记录导致顺序错乱，`navigation_enter` 填充倒序历史；同时 `priority_messages`、空闲进房与被抢占退回 `_unanswered` 的批次均无过期上限，导致旧消息被改写为当前时间并作为“收到新消息”复活回复，`with_mention_pull` 误把旧未读当成近 5 分钟热聊；此外 D156 自动引用仅在思考前冻结快照上计算（末尾目标距离恒为 0）且按假入库时间算年龄，加之 `reply_outbox` 在 `emoji.before_text=True` 时把引用额度消耗在表情上，导致“离得远的消息自动引用”几乎失效。

决定：
1. **平台聊天原件以 `inbox_messages` 为唯一真相源，时间线瘦身**：QQ 等平台入站消息不再逐条写入 `timeline` 的 `EVENT_MESSAGE`，由新增 `inbox_projection` 按真实发送/收件时间投影为只读视图；`timeline` 只记录主要事件（自身回复、本地通道、醒停、判断、激素、日程、探索、日记等）。
2. **伪 CLI 视口与翻页直读 `inbox_messages`**：`conversation_page`、`scroll_page` 与 `refresh_latest_page` 直接分页读取 `inbox_messages`（含入站和已确认外发、排除撤回），使用真实 `inbox_messages.id` 作为翻页锚点，彻底移除 `-message.id` 假记录；修复 `navigation_enter` 倒序历史，视口模式下不再重复拉取 `timeline` 历史。
3. **`FocusMemory` 复合主键支持双源回查**：通过 Alembic `0017_focus_memory_source_kind` 为 `working_memory_focus_items` / `seen` / `archive` 增加 `source_kind`（`'timeline' | 'inbox'`）复合主键，无损保留历史 `timeline` 条目并支持直接回查 `inbox_messages` 原件。
4. **旧消息真实时间与时效治理**：全链路保留 `source_timestamp`（缺失回退 `received_at`）真实时间；新增 `inbox_stale_message_seconds`（默认 1800 秒），超过阈值的旧优先未读不再复活混批，退回 `_unanswered` 的过期批次自动清理并写中断留痕；主动进房遇到全员过期未读时以浏览模式打开并标注距今时长；`with_mention_pull` 按真实时间统计近 5 分钟发言；`dialogue_format` 不再把源时间与当前时间并排输出。
5. **D156 自动引用实时重算与出箱修复**：`auto` 模式在规划后与**文字首段实际投递前**均按 `inbox_store` 实时新消息数与真实年龄重算；`reply_outbox` 禁止 `EmojiReplyPart`（含 `before_text=True`）消费或携带 `quote_source`，确保引用严格落在文字首段；Planner 显式 `always`/`never` 始终优先。

实现见 [3.224](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.224-inbox-native-viewport-and-timeline-slimming.md)。
补充（2026-12-10）：3.224 四项实现口径已定：平台会话的 `job.history` 改读 `inbox_messages`；投影记录显式写 `source_kind` 并以 `(source_kind, id)` 作身份；语言学习样本与证据带来源；`in_reply_to` 只放 timeline 编号，inbox 编号走 `in_reply_to_inbox_ids`。

### D361 · 规划工具预算只累计工具执行时间（2026-12-10，补充 D353、D359）

核查：D353 的 `planner_tool_budget_seconds` 从 `dispatch_planner_tools` 入口开始按墙钟计时，D359 又用剩余墙钟作为单个工具的超时。2026-12-10 的一次调用详情显示，规划模型调用和无效工具调用重试先消耗了预算，查询工具执行后 `reply` 被跳过，最终终止调用又没有给出有效决定，整轮不发言。设置页写的是“限制串行规划工具调用的总墙钟时间”，维护者确认本意是只限制工具执行，不应把模型思考时间算进去。

决定：一、`planner_tool_budget_seconds` 改为累计**工具执行时间**，不含规划模型调用、无效调用重试、参数校验、历史整理和最终终止调用；0 仍表示关闭。二、每次工具执行从进入工具处理块开始计时，到返回结果或超时结束，累计到 `tool_time_used`；单个工具的超时取 `budget_seconds - tool_time_used` 的剩余值。三、预算耗尽的判定和后续路径不变：停止继续查询、未执行工具标记 `not_run`、用只含终止工具的请求做一次最终调用；最终调用仍受 `thought_deadline_seconds` 约束。四、配置键名、默认值 20 秒和范围 0–180 不变，只改设置页说明和实现口径。五、不改 D158 的轮数/工具数上限、D103 的再审协议和工具预算之外的任何超时。

理由：模型延迟不应挤占工具预算；工具预算是为了限制查询和外部动作的等待，而不是限制模型思考。此次事故中模型调用和重试吃掉了预算，导致已选中的回复被跳过。

实现见 [3.225](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.225-planner-diagnostics-and-tool-time-budget.md)。
补充（2026-12-10）：预算耗尽后的最终调用不再要求恰好一个工具；只要批次含至少一个 `reply` 就接受整批，`reply` 之后的附加工具按既有终止顺序处理（`wait`/`stop` 合并，其余标记 `not_run`）；0 个或不含 `reply` 的多个工具仍返回 `None`，由 3.225 诊断记录原因。

### D362 · 后端公共层与网页实时连接的职责边界（2026-12-11）

网页应用工厂负责组装，单连接的实时协议和投递生命周期由网页传输模块负责。记忆与收件箱共享基础层的事务内脚本执行器。公共层禁止反向依赖任何业务包，新增包自动纳入检查。理由和验收见 [3.227](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.227-backend-modularity.md)。

### D363 · 会话媒体与 QQ 头像持久化（2026-12-11）

核查发现 `QQAvatars` 只有进程内 64 项、5 分钟缓存，`inbox_messages.attachments` 只保存平台 `file_id`，普通会话图片和头像都无法跨重启恢复。决定：一、在数据根目录建立独立的普通会话媒体仓库和 QQ 头像仓库，普通媒体按 SHA-256 内容寻址，头像按完整平台/账号/会话范围/目标键稳定寻址；二、消息附件保留原始平台标识，同时记录 digest、MIME、大小和可用状态，历史读取先读本地，缺失时才用原始标识补下载；三、头像图片与元数据采用临时文件加原子替换，有限 TTL 只控制上游重新验证，不阻止有效本地副本在上游暂时不可用时显示；四、网页媒体接口只返回经过当前会话授权核验的本地原件，不把 QQ URL 交给浏览器；五、清理按数据库活跃引用和保留期限/大小上限执行，不影响表情库、记忆包、`chat_assets` 和用户主动授权素材。实现见 [3.228](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.228-persistent-media-cache.md)。

### D364 · 旧迁移语料与梗百科插件（2026-12-11）

按现行迁移规则恢复旧快照中可用的表达，保留来源、人工编辑、停用与移除记录。梗百科使用 MaiBot 插件所用的公开词库和现有本地检索入口，联网更新由维护者选择，后台更新成功后才切换版本。见 [3.230](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.230-language-and-meme-wiki.md)。

### D365 · 收件箱头像按 QQ 身份复用（2026-12-11）

目录与消息行使用完整会话范围和头像目标生成稳定的同源地址，由浏览器在登录范围内复用。服务端每次读取按当前会话可见原件授权，区分登录 Cookie，30 秒后可按 ETag 重新核验。见 [3.231](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.231-avatar-cache-by-account.md)。

### D366 · 视觉原件准备并行及后台描述调用隔离（2026-12-11）

规划器启用视觉模型时，普通图片原件的授权读取、解码和缩放应与回复上下文准备并行，仍按 `[vision].max_images_per_request` 上限选取最近图片并在器官请求时核验原件可见性。图片 VLM 描述仍由独立后台 worker 运行。并发上限为 1 时先完成本轮回复思考，再启动后台图片任务；新一轮优先于上一轮尚在执行的图片任务。多个许可时两者并行，全部器官调用沿用同一网关的预算和许可。见 [3.232](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.232-parallel-vision-input.md)。

### D367 · 自动补发表情的默认语义门槛（2026-12-11）

为减少与正文仅弱相关的补图，将标签匹配默认下限从 0.25 提到 0.30。沿用独立的 `qq_emoji_followup_threshold`，已有显式配置继续生效。见 [3.233](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.233-emoji-followup-threshold.md)。

### D368 · 用有效活动和疲劳调节主动浏览与聊天（2026-12-11）

取消社交需求、昼夜活力及当前会话厌倦；保留睡眠与心流。全局无聊从最近一次实际参与的活动起算，空闲约一刻钟可主动浏览。被动群流量不算参与。活动使用统一标签和成功凭据，高疲劳在自主接话入口让出会话，休息后恢复。观察台在状态摘要显示剩余读数。取代 D76、D190、D338 中相冲突的部分。

### D369 · 建立按机制检索的前后端开发手册（2026-12-11）

以 `docs/handbook/README.md` 作为开发入口。按后端状态所有者和前端页面、组件、素材组织条目，每个机制用一两句说明用途，列出可复用的入口、标签或参数及源码。运行配置和 HTTP 接口从现有声明生成可查的参考表。后续变更公共接口、行为标签或资源时，同一步更新对应条目并检查生成页。见[任务单](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.235-developer-handbook.md)。

### D370 · QQ 聊天记录查询（2026-12-11）

沿用 `read_platform_history` 读取当前获准 QQ 会话已经保存的原文。规划器可按关键词、条数、游标和最近天数查找；时间依据项目时钟。参考 MaiBot 的关键词和时间检索方式，沿用 Aureus 的账号、会话和已读范围。见[任务单](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.236-qq-chat-history.md)。

### D371 · QQ 合并转发阅读（2026-12-11）

OneBot 接收合并转发时展开原节点，文字留在对应作者引文中，图片复用当前附件及视觉处理。操作台使用已有收件箱消息详情。见[任务单](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.237-qq-forward-reading.md)。

### D372 · 长期记忆只保留三类知识并在卡片内维护（2026-12-11）

长期记忆的用户可见类别收敛为段落、情景记忆、事实。筛选和事件生成对照 MaiBot/A_Memorix 的知识类型检测、Episode 策略及无效内容拒绝规则；纯投递/在线状态结果不成为长期候选，来源原件仍保留。文字记忆卡片提供编辑、删除和启停，日常模块退出“记忆检修”“记忆移除”专页。图片原图状态以真实归档资产为准。人物画像目录隐藏未建档对象并默认只显示每人最新三份。实现见 [3.238](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.238-long-term-memory-filter-and-ui.md)。

### D373 · 长期记忆进入规划器时强化（2026-12-11）

长期记忆实际进入主规划器输入即算想起，包含自然召回和查询工具结果，即使本轮沉默也计入。同一轮同一来源只强化一次。各类长期记忆统一采用艾宾浩斯式指数近似，沿用基础半衰期 30 天，每次想起延长基础值的一半，默认上限 180 天。时间从最近一次想起或记忆本身的时间起算，强化和评价分别记账。遗忘只降低召回排序，原件保留，低分仍可命中。见[任务单](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.239-planner-memory-retention.md)。

### D374 · 运行时并发与故障定位（2026-12-11）

头像同步按缓存键隔离；启动回执核对保持完整性并移出核心循环的阻塞路径。后台空领减少写入口竞争，摘要校验和网页慢请求保留不含正文的阶段信息。验收见 [3.240](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.240-runtime-failures.md)。

### D375 · 空闲联想独白与想说、想问的待办事项（2026-12-12）

Phase 3 在空闲心跳中按冷却触发低成本联想，涉及人物时查询已有画像。Planner 自由表达，念头沿唯一内心独白留痕；可选的想说、想问意图复用自主未完之事，以 1–5 级重要度独立于热情度排序，保留来源与适用范围。翻群时由 Planner 判断打扰成本和表达方式，对应事项在送达后完成。理由是让念头延续到合适的聊天机会，同时避免每拍强制生成或因格式中断。观察页复用现有卡片。见 [3.241](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.241-associative-thoughts.md)。

### D376 · 来源会话不明的迁入素材参与联想（2026-12-12）

启用且可召回的历史素材可参与空闲联想。无法确定来源会话时，由它产生的独白和待办仅供内部留存与本机观察，保留原始资料及关联关系。如此可以延续历史记忆，同时遵守已有的会话可见范围。

### D377 · 总览和观察页按区域就绪（2026-12-12）

时间线与总览共用核心循环，逐条同步查库会拖慢心跳，首读整页等待又会挡住已有内容。焦点投影改用线程外批读，核心循环负责可见性核对。总览和观察页在路由就绪后开放内容区，各区域独立加载与报错。规划器快照细分未读耗时，为后续优化提供依据。见 [3.242](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.242-responsive-console.md)。

### D378 · 高优先级来信在回复边界插队并恢复原会话（2026-12-12）

其他会话的绑定用户、提及、特别关心和经核实的定向引用沿用现有未答队列。绑定用户优先，但不取消正在进行的聊天。当前回复全部分段投递结束后，优先处理另一个会话的一批来信，再恢复原会话有效驻留和未答消息；临时会话的继续驻留建议不延长交接。撤权、过期或急停不恢复失效驻留。

`priority_handoff_enabled` 默认开启，取代空闲群让位和摘要控制切换的分支，以及 D149、D352 中绑定用户打断在途回复的规则。后台抢占独立保留。见 [3.243](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.243-priority-session-stack.md)。

### D379 · 模型瞬时故障按配置重试（2026-12-12）

D132 的一次上限与服务商设置不一致。业务 LLM 按 `max_retry` 追加重试；D346 熔断按一次路线调用的最终结果计数，不在组内截断。冷却后的探测仍只发一次，费用逐请求记录。见 [3.244](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.244-model-retry.md)。

### D380 · 疲劳只计对话（2026-12-12）

后台工作与模型重试不代表聊天强度。改按实际送达的聊天回复计算，每轮只记一次，折合原来的 3 次调用负荷，保持已有门槛和恢复参数。见 [3.245](https://github.com/cookies524288/AureusBot-digital-life-project/blob/fbd800ca7a7d380bfb6674767acf7981a95feb28/docs/tasks/3.245-chat-fatigue.md)。

### D381 · 以状态归属和可重跑的验收治理模块化单体（2026-12-12）

导入规则不能发现共享对象上的交叉写入。先将索引任务的启停、冷却与结果回收交给单一所有者，批内重试仍归 IndexSupervisor；人物概览、资源请求与旧库匹配按职责隔离，不调高结构基线。发布沿用已有检查入口，增加手册一致性和合成数据恢复验证。短测、耐久测试和实机验收分别记录，不以通过一项替代其他项。见 [3.246](tasks/3.246-governance.md)。

### D382 · 分段回执只结算一次，性能报告必须有有效样本（2026-12-12）

聚合计数不能识别同一回调被重复调用。以每次投递为单位结算；重复结算必须显式报错且不能释放同会话其他分段。耐久验证沿用现有合成载荷，分窗输出指标而非永久积累请求时长；发布报告缺样或非法数值不得当作零耗时放行。见 [3.246 E–G](tasks/3.246-governance.md)。

### D383 · 当前轮通知与平台原件的有效期（2026-12-12）

平台聊天分页不应包含通知，但不能因此丢失本轮实际触发的表情和戳一戳。仅在当前轮呈现已核实的触发信息，引用仍由聊天原件接口复验。平台撤回改变历史版本，已确认的撤回动作保留成功状态，本轮中断，不用旧上下文继续规划。精选工作记忆展示和压缩时同样不能以时间线副本取代已撤回的原件；不删除时间线或改变长期记忆范围。见 [3.246](tasks/3.246-governance.md)。

### D384 · 发行安装包携带同一提交的配套源码（2026-12-13）

控制台编译产物与浮动分支不能证明源码对应。正式发行从固定提交的白名单源码快照离线构建 wheel，把核验过的同一份 ZIP 嵌入包，控制台常驻入口提供下载和第三方通知。只提供固定静态文件，不在服务运行时访问 Git、打包本地目录或访问外网。普通开发安装没有配套包时如实说明，不可作为发行包。原许可证不变。见 [3.246](tasks/3.246-governance.md)。

### D385 · 精选滚动摘要采用全局原件版本（2026-12-13）

精选摘要继承前一轮摘要，无法仅检查最后一批编号，也不能可靠地从生成文本局部剔除撤回内容。与普通工作记忆共用原件库的全局版本，撤回或清理后不再展示或继承旧滚动摘要，重新压缩从仍有效的待处理原件开始。历史无版本摘要仅在无原件库或原件库尚无排除记录时可用。不改写时间线、归档或夜间沉淀。代价是同一摘要中的无关会话片段也暂停使用，保留原始资料。见 [3.246](tasks/3.246-governance.md)。

### D386 · 收件箱会话摘要按索引范围读取（2026-12-13）

百万条合成消息的会话列表每次聚合全部历史。改从会话出发，在单条查询中分别定位末条原件、未读区间与符合条件的私聊头像来源，保留原有可见性与排序。复用现有索引，不增加物化计数、缓存或迁移。见 [3.246](tasks/3.246-governance.md)。

### D387 · 发布证据保留最慢样本，自动检查分层启用（2026-12-13）

独立最大值不一定来自同一次写入。保留原门槛和计时口径，压测按操作仅附最长持有那次的分段，不拼接不同样本、不记录库路径。持续集成沿用现有检查命令，区分每次变更、定期回归与手动完整候选；自动运行须仓库负责人确认资源预算后启用。流水线只验证，不发布或重启实例。见 [3.246](tasks/3.246-governance.md)。

### D388 · 候选源码与合成数据必须可核对（2026-12-13）

同一虚拟环境中按文件执行脚本与按模块运行测试可能导入不同副本。完整发布先确认脚本实际解析的包来自当前候选，不符即停止，不靠修改搜索路径掩盖错装。压测复用合成库前核对初始规模与随机种子，旧标记不能证明来源时要求换新目录，不改写旧数据。审批负载轮转目标及判定以覆盖真实变更，仍按请求而非成功变更次数计数。保留原写入计时范围与 250ms 上限。见 [3.246](tasks/3.246-governance.md)。

### D389 · 挂起驻留由收件箱独占恢复（2026-12-13）

心跳负责确定交接批次何时收束、核验运行权限和处理失效批次，不直接弹出挂起项。收件箱 `InboxAttention` 持有原驻留及其时限，按原顺序复核并恢复身份，外部不能传回任意旧快照。保持 D378 的优先级、回执边界和过期语义，不新增持久状态。见 [3.246](tasks/3.246-governance.md)。

### D390 · 思考槽只允许心跳生命周期协调器写入（2026-12-13）

`_thought` 表示唯一后台思考槽，创建、发布、取消、完成收集和清空必须经一个所有者协调；调用方只申请启动或取消，并观察不可变快照。协调器须拒绝占用冲突，并保留并发任务完成时旧结果不得清除新任务、急停与暂停收尾、思考结束触发后续排程等既有行为。所有权迁移按任务类别小步进行，禁止批量改写来掩盖回放差异；不把数据模型拆成不增加明确隔离能力的包装层。见 [3.246](tasks/3.246-governance.md)。

### D391 · 分词表离线加载与完整性校验（2026-12-14）

LiteLLM 1.109.1 的随包分词表含 CRLF，tiktoken 0.14.0 校验原始字节失败后会删除该文件并下载。按 D38 与 06 号文档，器官初始化只读随包资源，仅规范换行并核对官方摘要，在私有临时目录通过公开接口加载，结束后清理。缺失或损坏须明确报错，禁止下载、改写安装目录或关闭校验。见 [3.246](tasks/3.246-governance.md)。

### D392 · 迁移中进程崩溃后须恢复到可启动数据库（2026-12-15）

SQLite Alembic revision 0021 在两次 DDL 之后强制进程退出，重启仍记录 0020，却已含新列。当前 `prepare_database` 会把这份半迁移库再次备份，再次失败并恢复到同一坏状态，无法自愈。每次迁移须保证进程终止后的恢复边界；恢复只能使用验证过的迁移前快照，不能把损坏当前库误作新备份。按真实交付包做合成库子进程强退、重新启动和重试演练，核对 revision、完整 schema、数据保留及 `integrity_check`。不得以 KeyboardInterrupt 或单事务异常替代进程终止证据；不降低迁移原子性或静默丢失数据。见 [3.246](tasks/3.246-governance.md)。
