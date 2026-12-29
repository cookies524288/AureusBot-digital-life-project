# 长期记忆页面契约

[长期记忆工作台](memory-page.tsx)通过[受保护路由](../../router.tsx)提供五个页签。无论从导航进入、在浏览器中前进后退，还是直接打开链接，页面都按地址选中页签。切换时保留标题，按用户偏好即时切换或减少动画。后台页签不为过渡动画预读数据。

| 地址 | 页面职责 |
| --- | --- |
| `/memory`、`/memory/text` | 共用[文字目录](text.tsx)和缓存。直接访问文字页时聚焦搜索框。 |
| `/memory/profiles` | [人物画像](profiles.tsx)展示当前版本和维护入口。账号关联另见[人物页](../people/CONTRACT.md)。 |
| `/memory/graph` | [关系图](graph.tsx)按可见范围展示节点和关系，详情需核对版本。 |
| `/memory/images` | [图片记忆](pictures.tsx)区分素材、出现位置、观察记录和关联证据。影响既有记录的操作先预览再确认。 |
| `/memory/flow` | [记忆流](flow.tsx)仅列关键事件、筛选、分页和详情，过滤在分页之前执行。 |

旧地址 `/memory/inspection` 与 `/memory/operations` 重定向至文字页。Aureus ZIP 的导出和导入位于独立的[数据管理页](../data-management.tsx) `/data-management`。

## 文字目录

[文字目录](text-data.ts)从 `/api/resources/memory` 读取段落、情景记忆和事实，每页合计最多 12 条。提交搜索词、切换类型或范围时返回第一页。翻页和刷新使用已应用的查询，数量与列表取自同一响应。窗口尺寸不改变查询或页码。

| 页面范围 | `recall` | `removed` | 额外条件 |
| --- | --- | --- | --- |
| 参与召回（默认） | `enabled` | `false` | 无 |
| 未参与召回 | `disabled` | `false` | 无 |
| 全部 | 空 | `false` | 无 |
| 恢复旧版记录 | 空 | `true` | `recoverable_only=true` |

目录按 `is_recallable` 筛选当前可召回的记录。开关修改的是 `is_enabled`。即使打开开关，证据不足的记录仍留在「未参与召回」。只有当前授权请求的响应标明 `has_legacy_removals` 时，页面才显示旧版恢复入口。恢复最后一项后，页面返回「全部」。

## 写入与权限

- 点击正文打开完整内容和依据。停用召回会保留文本和编辑记录。修改事实与情景记忆时，服务端校验来源和版本。普通段落沿用段落编辑接口。
- 永久移除使用独立确认流程，核对目标版本、数量与影响范围。删除摘要事实会连同所属摘要段落移除，独立事实另计。旧版可恢复记录单独处理。
- 读取权限失效后，页面清除旧目录和草稿。登录过期时，控制台记录目标地址并转到登录页。页面收到服务端回执后才显示保存成功，写入失败时显示具体原因。

## 验证

`tests/web/test_console_memory_home.py` 核对导航、分页及旧地址。`test_console_memory_text_candidate.py` 核对修改、停用、恢复和单项或批量移除。`test_console_image_memory.py`、`test_console_memory_profiles.py` 和 `test_console_memory_graph.py` 分别检查图片、人物画像和关系图。浏览器测试使用隔离目录与合成资料。
