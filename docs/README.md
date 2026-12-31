# AureusBot 文档

第一次使用 v0.0.2alpha，可以先照着[项目首页](../README.md)跑通一次模拟对话。想接入自己的模型、迁移旧资料或了解 bot 如何做决定，可以从下面的问题开始。

## 使用与部署

| 需要解决的问题 | 阅读入口 |
| --- | --- |
| Windows 如何安装、迁移或验收 | [独立包](windows-distribution.md) · [切换数据目录](default-home-cutover.md) |
| 模型如何分工，怎样录入密钥 | [15 模型管理](15-model-management.md) · [16 器官调用](16-organ-architecture.md) |
| 谁能访问哪些信息，如何备份 | [05 人物与账号](05-people.md) · [06 权限和隐私](06-safety.md) · [14 用户数据](14-user-data.md) |
| 如何接入 QQ、迁移 MaiBot 资料 | [13 参考项目与迁移](13-references-and-migration.md) · [03 子系统](03-subsystems.md#qq-兼容性) |

## 理解实现

[01 设计目标](01-vision.md)从一件隔天跟进的事讲起。[02 系统架构](02-architecture.md)追踪一条消息的处理过程，[03 子系统](03-subsystems.md)列出每份数据由谁管理，[04 身体信号](04-body-signals.md)用一笔月度预算解释精力如何影响选择。遇到项目术语可查[09 术语表](09-glossary.md)。[07 技术选型](07-tech-stack.md)解释依赖与取舍，[10 决策记录](10-decisions.md)保留近期设计的编号和理由。

## 评估与贡献

- [08 路线图](08-roadmap.md)区分已实现功能、待复核项目和未来计划。[19 质量评审](19-code-review.md)列出可复现的检查与待解决的问题。
- [12 内核实验](12-kernel.md)说明 E1–E7 的研究问题与对照条件。[17 调节模型](17-neuroscience-optimization.md)和[18 研究边界](18-neuroscience-completeness.md)介绍计算公式、研究依据和现有局限。
- [11 开发指南](11-dev-guide.md)说明本地检查和提交约定。[开发手册](handbook/README.md)按任务组织源码、组件和接口入口。查询具体字段可直接进入[配置表](handbook/config.md)、[HTTP 接口](handbook/http.md)和[事件表](handbook/events.md)。
- [任务模板](task-template.md)供开发时使用。提交问题请用合成数据复现，并移除账号、路径、凭据和会话内容。
