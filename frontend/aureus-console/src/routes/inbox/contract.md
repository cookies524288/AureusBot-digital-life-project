# 平台会话页面契约

登录控制台后，打开 `/inbox` 即可查看 QQ 会话和 QQ 空间状态。平台桌面只在有归档时显示「未归类历史」。[受保护的路由](../../router.tsx)按需加载 [InboxBrowserCandidate](index.tsx)，页面复用控制台的登录状态和实时连接。

桌面图标单击选中，双击或按回车打开，触屏轻点打开。拖动或用方向键移动，落在其他图标上会交换位置。布局保存在当前浏览器中。

## 从会话目录到消息

| 操作 | 读取方式与约束 |
| --- | --- |
| 打开目录 | [InboxCatalog](InboxCatalog.tsx) 读取 `GET /api/inbox/conversations`。群聊排在私聊前，各组保留服务端顺序。临时私聊单独标记。服务端返回未读数。仅浏览目录时，已读位置保持不变。 |
| 选择会话 | 页面用 `platform/account_id/kind/recipient_id/temporary_group_id` 组合平台、当前账号、会话类型、接收方和临时群。不同账号下的同名会话、不同群里的同一联系人，各自拥有独立的消息和访问权限。 |
| 打开历史 | [消息查询](inbox-data.ts)读取 `/api/inbox/messages`。归档改读 `/api/inbox/uncategorized`，来源为 `timeline` 或 `imported`。首次打开时并行读取最近两页，每页 50 条，按时间从早到晚展示。归档只供查阅。 |
| 向前翻页 | 使用 `next_before_id` 和服务端提供的来源生成下一次游标。按需携带 `before_source=timeline`，不与 `page` 混用。消息标识为 `(source, id)`。加载更早的消息时保持当前阅读位置，失败后可手动重试。 |
| 刷新或切换 | [会话读取逻辑](use-inbox-thread.ts)核对请求代次、会话和游标。最新页有缺口时重新读取，确认结果为空时清空过时记录。普通网络故障保留已授权内容并报告错误。切换会话、撤权或退出登录后，页面丢弃旧请求的响应。 |

## 媒体与活动

- 页面按纯文本显示正文，按服务端返回的组件及其位置显示引用、提及、通知、戳一戳与附件。归档中的文字原样展示，不将其解析为平台回执、附件或 bot 发言。
- [媒体读取](inbox-media.tsx)核对原件来源及会话键。头像从 `/api/inbox/conversations/avatar` 取得，原图从 `/api/inbox/messages/{id}/images/{position}` 取得，说明使用同一接口的 `view=description`。禁止从消息文本拼出外部地址。图片最多并发 3 个请求，缓存限制为 40 项、32 MiB 和 30 秒。权限失效时立即清除对应资源，忽略随后返回的旧对象地址。
- [活动区](inbox-activity.tsx)按会话读取最近一小时的时间线，最多 60 条。在线时优先使用匹配的轮次事件，缺少输入状态时读取 `/api/inbox/typing`。在输入或后台看图期间按需请求 `/api/live-round`。实时连接中断后，历史和输入状态分别按 15 秒和 1.5 秒间隔刷新。
- 如果读取期间又收到事件，页面会标记待刷新，合并后续读取。重连或收到重同步事件时补读。用户正在翻阅旧消息时，刷新后保留阅读位置。切换页面时停止订阅，离线或页面隐藏时停止预取历史消息。

## 设置与写操作

QQ 入口支持右键、长按和键盘菜单。`platformSetting` 指向平台字段。[QQ 设置](qq-settings/index.tsx)复用 [RuntimeSettings](../config/settings.tsx) 和 [qqGroups](../config/qq-fields.ts)。连接与账号、会话范围、申请与邀请、原生动作、QQ 空间及高级排障均从服务端配置定义生成。

- `GET /api/config` 提供只读约束、默认值和需要密码的分区。`PUT /api/config` 只提交变更的真实配置项。单项恢复使用 `POST /api/config/restore-default`，全局重置保留在全局设置。保存后，页面按服务端回执提示变更已生效或需要重启。
- QQ 开关控制是否启用通道，实际连接状态来自 `/api/qq/status`。在插件页可以启停 SnowLuma、打开本机控制台。通过 QQ 验证维护员身份时，先在私聊中完成挑战，再回到网页确认。页面分别管理手动授权和验证授权，且不缓存密码。
- [会话设置](session-settings.tsx)分开管理自动回复、学习、注意事项和人工固定提示。关闭自动回复也会停止主动联系，但已准入的 QQ 消息仍可能入库和参与反思。页面分别保存设置与注意事项的草稿。[群管理授权](group-moderation.tsx)仅对当前群生效，执行还需要 QQ 原生动作和平台管理权限。
- [历史清理](inbox-retention.tsx)仅在当前 QQ 会话存在有效提议时可确认。先通过 `GET /api/inbox/history-cleanup` 核对范围、截止日期、记录与向量数量，再向同一地址提交当前密码及 `proposal_id`。服务端返回 409 时必须重新预览。页面收到完成回执后再刷新消息和提议。未读、新到记录、其他会话和仍被引用的媒体不在本次清理范围。

## 验证

在 `frontend/aureus-console` 运行 `npm test -- src/routes/inbox`。仓库根目录的 `tests/web/test_inbox_candidate_browser.py` 与 `tests/web/test_console_qq_settings_appearance.py` 覆盖键鼠和触控入口、授权失效、设置与清理确认。浏览器测试使用合成数据。第三方 QQ 适配器的登录和消息投递还需在实机上验证。
