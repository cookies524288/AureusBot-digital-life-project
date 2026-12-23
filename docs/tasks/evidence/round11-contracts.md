# R124 · HTTP operation inventory

[Round 11](../round11.md) · Review parent `adfa13042`. The OpenAPI and TypeScript files below describe the state before R125–R128. The LF-normalized SHA-256 digests are 219062a65f4eef3694bde7a089273a74e1086326aa7c37020a9f3aab55500ab8 and 8f227e22b394329d390f964e183ace56313fc6388923d88179550ed1168b96d0 respectively.

## Coverage and interpretation

Build the [schema application](../../../aureus/web/schema_app.py). Traverse direct API routes and included routers with their effective prefixes. Compare unique method and path pairs with the [OpenAPI document](../../../frontend/aureus-console/src/lib/generated/openapi.json). There are 188 direct pairs and two included routers with 49 and 2. Theme assets at `/themes/{pack_id}/{asset:path}` and plugin assets at `/plugins/{plugin_id}/{package_sha256}/{asset:path}` each serve GET and HEAD outside the published schema. The WebSocket at `/ws` is separate. Deployment-only static console files are outside this assembly.

For each documented operation apply the [exporter's](../../../scripts/export_openapi.py) success selection to the response object. Of 235 results, 107 return a generic object type and 45 return unknown. Another 47 use typed maps or arrays of maps, 32 have specific types, two serve binary data and two have empty 204 responses. Inspect the producer for execution paths absent from the schema. The status column records the original declaration, including the inaccurate success for the legacy GET export. Real representations include two extra 202 paths. A missing image description is JSON with null values. A pending thumbnail has an empty body.

Handlers are relative to `aureus/web`. The consumer column gives one representative entry point at the review parent, relative to `frontend/aureus-console/src`, or `frontend/maibot-learning/src` for `legacy/`. Paths beginning with `tests/` identify a repository test client or its owning integration suite. A handler can have additional clients. A route appearing in a generated type alone does not establish a UI caller.

- R126 joins the two media branches of the same URL. R127 types a single live snapshot and shares its renderer.
- R128 projection and result indicate a JSON read or command with a dictionary or opaque response declaration. Follow the producer for fixed keys, conditional fields and genuinely variable dictionaries. R128 mapping indicates that a value type alone leaves the field names unspecified.
- R128 receipt represents an empty JSON object. Preserve the graph access revision header. R128 snapshot and detail preserves the read model's 202 response. R128 rejection is the obsolete GET path that always rejects with 409. POST with an accepted preview produces the bundle.
- R128 media, package and transfer use image bytes, attachment JSON and file or line streams respectively. Preserve their existing decoders. Typed, binary and empty identify controls to compare after regeneration.

## R128 comparison

At edbd92472 the last column gives final statuses and generated types, abbreviating component references to their schema names. Earlier columns retain the R124 inventory with three additional fixed rejections identified by replay. Recompute by matching method and path and applying _successful_response to each operation in the regenerated document. LF-normalized SHA-256 for OpenAPI and TypeScript respectively are 5b179350b36a7e926fabf337c7e5013ddeb50b619d3cd086f3fbeb82bcfb7034 and 85cc1785fcb882cc243ad03235c7304a3aea9e1c56f456c93461248abf5a5b8c.

Of 235 operations, 219 return structured JSON only, eight return bytes only, one serves bytes or JSON, one serves bytes or an empty pending response, two return 204 and four always reject. A 304 uses a cached representation. The type never denotes no successful response. Graph and cluster write acknowledgments use an empty object. The [review](../round11.md#r128--joint-review-at-edbd92472) records the individual suites and checks.

| Remaining open field | Owner and evidence |
|---|---|
| Background data, timeline metadata, reply channel and Inbox platform fields | Registered builders, event producers and legacy channel data vary. See test_background_status, test_timeline_api, test_overview_vital_signs and test_inbox_api. |
| Runtime schemas, field values and receipts, model extra_params, named organs and capability maps | Registry, provider JSON and configured identifiers determine keys and values. See test_config_api, test_models_api, test_prompt_api and test_web_pseudo_cli_api. |
| Package and resource counts, profile originals, optional vector statistics | Category and historical source fields vary. Registrars may supply independent statistics. See test_memory_transfer_api, test_unified_resources and test_resource_api. |
| Learning chat and format counts, theme icons and motion presets | The conversation set, file types and theme determine keys. Values retain their declared types. See test_learning_workbench_wire, test_learning_workbench_api and the console theme-pack tests. |

## Operations

| Method and path | Declared 2xx | Actual representation | Generated response | Handler | Consumer or test | Review | R128 outcome |
|---|---|---|---|---|---|---|---|
| `GET /api/background/read-models/{name}` | `200` | `JSON or 202 JSON` | `unknown` | `background_api.read_model` | `tests/web/test_background_status.py` | `R128 snapshot and detail` | `200/202 (ReadModelResponse) \| (ReadModelPending)` |
| `GET /api/background/status` | `200` | `JSON` | `unknown` | `background_api.background_status` | `tests/web/test_background_status.py` | `R128 projection` | `200 BackgroundStatusResponse` |
| `GET /api/chat/typing` | `200` | `JSON` | `unknown` | `chat_api.chat_typing` | `routes/chat/use-chat-typing.ts` | `R128 projection` | `200 TypingResponse` |
| `GET /api/config` | `200` | `JSON` | `components["schemas"]["RuntimeConfigResponse"]` | `config_api.view_config` | `routes/config/config-data.ts` | `typed` | `200 RuntimeConfigResponse` |
| `PUT /api/config` | `200` | `JSON` | `components["schemas"]["RuntimeEditResponse"]` | `config_api.edit_config` | `routes/config/config-data.ts` | `typed` | `200 RuntimeEditResponse` |
| `POST /api/config/restore-default` | `200` | `JSON` | `components["schemas"]["RuntimeRestoreResponse"]` | `config_api.restore_runtime_default` | `routes/config/settings.tsx` | `typed` | `200 RuntimeRestoreResponse` |
| `POST /api/config/restore-defaults` | `200` | `JSON` | `components["schemas"]["RuntimeRestoreAllResponse"]` | `config_api.restore_runtime_defaults` | `routes/config/settings.tsx` | `typed` | `200 RuntimeRestoreAllResponse` |
| `POST /api/config/restore-defaults/preview` | `200` | `JSON` | `components["schemas"]["RuntimeResetPreview"]` | `config_api.preview_runtime_defaults` | `routes/config/reset-preview.tsx` | `typed` | `200 RuntimeResetPreview` |
| `GET /api/config/timezones` | `200` | `JSON` | `Array<string>` | `config_api.timezones` | `routes/config/time-zone-control.tsx` | `typed` | `200 Array<string>` |
| `POST /api/crash/ack` | `200` | `JSON` | `Record<string, boolean>` | `session_api.acknowledge_crash` | `lib/auth.ts` | `R128 mapping` | `200 OkResponse` |
| `GET /api/history` | `200` | `JSON` | `Array<Record<string, unknown>>` | `chat_api.history` | `routes/chat/chat-history.ts` | `R128 mapping` | `200 Array<ChatHistoryMessage>` |
| `GET /api/inbox/conversations` | `200` | `JSON` | `components["schemas"]["InboxCatalogResponse"]` | `inbox_api.list_conversations` | `routes/inbox/inbox-data.ts` | `typed` | `200 InboxCatalogResponse` |
| `GET /api/inbox/conversations/avatar` | `200` | `image` | `unknown` | `inbox_api.read_conversation_avatar` | `routes/inbox/inbox-media.tsx` | `R128 media` | `200/304 Blob` |
| `GET /api/inbox/history-cleanup` | `200` | `JSON` | `unknown` | `inbox_retention_api.read_preview` | `routes/inbox/inbox-retention.tsx` | `R128 projection` | `200 InboxCleanupPreviewResponse` |
| `POST /api/inbox/history-cleanup` | `200` | `JSON` | `unknown` | `inbox_retention_api.confirm` | `routes/inbox/inbox-retention.tsx` | `R128 result` | `200 InboxCleanupResponse` |
| `GET /api/inbox/messages` | `200` | `JSON` | `components["schemas"]["InboxThreadResponse"]` | `inbox_api.list_messages` | `routes/inbox/inbox-data.ts` | `typed` | `200 InboxThreadResponse` |
| `GET /api/inbox/messages/{identifier}/avatar` | `200` | `image` | `unknown` | `inbox_api.read_avatar` | `tests/web/test_inbox_api.py` | `R128 media` | `200 Blob` |
| `GET /api/inbox/messages/{identifier}/images/{position}` | `200` | `image or description JSON` | `unknown` | `inbox_api.read_image` | `routes/inbox/inbox-media.tsx` | `R126` | `200 (InboxImageDescriptionResponse) \| (Blob)` |
| `GET /api/inbox/operations` | `200` | `JSON` | `Record<string, (boolean) \| (string)>` | `inbox_operations.operation_status` | `tests/web/test_inbox_operations.py` | `R128 mapping` | `200 InboxOperationStatus` |
| `POST /api/inbox/operations/file` | `200` | `JSON` | `Record<string, string>` | `inbox_operations.upload_file` | `tests/web/test_inbox_operations.py` | `R128 mapping` | `200 InboxFileResponse` |
| `POST /api/inbox/operations/poke` | `200` | `JSON` | `Record<string, boolean>` | `inbox_operations.send_poke` | `tests/web/test_inbox_operations.py` | `R128 mapping` | `200 InboxPokeResponse` |
| `POST /api/inbox/operations/text` | `200` | `JSON` | `Record<string, string>` | `inbox_operations.send_text` | `tests/web/test_inbox_operations.py` | `R128 mapping` | `200 InboxTextResponse` |
| `GET /api/inbox/typing` | `200` | `JSON` | `unknown` | `inbox_api.inbox_typing` | `routes/inbox/inbox-activity.tsx` | `R128 projection` | `200 TypingResponse` |
| `GET /api/inbox/uncategorized` | `200` | `JSON` | `Record<string, unknown>` | `inbox_api.list_uncategorized` | `routes/inbox/inbox-data.ts` | `R128 projection` | `200 InboxArchivePage` |
| `GET /api/keys` | `200` | `JSON` | `Record<string, unknown>` | `config_api.view_keys` | `routes/keys/keys-data.ts` | `R128 projection` | `200 KeysResponse` |
| `POST /api/keys` | `200` | `JSON` | `Record<string, unknown>` | `config_api.create_key` | `routes/keys/keys-data.ts` | `R128 result` | `200 KeyCreatedResponse` |
| `PUT /api/keys` | `200` | `JSON` | `Record<string, boolean>` | `config_api.edit_key` | `tests/web/test_keys_api.py` | `R128 mapping` | `200 KeyChangeResponse` |
| `POST /api/keys/remove` | `200` | `JSON` | `Record<string, boolean>` | `config_api.remove_key` | `routes/keys/keys-data.ts` | `R128 mapping` | `200 KeyChangeResponse` |
| `POST /api/keys/rename` | `200` | `JSON` | `Record<string, boolean>` | `config_api.rename_key` | `routes/keys/keys-data.ts` | `R128 mapping` | `200 KeyChangeResponse` |
| `POST /api/keys/update` | `200` | `JSON` | `Record<string, boolean>` | `config_api.update_key` | `routes/keys/keys-data.ts` | `R128 mapping` | `200 KeyChangeResponse` |
| `GET /api/live-round` | `200` | `JSON` | `Record<string, unknown>` | `timeline_api.live_round` | `routes/overview.tsx, routes/inbox/inbox-activity.tsx` | `R127` | `200 LiveRoundResponse` |
| `POST /api/login` | `200` | `JSON` | `components["schemas"]["LoginResponse"]` | `session_api.login` | `lib/auth.ts` | `typed` | `200 LoginResponse` |
| `POST /api/logout` | `200` | `JSON` | `components["schemas"]["OkResponse"]` | `session_api.logout` | `lib/auth.ts` | `typed` | `200 OkResponse` |
| `GET /api/marketplace` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.list_marketplace` | `plugins/marketplace-api.ts` | `R128 projection` | `200 MarketplaceResponse` |
| `POST /api/marketplace/{plugin_id}/install` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.install_marketplace_plugin` | `plugins/marketplace-api.ts` | `R128 result` | `200 MarketplaceInstallResult` |
| `POST /api/marketplace/{plugin_id}/uninstall` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.uninstall_marketplace_plugin` | `plugins/marketplace-api.ts` | `R128 result` | `200 MarketplaceUninstallResponse` |
| `GET /api/memes/catalog` | `200` | `JSON` | `components["schemas"]["CatalogStatus"]` | `meme_wiki_api.catalog_status` | `routes/plugins/meme-catalog.tsx` | `typed` | `200 CatalogStatus` |
| `PUT /api/memes/catalog` | `200` | `JSON` | `components["schemas"]["CatalogStatus"]` | `meme_wiki_api.configure_catalog` | `routes/plugins/meme-catalog.tsx` | `typed` | `200 CatalogStatus` |
| `POST /api/memes/catalog/update` | `200` | `JSON` | `components["schemas"]["CatalogStatus"]` | `meme_wiki_api.update_catalog` | `routes/plugins/meme-catalog.tsx` | `typed` | `200 CatalogStatus` |
| `POST /api/memes/import` | `200` | `JSON` | `Record<string, number>` | `meme_wiki_api.import_memes` | `routes/memory/transfer-data.ts` | `R128 mapping` | `200 MemeImportResponse` |
| `GET /api/memos` | `200` | `JSON` | `components["schemas"]["MemoListResponse"]` | `memo_api.list_memos` | `tests/web/test_memo_api.py` | `typed` | `200 MemoListResponse` |
| `POST /api/memos` | `201` | `JSON` | `components["schemas"]["MemoSummary"]` | `memo_api.create_memo` | `routes/monitor/monitor-data.ts` | `typed` | `201 MemoSummary` |
| `DELETE /api/memos/{memo_id}` | `204` | `empty` | `void` | `memo_api.delete_memo` | `routes/monitor/monitor-data.ts` | `empty` | `204 void` |
| `PATCH /api/memos/{memo_id}` | `200` | `JSON` | `components["schemas"]["MemoSummary"]` | `memo_api.update_memo` | `routes/monitor/monitor-data.ts` | `typed` | `200 MemoSummary` |
| `GET /api/models` | `200` | `JSON` | `Record<string, unknown>` | `config_api.view_models` | `routes/models/models-data.ts` | `R128 projection` | `200 ModelsResponse` |
| `PUT /api/models` | `200` | `JSON` | `Record<string, unknown>` | `config_api.edit_models` | `routes/models/models-data.ts` | `R128 result` | `200 ModelsEditResponse` |
| `POST /api/models/catalog` | `200` | `JSON` | `Record<string, Array<string>>` | `config_api.catalog` | `routes/models/model-editor.tsx` | `R128 mapping` | `200 ProviderCatalogResponse` |
| `POST /api/models/provider-test` | `200` | `JSON` | `Record<string, number>` | `config_api.test_provider` | `routes/models/probes.tsx` | `R128 mapping` | `200 ProviderProbeResponse` |
| `POST /api/models/test` | `200` | `JSON` | `Record<string, unknown>` | `config_api.test_model` | `routes/models/probes.tsx` | `R128 result` | `200 ModelProbeResponse` |
| `GET /api/monitor/issues` | `200` | `JSON` | `components["schemas"]["MonitorIssuesResponse"]` | `monitor_api.issues` | `routes/monitor/monitor-data.ts` | `typed` | `200 MonitorIssuesResponse` |
| `GET /api/monitor/pseudo-cli` | `200` | `JSON` | `components["schemas"]["PseudoCliSnapshotResponse"]` | `timeline_api.pseudo_cli` | `routes/monitor/monitor-data.ts` | `typed` | `200 PseudoCliSnapshotResponse` |
| `GET /api/monitor/pseudo-cli/images/{image_ref}` | `200` | `image/*` | `Blob` | `timeline_api.pseudo_cli_image` | `routes/monitor/monitor-data.ts` | `binary` | `200 Blob` |
| `POST /api/open-config-folder` | `200` | `JSON` | `Record<string, boolean>` | `session_api.open_config_folder` | `routes/config/settings.tsx` | `R128 mapping` | `200 OkResponse` |
| `GET /api/organs/{organ}/index-progress` | `200` | `JSON` | `components["schemas"]["IndexProgressResponse"]` | `server.read_index_progress` | `routes/organs/organ-data.ts` | `typed` | `200 IndexProgressResponse` |
| `GET /api/organs/{organ}/planner-tools` | `200` | `JSON` | `components["schemas"]["PlannerToolsResponse"]` | `config_api.view_planner_tools` | `routes/organs/organ-data.ts` | `typed` | `200 PlannerToolsResponse` |
| `GET /api/organs/{organ}/prompt-preview` | `200` | `JSON` | `components["schemas"]["PromptPreviewResponse"]` | `prompt_api.preview_prompt` | `routes/prompts/prompt-data.ts` | `typed` | `200 PromptPreviewResponse` |
| `GET /api/overview` | `200` | `JSON` | `components["schemas"]["OverviewResponse"]` | `timeline_api.overview` | `routes/overview.tsx, routes/monitor/monitor-data.ts` | `typed` | `200 OverviewResponse` |
| `POST /api/password` | `200` | `JSON` | `components["schemas"]["OkResponse"]` | `session_api.change_password` | `lib/auth.ts` | `typed` | `200 OkResponse` |
| `GET /api/people/overview` | `200` | `JSON` | `Record<string, unknown>` | `people_api.overview` | `routes/people/people-data.ts` | `R128 projection` | `200 PeopleOverviewResponse` |
| `POST /api/people/robots` | `200` | `JSON` | `Record<string, unknown>` | `people_api.robot_add` | `routes/people/people-data.ts` | `R128 result` | `200 PersonMarkResponse` |
| `GET /api/people/{person_id}` | `200` | `JSON` | `Record<string, unknown>` | `people_api.detail` | `routes/people/people-data.ts` | `R128 projection` | `200 PersonDetailResponse` |
| `DELETE /api/people/{person_id}/links` | `200` | `JSON` | `Record<string, unknown>` | `people_api.remove_link` | `routes/people/people-data.ts` | `R128 result` | `200 PersonLinkResponse` |
| `POST /api/people/{person_id}/links` | `200` | `JSON` | `Record<string, unknown>` | `people_api.add_link` | `routes/people/people-data.ts` | `R128 result` | `200 PersonLinkResponse` |
| `POST /api/people/{person_id}/profile-refresh/{version_id}/{action}` | `200` | `JSON` | `Record<string, boolean>` | `people_api.review_profile_refresh` | `routes/people/people-data.ts` | `R128 mapping` | `200 PersonChange` |
| `POST /api/people/{person_id}/robot` | `200` | `JSON` | `Record<string, unknown>` | `people_api.robot_change` | `routes/people/people-data.ts` | `R128 result` | `200 PersonMarkResponse` |
| `POST /api/people/{person_id}/special` | `200` | `JSON` | `Record<string, unknown>` | `people_api.set_special` | `routes/people/people-data.ts` | `R128 result` | `200 PersonMarkResponse` |
| `POST /api/people/{person_id}/threads` | `200` | `JSON` | `Record<string, number>` | `people_api.add_thread` | `tests/web/test_people_api.py` | `R128 mapping` | `200 PersonThreadResponse` |
| `DELETE /api/people/{person_id}/threads/{thread_id}` | `200` | `JSON` | `Record<string, boolean>` | `people_api.close_thread` | `tests/web/test_people_api.py` | `R128 mapping` | `200 PersonChange` |
| `GET /api/plugins` | `200` | `JSON` | `Record<string, Array<Record<string, unknown>>>` | `plugin_ui.list_plugins` | `plugins/plugin-api.ts` | `R128 mapping` | `200 PluginListResponse` |
| `POST /api/plugins/{plugin_id}/activate` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.activate_plugin` | `plugins/plugin-api.ts` | `R128 result` | `200 PluginActivationResponse` |
| `POST /api/plugins/{plugin_id}/confirm` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.confirm_plugin` | `plugins/plugin-api.ts` | `R128 result` | `200 PluginStateResponse` |
| `POST /api/plugins/{plugin_id}/enabled` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.set_plugin_enabled` | `plugins/plugin-api.ts` | `R128 result` | `200 PluginStateResponse` |
| `POST /api/power/{action}` | `200` | `JSON` | `Record<string, boolean>` | `session_api.power` | `tests/web/test_live_console_events.py` | `R128 mapping` | `200 PowerResponse` |
| `GET /api/prompts` | `200` | `JSON` | `Record<string, unknown>` | `prompt_api.list_prompts` | `routes/prompts/prompt-data.ts` | `R128 projection` | `200 PromptCatalogResponse` |
| `DELETE /api/prompts/{key}` | `200` | `JSON` | `Record<string, unknown>` | `prompt_api.reset_prompt` | `routes/prompts/prompt-data.ts` | `R128 result` | `200 PromptTemplateResponse` |
| `PUT /api/prompts/{key}` | `200` | `JSON` | `Record<string, unknown>` | `prompt_api.save_prompt` | `routes/prompts/prompt-data.ts` | `R128 result` | `200 PromptTemplateResponse` |
| `DELETE /api/qq-link` | `200` | `JSON` | `Record<string, boolean>` | `session_api.revoke_link` | `routes/config/settings.tsx` | `R128 mapping` | `200 OkResponse` |
| `POST /api/qq-link` | `200` | `JSON` | `Record<string, (string) \| (number)>` | `session_api.issue_link` | `routes/config/settings.tsx` | `R128 mapping` | `200 QQLinkPreview` |
| `POST /api/qq-link/confirm` | `200` | `JSON` | `Record<string, string>` | `session_api.confirm_link` | `routes/config/settings.tsx` | `R128 mapping` | `200 QQLinkConfirmation` |
| `GET /api/qq/status` | `200` | `JSON` | `Record<string, (boolean) \| (string) \| (null)>` | `session_api.read_qq_status` | `routes/config/settings.tsx` | `R128 mapping` | `200 (QQStatus) \| (QQUnavailable)` |
| `GET /api/qzone/status` | `200` | `JSON` | `Record<string, unknown>` | `session_api.read_qzone_status` | `routes/inbox/qzone-status.tsx` | `R128 projection` | `200 (QzoneStatus) \| (QzoneUnavailable)` |
| `POST /api/resources/emoji` | `200` | `JSON` | `Record<string, (string) \| (boolean)>` | `resource_api.upload_emoji` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 EmojiUploadResponse` |
| `PATCH /api/resources/emoji/batch` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.batch_emoji` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 OkResponse` |
| `POST /api/resources/emoji/integrity-preview` | `200` | `JSON` | `components["schemas"]["EmojiIntegrityPreview"]` | `resource_api.preview_emoji_integrity` | `routes/memory/corpus-data.ts` | `typed` | `200 EmojiIntegrityPreview` |
| `POST /api/resources/emoji/materials/export` | `200` | `JSON download` | `unknown` | `emoji_package_api.export_package` | `routes/learning/emoji/emoji-api.ts` | `R128 package` | `200 EmojiMaterialPackage` |
| `POST /api/resources/emoji/materials/import` | `200` | `JSON` | `Record<string, unknown>` | `emoji_package_api.import_package` | `routes/memory/corpus-data.ts` | `R128 result` | `200 EmojiMaterialReport` |
| `POST /api/resources/emoji/replacement/confirm` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.confirm_emoji_replacement` | `routes/learning/emoji/emoji-api.ts` | `R128 mapping` | `200 OkResponse` |
| `GET /api/resources/emoji/replacement/{incoming}` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.preview_emoji_replacement` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` | `200 EmojiReplacementOptionsResponse` |
| `POST /api/resources/emoji/replacement/{incoming}/suggest` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.propose_emoji_replacement` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 EmojiSuggestionResponse` |
| `GET /api/resources/emoji/thumbnail-cache` | `200` | `JSON` | `Record<string, (boolean) \| (number)>` | `resource_api.emoji_thumbnail_cache` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 EmojiThumbnailCacheResponse` |
| `PATCH /api/resources/emoji/{digest}` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.update_emoji` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 OkResponse` |
| `PATCH /api/resources/emoji/{digest}/review` | `200` | `JSON` | `components["schemas"]["EmojiReviewResult"]` | `resource_api.review_emoji` | `tests/web/test_resource_api.py` | `typed` | `200 EmojiReviewResult` |
| `GET /api/resources/images` | `200` | `JSON` | `Record<string, unknown>` | `picture_api.browse_images` | `routes/memory/picture-data.ts` | `R128 projection` | `200 (IndexedImagesResponse) \| (SimilarImagesResponse)` |
| `GET /api/resources/learning` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.browse_learning` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` | `200 LearningCatalogResponse` |
| `PATCH /api/resources/learning` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.update_learning` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 OkResponse` |
| `POST /api/resources/learning` | `201` | `JSON` | `Record<string, string>` | `resource_api.add_learning` | `tests/web/test_resource_api.py` | `R128 mapping` | `201 LearningCreateResponse` |
| `PATCH /api/resources/learning/batch` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.batch_learning` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 OkResponse` |
| `GET /api/resources/learning/clusters` | `200` | `JSON` | `unknown` | `expression_cluster_api.read_clusters` | `tests/web/test_expression_cluster_api.py` | `R128 projection` | `200 ExpressionClusters` |
| `GET /api/resources/learning/clusters/detail` | `200` | `JSON` | `unknown` | `expression_cluster_api.read_detail` | `tests/web/test_expression_cluster_api.py` | `R128 projection` | `200 ExpressionClusterDetail` |
| `GET /api/resources/learning/clusters/grants` | `200` | `JSON` | `unknown` | `expression_cluster_api.selection` | `tests/web/test_expression_cluster_api.py` | `R128 projection` | `200 (ClusterGrantDisabled) \| (ClusterGrantSelection)` |
| `PUT /api/resources/learning/clusters/grants` | `200` | `empty JSON object` | `unknown` | `expression_cluster_api.update` | `tests/web/test_expression_cluster_api.py` | `R128 receipt` | `200 ClusterGrantAcknowledgement` |
| `PATCH /api/resources/learning/jargon/classification` | `200` | `JSON` | `Record<string, (number) \| (components["schemas"]["JargonStatus"])>` | `resource_api.classify_jargons` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 JargonClassificationResponse` |
| `GET /api/resources/learning/origins` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.list_learning_origins` | `tests/web/test_resource_api.py` | `R128 projection` | `200 LearningConversationsResponse` |
| `GET /api/resources/learning/package/{kind}` | `200` | `JSON download` | `unknown` | `language_package_api.export_package` | `routes/memory/corpus-data.ts` | `R128 package` | `200 (ExpressionPackage) \| (JargonPackage)` |
| `POST /api/resources/learning/package/{kind}` | `200` | `JSON` | `Record<string, (string) \| (number) \| (null)>` | `language_package_api.preview_or_import` | `routes/memory/corpus-data.ts` | `R128 mapping` | `200 (LanguagePackagePreview) \| (LanguagePackageReceipt)` |
| `GET /api/resources/learning/quality` | `200` | `JSON` | `unknown` | `expression_quality_api.browse` | `routes/learning/expression/expression-api.ts` | `R128 projection` | `200 ExpressionQualityPage` |
| `POST /api/resources/learning/quality/{identifier}` | `200` | `JSON` | `unknown` | `expression_quality_api.maintain` | `routes/learning/expression/expression-api.ts` | `R128 result` | `200 (ExpressionRescuePreview) \| (ExpressionQualityReceipt)` |
| `GET /api/resources/learning/scope` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.list_learning_scope_targets` | `tests/web/test_resource_api.py` | `R128 projection` | `200 LearningConversationsResponse` |
| `POST /api/resources/learning/scope` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.update_learning_scope` | `tests/web/test_resource_api.py` | `R128 result` | `200 LearningScopeResponse` |
| `GET /api/resources/learning/vector-spaces` | `200` | `JSON` | `unknown` | `expression_vector_api.list_spaces` | `tests/web/test_expression_vector_api.py` | `R128 projection` | `200 ExpressionVectorSpaces` |
| `POST /api/resources/learning/vector-spaces/backfill` | `202` | `JSON` | `unknown` | `expression_vector_api.start` | `tests/web/test_expression_vector_api.py` | `R128 result` | `202 ExpressionBackfillStarted` |
| `DELETE /api/resources/learning/vector-spaces/backfill/{job}` | `200` | `JSON` | `unknown` | `expression_vector_api.cancel` | `tests/web/test_expression_vector_api.py` | `R128 result` | `200 ExpressionBackfillState` |
| `GET /api/resources/media` | `200` | `JSON` | `Record<string, unknown>` | `media_resource_api.browse_media` | `tests/web/test_unified_resources.py` | `R128 projection` | `200 MediaCatalogResponse` |
| `GET /api/resources/media/{digest}` | `200` | `image` | `unknown` | `media_resource_api.read_media` | `routes/memory/picture-data.ts` | `R128 media` | `200 Blob` |
| `GET /api/resources/memory` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.browse_memory` | `routes/memory/text-data.ts` | `R128 projection` | `200 MemoryCatalogResponse` |
| `PATCH /api/resources/memory` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.update_memory` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 OkResponse` |
| `PATCH /api/resources/memory/batch` | `200` | `JSON` | `Record<string, number>` | `resource_api.update_memory_batch` | `routes/memory/text-data.ts` | `R128 mapping` | `200 MemoryChangeCount` |
| `GET /api/resources/memory/bundles` | `200` | `JSON` | `unknown` | `memory_transfer_api.installations` | `routes/memory/transfer-data.ts` | `R128 projection` | `200 BundleListResponse` |
| `POST /api/resources/memory/bundles` | `200` | `JSON` | `unknown` | `memory_transfer_api.install` | `routes/memory/transfer-data.ts` | `R128 result` | `200 BundleInstallResponse` |
| `GET /api/resources/memory/bundles/export` | `200` | `409 only` | `unknown` | `memory_transfer_api.legacy_export` | `tests/web/test_memory_transfer_api.py` | `R128 rejection` | `409 never` |
| `POST /api/resources/memory/bundles/export` | `200` | `ZIP stream` | `unknown` | `memory_transfer_api.generate_export` | `routes/memory/transfer-data.ts` | `R128 transfer` | `200 Blob` |
| `POST /api/resources/memory/bundles/export-preview` | `200` | `JSON` | `unknown` | `memory_transfer_api.preview_export` | `routes/memory/transfer-data.ts` | `R128 result` | `200 BundleExportPreviewResponse` |
| `POST /api/resources/memory/bundles/preview` | `200` | `JSON` | `unknown` | `memory_transfer_api.preview` | `routes/memory/transfer-data.ts` | `R128 result` | `200 BundlePreviewResponse` |
| `GET /api/resources/memory/bundles/sources` | `200` | `JSON` | `unknown` | `memory_transfer_api.export_sources` | `routes/memory/transfer-data.ts` | `R128 projection` | `200 BundleSourcesResponse` |
| `GET /api/resources/memory/bundles/{installation_id}/download` | `200` | `ZIP stream` | `unknown` | `memory_transfer_api.download` | `routes/memory/transfer-data.ts` | `R128 transfer` | `200 Blob` |
| `POST /api/resources/memory/bundles/{installation_id}/{action}` | `200` | `JSON` | `Record<string, boolean>` | `memory_transfer_api.set_installed` | `routes/memory/transfer-data.ts` | `R128 mapping` | `200 BundleStateResponse` |
| `GET /api/resources/memory/corrections` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.corrections` | `routes/memory/audit-data.ts` | `R128 projection` | `200 MemoryCorrectionsResponse` |
| `POST /api/resources/memory/corrections/{operation_id}/rollback` | `200` | `JSON` | `Record<string, boolean>` | `memory_lifecycle_api.rollback` | `routes/memory/audit-data.ts` | `R128 mapping` | `200 MemoryRollbackResponse` |
| `GET /api/resources/memory/curation-reports` | `200` | `JSON` | `Record<string, unknown>` | `curation_report_api.reports` | `routes/memory/audit-data.ts` | `R128 projection` | `200 CurationReportsResponse` |
| `GET /api/resources/memory/facts/detail` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.browse_summary_fact` | `routes/memory/text-data.ts` | `R128 projection` | `200 HistoricalResource` |
| `GET /api/resources/memory/flow` | `200` | `JSON` | `Record<string, unknown>` | `memory_transfer_api.memory_flow` | `routes/memory/audit-data.ts` | `R128 projection` | `200 MemoryFlowResponse` |
| `GET /api/resources/memory/graph` | `200` | `JSON` | `unknown` | `memory_graph_api.read_graph` | `routes/memory/graph-data.ts` | `R128 projection` | `200 GraphPageResponse` |
| `GET /api/resources/memory/graph/access` | `200` | `{} with revision header` | `unknown` | `memory_graph_api.graph_access` | `routes/memory/graph-data.ts` | `R128 receipt` | `200 GraphAcknowledgement` |
| `GET /api/resources/memory/graph/detail` | `200` | `JSON` | `unknown` | `memory_graph_api.read_detail` | `routes/memory/graph-data.ts` | `R128 projection` | `200 GraphItem` |
| `GET /api/resources/memory/graph/grants` | `200` | `JSON` | `unknown` | `memory_graph_api.list_grants` | `routes/memory/graph-data.ts` | `R128 projection` | `200 GraphGrantsResponse` |
| `PUT /api/resources/memory/graph/grants/{batch_id}` | `200` | `empty JSON object` | `unknown` | `memory_graph_api.set_grants` | `routes/memory/graph-data.ts` | `R128 receipt` | `200 GraphAcknowledgement` |
| `GET /api/resources/memory/inspection` | `200` | `JSON` | `unknown` | `memory_inspection_api.read_inspection` | `tests/web/test_memory_inspection_api.py` | `R128 projection` | `200 MemoryInspectionResponse` |
| `GET /api/resources/memory/maintenance/history` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.history` | `routes/memory/text-data.ts` | `R128 projection` | `200 MemoryHistoryResponse` |
| `POST /api/resources/memory/maintenance/preview` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.preview` | `routes/memory/text-data.ts` | `R128 result` | `200 MemoryPreviewResponse` |
| `POST /api/resources/memory/maintenance/{plan}/{operation}` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.change` | `routes/memory/text-data.ts` | `R128 result` | `200 MemoryPlanResponse` |
| `GET /api/resources/memory/operations` | `200` | `JSON` | `unknown` | `memory_inspection_api.read_operations` | `routes/memory/audit-data.ts` | `R128 projection` | `200 MemoryOperationsResponse` |
| `POST /api/resources/memory/permanent-removal` | `200` | `JSON` | `Record<string, number>` | `memory_removal_api.permanently_remove_memory` | `routes/memory/text-data.ts` | `R128 mapping` | `200 MemoryChangeCount` |
| `POST /api/resources/memory/recall-tuning/apply` | `200` | `JSON` | `Record<string, unknown>` | `recall_tuning_api.apply_candidate` | `routes/memory/recall-tuning-data.ts` | `R128 result` | `200 RecallApplyResponse` |
| `POST /api/resources/memory/recall-tuning/compare` | `200` | `JSON` | `Record<string, unknown>` | `recall_tuning_api.compare_candidates` | `routes/memory/recall-tuning-data.ts` | `R128 result` | `200 RecallCompareResponse` |
| `GET /api/resources/memory/recall-tuning/samples` | `200` | `JSON` | `Record<string, unknown>` | `recall_tuning_api.browse_samples` | `routes/memory/recall-tuning-data.ts` | `R128 projection` | `200 RecallSamplesResponse` |
| `GET /api/resources/memory/transfer` | `200` | `NDJSON stream` | `unknown` | `memory_transfer_api.export_memory` | `routes/memory/transfer-data.ts` | `R128 transfer` | `200 Blob` |
| `POST /api/resources/memory/transfer` | `200` | `JSON` | `Record<string, number>` | `memory_transfer_api.import_memory` | `routes/memory/transfer-data.ts` | `R128 mapping` | `200 ArchiveImportResponse` |
| `POST /api/resources/memory/transfer/preview` | `200` | `JSON` | `unknown` | `memory_transfer_api.preview_memory` | `routes/memory/transfer-data.ts` | `R128 result` | `200 ArchivePreviewResponse` |
| `GET /api/resources/pictures` | `200` | `JSON` | `Record<string, unknown>` | `picture_api.list_pictures` | `routes/memory/picture-data.ts` | `R128 projection` | `200 PicturesResponse` |
| `GET /api/resources/profiles` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.browse_profiles` | `routes/memory/profile-data.ts` | `R128 projection` | `200 ProfileCatalogResponse` |
| `GET /api/resources/profiles/maintenance` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.details` | `routes/memory/profile-data.ts` | `R128 projection` | `200 ProfileMaintenanceResponse` |
| `POST /api/resources/profiles/maintenance/preview` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.preview` | `routes/memory/profile-data.ts` | `R128 result` | `200 ProfilePreviewResponse` |
| `POST /api/resources/profiles/maintenance/{plan}/{operation}` | `200` | `JSON` | `Record<string, boolean>` | `memory_lifecycle_api.change` | `routes/memory/profile-data.ts` | `R128 mapping` | `200 OkResponse` |
| `GET /api/resources/profiles/{profile_id}/aliases` | `200` | `JSON` | `Record<string, (Array<string>) \| (null)>` | `resource_api.get_profile_aliases` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 ProfileAliasesResponse` |
| `PATCH /api/resources/profiles/{profile_id}/aliases` | `200` | `JSON` | `Record<string, (Array<string>) \| (null)>` | `resource_api.set_profile_aliases` | `tests/web/test_resource_api.py` | `R128 mapping` | `200 ProfileAliasesResponse` |
| `POST /api/restart` | `200` | `JSON` | `Record<string, string>` | `session_api.restart` | `lib/console-actions.ts` | `R128 mapping` | `200 RestartResponse` |
| `PUT /api/sessions/{scope_key}/moderation` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.grant_moderation` | `routes/inbox/session-settings.tsx` | `R128 result` | `200 SessionSettingsResponse` |
| `POST /api/sessions/{scope_key}/notes` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.add` | `routes/inbox/session-settings.tsx` | `R128 result` | `200 SessionNoteReceipt` |
| `POST /api/sessions/{scope_key}/notes/rollback` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.rollback` | `routes/inbox/session-settings.tsx` | `R128 result` | `200 SessionNoteReceipt` |
| `DELETE /api/sessions/{scope_key}/notes/{note_id}` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.remove` | `routes/inbox/session-settings.tsx` | `R128 result` | `200 SessionNoteReceipt` |
| `PUT /api/sessions/{scope_key}/notes/{note_id}` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.update` | `routes/inbox/session-settings.tsx` | `R128 result` | `200 SessionNoteReceipt` |
| `GET /api/sessions/{scope_key}/settings` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.read` | `routes/inbox/session-settings.tsx` | `R128 projection` | `200 SessionSettingsResponse` |
| `PATCH /api/sessions/{scope_key}/settings` | `200` | `JSON` | `components["schemas"]["SessionLearningBody"]` | `session_settings_api.update_learning` | `routes/learning/api.ts` | `typed` | `200 SessionLearningBody` |
| `PUT /api/sessions/{scope_key}/settings` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.save` | `routes/inbox/session-settings.tsx` | `R128 result` | `200 SessionSettingsResponse` |
| `GET /api/settings` | `200` | `JSON` | `Record<string, unknown>` | `settings_api.view` | `routes/persona/persona-data.ts` | `R128 projection` | `200 IdentitySettingsResponse` |
| `PUT /api/settings` | `200` | `JSON` | `Record<string, unknown>` | `settings_api.edit` | `routes/persona/persona-data.ts` | `R128 result` | `200 IdentityChanges` |
| `POST /api/settings/locks/restore-default` | `200` | `JSON` | `Record<string, boolean>` | `settings_api.restore_lock` | `tests/web/test_settings_api.py` | `R128 mapping` | `200 RestoredLock` |
| `POST /api/settings/rollback` | `200` | `JSON` | `Record<string, unknown>` | `settings_api.roll_back` | `tests/web/test_settings_api.py` | `R128 result` | `200 IdentityChanges` |
| `POST /api/shutdown` | `200` | `JSON` | `components["schemas"]["OkResponse"]` | `session_api.shutdown` | `lib/auth.ts` | `typed` | `200 OkResponse` |
| `GET /api/status` | `200` | `JSON` | `components["schemas"]["SessionStatusResponse"]` | `session_api.status` | `lib/auth.ts` | `typed` | `200 SessionStatusResponse` |
| `POST /api/terminal/open` | `200` | `JSON` | `Record<string, boolean>` | `session_api.show_terminal` | `lib/console-actions.ts` | `R128 mapping` | `200 OkResponse` |
| `GET /api/theme-packs` | `200` | `JSON` | `components["schemas"]["ThemePackCatalogResponse"]` | `theme_pack_api.list_packs` | `lib/theme-pack.ts` | `typed` | `200 ThemePackCatalogResponse` |
| `GET /api/theme-packs/active` | `200` | `JSON` | `components["schemas"]["ActiveThemePackResponse"]` | `theme_pack_api.read_active` | `lib/theme-pack.ts` | `typed` | `200 ActiveThemePackResponse` |
| `PUT /api/theme-packs/active` | `200` | `JSON` | `components["schemas"]["ActiveThemePackResponse"]` | `theme_pack_api.activate` | `lib/theme-pack.ts` | `typed` | `200 ActiveThemePackResponse` |
| `POST /api/theme-packs/import` | `200` | `JSON` | `components["schemas"]["ThemePackMetadata"]` | `theme_pack_api.import_pack` | `lib/theme-pack.ts` | `typed` | `200 ThemePackMetadata` |
| `GET /api/theme-packs/template.zip` | `200` | `application/zip` | `Blob` | `theme_pack_api.download_template` | `routes/config/AppearancePanel.tsx` | `binary` | `200 Blob` |
| `DELETE /api/theme-packs/{pack_id}` | `204` | `empty` | `void` | `theme_pack_api.delete_pack` | `lib/theme-pack.ts` | `empty` | `204 void` |
| `GET /api/timeline` | `200` | `JSON` | `Record<string, unknown>` | `timeline_api.view_timeline` | `routes/timeline-data.ts` | `R128 projection` | `200 (TimelinePage) \| (TimelineOriginal)` |
| `GET /api/timeline/{reply_id}/recall-feedback` | `200` | `JSON` | `Array<Record<string, (string) \| (null)>>` | `recall_feedback_api.read_feedback` | `routes/timeline-item.tsx` | `R128 mapping` | `200 Array<RecallFeedbackItem>` |
| `PATCH /api/timeline/{reply_id}/recall-feedback` | `200` | `JSON` | `Record<string, (components["schemas"]["Rating"]) \| (null)>` | `recall_feedback_api.write_feedback` | `routes/timeline-item.tsx` | `R128 mapping` | `200 RecallRatingResponse` |
| `POST /api/webui/emoji/batch/delete` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.batch_delete_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 WorkbenchEmojiDeletion` |
| `POST /api/webui/emoji/batch/upload` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.batch_upload_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 WorkbenchEmojiBatchUpload` |
| `GET /api/webui/emoji/list` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.emojis` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` | `200 WorkbenchPage_WorkbenchEmoji_` |
| `GET /api/webui/emoji/stats/summary` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.emoji_stats` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` | `200 WorkbenchData_WorkbenchEmojiStatistics_` |
| `GET /api/webui/emoji/stats/vector-coverage` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.emoji_vector_coverage` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` | `200 WorkbenchData_WorkbenchEmojiVectors_` |
| `POST /api/webui/emoji/thumbnail-cache/cleanup` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.thumbnail_cache_cleanup` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 ThumbnailCleanup` |
| `DELETE /api/webui/emoji/thumbnail-cache/clear` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.thumbnail_cache_clear` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 ThumbnailCleanup` |
| `POST /api/webui/emoji/thumbnail-cache/preheat` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.thumbnail_cache_preheat` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 ThumbnailPreheat` |
| `GET /api/webui/emoji/thumbnail-cache/stats` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.thumbnail_cache_stats` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` | `200 ThumbnailCacheStatistics` |
| `POST /api/webui/emoji/upload` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.upload_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 WorkbenchEmojiUpload` |
| `DELETE /api/webui/emoji/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.delete_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 WorkbenchEmojiDeletion` |
| `GET /api/webui/emoji/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` | `200 WorkbenchData_WorkbenchEmoji_` |
| `PATCH /api/webui/emoji/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.update_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 WorkbenchUpdate_WorkbenchEmoji_` |
| `POST /api/webui/emoji/{identifier}/ban` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.ban_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 WorkbenchUpdate_WorkbenchEmoji_` |
| `POST /api/webui/emoji/{identifier}/register` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.register_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 WorkbenchUpdate_WorkbenchEmoji_` |
| `PATCH /api/webui/emoji/{identifier}/review` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.review_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` | `200 WorkbenchEmojiReview` |
| `GET /api/webui/emoji/{identifier}/thumbnail` | `200` | `image or 202 empty` | `unknown` | `learning_workbench_emoji.media` | `routes/learning/emoji/emoji-api.ts` | `R128 media` | `200/202/304 (Blob) \| (void)` |
| `POST /api/webui/expression/` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.create_expression` | `legacy/lib/expression-api.ts` | `R128 result` | `200 WorkbenchUpdate_ExpressionRow_` |
| `POST /api/webui/expression/batch/delete` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.remove` | `legacy/lib/expression-api.ts` | `R128 result` | `200 WorkbenchDeletion` |
| `GET /api/webui/expression/chat-targets` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.chats` | `routes/learning/overview/text-learning-data.ts` | `R128 projection` | `200 WorkbenchChats` |
| `GET /api/webui/expression/chats` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.chats` | `legacy/lib/expression-api.ts` | `R128 projection` | `200 WorkbenchChats` |
| `POST /api/webui/expression/clear` | `200` | `409 only` | `Record<string, unknown>` | `learning_workbench_api.clear` | `legacy/lib/expression-api.ts` | `R128 result` | `409 never` |
| `GET /api/webui/expression/clusters` | `200` | `JSON` | `unknown` | `expression_cluster_api.workbench_list` | `legacy/lib/expression-api.ts` | `R128 projection` | `200 WorkbenchClusterList` |
| `GET /api/webui/expression/clusters/{cluster_id}/members` | `200` | `JSON` | `unknown` | `expression_cluster_api.workbench_members` | `legacy/lib/expression-api.ts` | `R128 projection` | `200 WorkbenchClusterMembers` |
| `POST /api/webui/expression/export` | `200` | `JSON download` | `unknown` | `learning_workbench_api.export` | `routes/learning/expression/expression-api.ts` | `R128 package` | `200 ExpressionExport` |
| `GET /api/webui/expression/groups` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.groups` | `legacy/lib/expression-api.ts` | `R128 projection` | `200 WorkbenchGroups` |
| `POST /api/webui/expression/import` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.import_entries` | `legacy/lib/expression-api.ts` | `R128 result` | `200 WorkbenchImport` |
| `POST /api/webui/expression/legacy-import/import` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.legacy_import` | `legacy/lib/expression-api.ts` | `R128 result` | `200 LegacyExpressionImport` |
| `POST /api/webui/expression/legacy-import/preview` | `200` | `422 only` | `Record<string, unknown>` | `learning_workbench_api.legacy_path_preview` | `legacy/lib/expression-api.ts` | `R128 result` | `422 never` |
| `POST /api/webui/expression/legacy-import/preview-file` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.legacy_preview` | `legacy/lib/expression-api.ts` | `R128 result` | `200 LegacyExpressionPreview` |
| `GET /api/webui/expression/list` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.listing` | `legacy/lib/expression-api.ts` | `R128 projection` | `200 WorkbenchPage_ExpressionRow_` |
| `GET /api/webui/expression/runtime/vectors/spaces` | `200` | `JSON` | `unknown` | `expression_vector_api.workbench_list` | `legacy/lib/expression-api.ts` | `R128 projection` | `200 WorkbenchVectorSpaces` |
| `GET /api/webui/expression/stats/summary` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.stats` | `legacy/lib/expression-api.ts` | `R128 projection` | `200 WorkbenchData_ExpressionStatistics_` |
| `GET /api/webui/expression/vector-build-progress` | `200` | `JSON` | `unknown` | `expression_vector_api.workbench_progress` | `routes/learning/expression/expression-api.ts` | `R128 projection` | `200 WorkbenchVectorProgress` |
| `DELETE /api/webui/expression/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.delete` | `routes/learning/expression/expression-api.ts` | `R128 result` | `200 WorkbenchDeletion` |
| `GET /api/webui/expression/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.detail` | `routes/learning/expression/expression-api.ts` | `R128 projection` | `200 WorkbenchData_ExpressionRow_` |
| `PATCH /api/webui/expression/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.update_expression` | `routes/learning/expression/expression-api.ts` | `R128 result` | `200 WorkbenchUpdate_ExpressionRow_` |
| `POST /api/webui/jargon/` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.create_jargon` | `routes/learning/jargon/jargon-data.ts` | `R128 result` | `200 WorkbenchUpdate_JargonRow_` |
| `POST /api/webui/jargon/batch/delete` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.remove` | `routes/learning/jargon/jargon-data.ts` | `R128 result` | `200 WorkbenchDeletion` |
| `POST /api/webui/jargon/batch/set-jargon` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.classify` | `routes/learning/jargon/jargon-data.ts` | `R128 result` | `200 WorkbenchJargonClassification` |
| `GET /api/webui/jargon/chat-targets` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.chats` | `tests/web/test_learning_workbench_api.py` | `R128 projection` | `200 WorkbenchChats` |
| `GET /api/webui/jargon/chats` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.chats` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` | `200 WorkbenchChats` |
| `POST /api/webui/jargon/clear` | `200` | `409 only` | `Record<string, unknown>` | `learning_workbench_api.clear` | `tests/web/test_learning_workbench_api.py` | `R128 result` | `409 never` |
| `POST /api/webui/jargon/export` | `200` | `JSON download` | `unknown` | `learning_workbench_api.export` | `routes/learning/jargon/jargon-data.ts` | `R128 package` | `200 JargonExport` |
| `GET /api/webui/jargon/groups` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.groups` | `legacy/lib/jargon-api.ts` | `R128 projection` | `200 WorkbenchGroups` |
| `POST /api/webui/jargon/import` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.import_entries` | `routes/learning/jargon/jargon-data.ts` | `R128 result` | `200 WorkbenchImport` |
| `GET /api/webui/jargon/list` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.listing` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` | `200 WorkbenchPage_JargonRow_` |
| `GET /api/webui/jargon/stats/summary` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.stats` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` | `200 WorkbenchData_JargonStatistics_` |
| `DELETE /api/webui/jargon/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.delete` | `routes/learning/jargon/jargon-data.ts` | `R128 result` | `200 WorkbenchDeletion` |
| `GET /api/webui/jargon/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.detail` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` | `200 WorkbenchData_JargonRow_` |
| `PATCH /api/webui/jargon/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.update_jargon` | `routes/learning/jargon/jargon-data.ts` | `R128 result` | `200 WorkbenchUpdate_JargonRow_` |
| `POST /api/webui/learning/text/extract` | `200` | `JSON` | `Record<string, unknown>` | `text_learning.extract` | `routes/learning/overview/text-learning-data.ts` | `R128 result` | `200 LearningTextCandidates` |
| `POST /api/webui/learning/text/prepare` | `200` | `JSON` | `Record<string, unknown>` | `text_learning.prepare` | `routes/learning/overview/text-learning-data.ts` | `R128 result` | `200 PreparedLearningText` |
| `POST /api/webui/session/disable-language` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.disable_session_language` | `tests/web/test_learning_workbench_api.py` | `R128 result` | `200 SessionLanguageDisabled` |
| `GET /api/webui/workbench-ids/status` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.workbench_ids_status` | `routes/learning/api.ts` | `R128 projection` | `200 BackfillProgress` |
