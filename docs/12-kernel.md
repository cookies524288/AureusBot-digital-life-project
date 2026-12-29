# 12 · 认知内核与实验设计

一次行动从感知开始。模型提出下一步，内核核对执行条件，记录结果，再把反馈用于后续选择。以回复消息为例，可以从三个角度检验这个过程。

| 问题 | 检验办法 |
| --- | --- |
| 同一条回执来了两次，程序会重复结算吗？ | 重放同一段消息的确认事件，检查账本和时间线里的记录次数 |
| 精力调节改变了哪些选择？ | 固定预算和消息顺序，只切换精力调节，比较回复、可选活动、延迟和用量 |
| 使用者觉得交流更顺畅吗？ | 邀请知情同意的参与者完成独立任务，结合实际样本记录等待时间、误召回和主观评价 |

## 实验进度

七项实验中，E2 精力调节和 E4 置信度校准已有离线模拟。在[实验登记表](../aureus/lab/registry.py)中，它们分别叫 `energy` 和 `calibration`。

| 编号 | 比较条件 | 指标与状态 |
| --- | --- | --- |
| E1 连续性与唯一性 | 正常重启、异常中断、同目录重复启动 | 恢复后的记录一致性、停机时间误差、重复启动阻止率。已有工程测试，完整实验待做 |
| E2 精力调节 | 同一模拟月的精力开关对照，月上限保持一致 | 月用量、超前消耗天数、预算拒绝天数、回应率及可选工作量。可运行模拟 |
| E3 状态报告 | 对同一状态随机提问，对照内核与扮演模式，由独立评阅者核实 | 与实际读数相符的比例、评阅一致性。待做 |
| E4 置信度校准 | 已知成功概率的合成任务，比较反馈估计与固定先验 | ECE、Brier 分数和收敛过程。已完成模拟，下一步与真实模型自评对照 |
| E5 机制消融 | 分别关闭疲劳、压力、全局无聊、短时反应、心情，再考察组合 | 合并率、主动行为、失败后决策、响应延迟和成本。系统性消融待做 |
| E6 参与者评价 | 随机平衡完整、消融与扮演条件的体验顺序 | 拟人感与自定义连续性、独立性指标分别报告。参与者研究待做 |
| E7 人设演化 | 长期模拟、普通互动与诱导修改场景 | 变更可追溯率、不变层越权、错误采纳率。长期实验待做 |

## 离线复现

在源码根目录使用单独的实验目录。两项实验均使用合成任务，不访问真实模型。可选的 `lab` 依赖负责生成图表。

```powershell
uv sync --locked --extra lab
uv run --no-sync aureus lab list
uv run --no-sync aureus --home ./build/lab-demo lab run energy --seed 42
uv run --no-sync aureus --home ./build/lab-demo lab run calibration --seed 42
```

结果写入所选目录的 `data/experiments/<实验名>/<运行时间>/`，含 `config.json`、`metrics.json` 和 CSV 表。每项保留最近 20 次运行。需要长期复核时，另存参数、版本、随机种子和原始输出。比较不同实现时不要复用真实账号或运行中的数据目录。

### E2 一次运行的取舍

[精力模拟](../aureus/lab/energy.py)以 30 天为一轮，月上限 300,000 token，每次调用固定消耗 500 token。每天有 1–3 条用户消息和 40 次可选活动请求，两组使用同一份随机顺序。以下是种子 42 的一次离线复现。

| 结果 | 精力开启 | 精力关闭 |
| --- | ---: | ---: |
| 月用量（token） | 299,000 | 300,000 |
| 累计用量超过当日线性进度的天数 | 0 | 29 |
| 至少一条用户消息因预算被拒的天数 | 0 | 16 |
| 65 条用户消息的回应率 | 100.00% | 47.69% |
| 完成的可选活动 | 533 | 569 |

同样的月度上限下，开启调节后，bot 少做了 36 次可选活动，却回复了全部 65 条消息。关闭调节时，bot 回复了 31 条，另有 34 条因额度耗尽被拒。表中的“线性进度”按每一天平均分配月度额度计算。

**局限**　模拟中每次调用固定消耗 500 token，每天的消息量也有预设范围。实际账单和回应率还会受对话长度、模型价格和消息到达时间影响。

### E4 如何理解误差

[校准模拟](../aureus/lab/calibration.py)设定三类成功概率为 0.3、0.7、0.9 的任务，各 200 轮。种子 42 共生成 600 次尝试。

| 估计方法 | 期望校准误差 ECE | Brier 分数 |
| --- | ---: | ---: |
| 根据反馈更新 | 0.0413 | 0.1707 |
| 固定先验 | 0.1450 | 0.2500 |

ECE 衡量预测概率与实际成功率相差多少。先按预测概率分组，计算每组平均预测值与成功率之差的绝对值，再按样本数加权。Brier 分数是预测概率和实际结果（成功为 1，失败为 0）之间的均方误差。这次模拟中，根据反馈更新的估计在两项指标上的误差都更小。

**局限**　这次对照采用固定先验。真实模型怎样评估自己的答案，还需要单独测试。复现实验时要留意分组方式、样本量和任务分布，三者都会影响读数。

## 后续实验怎样减少偏差

实验开始前，先确定对照条件、观察时长、主要指标和失败处理方式。每个随机种子生成一份日程，两组共用。换几个种子重复实验，报告样本量、结果分布和不确定性。

每次运行都要记录实际启用的开关和模型、请求中裁掉的内容、费用和超时。任务没执行和执行后失败要分开统计。若关闭一项机制会改变另一项的输入，另列两者的交互作用。

涉及参与者时，事先说明对话方是 bot、收集什么、如何退出与删除研究资料。避免收集敏感信息，获得同意后再开始。量表分数、主观体验和实际完成率分别分析。

## 研究脉络

**认知架构**　ACT-R（Anderson et al., 2004）、LIDA（Franklin et al., 2014）和 Soar（Laird, 2012）为比较持续调度、记忆与动作选择的分工提供了参照。沿一次心跳，可以追踪哪些信息进入工作记忆、谁提出动作，以及谁决定执行。

**语言代理**　CoALA（Sumers et al., 2024）提供了描述记忆与行动的框架。对照 Generative Agents（Park et al., 2023）、MemGPT（Packer et al., 2023）和 Reflexion（Shinn et al., 2023），可以分别考察经历如何形成反思、有限上下文如何容纳长期资料，以及执行反馈如何影响下一次尝试。

**监测与控制**　Nelson 和 Narens（1990）的元记忆框架区分了监测和控制。Kephart 和 Chess（2003）从计算系统的角度讨论自主调节。对 E3 而言，能否准确报告状态和能否据此改变行动，需要分别测量。

**校准与自评**　Guo et al.（2017）讨论预测置信度与实际正确率的关系。Kadavath et al.（2022）研究语言模型对自身答案的判断。E4 目前只检验合成任务上的反馈估计，尚未比较真实模型自评。参与者评价的依据和适用范围见[研究边界](18-neuroscience-completeness.md)。

## References

Anderson, J. R., Bothell, D., Byrne, M. D., Douglass, S., Lebiere, C., & Qin, Y. (2004). An integrated theory of the mind. *Psychological Review, 111*(4), 1036–1060. <https://doi.org/10.1037/0033-295X.111.4.1036>

Franklin, S., Madl, T., D’Mello, S., & Snaider, J. (2014). LIDA: A systems-level architecture for cognition, emotion, and learning. *IEEE Transactions on Autonomous Mental Development, 6*(1), 19–41. <https://doi.org/10.1109/TAMD.2013.2277589>

Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). On calibration of modern neural networks. In D. Precup & Y. W. Teh (Eds.), *Proceedings of the 34th International Conference on Machine Learning* (Vol. 70, pp. 1321–1330). PMLR. <https://proceedings.mlr.press/v70/guo17a.html>

Kadavath, S., Conerly, T., Askell, A., Henighan, T., Drain, D., Perez, E., Schiefer, N., Hatfield-Dodds, Z., DasSarma, N., Tran-Johnson, E., Johnston, S., El-Showk, S., Jones, A., Elhage, N., Hume, T., Chen, A., Bai, Y., Bowman, S., Fort, S., . . . Kaplan, J. (2022). *Language models (mostly) know what they know* [Preprint]. arXiv. <https://doi.org/10.48550/arXiv.2207.05221>

Kephart, J. O., & Chess, D. M. (2003). The vision of autonomic computing. *Computer, 36*(1), 41–50. <https://doi.org/10.1109/MC.2003.1160055>

Laird, J. E. (2012). *The Soar cognitive architecture*. MIT Press. <https://doi.org/10.7551/mitpress/7688.001.0001>

Nelson, T. O., & Narens, L. (1990). Metamemory: A theoretical framework and new findings. In G. H. Bower (Ed.), *The psychology of learning and motivation* (Vol. 26, pp. 125–173). Academic Press. <https://doi.org/10.1016/S0079-7421(08)60053-5>

Packer, C., Wooders, S., Lin, K., Fang, V., Patil, S. G., Stoica, I., & Gonzalez, J. E. (2023). *MemGPT: Towards LLMs as operating systems* [Preprint]. arXiv. <https://doi.org/10.48550/arXiv.2310.08560>

Park, J. S., O’Brien, J. C., Cai, C. J., Morris, M. R., Liang, P., & Bernstein, M. S. (2023). Generative agents: Interactive simulacra of human behavior. In *Proceedings of the 36th Annual ACM Symposium on User Interface Software and Technology* (Article 2, pp. 1–22). Association for Computing Machinery. <https://doi.org/10.1145/3586183.3606763>

Shinn, N., Cassano, F., Gopinath, A., Narasimhan, K., & Yao, S. (2023). Reflexion: Language agents with verbal reinforcement learning. In A. Oh, T. Naumann, A. Globerson, K. Saenko, M. Hardt, & S. Levine (Eds.), *Advances in neural information processing systems* (Vol. 36, pp. 8634–8652). Curran Associates. <https://doi.org/10.52202/075280-0377>

Sumers, T. R., Yao, S., Narasimhan, K., & Griffiths, T. L. (2024). Cognitive architectures for language agents. *Transactions on Machine Learning Research*. <https://openreview.net/forum?id=1i6ZCvflQJ>
