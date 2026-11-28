# 提示词前缀与缓存命中率审计（2026-11-28）

审计提交 `fff5fb3fa181b38ffbda8680dc861bd6b5a65339`，复核于 2026-11-29。以下行号对应这个提交。依据 D194，核对运行路径与合成请求，不改变模型入参或缓存策略。`docs/10-decisions.md:1514`

## 实际消息顺序

适配器取一次模板快照，先放 `system`，再按输入顺序放 `preceding_messages`，最后放 `user` 的 `prompt`。`context` 中的任务名、来源记录编号是内部字段，不会作为独立消息加入数组。`aureus/organs/llm_adapter.py:1655`、`aureus/organs/llm_adapter.py:1834`、`aureus/organs/interface.py:84`

| 器官 | 组装后的消息顺序 | 实际来源 |
|---|---|---|
| Planner | `system` 为 `full_context`，有四层人设。没有 `preceding_messages`。唯一的 `user` 依次为获准的工作记忆、按早到晚合成的一段历史、本批新消息（可选目标带候选记录编号）、黑话、再审理由、启发式召回、规划任务与输出要求、工具名称及描述、按能力加入的习得表达意图／日程／兴趣／召回说明，最后按场景追加点名、定时回看或限时叮嘱。 | `aureus/heartbeat/conversation.py:538`、`aureus/heartbeat/conversation.py:2039`、`aureus/heartbeat/context.py:762`、`aureus/heartbeat/conversation.py:2054` |
| Replyer | `system` 为 `replyer_context`，省去行为风格，并在最后追加由配置生成的注意力漂移说明。`preceding_messages` 先逐条放历史（己方是 `assistant`，其余是 `user`），再逐条放本轮新消息（`user`）。如有参考，再追加一条 `user`，依次放获准的工作记忆、召回、人物资料、黑话、习得表达、规划意图／理由／被点名判断／回复参考。最后一条 `user` 放长度上限、发言规则、可选分段规则和本次审核标记。 | `aureus/heartbeat/conversation.py:2358`、`aureus/heartbeat/conversation.py:2382`、`aureus/heartbeat/context.py:682`、`aureus/heartbeat/context.py:708` |
| Judge | `system` 为不变人格、可变人格（非空时）、有权使用且已开启的自身读数。没有 `preceding_messages`。唯一的 `user` 依次放同源历史、本轮带记录编号的新消息、判断任务和输出格式。历史从本轮历史按来源筛选后取最后 `context_messages` 条；`context_messages=0` 时不放历史。 | `aureus/heartbeat/conversation.py:866`、`aureus/heartbeat/conversation.py:940`、`aureus/heartbeat/conversation.py:1753`、`aureus/heartbeat/context.py:502`、`aureus/heartbeat/context.py:885` |

当前普通聊天没有 D59 旧描述的「低档位合并调用」。普通会话仍先走规划器，仅在本轮采纳明确的发言决定后才生成回复；低档位影响模型偏好、历史窗口、长度和判断资格。主动联系另行发送 `initiative_plan` 和 `initiative_reply`，不作为普通聊天合并样本。`docs/10-decisions.md:521`、`docs/10-decisions.md:1034`、`aureus/heartbeat/reply_strategy.py:97`、`aureus/heartbeat/conversation.py:1147`、`aureus/heartbeat/conversation.py:1758`、`aureus/heartbeat/main_loop.py:4317`

带图时，适配器在最后一条 `user` 内组装文字、图片标签与图片。Planner 的正式工具定义另放请求 `tools` 字段。工具查询后的同轮规划请求，在已有消息之后追加 `assistant` 工具调用及其 `tool` 结果，按交换顺序保留以前的记录。直连 OpenAI 兼容入口发送此请求体，其他路线交给 LiteLLM 转换，可能有协议专属工具。`aureus/organs/llm_adapter.py:1674`、`aureus/organs/llm_adapter.py:1977`、`aureus/organs/llm_adapter.py:480`、`aureus/organs/llm_adapter.py:1019`、`aureus/heartbeat/planner_tools.py:854`、`aureus/organs/llm_tools.py:25`

## 系统消息逐段稳定性

Planner 和 Replyer 使用同一组装函数，均按下表顺序排列。可选段为空便省略，因此段的出现和消失也会改变字节位置。`aureus/heartbeat/context.py:394`、`aureus/heartbeat/conversation.py:831`

| 系统段落 | 稳定性及来源 | 证据 |
|---|---|---|
| 固定开头、姓名、别名、性别 | 固定模板期间、身份未编辑时稳定；别名和性别可能省略。 | `aureus/heartbeat/context.py:438` |
| 生日与年龄 | 生日取身份，年龄按当地日期计算，通常跨生日变化；生日无法解析或尚未来到时用仅含生日的段。 | `aureus/heartbeat/context.py:348`、`aureus/heartbeat/context.py:445` |
| 主人称呼或非主人说明 | 同一联系人身份稳定时可复用；切换主人／联系人会换段，同群更换发言者可能改账号字段。混合发言者在规划前用未选定对象说明，在选择目标后按目标重建。固定安全说明与代码中的可见范围校验同时存在。 | `aureus/heartbeat/context.py:81`、`aureus/heartbeat/context.py:452`、`aureus/heartbeat/conversation.py:511`、`aureus/heartbeat/conversation.py:769`、`aureus/heartbeat/conversation.py:1197` |
| 不变人格、可变人格、行为风格、表达风格 | 不变人格随身份编辑；后三层也可能由人设成长改变。可选层只在非空时发出，Replyer 省略行为风格。 | `aureus/heartbeat/context.py:28`、`aureus/heartbeat/context.py:457`、`aureus/identity/models.py:60`、`aureus/heartbeat/conversation.py:852` |
| 当前时间 | 来自时钟，格式精确到分钟并带 UTC 偏移，同一分钟与固定时区下字节相同。 | `aureus/heartbeat/conversation.py:807`、`aureus/heartbeat/context.py:468`、`aureus/common/time_format.py:16` |
| 醒来信息与停机摘要 | 同一次运行里通常稳定，重启或时区变化时更新。 | `aureus/heartbeat/context.py:471`、`aureus/heartbeat/downtime.py:21` |
| 身份调整说明 | 离线变更取已记层名；运行中变更只作为一次性提示，取用后清除。 | `aureus/heartbeat/context.py:480`、`aureus/heartbeat/conversation.py:808` |
| 身体摘要 | 随本轮身体读数和回复策略变化；无读数、状态关闭时省略；扮演模式用固定文字。 | `aureus/heartbeat/context.py:485`、`aureus/heartbeat/conversation.py:1028` |
| 激素、好感、心情 | 激素取时钟、目标、有效触发和长度影响，两个器官的行为解释不同；好感按当前人物取得，心情取当次评估，按事件或轮次变化。 | `aureus/heartbeat/context.py:487`、`aureus/heartbeat/conversation.py:820`、`aureus/heartbeat/conversation.py:964` |
| 日程、主动联系原因、兴趣与近期收获 | 日程按当前人物和未完成事项变化；原因只用于相应主动联系语境；兴趣按开关、已确认用户与私聊可见性决定是否出现，内容随兴趣或收获更新。 | `aureus/heartbeat/context.py:493`、`aureus/heartbeat/conversation.py:820`、`aureus/heartbeat/conversation.py:849`、`aureus/heartbeat/interest_changes.py:28` |
| 注意力漂移（仅 Replyer） | 配置不变时稳定，位于系统消息末尾。其字节可保持不变，但无法越过更靠前的差异成为连续前缀。 | `aureus/heartbeat/context.py:181`、`aureus/heartbeat/context.py:718`、`aureus/heartbeat/conversation.py:2390` |

Judge 的两层人格在身份及模板相同时稳定。自身读数排在两层人格之后，随本轮身体、情绪、心情变化，是否出现受来信、来源信任、场景、扮演模式、配置和可用读数共同影响。关闭读数且人格没变时，整个系统消息可保持相同，首处变化通常在 `user` 的历史或新消息。`aureus/heartbeat/context.py:502`、`aureus/heartbeat/conversation.py:940`、`aureus/heartbeat/conversation.py:1758`

## 首处变化与稳定字节数

只测渲染后单条消息 `content` 的 UTF-8 字节，不含角色、HTTP 包装、工具和供应商分词。使用默认模板、UTC、11 月 27 日 10:30 的合成时钟、翌日为生日、含四层短人格的合成身份、固定停机与状态字段；对照只改表中变量。段边界长度不含紧随该段的分隔符。公共字节数含恰好相同的数字或字段开头，不能作为普遍稳定下限。`aureus/heartbeat/context.py:438`、`aureus/common/time_format.py:16`、`aureus/organs/llm_adapter.py:1655`

| 对照 | 第一个发生变化的位置 | Planner / Replyer / Judge 的相同字节数 |
|---|---|---|
| 同身份、同主人，跨一分钟 | `system` 当前时间。时间段前完整段分别为 534、506 字节；含同样的时间模板与数字开头，才得到下面的公共长度。 | 561 / 533 / 整条系统相同 |
| 跨生日 | `system` 身份段内的年龄，早于人格和当前时间。 | 350 / 350 / 整条系统相同 |
| 从主人切换到联系人 | `system` 身份段内的称呼或对方说明，早于人格与当前时间。 | 373 / 373 / 整条系统相同 |
| 两名联系人（只改合成账号末字符） | `system` 联系人说明的账号字段。 | 437 / 437 / 整条系统相同 |
| Judge 读数值变化／去掉整个读数段 | `system` 自身读数。两层人格结束为 54 字节。 | 此对照只用于 Judge（93 / 54） |

同一主人样本的逻辑段累计字节数如下。Judge 人格固定时有 54 字节已完整确定，读数段还包含固定模板文字，读数值的位置取决于实际模板。Planner／Replyer 的跨轮长度取决于身份内容、模板和发言者；不能用下表估算所有用户数据。`aureus/heartbeat/context.py:457`、`aureus/heartbeat/context.py:502`、`aureus/heartbeat/context.py:718`

| 段落顺序 | Planner | Replyer | Judge |
|---|---:|---:|---:|
| 开头与身份事实 | 422 | 422 | — |
| 不变人格 | 450 | 450 | 26 |
| 可变人格 | 478 | 478 | 54 |
| 行为风格 | 506 | — | — |
| 表达风格 | 534 | 506 | — |
| 当前时间 | 580 | 552 | — |
| 停机摘要 | 743 | 715 | — |
| 离线／实时身份变更 | 833／914 | 805／886 | — |
| 身体／激素／好感／心情 | 922／933／945／953 | 894／905／917／925 | — |
| 日程／兴趣 | 963／975 | 935／947 | — |
| 注意力漂移 | — | 1941 | — |
| 自身读数 | — | — | 272 |

只改较后段，对前面确已相同的字节没有影响。因此当前身份与人格的排序在同一对象、同一生日周期、同一模板下保留了一部分可复用内容。更换联系人时，排在其说明之后的人格即使完全一样，也超出了请求的连续公共前缀。对于模板可编辑段，任何靠前的模板改动都可能进一步缩短前缀。`aureus/heartbeat/context.py:452`、`aureus/heartbeat/context.py:468`、`aureus/common/prompt_text.py:76`

## 历史、工作记忆和工具

- 普通历史经会话和可见范围过滤、投影后从早到晚返回。每轮保留最近的策略条数，排除本批编号；工作记忆开启时先给本批预留容量，再筛出可见焦点并合并当前会话的待确认历史。滑窗移走最老一条后，即使后面的历史还在，第一个历史位置也可能发生文字或角色变化。回复目标重选也可能把本批的非目标消息归为历史。`aureus/heartbeat/conversation.py:651`、`aureus/heartbeat/conversation.py:683`、`aureus/heartbeat/conversation.py:781`、`aureus/heartbeat/conversation.py:1226`、`aureus/attention/working_memory.py:306`
- 同一条历史可因角色、时间格式、发送者标注、机器人状态、原件投影或附件资料变化而换字节。当前消息在后续轮次升为历史时，使用不同的模板标记。Judge 和 Planner 把历史拼成单个文本段而非独立角色消息，所以同样的变化发生在其 `user` 正文内部。合成滑窗从旧 `user` 记录切到旧 `assistant` 记录时，Replyer 的第 1 号消息（索引从 0 起）直接改变角色；Planner 和 Judge 的第 1 号消息仍为 `user`，内容公共前缀分别为 59 和 48 字节。`aureus/heartbeat/context.py:54`、`aureus/heartbeat/context.py:513`、`aureus/heartbeat/context.py:547`、`aureus/heartbeat/context.py:611`、`aureus/heartbeat/context.py:682`、`aureus/heartbeat/chat_history.py:147`
- 工作记忆不是每次请求都重写摘要。成功压缩且版本仍有效时才共同发布摘要与游标；可见焦点独立随新资料改变。只改合成摘要标记，Planner 在第 1 号 `user` 的开头变化，Replyer 在第 4 号参考 `user` 变化，两者在该消息内实测均保留 8 字节；Judge 不携带这个块。召回和画像随检索、授权、来源版本及当前人物变化；黑话按本轮可见历史匹配，习得表达按主题、意图及已有表达检索。它们按轮次或会话变化，通常晚于历史或新消息；在 Planner 中黑话与启发式召回仍位于任务说明之前。`aureus/attention/working_memory.py:272`、`aureus/attention/working_memory.py:327`、`aureus/heartbeat/conversation.py:538`、`aureus/heartbeat/conversation.py:2027`、`aureus/heartbeat/conversation.py:2201`、`aureus/heartbeat/conversation.py:2364`、`aureus/heartbeat/context.py:693`
- 发言任务文字、模板中固定的协议和分段说明，在配置不变时稳定；长度上限受规划、档位和激素影响，规划意图、依据、回复参考与当前材料同步变化。Replyer 每次 `_reply` 生成新审核标记，连完全相同的上游材料再次生成也可能改变末条消息。只改合成标记的最后一字符，前五条消息完全相同，末条公共前缀为 2313 字节。`aureus/heartbeat/conversation.py:2358`、`aureus/heartbeat/context.py:693`、`aureus/heartbeat/context.py:708`
- Planner 工具由明确的代码顺序和能力条件生成。能力、授权、动作设置、目标候选与默认回复目标都可使声明不同。工具名称、顺序相同也不能保证参数模式相同。用默认选项分别带两个不同的单候选编号，复跑同一选项得到完全相同的工具 JSON；只改候选与默认值，工具名称顺序相同，紧凑 JSON 共 1666 字节，前 1172 字节相同。适配器还把成功查询的函数调用、调用编号和结果逐批附到后续请求，服务商如何序列化这些结构需以路由为准。`aureus/heartbeat/conversation.py:1980`、`aureus/heartbeat/planner_tools.py:369`、`aureus/heartbeat/planner_tools.py:419`、`aureus/heartbeat/planner_tools.py:585`、`aureus/heartbeat/planner_tools.py:613`、`aureus/heartbeat/planner_tools.py:854`、`aureus/organs/llm_adapter.py:1990`

## 模板与渲染

`PromptStore` 启动时尝试从 `prompts.toml` 读入有效覆盖。每次请求的 `snapshot()` 读取当前内存映射，不按文件时间逐次重新读取；通过现有写入接口原子保存成功后才发布新映射。外部手改文件何时生效取决于是否重新装配该存储，不能从文件时间直接推断。`PromptText` 对登记模板递归做一次占位符替换，保留字面内部空格、换行和拼接分隔符。只有 `system` 最外层在组装时 `.strip()`，个别字段由调用方另行裁剪或通过 `_one_line` 转义换行。同一语义可能仍有不同渲染字节，首次差异的位置决定影响范围。合成对照只在历史模板内部换行后插一个空格，系统消息完全相同，第 1 号历史消息仅保留 37 字节公共前缀。`aureus/organs/prompts.py:18`、`aureus/organs/prompts.py:48`、`aureus/organs/prompts.py:61`、`aureus/common/prompt_text.py:33`、`aureus/common/prompt_text.py:76`、`aureus/heartbeat/context.py:596`、`aureus/organs/llm_adapter.py:1655`

Planner 有一个覆盖例外：`build_plan_prompt` 返回保留模板结构的 `PromptText`，但点名、定时回看、限时叮嘱分支用普通 `+=` 追加，把先前内容变成默认文字的普通 `str`。即使外层随后用 `join_prompt` 加工作记忆，已丢失的模板结构也不会恢复。合成历史模板覆盖能改变保留结构版本的字节，在普通拼接版本中消失。本审计只登记此差异。`aureus/heartbeat/context.py:796`、`aureus/heartbeat/conversation.py:2054`、`aureus/heartbeat/conversation.py:538`、`aureus/common/prompt_text.py:94`

## 指标能回答什么

`model_prompt_measurement` 的 `prefix_bytes` 是渲染后整条 `system` 的字节数，`prefix_tag` 是整条内容的带进程随机密钥的 BLAKE2s 摘要。两个标签不同，无法判断第几个字节变了；标签相同，不覆盖历史、最后一条 `user`、工具、图片、模型协议包装。进程重启后标签不能直接比较。测试用同一系统提示得到相同标签，同时覆盖服务商未报告及明确报告缓存 token 的差异。`aureus/organs/llm_adapter.py:78`、`aureus/organs/llm_adapter.py:2140`、`tests/organs/test_llm_adapter.py:2162`

`prompt_tokens` 保留可信的输入用量，`cached_tokens` 仅在供应商返回有效缓存数字时记录，`None` 代表未报告，`0` 才是报告零命中。计费可把已报告命中的输入按对应缓存单价核算，仍计入总输入。按连续 token 前缀匹配的服务中，较早变化通常缩短可能命中的范围。实际分词、起算阈值、分块、有效期、缓存作用域、工具/图片位置和服务商缓存模式未实测；本仓库组装代码没有统一设置跨协议的缓存标记，路线额外参数仍可能由部署者配置。相同字节的增加不足以推断命中率、费用或响应时间。D132 的连接复用作用于 HTTP，独立于模型输入缓存；当前文档中超时默认值另由 D135 修订。`aureus/organs/llm_usage.py:44`、`aureus/organs/llm_usage.py:94`、`aureus/organs/llm_adapter.py:399`、`aureus/organs/llm_adapter.py:1019`、`docs/10-decisions.md:1189`、`docs/15-model-management.md:23`、`docs/15-model-management.md:62`

复现用纯本地 `assemble_messages`。用同一合成身份构建 `build_system_context`（Planner 保留行为风格，Replyer 去掉）和 `build_judge_context`，在分别调用对应提示词构造函数后逐一比较 `role` 与 `content.encode('utf-8')`。对第一个不同的位置用 `os.path.commonprefix` 比较两条 `bytes` 并取长度；统计每一段时按 `join_prompt(...).render(...).strip()` 渲染前 N 段。依次只改时钟一分钟、跨生日、联系人、读数、首条历史、摘要或末尾审核标记。模拟模板覆盖时用临时 `PromptStore`；对工具用 `encode_tools` 和 `json.dumps(..., ensure_ascii=False, separators=(',', ':'))`。所有输出仅包含角色、索引、字节数或是否一致；未读取正式日志，未向真实服务发送请求。`aureus/heartbeat/context.py:394`、`aureus/heartbeat/context.py:627`、`aureus/heartbeat/context.py:723`、`aureus/heartbeat/context.py:885`、`aureus/organs/llm_adapter.py:1655`、`aureus/organs/llm_tools.py:10`

合成样本使用 2026-11-27 10:30 UTC，出生日期 2000-11-28，姓名、别名、性别、主人称呼分别为 `Agent A`、`Alias A`、`X`、`Owner A`，人格材料是 `Layer I`、`Layer M`、`Layer B`、`Layer E`。醒来比时钟早 1 小时，上次关闭早 3 小时；两种身份调整材料是 `Layer X` 和 `Layer Y`。八项自身或互动状态使用 `Body 1`、`Hormone 1`、`Affinity 1`、`Mood 1`、`Agenda 1`、`Interest 1`、`State 1`（Judge）和默认注意力漂移配置（Replyer）。历史的两条与来信的一条使用连续分钟及递增记录编号，角色依次为用户、己方、用户。其余参考填短占位，分段开启，合成审核标记只改单字符。`aureus/heartbeat/context.py:394`、`aureus/heartbeat/context.py:502`、`aureus/heartbeat/context.py:627`、`aureus/common/config.py:312`

## 建议与待设计问题

1. **先补观测。** 在隔离环境按器官、协议和模型聚合「完整稳定段字节」及首处变化的段名，和现有实际输入/缓存 token 对照。无需发送真实资料。若实施，先测改动后段不会改变早期段归因、未报告仍为 `None`、输出无正文。`aureus/organs/llm_adapter.py:2140`、`docs/15-model-management.md:62`
2. **保住有意固定的前缀。** 评估把固定人格与配置规则保留成连续块，再在同一系统消息中放时间、年龄、联系人、身体等动态材料。比如同一群两位联系人接续发言时，可让固定人格先于发言者差异。代价是规则顺序会影响模型对身份、联系人安全说明和风格的理解；备选是保持现有顺序、只测量差异。建议先做受控的提示词快照和真假联系人、混合发言者、权限撤销对照，拍板后再决定是否调整，来源与可见范围始终按原边界。`aureus/heartbeat/context.py:438`、`aureus/heartbeat/conversation.py:511`、`aureus/heartbeat/conversation.py:1197`
3. **确认特殊规划场景的覆盖语义。** 目前追加点名、回看、叮嘱会使用默认模板文字。建议继续延迟渲染可编辑片段，并保持追加的固定边界；备选是保留现有组合并明确告知这些场景不使用相关覆盖。例如同一个历史模板修改在普通规划和触发点名的规划中可能只影响前者。若批准变更，应用假 HTTP 捕获三种实际分支，验证时序、材料隔离及安全说明。`aureus/heartbeat/conversation.py:2054`、`aureus/common/prompt_text.py:76`、`tests/web/test_prompt_http_integration.py:1160`
4. **选择协议后再对照冷热请求。** 保留目前历史真实性、工具参数校验、授权筛选和一次性审核标记。在允许的服务商上用同模型、同工具、同合成消息做多次冷／热对照，分别记录可报告的缓存 token、时延和拒绝，再决定是否需要协议级缓存设置；不为了匹配前缀冻结历史或把资料加入无权会话。`aureus/heartbeat/conversation.py:683`、`aureus/heartbeat/conversation.py:2363`、`aureus/heartbeat/planner_tools.py:419`、`docs/15-model-management.md:64`

## 验证范围

纯合成组装与字节比较通过，且 `tests/heartbeat/test_context.py`、`tests/organs/test_llm_adapter.py::test_prompt_measurements_observe_usage_without_logging_prompt`、`tests/web/test_prompt_http_integration.py` 共 34 项通过，含 3 条 Pydantic 依赖警告。数值仅对应冻结提交和指定合成样本。3.107 调整工具声明、3.105 调整画像参考后，应按最终提交复核受影响段落与行号。没有真实服务商的冷热缓存数据，无法验证命中率、成本或延迟。`docs/tasks/3.104-3.112-ledger3-plan.md:20`、`docs/15-model-management.md:64`
