# HTTP 接口参考

本页由代码声明生成。修改声明后运行 `uv run python scripts/export_handbook.py` 更新。[返回开发手册](README.md)

离线导出的 OpenAPI 规范包含 227 条路径、262 项操作。表格按 `/api/` 后的首段路径分组。参数前缀表示来源，`path` 为路径，`query` 为查询字符串，`?` 表示可选。请求与响应的结构定义见 [OpenAPI JSON](../../frontend/aureus-console/src/lib/generated/openapi.json) 的 `components.schemas` 或[控制台类型索引](../../frontend/aureus-console/src/lib/generated/api-types.ts)。

响应类型标为“未声明”时，接口规范未说明具体结构。可按操作标识的前缀在 [Web 服务源码](../../aureus/web/)中定位处理函数。WebSocket 消息格式见[实时通信实现](../../aureus/web/chat_socket.py)。

[background](#background) · [chat](#chat) · [config](#config) · [crash](#crash) · [data-management](#data-management) · [history](#history) · [inbox](#inbox) · [keys](#keys) · [live-round](#live-round) · [login](#login) · [logout](#logout) · [marketplace](#marketplace) · [memes](#memes) · [memos](#memos) · [models](#models) · [monitor](#monitor) · [open-config-folder](#open-config-folder) · [open-plugins-folder](#open-plugins-folder) · [organs](#organs) · [overview](#overview) · [password](#password) · [people](#people) · [plugins](#plugins) · [power](#power) · [prompts](#prompts) · [qq-link](#qq-link) · [qq](#qq) · [qzone](#qzone) · [resources](#resources) · [restart](#restart) · [sessions](#sessions) · [settings](#settings) · [shutdown](#shutdown) · [snowluma](#snowluma) · [status](#status) · [terminal](#terminal) · [theme-packs](#theme-packs) · [timeline](#timeline) · [webui](#webui)

## background

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/background/read-models/{name}` | `read_model_api_background_read_models__name__get` | path `name` `string` | — | 200 `application/json` `ReadModelResponse`, 202 `application/json` `ReadModelPending` |
| `GET /api/background/status` | `background_status_api_background_status_get` | — | — | 200 `application/json` `BackgroundStatusResponse` |

## chat

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/chat/typing` | `chat_typing_api_chat_typing_get` | — | — | 200 `application/json` `TypingResponse` |

## config

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/config` | `view_config_api_config_get` | — | — | 200 `application/json` `RuntimeConfigResponse` |
| `PUT /api/config` | `edit_config_api_config_put` | — | `application/json` `object` | 200 `application/json` `RuntimeEditResponse` |
| `POST /api/config/memos/preview` | `preview_memo_capacity_api_config_memos_preview_post` | — | `application/json` `object` | 200 `application/json` `MemoCapacityReview` |
| `POST /api/config/restore-default` | `restore_runtime_default_api_config_restore_default_post` | — | `application/json` `object` | 200 `application/json` `RuntimeRestoreResponse` |
| `POST /api/config/restore-defaults` | `restore_runtime_defaults_api_config_restore_defaults_post` | — | `application/json` `object` | 200 `application/json` `RuntimeRestoreAllResponse` |
| `POST /api/config/restore-defaults/preview` | `preview_runtime_defaults_api_config_restore_defaults_preview_post` | — | `application/json` `object` | 200 `application/json` `RuntimeResetPreview` |
| `GET /api/config/timezones` | `timezones_api_config_timezones_get` | — | — | 200 `application/json` `array<string>` |

## crash

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/crash/ack` | `acknowledge_crash_api_crash_ack_post` | — | — | 200 `application/json` `OkResponse` |

## data-management

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/data-management/exports` | `list_exports_api_data_management_exports_get` | — | — | 200 `application/json` `ExportHistory` |
| `POST /api/data-management/exports` | `create_export_api_data_management_exports_post` | — | `application/json` `ExportOptions` | 200 `application/json` `ExportItem` |
| `GET /api/data-management/exports/{id}` | `download_export_api_data_management_exports__id__get` | path `id` `string` | — | 200 `application/zip` `binary` |
| `POST /api/data-management/import` | `confirm_import_api_data_management_import_post` | — | `application/json` `object` | 200 `application/json` `PendingImport` |
| `POST /api/data-management/inspect` | `inspect_upload_api_data_management_inspect_post` | — | `application/zip` `binary` | 200 `application/json` `PackageInspection` |

## history

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/history` | `history_api_history_get` | query `limit`? `integer`, query `replies_only`? `boolean`, query `since_id`? `integer / null`, query `before_id`? `integer / null`, query `include_inbox`? `boolean`, query `before_inbox_id`? `integer / null` | — | 200 `application/json` `array<ChatHistoryMessage>` |

## inbox

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/inbox/conversations` | `list_conversations_api_inbox_conversations_get` | — | — | 200 `application/json` `InboxCatalogResponse` |
| `GET /api/inbox/conversations/avatar` | `read_conversation_avatar_api_inbox_conversations_avatar_get` | query `sender_id`? `string / null`, query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | — | 200 `image/gif` `binary`, `image/jpeg` `binary`, `image/png` `binary`, `image/webp` `binary` |
| `GET /api/inbox/history-cleanup` | `read_preview_api_inbox_history_cleanup_get` | query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | — | 200 `application/json` `InboxCleanupPreviewResponse` |
| `POST /api/inbox/history-cleanup` | `confirm_api_inbox_history_cleanup_post` | query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | `application/json` `_Confirmation` | 200 `application/json` `InboxCleanupResponse` |
| `GET /api/inbox/messages` | `list_messages_api_inbox_messages_get` | query `before_id`? `integer / null`, query `limit`? `integer`, query `before_source`? `inbox / timeline`, query `page`? `integer / null`, query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | — | 200 `application/json` `InboxThreadResponse` |
| `GET /api/inbox/messages/{identifier}/avatar` | `read_avatar_api_inbox_messages__identifier__avatar_get` | path `identifier` `integer`, query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | — | 200 `image/gif` `binary`, `image/jpeg` `binary`, `image/png` `binary`, `image/webp` `binary` |
| `GET /api/inbox/messages/{identifier}/images/{position}` | `read_image_api_inbox_messages__identifier__images__position__get` | path `identifier` `integer`, path `position` `integer`, query `view`? `image / description`, query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | — | 200 `application/json` `InboxImageDescriptionResponse`, `image/gif` `binary`, `image/jpeg` `binary`, `image/png` `binary`, `image/webp` `binary` |
| `GET /api/inbox/operations` | `operation_status_api_inbox_operations_get` | query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | — | 200 `application/json` `InboxOperationStatus` |
| `POST /api/inbox/operations/file` | `upload_file_api_inbox_operations_file_post` | query `name` `string`, query `confirmed` `string`, query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | — | 200 `application/json` `InboxFileResponse` |
| `POST /api/inbox/operations/poke` | `send_poke_api_inbox_operations_poke_post` | query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | `application/json` `PokeOperation` | 200 `application/json` `InboxPokeResponse` |
| `POST /api/inbox/operations/text` | `send_text_api_inbox_operations_text_post` | query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | `application/json` `TextOperation` | 200 `application/json` `InboxTextResponse` |
| `GET /api/inbox/typing` | `inbox_typing_api_inbox_typing_get` | query `platform` `string`, query `account_id` `string`, query `kind` `string`, query `recipient_id` `string`, query `temporary_group_id`? `string / null` | — | 200 `application/json` `TypingResponse` |
| `GET /api/inbox/uncategorized` | `list_uncategorized_api_inbox_uncategorized_get` | query `source` `timeline / imported`, query `before_id`? `integer / null`, query `limit`? `integer`, query `page`? `integer / null` | — | 200 `application/json` `InboxArchivePage` |

## keys

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/keys` | `view_keys_api_keys_get` | — | — | 200 `application/json` `KeysResponse` |
| `POST /api/keys` | `create_key_api_keys_post` | — | — | 200 `application/json` `KeyCreatedResponse` |
| `PUT /api/keys` | `edit_key_api_keys_put` | — | — | 200 `application/json` `KeyChangeResponse` |
| `POST /api/keys/remove` | `remove_key_api_keys_remove_post` | — | — | 200 `application/json` `KeyChangeResponse` |
| `POST /api/keys/rename` | `rename_key_api_keys_rename_post` | — | — | 200 `application/json` `KeyChangeResponse` |
| `POST /api/keys/update` | `update_key_api_keys_update_post` | — | — | 200 `application/json` `KeyChangeResponse` |

## live-round

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/live-round` | `live_round_api_live_round_get` | query `conversation`? `string / null` | — | 200 `application/json` `LiveRoundResponse` |

## login

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/login` | `login_api_login_post` | — | `application/json` `LoginRequest` | 200 `application/json` `LoginResponse` |

## logout

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/logout` | `logout_api_logout_post` | — | — | 200 `application/json` `OkResponse` |

## marketplace

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/marketplace` | `list_marketplace_api_marketplace_get` | — | — | 200 `application/json` `MarketplaceResponse` |
| `POST /api/marketplace/{plugin_id}/install` | `install_marketplace_plugin_api_marketplace__plugin_id__install_post` | path `plugin_id` `string` | `application/json` `_MarketplaceInstallRequest` | 200 `application/json` `MarketplaceInstallResult` |
| `POST /api/marketplace/{plugin_id}/uninstall` | `uninstall_marketplace_plugin_api_marketplace__plugin_id__uninstall_post` | path `plugin_id` `string` | `application/json` `_MarketplaceUninstallRequest` | 200 `application/json` `MarketplaceUninstallResponse` |

## memes

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/memes/catalog` | `catalog_status_api_memes_catalog_get` | — | — | 200 `application/json` `CatalogStatus` |
| `PUT /api/memes/catalog` | `configure_catalog_api_memes_catalog_put` | — | `application/json` `CatalogSettings` | 200 `application/json` `CatalogStatus` |
| `POST /api/memes/catalog/update` | `update_catalog_api_memes_catalog_update_post` | — | — | 200 `application/json` `CatalogStatus` |
| `POST /api/memes/import` | `import_memes_api_memes_import_post` | query `format` `json / csv` | — | 200 `application/json` `MemeImportResponse` |

## memos

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/memos` | `list_memos_api_memos_get` | — | — | 200 `application/json` `MemoListResponse` |
| `POST /api/memos` | `create_memo_api_memos_post` | — | `application/json` `MemoCreateBody` | 201 `application/json` `MemoSummary` |
| `DELETE /api/memos/{memo_id}` | `delete_memo_api_memos__memo_id__delete` | path `memo_id` `integer`, query `revision` `integer` | — | 204 无响应体 |
| `PATCH /api/memos/{memo_id}` | `update_memo_api_memos__memo_id__patch` | path `memo_id` `integer` | `application/json` `MemoUpdateBody` | 200 `application/json` `MemoSummary` |

## models

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/models` | `view_models_api_models_get` | — | — | 200 `application/json` `ModelsResponse` |
| `PUT /api/models` | `edit_models_api_models_put` | — | — | 200 `application/json` `ModelsEditResponse` |
| `POST /api/models/catalog` | `catalog_api_models_catalog_post` | — | — | 200 `application/json` `ProviderCatalogResponse` |
| `POST /api/models/provider-test` | `test_provider_api_models_provider_test_post` | — | — | 200 `application/json` `ProviderProbeResponse` |
| `POST /api/models/test` | `test_model_api_models_test_post` | — | — | 200 `application/json` `ModelProbeResponse` |

## monitor

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/monitor/issues` | `issues_api_monitor_issues_get` | query `hours`? `integer`, query `level`? `string / error / warn`, query `source`? `string / model / channel / background / startup`, query `limit`? `integer` | — | 200 `application/json` `MonitorIssuesResponse` |
| `GET /api/monitor/pseudo-cli` | `pseudo_cli_api_monitor_pseudo_cli_get` | query `include_memory`? `boolean`, query `memory_before`? `string / null` | — | 200 `application/json` `PseudoCliSnapshotResponse` |
| `GET /api/monitor/pseudo-cli/images/{image_ref}` | `pseudo_cli_image_api_monitor_pseudo_cli_images__image_ref__get` | path `image_ref` `string` | — | 200 `image/*` `未声明` |

## open-config-folder

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/open-config-folder` | `open_config_folder_api_open_config_folder_post` | — | — | 200 `application/json` `OkResponse` |

## open-plugins-folder

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/open-plugins-folder` | `open_plugins_folder_api_open_plugins_folder_post` | — | — | 200 `application/json` `OkResponse` |

## organs

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/organs/{organ}/index-progress` | `read_index_progress_api_organs__organ__index_progress_get` | path `organ` `string` | — | 200 `application/json` `IndexProgressResponse` |
| `GET /api/organs/{organ}/planner-tools` | `view_planner_tools_api_organs__organ__planner_tools_get` | path `organ` `string` | — | 200 `application/json` `PlannerToolsResponse` |
| `GET /api/organs/{organ}/prompt-preview` | `preview_prompt_api_organs__organ__prompt_preview_get` | path `organ` `string` | — | 200 `application/json` `PromptPreviewResponse` |

## overview

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/overview` | `overview_api_overview_get` | — | — | 200 `application/json` `OverviewResponse` |

## password

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/password` | `change_password_api_password_post` | — | `application/json` `ChangePasswordRequest` | 200 `application/json` `OkResponse` |

## people

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/people/overview` | `overview_api_people_overview_get` | — | — | 200 `application/json` `PeopleOverviewResponse` |
| `POST /api/people/robots` | `robot_add_api_people_robots_post` | — | `application/json` `VerifiedRobot` | 200 `application/json` `PersonMarkResponse` |
| `GET /api/people/{person_id}` | `detail_api_people__person_id__get` | path `person_id` `integer` | — | 200 `application/json` `PersonDetailResponse` |
| `DELETE /api/people/{person_id}/links` | `remove_link_api_people__person_id__links_delete` | path `person_id` `integer`, query `platform` `string`, query `account_id` `string` | — | 200 `application/json` `PersonLinkResponse` |
| `POST /api/people/{person_id}/links` | `add_link_api_people__person_id__links_post` | path `person_id` `integer` | `application/json` `AccountLinkChange` | 200 `application/json` `PersonLinkResponse` |
| `POST /api/people/{person_id}/profile-refresh/{version_id}/{action}` | `review_profile_refresh_api_people__person_id__profile_refresh__version_id___action__post` | path `person_id` `integer`, path `version_id` `integer`, path `action` `adopt / ignore / rollback` | — | 200 `application/json` `PersonChange` |
| `POST /api/people/{person_id}/robot` | `robot_change_api_people__person_id__robot_post` | path `person_id` `integer` | `application/json` `RobotChange` | 200 `application/json` `PersonMarkResponse` |
| `POST /api/people/{person_id}/special` | `set_special_api_people__person_id__special_post` | path `person_id` `integer` | `application/json` `SpecialChange` | 200 `application/json` `PersonMarkResponse` |
| `POST /api/people/{person_id}/threads` | `add_thread_api_people__person_id__threads_post` | path `person_id` `integer` | `application/json` `ThreadChange` | 200 `application/json` `PersonThreadResponse` |
| `DELETE /api/people/{person_id}/threads/{thread_id}` | `close_thread_api_people__person_id__threads__thread_id__delete` | path `person_id` `integer`, path `thread_id` `integer`, query `fulfilled`? `boolean` | — | 200 `application/json` `PersonChange` |

## plugins

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/plugins` | `list_plugins_api_plugins_get` | — | — | 200 `application/json` `PluginListResponse` |
| `POST /api/plugins/{plugin_id}/activate` | `activate_plugin_api_plugins__plugin_id__activate_post` | path `plugin_id` `string` | `application/json` `_PluginActivation` | 200 `application/json` `PluginActivationResponse` |
| `POST /api/plugins/{plugin_id}/confirm` | `confirm_plugin_api_plugins__plugin_id__confirm_post` | path `plugin_id` `string` | `application/json` `_PluginConfirmation` | 200 `application/json` `PluginStateResponse` |
| `POST /api/plugins/{plugin_id}/enabled` | `set_plugin_enabled_api_plugins__plugin_id__enabled_post` | path `plugin_id` `string` | `application/json` `_PluginEnabledRequest` | 200 `application/json` `PluginStateResponse` |
| `GET /api/plugins/{plugin_id}/readme-image` | `read_plugin_readme_image_api_plugins__plugin_id__readme_image_get` | path `plugin_id` `string`, query `source` `builtin / user`, query `package_sha256` `string`, query `path` `string` | — | 200 `image/png` `binary`, `image/jpeg` `binary`, `image/gif` `binary`, `image/webp` `binary` |

## power

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/power/{action}` | `power_api_power__action__post` | path `action` `string` | — | 200 `application/json` `PowerResponse` |

## prompts

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/prompts` | `list_prompts_api_prompts_get` | — | — | 200 `application/json` `PromptCatalogResponse` |
| `DELETE /api/prompts/{key}` | `reset_prompt_api_prompts__key__delete` | path `key` `string` | — | 200 `application/json` `PromptTemplateResponse` |
| `PUT /api/prompts/{key}` | `save_prompt_api_prompts__key__put` | path `key` `string` | `application/json` `PromptUpdate` | 200 `application/json` `PromptTemplateResponse` |

## qq-link

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `DELETE /api/qq-link` | `revoke_link_api_qq_link_delete` | — | — | 200 `application/json` `OkResponse` |
| `POST /api/qq-link` | `issue_link_api_qq_link_post` | — | `application/json` `QQLinkRequest` | 200 `application/json` `QQLinkPreview` |
| `POST /api/qq-link/confirm` | `confirm_link_api_qq_link_confirm_post` | — | 可选 `application/json` `OwnerConfirmation / null` | 200 `application/json` `QQLinkConfirmation` |

## qq

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/qq/status` | `read_qq_status_api_qq_status_get` | — | — | 200 `application/json` `QQStatus / QQUnavailable` |

## qzone

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/qzone/status` | `read_qzone_status_api_qzone_status_get` | — | — | 200 `application/json` `QzoneStatus / QzoneUnavailable` |

## resources

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/resources/emoji` | `upload_emoji_api_resources_emoji_post` | — | — | 200 `application/json` `EmojiUploadResponse` |
| `PATCH /api/resources/emoji/batch` | `batch_emoji_api_resources_emoji_batch_patch` | — | `application/json` `ResourceRemoval` | 200 `application/json` `OkResponse` |
| `POST /api/resources/emoji/integrity-preview` | `preview_emoji_integrity_api_resources_emoji_integrity_preview_post` | — | — | 200 `application/json` `EmojiIntegrityPreview` |
| `POST /api/resources/emoji/materials/export` | `export_package_api_resources_emoji_materials_export_post` | — | `application/json` `_ExportSelection` | 200 `application/json` `EmojiMaterialPackage` |
| `POST /api/resources/emoji/materials/import` | `import_package_api_resources_emoji_materials_import_post` | query `register`? `boolean`, query `confirmed`? `string / null` | — | 200 `application/json` `EmojiMaterialReport` |
| `POST /api/resources/emoji/replacement/confirm` | `confirm_emoji_replacement_api_resources_emoji_replacement_confirm_post` | — | `application/json` `EmojiReplacementConfirm` | 200 `application/json` `OkResponse` |
| `GET /api/resources/emoji/replacement/{incoming}` | `preview_emoji_replacement_api_resources_emoji_replacement__incoming__get` | path `incoming` `string`, query `offset`? `integer` | — | 200 `application/json` `EmojiReplacementOptionsResponse` |
| `POST /api/resources/emoji/replacement/{incoming}/suggest` | `propose_emoji_replacement_api_resources_emoji_replacement__incoming__suggest_post` | path `incoming` `string` | — | 200 `application/json` `EmojiSuggestionResponse` |
| `GET /api/resources/emoji/thumbnail-cache` | `emoji_thumbnail_cache_api_resources_emoji_thumbnail_cache_get` | — | — | 200 `application/json` `EmojiThumbnailCacheResponse` |
| `PATCH /api/resources/emoji/{digest}` | `update_emoji_api_resources_emoji__digest__patch` | path `digest` `string` | `application/json` `EmojiUpdate` | 200 `application/json` `OkResponse` |
| `PATCH /api/resources/emoji/{digest}/review` | `review_emoji_api_resources_emoji__digest__review_patch` | path `digest` `string` | `application/json` `EmojiReviewUpdate` | 200 `application/json` `EmojiReviewResult` |
| `POST /api/resources/image-memory/changes/apply` | `apply_image_change_api_resources_image_memory_changes_apply_post` | — | `application/json` `ImageMemoryApply` | 200 `application/json` `ChangeReceipt` |
| `POST /api/resources/image-memory/changes/preview` | `preview_image_change_api_resources_image_memory_changes_preview_post` | — | `application/json` `ImageMemoryChange` | 200 `application/json` `Impact` |
| `POST /api/resources/image-memory/history/preview` | `preview_image_history_api_resources_image_memory_history_preview_post` | — | `application/json` `ImageMemoryHistorySelection` | 200 `application/json` `ImageHistoryPreview` |
| `POST /api/resources/image-memory/history/start` | `start_image_history_api_resources_image_memory_history_start_post` | — | `application/json` `ImageMemoryHistoryStart` | 200 `application/json` `ImageHistoryJob` |
| `POST /api/resources/image-memory/history/{key}/{action}` | `control_image_history_api_resources_image_memory_history__key___action__post` | path `key` `string`, path `action` `pause / resume / cancel` | `application/json` `ControlHistory` | 200 `application/json` `ImageHistoryJob` |
| `GET /api/resources/image-memory/items` | `image_memory_items_api_resources_image_memory_items_get` | query `offset`? `integer`, query `limit`? `integer`, query `view`? `View`, query `q`? `string`, query `source`? `Source / null`, query `kind`? `ImageKind / null`, query `conversation`? `Handle / null`, query `sender`? `Handle / null`, query `from_date`? `CivilDate / null`, query `before_date`? `CivilDate / null`, query `availability`? `available / missing / null`, query `state`? `ImageMemoryState / null` | — | 200 `application/json` `ImageMemoryPage` |
| `GET /api/resources/image-memory/items/{ref}` | `image_memory_detail_api_resources_image_memory_items__ref__get` | path `ref` `string`, query `offset`? `integer`, query `limit`? `integer`, query `section`? `Section` | — | 200 `application/json` `ImageMemoryDetail` |
| `POST /api/resources/image-memory/observations` | `edit_image_observation_api_resources_image_memory_observations_post` | — | `application/json` `ImageMemoryEdit` | 200 `application/json` `ImageMemoryEdited` |
| `GET /api/resources/image-memory/work` | `image_memory_work_api_resources_image_memory_work_get` | query `offset`? `integer`, query `limit`? `integer`, query `purpose`? `Purpose / null`, query `state`? `pending / leased / done / deferred / stale / failed / null` | — | 200 `application/json` `ImageMemoryProgress` |
| `POST /api/resources/image-memory/work/{key}/resume` | `resume_image_work_api_resources_image_memory_work__key__resume_post` | path `key` `string` | `application/json` `ImageMemoryRetry` | 200 `application/json` `ImageWorkEntry` |
| `GET /api/resources/images` | `browse_images_api_resources_images_get` | query `before`? `integer / null`, query `similar_to`? `integer / null`, query `limit`? `integer` | — | 200 `application/json` `IndexedImagesResponse / SimilarImagesResponse` |
| `GET /api/resources/learning` | `browse_learning_api_resources_learning_get` | query `kind`? `LanguageKind`, query `recall`? ` / enabled / disabled`, query `jargon_status`? `JargonStatus / null`, query `shared`? `boolean`, query `removed`? `boolean`, query `conversation_key`? `string`, query `origin_conversation_key`? `string`, query `authorized_conversation_key`? `string`, query `q`? `string`, query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `LearningCatalogResponse` |
| `PATCH /api/resources/learning` | `update_learning_api_resources_learning_patch` | — | `application/json` `LearningUpdate` | 200 `application/json` `OkResponse` |
| `POST /api/resources/learning` | `add_learning_api_resources_learning_post` | — | `application/json` `LearningCreate` | 201 `application/json` `LearningCreateResponse` |
| `PATCH /api/resources/learning/batch` | `batch_learning_api_resources_learning_batch_patch` | — | `application/json` `LearningBatch` | 200 `application/json` `OkResponse` |
| `GET /api/resources/learning/clusters` | `read_clusters_api_resources_learning_clusters_get` | query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `ExpressionClusters` |
| `GET /api/resources/learning/clusters/detail` | `read_detail_api_resources_learning_clusters_detail_get` | query `location`? `string`, query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `ExpressionClusterDetail` |
| `GET /api/resources/learning/clusters/grants` | `selection_api_resources_learning_clusters_grants_get` | query `entry_key` `string` | — | 200 `application/json` `ClusterGrantDisabled / ClusterGrantSelection` |
| `PUT /api/resources/learning/clusters/grants` | `update_api_resources_learning_clusters_grants_put` | — | — | 200 `application/json` `ClusterGrantAcknowledgement` |
| `PATCH /api/resources/learning/jargon/classification` | `classify_jargons_api_resources_learning_jargon_classification_patch` | — | `application/json` `JargonClassification` | 200 `application/json` `JargonClassificationResponse` |
| `GET /api/resources/learning/origins` | `list_learning_origins_api_resources_learning_origins_get` | — | — | 200 `application/json` `LearningConversationsResponse` |
| `GET /api/resources/learning/package/{kind}` | `export_package_api_resources_learning_package__kind__get` | path `kind` `LanguageKind` | — | 200 `application/json` `ExpressionPackage / JargonPackage` |
| `POST /api/resources/learning/package/{kind}` | `preview_or_import_api_resources_learning_package__kind__post` | path `kind` `LanguageKind`, query `confirmed`? `string / null` | — | 200 `application/json` `LanguagePackagePreview / LanguagePackageReceipt` |
| `GET /api/resources/learning/quality` | `browse_api_resources_learning_quality_get` | query `offset`? `integer`, query `limit`? `integer`, query `scope`? `string`, query `status`? `ExpressionQualityStatus / null`, query `start`? `date / null`, query `end`? `date / null` | — | 200 `application/json` `ExpressionQualityPage` |
| `POST /api/resources/learning/quality/{identifier}` | `maintain_api_resources_learning_quality__identifier__post` | path `identifier` `integer` | `application/json` `QualityOperation` | 200 `application/json` `ExpressionRescuePreview / ExpressionQualityReceipt` |
| `GET /api/resources/learning/scope` | `list_learning_scope_targets_api_resources_learning_scope_get` | — | — | 200 `application/json` `LearningConversationsResponse` |
| `POST /api/resources/learning/scope` | `update_learning_scope_api_resources_learning_scope_post` | — | `application/json` `LearningScopeUpdate` | 200 `application/json` `LearningScopeResponse` |
| `GET /api/resources/learning/vector-spaces` | `list_spaces_api_resources_learning_vector_spaces_get` | — | — | 200 `application/json` `ExpressionVectorSpaces` |
| `POST /api/resources/learning/vector-spaces/backfill` | `start_api_resources_learning_vector_spaces_backfill_post` | — | `application/json` `StartBackfill` | 202 `application/json` `ExpressionBackfillStarted` |
| `DELETE /api/resources/learning/vector-spaces/backfill/{job}` | `cancel_api_resources_learning_vector_spaces_backfill__job__delete` | path `job` `string` | — | 200 `application/json` `ExpressionBackfillState` |
| `GET /api/resources/media` | `browse_media_api_resources_media_get` | query `kind`? `emoji / image_assets`, query `q`? `string`, query `offset`? `integer`, query `limit`? `integer`, query `status`? ` / registered / unregistered / known / unknown / banned`, query `removed`? `boolean`, query `format`? `EmojiFormat`, query `sort`? `recent / most_used / most_collected / last_used`, query `review`? `aureus__memory__emoji_types__EmojiReview / string` | — | 200 `application/json` `MediaCatalogResponse` |
| `GET /api/resources/media/{digest}` | `read_media_api_resources_media__digest__get` | path `digest` `string`, query `kind`? `emoji / image_assets / image_memory` | — | 200 `image/png` `binary`, `image/jpeg` `binary`, `image/gif` `binary`, `image/webp` `binary`, `image/bmp` `binary`, `image/tiff` `binary` |
| `GET /api/resources/memory` | `browse_memory_api_resources_memory_get` | query `kind`? `all / history / live`, query `category`? ` / messages / experiences / paragraphs / relations / fact_claims / episodes`, query `recall`? ` / enabled / disabled`, query `removed`? `boolean`, query `recoverable_only`? `boolean`, query `source_table`? `string`, query `q`? `string`, query `status`? ` / active / inactive / conflicted / superseded / retracted / deleted / missing`, query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `MemoryCatalogResponse` |
| `PATCH /api/resources/memory` | `update_memory_api_resources_memory_patch` | — | `application/json` `MemoryUpdate` | 200 `application/json` `OkResponse` |
| `POST /api/resources/memory/backfill/preview` | `preview_history_api_resources_memory_backfill_preview_post` | — | `application/json` `Selection / PageSelection` | 200 `application/json` `HistoryPlan / BoundsPage` |
| `POST /api/resources/memory/backfill/start` | `start_history_api_resources_memory_backfill_start_post` | — | `application/json` `StartHistory` | 200 `application/json` `HistoryJob` |
| `POST /api/resources/memory/backfill/{id}/{action}` | `control_history_api_resources_memory_backfill__id___action__post` | path `id` `string`, path `action` `pause / resume / cancel` | `application/json` `ControlHistory` | 200 `application/json` `HistoryJob` |
| `PATCH /api/resources/memory/batch` | `update_memory_batch_api_resources_memory_batch_patch` | — | `application/json` `MemoryBatch` | 200 `application/json` `MemoryChangeCount` |
| `GET /api/resources/memory/bundles` | `installations_api_resources_memory_bundles_get` | query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `BundleListResponse` |
| `POST /api/resources/memory/bundles` | `install_api_resources_memory_bundles_post` | query `mode`? `merge / restore` | — | 200 `application/json` `BundleInstallResponse` |
| `GET /api/resources/memory/bundles/export` | `legacy_export_api_resources_memory_bundles_export_get` | — | — | — |
| `POST /api/resources/memory/bundles/export` | `generate_export_api_resources_memory_bundles_export_post` | — | `application/json` `BundleExportSelection` | 200 `application/zip` `binary` |
| `POST /api/resources/memory/bundles/export-preview` | `preview_export_api_resources_memory_bundles_export_preview_post` | — | `application/json` `BundleExportSelection` | 200 `application/json` `BundleExportPreviewResponse` |
| `POST /api/resources/memory/bundles/preview` | `preview_api_resources_memory_bundles_preview_post` | — | — | 200 `application/json` `BundlePreviewResponse` |
| `GET /api/resources/memory/bundles/sources` | `export_sources_api_resources_memory_bundles_sources_get` | — | — | 200 `application/json` `BundleSourcesResponse` |
| `GET /api/resources/memory/bundles/{installation_id}/download` | `download_api_resources_memory_bundles__installation_id__download_get` | path `installation_id` `string` | — | 200 `application/zip` `binary` |
| `POST /api/resources/memory/bundles/{installation_id}/{action}` | `set_installed_api_resources_memory_bundles__installation_id___action__post` | path `installation_id` `string`, path `action` `uninstall / restore` | — | 200 `application/json` `BundleStateResponse` |
| `GET /api/resources/memory/corrections` | `corrections_api_resources_memory_corrections_get` | query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `MemoryCorrectionsResponse` |
| `POST /api/resources/memory/corrections/{operation_id}/rollback` | `rollback_api_resources_memory_corrections__operation_id__rollback_post` | path `operation_id` `string` | — | 200 `application/json` `MemoryRollbackResponse` |
| `GET /api/resources/memory/curation-reports` | `reports_api_resources_memory_curation_reports_get` | query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `CurationReportsResponse` |
| `GET /api/resources/memory/facts/detail` | `browse_summary_fact_api_resources_memory_facts_detail_get` | query `source` `string` | — | 200 `application/json` `SummaryFactDetail` |
| `POST /api/resources/memory/facts/evidence` | `read_evidence_api_resources_memory_facts_evidence_post` | — | `application/json` `EvidenceSelection` | 200 `application/json` `EvidenceText` |
| `GET /api/resources/memory/flow` | `memory_flow_api_resources_memory_flow_get` | query `offset`? `integer`, query `limit`? `integer`, query `event_type`? `MemoryEventType / null`, query `conversation`? `string`, query `start`? `date-time / null`, query `end`? `date-time / null`, query `hours`? `integer / null`, query `include_work`? `boolean`, query `key_only`? `boolean` | — | 200 `application/json` `MemoryFlowResponse` |
| `GET /api/resources/memory/graph` | `read_graph_api_resources_memory_graph_get` | query `q`? `string`, query `neighbor_of`? `string / null`, query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `GraphPageResponse` |
| `GET /api/resources/memory/graph/access` | `graph_access_api_resources_memory_graph_access_get` | — | — | 200 `application/json` `GraphAcknowledgement` |
| `GET /api/resources/memory/graph/detail` | `read_detail_api_resources_memory_graph_detail_get` | query `source`? `string` | — | 200 `application/json` `GraphItem` |
| `GET /api/resources/memory/graph/grants` | `list_grants_api_resources_memory_graph_grants_get` | — | — | 200 `application/json` `GraphGrantsResponse` |
| `PUT /api/resources/memory/graph/grants/{batch_id}` | `set_grants_api_resources_memory_graph_grants__batch_id__put` | path `batch_id` `string` | — | 200 `application/json` `GraphAcknowledgement` |
| `GET /api/resources/memory/inspection` | `read_inspection_api_resources_memory_inspection_get` | — | — | 200 `application/json` `MemoryInspectionResponse` |
| `GET /api/resources/memory/maintenance/history` | `history_api_resources_memory_maintenance_history_get` | query `source` `string`, query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `MemoryHistoryResponse` |
| `POST /api/resources/memory/maintenance/preview` | `preview_api_resources_memory_maintenance_preview_post` | — | `application/json` `LifecyclePreview` | 200 `application/json` `MemoryPreviewResponse` |
| `POST /api/resources/memory/maintenance/{plan}/{operation}` | `change_api_resources_memory_maintenance__plan___operation__post` | path `plan` `string`, path `operation` `string` | — | 200 `application/json` `MemoryPlanResponse` |
| `GET /api/resources/memory/operations` | `read_operations_api_resources_memory_operations_get` | query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `MemoryOperationsResponse` |
| `POST /api/resources/memory/permanent-removal` | `permanently_remove_memory_api_resources_memory_permanent_removal_post` | — | `application/json` `PermanentRemoval` | 200 `application/json` `MemoryChangeCount` |
| `POST /api/resources/memory/recall-tuning/apply` | `apply_candidate_api_resources_memory_recall_tuning_apply_post` | — | `application/json` `TuningApply` | 200 `application/json` `RecallApplyResponse` |
| `POST /api/resources/memory/recall-tuning/compare` | `compare_candidates_api_resources_memory_recall_tuning_compare_post` | — | `application/json` `TuningSample` | 200 `application/json` `RecallCompareResponse` |
| `POST /api/resources/memory/recall-tuning/preview` | `preview_api_resources_memory_recall_tuning_preview_post` | — | `application/json` `PreviewQuery` | 200 `application/json` `RecallPreview` |
| `GET /api/resources/memory/recall-tuning/samples` | `browse_samples_api_resources_memory_recall_tuning_samples_get` | query `q`? `string`, query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `RecallSamplesResponse` |
| `GET /api/resources/memory/transfer` | `export_memory_api_resources_memory_transfer_get` | — | — | 200 `application/x-ndjson` `binary` |
| `POST /api/resources/memory/transfer` | `import_memory_api_resources_memory_transfer_post` | — | — | 200 `application/json` `ArchiveImportResponse` |
| `POST /api/resources/memory/transfer/preview` | `preview_memory_api_resources_memory_transfer_preview_post` | — | — | 200 `application/json` `ArchivePreviewResponse` |
| `GET /api/resources/memory/work` | `summary_work_api_resources_memory_work_get` | query `offset`? `integer`, query `limit`? `integer`, query `state`? `State / null`, query `include_history`? `boolean`, query `include_stages`? `boolean` | — | 200 `application/json` `MemoryWorkResponse` |
| `POST /api/resources/memory/work/{key}/resume` | `resume_summary_work_api_resources_memory_work__key__resume_post` | path `key` `string` | `application/json` `ResumeSummaryWork` | 200 `application/json` `MemoryWorkReceipt` |
| `GET /api/resources/pictures` | `list_pictures_api_resources_pictures_get` | query `q`? `string`, query `availability`? ` / archived / reference`, query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `PicturesResponse` |
| `GET /api/resources/profiles` | `browse_profiles_api_resources_profiles_get` | query `q`? `string`, query `offset`? `integer`, query `limit`? `integer`, query `include_versions`? `boolean` | — | 200 `application/json` `ProfileCatalogResponse` |
| `GET /api/resources/profiles/maintenance` | `details_api_resources_profiles_maintenance_get` | query `source` `string` | — | 200 `application/json` `ProfileMaintenanceResponse` |
| `POST /api/resources/profiles/maintenance/preview` | `preview_api_resources_profiles_maintenance_preview_post` | — | `application/json` `ProfilePreview` | 200 `application/json` `ProfilePreviewResponse` |
| `POST /api/resources/profiles/maintenance/{plan}/{operation}` | `change_api_resources_profiles_maintenance__plan___operation__post` | path `plan` `string`, path `operation` `string` | — | 200 `application/json` `OkResponse` |
| `GET /api/resources/profiles/{profile_id}/aliases` | `get_profile_aliases_api_resources_profiles__profile_id__aliases_get` | path `profile_id` `integer` | — | 200 `application/json` `ProfileAliasesResponse` |
| `PATCH /api/resources/profiles/{profile_id}/aliases` | `set_profile_aliases_api_resources_profiles__profile_id__aliases_patch` | path `profile_id` `integer` | `application/json` `ProfileAliasUpdate` | 200 `application/json` `ProfileAliasesResponse` |

## restart

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/restart` | `restart_api_restart_post` | — | — | 200 `application/json` `RestartResponse` |

## sessions

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `PUT /api/sessions/{scope_key}/moderation` | `grant_moderation_api_sessions__scope_key__moderation_put` | path `scope_key` `string` | `application/json` `ModerationBody` | 200 `application/json` `SessionSettingsResponse` |
| `POST /api/sessions/{scope_key}/notes` | `add_api_sessions__scope_key__notes_post` | path `scope_key` `string` | `application/json` `NoteBody` | 200 `application/json` `SessionNoteReceipt` |
| `POST /api/sessions/{scope_key}/notes/rollback` | `rollback_api_sessions__scope_key__notes_rollback_post` | path `scope_key` `string` | `application/json` `RollbackBody` | 200 `application/json` `SessionNoteReceipt` |
| `DELETE /api/sessions/{scope_key}/notes/{note_id}` | `remove_api_sessions__scope_key__notes__note_id__delete` | path `scope_key` `string`, path `note_id` `integer` | — | 200 `application/json` `SessionNoteReceipt` |
| `PUT /api/sessions/{scope_key}/notes/{note_id}` | `update_api_sessions__scope_key__notes__note_id__put` | path `scope_key` `string`, path `note_id` `integer` | `application/json` `NoteBody` | 200 `application/json` `SessionNoteReceipt` |
| `GET /api/sessions/{scope_key}/settings` | `read_api_sessions__scope_key__settings_get` | path `scope_key` `string` | — | 200 `application/json` `SessionSettingsResponse` |
| `PATCH /api/sessions/{scope_key}/settings` | `update_learning_api_sessions__scope_key__settings_patch` | path `scope_key` `string` | `application/json` `SessionLearningUpdate` | 200 `application/json` `SessionLearningBody` |
| `PUT /api/sessions/{scope_key}/settings` | `save_api_sessions__scope_key__settings_put` | path `scope_key` `string` | `application/json` `SettingsUpdate` | 200 `application/json` `SessionSettingsResponse` |

## settings

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/settings` | `view_api_settings_get` | — | — | 200 `application/json` `IdentitySettingsResponse` |
| `PUT /api/settings` | `edit_api_settings_put` | — | `application/json` `EditRequest` | 200 `application/json` `IdentityChanges` |
| `POST /api/settings/locks/restore-default` | `restore_lock_api_settings_locks_restore_default_post` | — | `application/json` `RestoreLockRequest` | 200 `application/json` `RestoredLock` |
| `POST /api/settings/rollback` | `roll_back_api_settings_rollback_post` | — | `application/json` `RollbackRequest` | 200 `application/json` `IdentityChanges` |

## shutdown

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/shutdown` | `shutdown_api_shutdown_post` | — | — | 200 `application/json` `OkResponse` |

## snowluma

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/snowluma` | `read_snowluma_api_snowluma_get` | — | — | 200 `application/json` `SnowLumaStatus` |
| `PUT /api/snowluma` | `switch_snowluma_api_snowluma_put` | — | `application/json` `SnowLumaSwitch` | 200 `application/json` `SnowLumaStatus` |

## status

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/status` | `status_api_status_get` | — | — | 200 `application/json` `SessionStatusResponse` |

## terminal

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/terminal/open` | `show_terminal_api_terminal_open_post` | — | — | 200 `application/json` `OkResponse` |

## theme-packs

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/theme-packs` | `list_packs_api_theme_packs_get` | — | — | 200 `application/json` `ThemePackCatalogResponse` |
| `GET /api/theme-packs/active` | `read_active_api_theme_packs_active_get` | — | — | 200 `application/json` `ActiveThemePackResponse` |
| `PUT /api/theme-packs/active` | `activate_api_theme_packs_active_put` | — | `application/json` `ThemePackActivation` | 200 `application/json` `ActiveThemePackResponse` |
| `POST /api/theme-packs/import` | `import_pack_api_theme_packs_import_post` | — | `multipart/form-data` `Body_import_pack_api_theme_packs_import_post` | 200 `application/json` `ThemePackMetadata` |
| `GET /api/theme-packs/template.zip` | `download_template_api_theme_packs_template_zip_get` | — | — | 200 `application/zip` `binary` |
| `DELETE /api/theme-packs/{pack_id}` | `delete_pack_api_theme_packs__pack_id__delete` | path `pack_id` `string` | — | 204 无响应体 |

## timeline

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET /api/timeline` | `view_timeline_api_timeline_get` | query `hours`? `string`, query `before_id`? `string / null`, query `since_id`? `string / null`, query `limit`? `string`, query `types`? `string`, query `conversation`? `string / null`, query `include_reply_monologues`? `boolean`, query `memory_record_id`? `integer / null` | — | 200 `application/json` `TimelinePage / TimelineOriginal` |
| `GET /api/timeline/{reply_id}/recall-feedback` | `read_feedback_api_timeline__reply_id__recall_feedback_get` | path `reply_id` `integer` | — | 200 `application/json` `array<RecallFeedbackItem>` |
| `PATCH /api/timeline/{reply_id}/recall-feedback` | `write_feedback_api_timeline__reply_id__recall_feedback_patch` | path `reply_id` `integer` | `application/json` `RecallFeedbackUpdate` | 200 `application/json` `RecallRatingResponse` |

## webui

| 方法与路径 | 操作标识 | 参数 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `POST /api/webui/emoji/batch/delete` | `batch_delete_emoji_api_webui_emoji_batch_delete_post` | — | `application/json` `EmojiBatch` | 200 `application/json` `WorkbenchEmojiDeletion` |
| `POST /api/webui/emoji/batch/upload` | `batch_upload_emoji_api_webui_emoji_batch_upload_post` | — | — | 200 `application/json` `WorkbenchEmojiBatchUpload` |
| `GET /api/webui/emoji/list` | `emojis_api_webui_emoji_list_get` | query `page`? `integer`, query `page_size`? `integer`, query `search`? `string`, query `is_registered`? `boolean / null`, query `is_banned`? `boolean / null`, query `status`? `string / null`, query `format`? `string / null`, query `sort_by`? `recent / most_used / most_collected / last_used`, query `sort_order`? `asc / desc`, query `review`? `approved / rejected / unreviewed / null`, query `removed`? `boolean` | — | 200 `application/json` `WorkbenchPage_WorkbenchEmoji_` |
| `GET /api/webui/emoji/stats/summary` | `emoji_stats_api_webui_emoji_stats_summary_get` | — | — | 200 `application/json` `WorkbenchData_WorkbenchEmojiStatistics_` |
| `GET /api/webui/emoji/stats/vector-coverage` | `emoji_vector_coverage_api_webui_emoji_stats_vector_coverage_get` | — | — | 200 `application/json` `WorkbenchData_WorkbenchEmojiVectors_` |
| `POST /api/webui/emoji/thumbnail-cache/cleanup` | `thumbnail_cache_cleanup_api_webui_emoji_thumbnail_cache_cleanup_post` | — | — | 200 `application/json` `ThumbnailCleanup` |
| `DELETE /api/webui/emoji/thumbnail-cache/clear` | `thumbnail_cache_clear_api_webui_emoji_thumbnail_cache_clear_delete` | — | — | 200 `application/json` `ThumbnailCleanup` |
| `POST /api/webui/emoji/thumbnail-cache/preheat` | `thumbnail_cache_preheat_api_webui_emoji_thumbnail_cache_preheat_post` | query `limit`? `integer` | — | 200 `application/json` `ThumbnailPreheat` |
| `GET /api/webui/emoji/thumbnail-cache/stats` | `thumbnail_cache_stats_api_webui_emoji_thumbnail_cache_stats_get` | — | — | 200 `application/json` `ThumbnailCacheStatistics` |
| `POST /api/webui/emoji/upload` | `upload_emoji_api_webui_emoji_upload_post` | — | `multipart/form-data` `Body_upload_emoji_api_webui_emoji_upload_post` | 200 `application/json` `WorkbenchEmojiUpload` |
| `DELETE /api/webui/emoji/{identifier}` | `delete_emoji_api_webui_emoji__identifier__delete` | path `identifier` `integer` | — | 200 `application/json` `WorkbenchEmojiDeletion` |
| `GET /api/webui/emoji/{identifier}` | `emoji_api_webui_emoji__identifier__get` | path `identifier` `integer` | — | 200 `application/json` `WorkbenchData_WorkbenchEmoji_` |
| `PATCH /api/webui/emoji/{identifier}` | `update_emoji_api_webui_emoji__identifier__patch` | path `identifier` `integer` | `application/json` `EmojiFields` | 200 `application/json` `WorkbenchUpdate_WorkbenchEmoji_` |
| `POST /api/webui/emoji/{identifier}/ban` | `ban_emoji_api_webui_emoji__identifier__ban_post` | path `identifier` `integer` | — | 200 `application/json` `WorkbenchUpdate_WorkbenchEmoji_` |
| `POST /api/webui/emoji/{identifier}/register` | `register_emoji_api_webui_emoji__identifier__register_post` | path `identifier` `integer` | — | 200 `application/json` `WorkbenchUpdate_WorkbenchEmoji_` |
| `PATCH /api/webui/emoji/{identifier}/review` | `review_emoji_api_webui_emoji__identifier__review_patch` | path `identifier` `integer` | `application/json` `aureus__web__learning_workbench_api__EmojiReview` | 200 `application/json` `WorkbenchEmojiReview` |
| `GET /api/webui/emoji/{identifier}/thumbnail` | `media_api_webui_emoji__identifier__thumbnail_get` | path `identifier` `integer`, query `original`? `boolean` | — | 200 `image/png` `binary`, `image/jpeg` `binary`, `image/gif` `binary`, `image/webp` `binary`, 202 无响应体 |
| `POST /api/webui/expression/` | `create_expression_api_webui_expression__post` | — | `application/json` `ExpressionFields` | 200 `application/json` `WorkbenchUpdate_ExpressionRow_` |
| `POST /api/webui/expression/batch/delete` | `remove_api_webui_expression_batch_delete_post` | — | `application/json` `LanguageBatch` | 200 `application/json` `WorkbenchDeletion` |
| `GET /api/webui/expression/chat-targets` | `chats_api_webui_expression_chat_targets_get` | — | — | 200 `application/json` `WorkbenchChats` |
| `GET /api/webui/expression/chats` | `chats_api_webui_expression_chats_get` | — | — | 200 `application/json` `WorkbenchChats` |
| `POST /api/webui/expression/clear` | `clear_api_webui_expression_clear_post` | — | `application/json` `map<string, string>` | — |
| `GET /api/webui/expression/clusters` | `workbench_list_api_webui_expression_clusters_get` | query `offset`? `integer`, query `limit`? `integer`, query `search`? `string`, query `multi_only`? `boolean` | — | 200 `application/json` `WorkbenchClusterList` |
| `GET /api/webui/expression/clusters/{cluster_id}/members` | `workbench_members_api_webui_expression_clusters__cluster_id__members_get` | path `cluster_id` `integer`, query `profile_marker` `string`, query `offset`? `integer`, query `limit`? `integer` | — | 200 `application/json` `WorkbenchClusterMembers` |
| `POST /api/webui/expression/export` | `export_api_webui_expression_export_post` | — | `application/json` `LanguageExport` | 200 `application/json` `ExpressionExport` |
| `GET /api/webui/expression/groups` | `groups_api_webui_expression_groups_get` | — | — | 200 `application/json` `WorkbenchGroups` |
| `POST /api/webui/expression/import` | `import_entries_api_webui_expression_import_post` | — | — | 200 `application/json` `WorkbenchImport` |
| `POST /api/webui/expression/legacy-import/import` | `legacy_import_api_webui_expression_legacy_import_import_post` | — | `application/json` `LegacyConfirmation` | 200 `application/json` `LegacyExpressionImport` |
| `POST /api/webui/expression/legacy-import/preview` | `legacy_path_preview_api_webui_expression_legacy_import_preview_post` | — | — | — |
| `POST /api/webui/expression/legacy-import/preview-file` | `legacy_preview_api_webui_expression_legacy_import_preview_file_post` | — | `multipart/form-data` `Body_legacy_preview_api_webui_expression_legacy_import_preview_file_post` | 200 `application/json` `LegacyExpressionPreview` |
| `GET /api/webui/expression/list` | `listing_api_webui_expression_list_get` | query `page`? `integer`, query `page_size`? `integer`, query `search`? `string`, query `chat_id`? `string`, query `session_id`? `string`, query `chat_ids`? `array<string> / null`, query `session_ids`? `array<string> / null`, query `sort_by`? `time / time_asc / created / created_asc`, query `jargon_status`? `string / null`, query `is_jargon`? `boolean / null`, query `is_global`? `boolean / null`, query `is_complete`? `boolean / null`, query `removed`? `boolean` | — | 200 `application/json` `WorkbenchPage_ExpressionRow_` |
| `GET /api/webui/expression/runtime/vectors/spaces` | `workbench_list_api_webui_expression_runtime_vectors_spaces_get` | — | — | 200 `application/json` `WorkbenchVectorSpaces` |
| `GET /api/webui/expression/stats/summary` | `stats_api_webui_expression_stats_summary_get` | — | — | 200 `application/json` `WorkbenchData_ExpressionStatistics_` |
| `GET /api/webui/expression/vector-build-progress` | `workbench_progress_api_webui_expression_vector_build_progress_get` | — | — | 200 `application/json` `WorkbenchVectorProgress` |
| `DELETE /api/webui/expression/{identifier}` | `delete_api_webui_expression__identifier__delete` | path `identifier` `integer` | — | 200 `application/json` `WorkbenchDeletion` |
| `GET /api/webui/expression/{identifier}` | `detail_api_webui_expression__identifier__get` | path `identifier` `integer` | — | 200 `application/json` `WorkbenchData_ExpressionRow_` |
| `PATCH /api/webui/expression/{identifier}` | `update_expression_api_webui_expression__identifier__patch` | path `identifier` `integer` | `application/json` `ExpressionFields` | 200 `application/json` `WorkbenchUpdate_ExpressionRow_` |
| `POST /api/webui/jargon/` | `create_jargon_api_webui_jargon__post` | — | `application/json` `JargonFields` | 200 `application/json` `WorkbenchUpdate_JargonRow_` |
| `POST /api/webui/jargon/batch/delete` | `remove_api_webui_jargon_batch_delete_post` | — | `application/json` `LanguageBatch` | 200 `application/json` `WorkbenchDeletion` |
| `POST /api/webui/jargon/batch/set-jargon` | `classify_api_webui_jargon_batch_set_jargon_post` | — | `application/json` `JargonBatch` | 200 `application/json` `WorkbenchJargonClassification` |
| `GET /api/webui/jargon/chat-targets` | `chats_api_webui_jargon_chat_targets_get` | — | — | 200 `application/json` `WorkbenchChats` |
| `GET /api/webui/jargon/chats` | `chats_api_webui_jargon_chats_get` | — | — | 200 `application/json` `WorkbenchChats` |
| `POST /api/webui/jargon/clear` | `clear_api_webui_jargon_clear_post` | — | `application/json` `map<string, string>` | — |
| `POST /api/webui/jargon/export` | `export_api_webui_jargon_export_post` | — | `application/json` `LanguageExport` | 200 `application/json` `JargonExport` |
| `GET /api/webui/jargon/groups` | `groups_api_webui_jargon_groups_get` | — | — | 200 `application/json` `WorkbenchGroups` |
| `POST /api/webui/jargon/import` | `import_entries_api_webui_jargon_import_post` | — | — | 200 `application/json` `WorkbenchImport` |
| `GET /api/webui/jargon/list` | `listing_api_webui_jargon_list_get` | query `page`? `integer`, query `page_size`? `integer`, query `search`? `string`, query `chat_id`? `string`, query `session_id`? `string`, query `chat_ids`? `array<string> / null`, query `session_ids`? `array<string> / null`, query `sort_by`? `time / time_asc / created / created_asc`, query `jargon_status`? `string / null`, query `is_jargon`? `boolean / null`, query `is_global`? `boolean / null`, query `is_complete`? `boolean / null`, query `removed`? `boolean` | — | 200 `application/json` `WorkbenchPage_JargonRow_` |
| `GET /api/webui/jargon/stats/summary` | `stats_api_webui_jargon_stats_summary_get` | — | — | 200 `application/json` `WorkbenchData_JargonStatistics_` |
| `DELETE /api/webui/jargon/{identifier}` | `delete_api_webui_jargon__identifier__delete` | path `identifier` `integer` | — | 200 `application/json` `WorkbenchDeletion` |
| `GET /api/webui/jargon/{identifier}` | `detail_api_webui_jargon__identifier__get` | path `identifier` `integer` | — | 200 `application/json` `WorkbenchData_JargonRow_` |
| `PATCH /api/webui/jargon/{identifier}` | `update_jargon_api_webui_jargon__identifier__patch` | path `identifier` `integer` | `application/json` `JargonFields` | 200 `application/json` `WorkbenchUpdate_JargonRow_` |
| `POST /api/webui/learning/text/extract` | `extract_api_webui_learning_text_extract_post` | — | `application/json` `ExtractText` | 200 `application/json` `LearningTextCandidates` |
| `POST /api/webui/learning/text/prepare` | `prepare_api_webui_learning_text_prepare_post` | — | `application/json` `PrepareText` | 200 `application/json` `PreparedLearningText` |
| `POST /api/webui/session/disable-language` | `disable_session_language_api_webui_session_disable_language_post` | — | `application/json` `SessionLanguageDisable` | 200 `application/json` `SessionLanguageDisabled` |
| `GET /api/webui/workbench-ids/status` | `workbench_ids_status_api_webui_workbench_ids_status_get` | — | — | 200 `application/json` `BackfillProgress` |
