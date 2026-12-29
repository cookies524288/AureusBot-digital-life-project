# 17 · 状态调节的计算模型

一次意外事件引发的惊讶会逐渐减弱，几次互动累积起来的心情变化则可能持续更久。程序用事件次数、时间差和归一化分数记录这些变化。“疲劳”“惊讶”“心情”在这里都有各自的计算方式。

## 四种短时反应

[触发计算](../aureus/hormones/hormones.py)处理情境判断或共情输入。模型可给出类别、强度与置信度，程序负责重复抑制、单次上限、作用对象与衰减。普通判断的单次增量可概括为

```text
增量 = min(单次上限, 基础量 × 强度 × 置信度 × 重复衰减系数^同类前序次数)
```

共情输入有单独的权重。相同刺激接连出现时，每次新增的影响会逐渐减小。[短时状态](../aureus/hormones/state.py)按经过的时间计算剩余值。同一分钟内多检查几次，衰减量保持不变。

| 变量 | 含义 | 对较慢心情的直接贡献 |
| --- | --- | --- |
| `anger` | 与冲突、特定人物有关的怒气 | 负向 |
| `joy` | 正向事件带来的愉悦 | 正向 |
| `hurt` | 受挫或低落 | 负向 |
| `surprise` | 引起注意的意外程度 | 无固定正负方向 |

[行为约束](../aureus/hormones/effects.py)会根据交谈对象和当前状态调整表达方式与回应条件。情绪线索只是对语境的估计，可能误读对方的意图，进而影响后续回应。排查时可以回看触发来源，关闭对应调节做对照。权限检查始终独立生效。

## 心情与当前压力

[心情计算](../aureus/mood/mood.py)只考虑截至当前已经发生的短时事件和已结算的反馈。每项影响有正有负，随时间减弱。程序把剩余影响相加，再扣除当前压力的影响。公式中的 `clip` 把数值限制在指定范围内。

```text
剩余贡献 = 初始贡献 × 2^(-经过时间 / 半衰期)
心情 = clip(剩余贡献之和 − 压力权重 × clip(压力, 0, 1), -1, 1)
```

半衰期是原有贡献下降到一半所需的时间。例如一项 0.4 的贡献，经过两个半衰期后剩余 0.1。程序会截掉过于久远的贡献。短时反应消退后，心情仍可能受先前事件影响。公式里的压力取自近期调用结果，短时负向事件和长期关系判断另有记录。

## 独立的主动联系调节

[`CortisolTiming`](../aureus/heartbeat/cortisol.py) 是默认关闭的独立选项。程序根据本地时间用余弦插值计算一天中的基线。承诺结算为失败后，会在基线上叠加一段先升后降的变化。读数达到门槛时，调度器推迟可选主动联系，后续心跳重新判断。关闭后读数为零且不查询反馈。

`cortisol` 没有物理单位，只影响接入这项判断的主动行为。它与四种短时反应、调用失败率和夜间时段分别配置。早期讨论过的多巴胺、血清素和完整生理模拟仍处在设想阶段。

## 如何检查调节是否合理

固定时钟后，改变一个输入，分别观察读数低于、等于和高于阈值时的行为。再关闭相应机制，检查其他权限和预算仍独立生效。重启后用相同历史重建读数，检查计算是否依赖采样次数。最后用相同任务对比行为和代价，避免只检验数值曲线。

[身体信号](04-body-signals.md) · [短时配置](handbook/config.md#hormones) · [主动联系调节](handbook/config.md#cortisol) · [实验计划](12-kernel.md)

## 理论参考与取舍

Wiener（1948）讨论反馈控制，Sterling（2012）讨论预期调节。拿月度预算来说，可以先看 bot 在用量超过计划时怎样减少开支，再看它会不会提前为接下来的对话留出额度。

Friston（2010）和 Seth（2013）讨论了预测、内部状态和感知之间的关系。AureusBot 采用显式的阈值和衰减公式，研究范围限于这些变量对程序行为的影响。

Keramati 和 Gutkin（2014）把资源平衡和行为收益放在同一框架中讨论。本项目的预算、阈值和衰减主要由规则设定，仍需分别验证参数敏感性和行为效果。

## References

Friston, K. (2010). The free-energy principle: A unified brain theory? *Nature Reviews Neuroscience, 11*(2), 127–138. <https://doi.org/10.1038/nrn2787>

Keramati, M., & Gutkin, B. (2014). Homeostatic reinforcement learning for integrating reward collection and physiological stability. *eLife, 3*, Article e04811. <https://doi.org/10.7554/eLife.04811>

Seth, A. K. (2013). Interoceptive inference, emotion, and the embodied self. *Trends in Cognitive Sciences, 17*(11), 565–573. <https://doi.org/10.1016/j.tics.2013.09.007>

Sterling, P. (2012). Allostasis: A model of predictive regulation. *Physiology & Behavior, 106*(1), 5–15. <https://doi.org/10.1016/j.physbeh.2011.06.004>

Wiener, N. (1948). *Cybernetics, or control and communication in the animal and the machine*. The Technology Press; John Wiley & Sons.
