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

## Operations

| Method and path | Declared 2xx | Actual representation | Generated response | Handler | Consumer or test | Review |
|---|---|---|---|---|---|---|
| `GET /api/background/read-models/{name}` | `200` | `JSON or 202 JSON` | `unknown` | `background_api.read_model` | `tests/web/test_background_status.py` | `R128 snapshot and detail` |
| `GET /api/background/status` | `200` | `JSON` | `unknown` | `background_api.background_status` | `tests/web/test_background_status.py` | `R128 projection` |
| `GET /api/chat/typing` | `200` | `JSON` | `unknown` | `chat_api.chat_typing` | `routes/chat/use-chat-typing.ts` | `R128 projection` |
| `GET /api/config` | `200` | `JSON` | `components["schemas"]["RuntimeConfigResponse"]` | `config_api.view_config` | `routes/config/config-data.ts` | `typed` |
| `PUT /api/config` | `200` | `JSON` | `components["schemas"]["RuntimeEditResponse"]` | `config_api.edit_config` | `routes/config/config-data.ts` | `typed` |
| `POST /api/config/restore-default` | `200` | `JSON` | `components["schemas"]["RuntimeRestoreResponse"]` | `config_api.restore_runtime_default` | `routes/config/settings.tsx` | `typed` |
| `POST /api/config/restore-defaults` | `200` | `JSON` | `components["schemas"]["RuntimeRestoreAllResponse"]` | `config_api.restore_runtime_defaults` | `routes/config/settings.tsx` | `typed` |
| `POST /api/config/restore-defaults/preview` | `200` | `JSON` | `components["schemas"]["RuntimeResetPreview"]` | `config_api.preview_runtime_defaults` | `routes/config/reset-preview.tsx` | `typed` |
| `GET /api/config/timezones` | `200` | `JSON` | `Array<string>` | `config_api.timezones` | `routes/config/time-zone-control.tsx` | `typed` |
| `POST /api/crash/ack` | `200` | `JSON` | `Record<string, boolean>` | `session_api.acknowledge_crash` | `lib/auth.ts` | `R128 mapping` |
| `GET /api/history` | `200` | `JSON` | `Array<Record<string, unknown>>` | `chat_api.history` | `routes/chat/chat-history.ts` | `R128 mapping` |
| `GET /api/inbox/conversations` | `200` | `JSON` | `components["schemas"]["InboxCatalogResponse"]` | `inbox_api.list_conversations` | `routes/inbox/inbox-data.ts` | `typed` |
| `GET /api/inbox/conversations/avatar` | `200` | `image` | `unknown` | `inbox_api.read_conversation_avatar` | `routes/inbox/inbox-media.tsx` | `R128 media` |
| `GET /api/inbox/history-cleanup` | `200` | `JSON` | `unknown` | `inbox_retention_api.read_preview` | `routes/inbox/inbox-retention.tsx` | `R128 projection` |
| `POST /api/inbox/history-cleanup` | `200` | `JSON` | `unknown` | `inbox_retention_api.confirm` | `routes/inbox/inbox-retention.tsx` | `R128 result` |
| `GET /api/inbox/messages` | `200` | `JSON` | `components["schemas"]["InboxThreadResponse"]` | `inbox_api.list_messages` | `routes/inbox/inbox-data.ts` | `typed` |
| `GET /api/inbox/messages/{identifier}/avatar` | `200` | `image` | `unknown` | `inbox_api.read_avatar` | `tests/web/test_inbox_api.py` | `R128 media` |
| `GET /api/inbox/messages/{identifier}/images/{position}` | `200` | `image or description JSON` | `unknown` | `inbox_api.read_image` | `routes/inbox/inbox-media.tsx` | `R126` |
| `GET /api/inbox/operations` | `200` | `JSON` | `Record<string, (boolean) \| (string)>` | `inbox_operations.operation_status` | `tests/web/test_inbox_operations.py` | `R128 mapping` |
| `POST /api/inbox/operations/file` | `200` | `JSON` | `Record<string, string>` | `inbox_operations.upload_file` | `tests/web/test_inbox_operations.py` | `R128 mapping` |
| `POST /api/inbox/operations/poke` | `200` | `JSON` | `Record<string, boolean>` | `inbox_operations.send_poke` | `tests/web/test_inbox_operations.py` | `R128 mapping` |
| `POST /api/inbox/operations/text` | `200` | `JSON` | `Record<string, string>` | `inbox_operations.send_text` | `tests/web/test_inbox_operations.py` | `R128 mapping` |
| `GET /api/inbox/typing` | `200` | `JSON` | `unknown` | `inbox_api.inbox_typing` | `routes/inbox/inbox-activity.tsx` | `R128 projection` |
| `GET /api/inbox/uncategorized` | `200` | `JSON` | `Record<string, unknown>` | `inbox_api.list_uncategorized` | `routes/inbox/inbox-data.ts` | `R128 projection` |
| `GET /api/keys` | `200` | `JSON` | `Record<string, unknown>` | `config_api.view_keys` | `routes/keys/keys-data.ts` | `R128 projection` |
| `POST /api/keys` | `200` | `JSON` | `Record<string, unknown>` | `config_api.create_key` | `routes/keys/keys-data.ts` | `R128 result` |
| `PUT /api/keys` | `200` | `JSON` | `Record<string, boolean>` | `config_api.edit_key` | `tests/web/test_keys_api.py` | `R128 mapping` |
| `POST /api/keys/remove` | `200` | `JSON` | `Record<string, boolean>` | `config_api.remove_key` | `routes/keys/keys-data.ts` | `R128 mapping` |
| `POST /api/keys/rename` | `200` | `JSON` | `Record<string, boolean>` | `config_api.rename_key` | `routes/keys/keys-data.ts` | `R128 mapping` |
| `POST /api/keys/update` | `200` | `JSON` | `Record<string, boolean>` | `config_api.update_key` | `routes/keys/keys-data.ts` | `R128 mapping` |
| `GET /api/live-round` | `200` | `JSON` | `Record<string, unknown>` | `timeline_api.live_round` | `routes/overview.tsx, routes/inbox/inbox-activity.tsx` | `R127` |
| `POST /api/login` | `200` | `JSON` | `components["schemas"]["LoginResponse"]` | `session_api.login` | `lib/auth.ts` | `typed` |
| `POST /api/logout` | `200` | `JSON` | `components["schemas"]["OkResponse"]` | `session_api.logout` | `lib/auth.ts` | `typed` |
| `GET /api/marketplace` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.list_marketplace` | `plugins/marketplace-api.ts` | `R128 projection` |
| `POST /api/marketplace/{plugin_id}/install` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.install_marketplace_plugin` | `plugins/marketplace-api.ts` | `R128 result` |
| `POST /api/marketplace/{plugin_id}/uninstall` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.uninstall_marketplace_plugin` | `plugins/marketplace-api.ts` | `R128 result` |
| `GET /api/memes/catalog` | `200` | `JSON` | `components["schemas"]["CatalogStatus"]` | `meme_wiki_api.catalog_status` | `routes/plugins/meme-catalog.tsx` | `typed` |
| `PUT /api/memes/catalog` | `200` | `JSON` | `components["schemas"]["CatalogStatus"]` | `meme_wiki_api.configure_catalog` | `routes/plugins/meme-catalog.tsx` | `typed` |
| `POST /api/memes/catalog/update` | `200` | `JSON` | `components["schemas"]["CatalogStatus"]` | `meme_wiki_api.update_catalog` | `routes/plugins/meme-catalog.tsx` | `typed` |
| `POST /api/memes/import` | `200` | `JSON` | `Record<string, number>` | `meme_wiki_api.import_memes` | `routes/memory/transfer-data.ts` | `R128 mapping` |
| `GET /api/memos` | `200` | `JSON` | `components["schemas"]["MemoListResponse"]` | `memo_api.list_memos` | `tests/web/test_memo_api.py` | `typed` |
| `POST /api/memos` | `201` | `JSON` | `components["schemas"]["MemoSummary"]` | `memo_api.create_memo` | `routes/monitor/monitor-data.ts` | `typed` |
| `DELETE /api/memos/{memo_id}` | `204` | `empty` | `void` | `memo_api.delete_memo` | `routes/monitor/monitor-data.ts` | `empty` |
| `PATCH /api/memos/{memo_id}` | `200` | `JSON` | `components["schemas"]["MemoSummary"]` | `memo_api.update_memo` | `routes/monitor/monitor-data.ts` | `typed` |
| `GET /api/models` | `200` | `JSON` | `Record<string, unknown>` | `config_api.view_models` | `routes/models/models-data.ts` | `R128 projection` |
| `PUT /api/models` | `200` | `JSON` | `Record<string, unknown>` | `config_api.edit_models` | `routes/models/models-data.ts` | `R128 result` |
| `POST /api/models/catalog` | `200` | `JSON` | `Record<string, Array<string>>` | `config_api.catalog` | `routes/models/model-editor.tsx` | `R128 mapping` |
| `POST /api/models/provider-test` | `200` | `JSON` | `Record<string, number>` | `config_api.test_provider` | `routes/models/probes.tsx` | `R128 mapping` |
| `POST /api/models/test` | `200` | `JSON` | `Record<string, unknown>` | `config_api.test_model` | `routes/models/probes.tsx` | `R128 result` |
| `GET /api/monitor/issues` | `200` | `JSON` | `components["schemas"]["MonitorIssuesResponse"]` | `monitor_api.issues` | `routes/monitor/monitor-data.ts` | `typed` |
| `GET /api/monitor/pseudo-cli` | `200` | `JSON` | `components["schemas"]["PseudoCliSnapshotResponse"]` | `timeline_api.pseudo_cli` | `routes/monitor/monitor-data.ts` | `typed` |
| `GET /api/monitor/pseudo-cli/images/{image_ref}` | `200` | `image/*` | `Blob` | `timeline_api.pseudo_cli_image` | `routes/monitor/monitor-data.ts` | `binary` |
| `POST /api/open-config-folder` | `200` | `JSON` | `Record<string, boolean>` | `session_api.open_config_folder` | `routes/config/settings.tsx` | `R128 mapping` |
| `GET /api/organs/{organ}/index-progress` | `200` | `JSON` | `components["schemas"]["IndexProgressResponse"]` | `server.read_index_progress` | `routes/organs/organ-data.ts` | `typed` |
| `GET /api/organs/{organ}/planner-tools` | `200` | `JSON` | `components["schemas"]["PlannerToolsResponse"]` | `config_api.view_planner_tools` | `routes/organs/organ-data.ts` | `typed` |
| `GET /api/organs/{organ}/prompt-preview` | `200` | `JSON` | `components["schemas"]["PromptPreviewResponse"]` | `prompt_api.preview_prompt` | `routes/prompts/prompt-data.ts` | `typed` |
| `GET /api/overview` | `200` | `JSON` | `components["schemas"]["OverviewResponse"]` | `timeline_api.overview` | `routes/overview.tsx, routes/monitor/monitor-data.ts` | `typed` |
| `POST /api/password` | `200` | `JSON` | `components["schemas"]["OkResponse"]` | `session_api.change_password` | `lib/auth.ts` | `typed` |
| `GET /api/people/overview` | `200` | `JSON` | `Record<string, unknown>` | `people_api.overview` | `routes/people/people-data.ts` | `R128 projection` |
| `POST /api/people/robots` | `200` | `JSON` | `Record<string, unknown>` | `people_api.robot_add` | `routes/people/people-data.ts` | `R128 result` |
| `GET /api/people/{person_id}` | `200` | `JSON` | `Record<string, unknown>` | `people_api.detail` | `routes/people/people-data.ts` | `R128 projection` |
| `DELETE /api/people/{person_id}/links` | `200` | `JSON` | `Record<string, unknown>` | `people_api.remove_link` | `routes/people/people-data.ts` | `R128 result` |
| `POST /api/people/{person_id}/links` | `200` | `JSON` | `Record<string, unknown>` | `people_api.add_link` | `routes/people/people-data.ts` | `R128 result` |
| `POST /api/people/{person_id}/profile-refresh/{version_id}/{action}` | `200` | `JSON` | `Record<string, boolean>` | `people_api.review_profile_refresh` | `routes/people/people-data.ts` | `R128 mapping` |
| `POST /api/people/{person_id}/robot` | `200` | `JSON` | `Record<string, unknown>` | `people_api.robot_change` | `routes/people/people-data.ts` | `R128 result` |
| `POST /api/people/{person_id}/special` | `200` | `JSON` | `Record<string, unknown>` | `people_api.set_special` | `routes/people/people-data.ts` | `R128 result` |
| `POST /api/people/{person_id}/threads` | `200` | `JSON` | `Record<string, number>` | `people_api.add_thread` | `tests/web/test_people_api.py` | `R128 mapping` |
| `DELETE /api/people/{person_id}/threads/{thread_id}` | `200` | `JSON` | `Record<string, boolean>` | `people_api.close_thread` | `tests/web/test_people_api.py` | `R128 mapping` |
| `GET /api/plugins` | `200` | `JSON` | `Record<string, Array<Record<string, unknown>>>` | `plugin_ui.list_plugins` | `plugins/plugin-api.ts` | `R128 mapping` |
| `POST /api/plugins/{plugin_id}/activate` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.activate_plugin` | `plugins/plugin-api.ts` | `R128 result` |
| `POST /api/plugins/{plugin_id}/confirm` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.confirm_plugin` | `plugins/plugin-api.ts` | `R128 result` |
| `POST /api/plugins/{plugin_id}/enabled` | `200` | `JSON` | `Record<string, unknown>` | `plugin_ui.set_plugin_enabled` | `plugins/plugin-api.ts` | `R128 result` |
| `POST /api/power/{action}` | `200` | `JSON` | `Record<string, boolean>` | `session_api.power` | `tests/web/test_live_console_events.py` | `R128 mapping` |
| `GET /api/prompts` | `200` | `JSON` | `Record<string, unknown>` | `prompt_api.list_prompts` | `routes/prompts/prompt-data.ts` | `R128 projection` |
| `DELETE /api/prompts/{key}` | `200` | `JSON` | `Record<string, unknown>` | `prompt_api.reset_prompt` | `routes/prompts/prompt-data.ts` | `R128 result` |
| `PUT /api/prompts/{key}` | `200` | `JSON` | `Record<string, unknown>` | `prompt_api.save_prompt` | `routes/prompts/prompt-data.ts` | `R128 result` |
| `DELETE /api/qq-link` | `200` | `JSON` | `Record<string, boolean>` | `session_api.revoke_link` | `routes/config/settings.tsx` | `R128 mapping` |
| `POST /api/qq-link` | `200` | `JSON` | `Record<string, (string) \| (number)>` | `session_api.issue_link` | `routes/config/settings.tsx` | `R128 mapping` |
| `POST /api/qq-link/confirm` | `200` | `JSON` | `Record<string, string>` | `session_api.confirm_link` | `routes/config/settings.tsx` | `R128 mapping` |
| `GET /api/qq/status` | `200` | `JSON` | `Record<string, (boolean) \| (string) \| (null)>` | `session_api.read_qq_status` | `routes/config/settings.tsx` | `R128 mapping` |
| `GET /api/qzone/status` | `200` | `JSON` | `Record<string, unknown>` | `session_api.read_qzone_status` | `routes/inbox/qzone-status.tsx` | `R128 projection` |
| `POST /api/resources/emoji` | `200` | `JSON` | `Record<string, (string) \| (boolean)>` | `resource_api.upload_emoji` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `PATCH /api/resources/emoji/batch` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.batch_emoji` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `POST /api/resources/emoji/integrity-preview` | `200` | `JSON` | `components["schemas"]["EmojiIntegrityPreview"]` | `resource_api.preview_emoji_integrity` | `routes/memory/corpus-data.ts` | `typed` |
| `POST /api/resources/emoji/materials/export` | `200` | `JSON download` | `unknown` | `emoji_package_api.export_package` | `routes/learning/emoji/emoji-api.ts` | `R128 package` |
| `POST /api/resources/emoji/materials/import` | `200` | `JSON` | `Record<string, unknown>` | `emoji_package_api.import_package` | `routes/memory/corpus-data.ts` | `R128 result` |
| `POST /api/resources/emoji/replacement/confirm` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.confirm_emoji_replacement` | `routes/learning/emoji/emoji-api.ts` | `R128 mapping` |
| `GET /api/resources/emoji/replacement/{incoming}` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.preview_emoji_replacement` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` |
| `POST /api/resources/emoji/replacement/{incoming}/suggest` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.propose_emoji_replacement` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `GET /api/resources/emoji/thumbnail-cache` | `200` | `JSON` | `Record<string, (boolean) \| (number)>` | `resource_api.emoji_thumbnail_cache` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `PATCH /api/resources/emoji/{digest}` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.update_emoji` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `PATCH /api/resources/emoji/{digest}/review` | `200` | `JSON` | `components["schemas"]["EmojiReviewResult"]` | `resource_api.review_emoji` | `tests/web/test_resource_api.py` | `typed` |
| `GET /api/resources/images` | `200` | `JSON` | `Record<string, unknown>` | `picture_api.browse_images` | `routes/memory/picture-data.ts` | `R128 projection` |
| `GET /api/resources/learning` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.browse_learning` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` |
| `PATCH /api/resources/learning` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.update_learning` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `POST /api/resources/learning` | `201` | `JSON` | `Record<string, string>` | `resource_api.add_learning` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `PATCH /api/resources/learning/batch` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.batch_learning` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `GET /api/resources/learning/clusters` | `200` | `JSON` | `unknown` | `expression_cluster_api.read_clusters` | `tests/web/test_expression_cluster_api.py` | `R128 projection` |
| `GET /api/resources/learning/clusters/detail` | `200` | `JSON` | `unknown` | `expression_cluster_api.read_detail` | `tests/web/test_expression_cluster_api.py` | `R128 projection` |
| `GET /api/resources/learning/clusters/grants` | `200` | `JSON` | `unknown` | `expression_cluster_api.selection` | `tests/web/test_expression_cluster_api.py` | `R128 projection` |
| `PUT /api/resources/learning/clusters/grants` | `200` | `empty JSON object` | `unknown` | `expression_cluster_api.update` | `tests/web/test_expression_cluster_api.py` | `R128 receipt` |
| `PATCH /api/resources/learning/jargon/classification` | `200` | `JSON` | `Record<string, (number) \| (components["schemas"]["JargonStatus"])>` | `resource_api.classify_jargons` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `GET /api/resources/learning/origins` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.list_learning_origins` | `tests/web/test_resource_api.py` | `R128 projection` |
| `GET /api/resources/learning/package/{kind}` | `200` | `JSON download` | `unknown` | `language_package_api.export_package` | `routes/memory/corpus-data.ts` | `R128 package` |
| `POST /api/resources/learning/package/{kind}` | `200` | `JSON` | `Record<string, (string) \| (number) \| (null)>` | `language_package_api.preview_or_import` | `routes/memory/corpus-data.ts` | `R128 mapping` |
| `GET /api/resources/learning/quality` | `200` | `JSON` | `unknown` | `expression_quality_api.browse` | `routes/learning/expression/expression-api.ts` | `R128 projection` |
| `POST /api/resources/learning/quality/{identifier}` | `200` | `JSON` | `unknown` | `expression_quality_api.maintain` | `routes/learning/expression/expression-api.ts` | `R128 result` |
| `GET /api/resources/learning/scope` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.list_learning_scope_targets` | `tests/web/test_resource_api.py` | `R128 projection` |
| `POST /api/resources/learning/scope` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.update_learning_scope` | `tests/web/test_resource_api.py` | `R128 result` |
| `GET /api/resources/learning/vector-spaces` | `200` | `JSON` | `unknown` | `expression_vector_api.list_spaces` | `tests/web/test_expression_vector_api.py` | `R128 projection` |
| `POST /api/resources/learning/vector-spaces/backfill` | `202` | `JSON` | `unknown` | `expression_vector_api.start` | `tests/web/test_expression_vector_api.py` | `R128 result` |
| `DELETE /api/resources/learning/vector-spaces/backfill/{job}` | `200` | `JSON` | `unknown` | `expression_vector_api.cancel` | `tests/web/test_expression_vector_api.py` | `R128 result` |
| `GET /api/resources/media` | `200` | `JSON` | `Record<string, unknown>` | `media_resource_api.browse_media` | `tests/web/test_unified_resources.py` | `R128 projection` |
| `GET /api/resources/media/{digest}` | `200` | `image` | `unknown` | `media_resource_api.read_media` | `routes/memory/picture-data.ts` | `R128 media` |
| `GET /api/resources/memory` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.browse_memory` | `routes/memory/text-data.ts` | `R128 projection` |
| `PATCH /api/resources/memory` | `200` | `JSON` | `Record<string, boolean>` | `resource_api.update_memory` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `PATCH /api/resources/memory/batch` | `200` | `JSON` | `Record<string, number>` | `resource_api.update_memory_batch` | `routes/memory/text-data.ts` | `R128 mapping` |
| `GET /api/resources/memory/bundles` | `200` | `JSON` | `unknown` | `memory_transfer_api.installations` | `routes/memory/transfer-data.ts` | `R128 projection` |
| `POST /api/resources/memory/bundles` | `200` | `JSON` | `unknown` | `memory_transfer_api.install` | `routes/memory/transfer-data.ts` | `R128 result` |
| `GET /api/resources/memory/bundles/export` | `200` | `409 only` | `unknown` | `memory_transfer_api.legacy_export` | `tests/web/test_memory_transfer_api.py` | `R128 rejection` |
| `POST /api/resources/memory/bundles/export` | `200` | `ZIP stream` | `unknown` | `memory_transfer_api.generate_export` | `routes/memory/transfer-data.ts` | `R128 transfer` |
| `POST /api/resources/memory/bundles/export-preview` | `200` | `JSON` | `unknown` | `memory_transfer_api.preview_export` | `routes/memory/transfer-data.ts` | `R128 result` |
| `POST /api/resources/memory/bundles/preview` | `200` | `JSON` | `unknown` | `memory_transfer_api.preview` | `routes/memory/transfer-data.ts` | `R128 result` |
| `GET /api/resources/memory/bundles/sources` | `200` | `JSON` | `unknown` | `memory_transfer_api.export_sources` | `routes/memory/transfer-data.ts` | `R128 projection` |
| `GET /api/resources/memory/bundles/{installation_id}/download` | `200` | `ZIP stream` | `unknown` | `memory_transfer_api.download` | `routes/memory/transfer-data.ts` | `R128 transfer` |
| `POST /api/resources/memory/bundles/{installation_id}/{action}` | `200` | `JSON` | `Record<string, boolean>` | `memory_transfer_api.set_installed` | `routes/memory/transfer-data.ts` | `R128 mapping` |
| `GET /api/resources/memory/corrections` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.corrections` | `routes/memory/audit-data.ts` | `R128 projection` |
| `POST /api/resources/memory/corrections/{operation_id}/rollback` | `200` | `JSON` | `Record<string, boolean>` | `memory_lifecycle_api.rollback` | `routes/memory/audit-data.ts` | `R128 mapping` |
| `GET /api/resources/memory/curation-reports` | `200` | `JSON` | `Record<string, unknown>` | `curation_report_api.reports` | `routes/memory/audit-data.ts` | `R128 projection` |
| `GET /api/resources/memory/facts/detail` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.browse_summary_fact` | `routes/memory/text-data.ts` | `R128 projection` |
| `GET /api/resources/memory/flow` | `200` | `JSON` | `Record<string, unknown>` | `memory_transfer_api.memory_flow` | `routes/memory/audit-data.ts` | `R128 projection` |
| `GET /api/resources/memory/graph` | `200` | `JSON` | `unknown` | `memory_graph_api.read_graph` | `routes/memory/graph-data.ts` | `R128 projection` |
| `GET /api/resources/memory/graph/access` | `200` | `{} with revision header` | `unknown` | `memory_graph_api.graph_access` | `routes/memory/graph-data.ts` | `R128 receipt` |
| `GET /api/resources/memory/graph/detail` | `200` | `JSON` | `unknown` | `memory_graph_api.read_detail` | `routes/memory/graph-data.ts` | `R128 projection` |
| `GET /api/resources/memory/graph/grants` | `200` | `JSON` | `unknown` | `memory_graph_api.list_grants` | `routes/memory/graph-data.ts` | `R128 projection` |
| `PUT /api/resources/memory/graph/grants/{batch_id}` | `200` | `empty JSON object` | `unknown` | `memory_graph_api.set_grants` | `routes/memory/graph-data.ts` | `R128 receipt` |
| `GET /api/resources/memory/inspection` | `200` | `JSON` | `unknown` | `memory_inspection_api.read_inspection` | `tests/web/test_memory_inspection_api.py` | `R128 projection` |
| `GET /api/resources/memory/maintenance/history` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.history` | `routes/memory/text-data.ts` | `R128 projection` |
| `POST /api/resources/memory/maintenance/preview` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.preview` | `routes/memory/text-data.ts` | `R128 result` |
| `POST /api/resources/memory/maintenance/{plan}/{operation}` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.change` | `routes/memory/text-data.ts` | `R128 result` |
| `GET /api/resources/memory/operations` | `200` | `JSON` | `unknown` | `memory_inspection_api.read_operations` | `routes/memory/audit-data.ts` | `R128 projection` |
| `POST /api/resources/memory/permanent-removal` | `200` | `JSON` | `Record<string, number>` | `memory_removal_api.permanently_remove_memory` | `routes/memory/text-data.ts` | `R128 mapping` |
| `POST /api/resources/memory/recall-tuning/apply` | `200` | `JSON` | `Record<string, unknown>` | `recall_tuning_api.apply_candidate` | `routes/memory/recall-tuning-data.ts` | `R128 result` |
| `POST /api/resources/memory/recall-tuning/compare` | `200` | `JSON` | `Record<string, unknown>` | `recall_tuning_api.compare_candidates` | `routes/memory/recall-tuning-data.ts` | `R128 result` |
| `GET /api/resources/memory/recall-tuning/samples` | `200` | `JSON` | `Record<string, unknown>` | `recall_tuning_api.browse_samples` | `routes/memory/recall-tuning-data.ts` | `R128 projection` |
| `GET /api/resources/memory/transfer` | `200` | `NDJSON stream` | `unknown` | `memory_transfer_api.export_memory` | `routes/memory/transfer-data.ts` | `R128 transfer` |
| `POST /api/resources/memory/transfer` | `200` | `JSON` | `Record<string, number>` | `memory_transfer_api.import_memory` | `routes/memory/transfer-data.ts` | `R128 mapping` |
| `POST /api/resources/memory/transfer/preview` | `200` | `JSON` | `unknown` | `memory_transfer_api.preview_memory` | `routes/memory/transfer-data.ts` | `R128 result` |
| `GET /api/resources/pictures` | `200` | `JSON` | `Record<string, unknown>` | `picture_api.list_pictures` | `routes/memory/picture-data.ts` | `R128 projection` |
| `GET /api/resources/profiles` | `200` | `JSON` | `Record<string, unknown>` | `resource_api.browse_profiles` | `routes/memory/profile-data.ts` | `R128 projection` |
| `GET /api/resources/profiles/maintenance` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.details` | `routes/memory/profile-data.ts` | `R128 projection` |
| `POST /api/resources/profiles/maintenance/preview` | `200` | `JSON` | `Record<string, unknown>` | `memory_lifecycle_api.preview` | `routes/memory/profile-data.ts` | `R128 result` |
| `POST /api/resources/profiles/maintenance/{plan}/{operation}` | `200` | `JSON` | `Record<string, boolean>` | `memory_lifecycle_api.change` | `routes/memory/profile-data.ts` | `R128 mapping` |
| `GET /api/resources/profiles/{profile_id}/aliases` | `200` | `JSON` | `Record<string, (Array<string>) \| (null)>` | `resource_api.get_profile_aliases` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `PATCH /api/resources/profiles/{profile_id}/aliases` | `200` | `JSON` | `Record<string, (Array<string>) \| (null)>` | `resource_api.set_profile_aliases` | `tests/web/test_resource_api.py` | `R128 mapping` |
| `POST /api/restart` | `200` | `JSON` | `Record<string, string>` | `session_api.restart` | `lib/console-actions.ts` | `R128 mapping` |
| `PUT /api/sessions/{scope_key}/moderation` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.grant_moderation` | `routes/inbox/session-settings.tsx` | `R128 result` |
| `POST /api/sessions/{scope_key}/notes` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.add` | `routes/inbox/session-settings.tsx` | `R128 result` |
| `POST /api/sessions/{scope_key}/notes/rollback` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.rollback` | `routes/inbox/session-settings.tsx` | `R128 result` |
| `DELETE /api/sessions/{scope_key}/notes/{note_id}` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.remove` | `routes/inbox/session-settings.tsx` | `R128 result` |
| `PUT /api/sessions/{scope_key}/notes/{note_id}` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.update` | `routes/inbox/session-settings.tsx` | `R128 result` |
| `GET /api/sessions/{scope_key}/settings` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.read` | `routes/inbox/session-settings.tsx` | `R128 projection` |
| `PATCH /api/sessions/{scope_key}/settings` | `200` | `JSON` | `components["schemas"]["SessionLearningBody"]` | `session_settings_api.update_learning` | `routes/learning/api.ts` | `typed` |
| `PUT /api/sessions/{scope_key}/settings` | `200` | `JSON` | `Record<string, unknown>` | `session_settings_api.save` | `routes/inbox/session-settings.tsx` | `R128 result` |
| `GET /api/settings` | `200` | `JSON` | `Record<string, unknown>` | `settings_api.view` | `routes/persona/persona-data.ts` | `R128 projection` |
| `PUT /api/settings` | `200` | `JSON` | `Record<string, unknown>` | `settings_api.edit` | `routes/persona/persona-data.ts` | `R128 result` |
| `POST /api/settings/locks/restore-default` | `200` | `JSON` | `Record<string, boolean>` | `settings_api.restore_lock` | `tests/web/test_settings_api.py` | `R128 mapping` |
| `POST /api/settings/rollback` | `200` | `JSON` | `Record<string, unknown>` | `settings_api.roll_back` | `tests/web/test_settings_api.py` | `R128 result` |
| `POST /api/shutdown` | `200` | `JSON` | `components["schemas"]["OkResponse"]` | `session_api.shutdown` | `lib/auth.ts` | `typed` |
| `GET /api/status` | `200` | `JSON` | `components["schemas"]["SessionStatusResponse"]` | `session_api.status` | `lib/auth.ts` | `typed` |
| `POST /api/terminal/open` | `200` | `JSON` | `Record<string, boolean>` | `session_api.show_terminal` | `lib/console-actions.ts` | `R128 mapping` |
| `GET /api/theme-packs` | `200` | `JSON` | `components["schemas"]["ThemePackCatalogResponse"]` | `theme_pack_api.list_packs` | `lib/theme-pack.ts` | `typed` |
| `GET /api/theme-packs/active` | `200` | `JSON` | `components["schemas"]["ActiveThemePackResponse"]` | `theme_pack_api.read_active` | `lib/theme-pack.ts` | `typed` |
| `PUT /api/theme-packs/active` | `200` | `JSON` | `components["schemas"]["ActiveThemePackResponse"]` | `theme_pack_api.activate` | `lib/theme-pack.ts` | `typed` |
| `POST /api/theme-packs/import` | `200` | `JSON` | `components["schemas"]["ThemePackMetadata"]` | `theme_pack_api.import_pack` | `lib/theme-pack.ts` | `typed` |
| `GET /api/theme-packs/template.zip` | `200` | `application/zip` | `Blob` | `theme_pack_api.download_template` | `routes/config/AppearancePanel.tsx` | `binary` |
| `DELETE /api/theme-packs/{pack_id}` | `204` | `empty` | `void` | `theme_pack_api.delete_pack` | `lib/theme-pack.ts` | `empty` |
| `GET /api/timeline` | `200` | `JSON` | `Record<string, unknown>` | `timeline_api.view_timeline` | `routes/timeline-data.ts` | `R128 projection` |
| `GET /api/timeline/{reply_id}/recall-feedback` | `200` | `JSON` | `Array<Record<string, (string) \| (null)>>` | `recall_feedback_api.read_feedback` | `routes/timeline-item.tsx` | `R128 mapping` |
| `PATCH /api/timeline/{reply_id}/recall-feedback` | `200` | `JSON` | `Record<string, (components["schemas"]["Rating"]) \| (null)>` | `recall_feedback_api.write_feedback` | `routes/timeline-item.tsx` | `R128 mapping` |
| `POST /api/webui/emoji/batch/delete` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.batch_delete_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `POST /api/webui/emoji/batch/upload` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.batch_upload_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `GET /api/webui/emoji/list` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.emojis` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` |
| `GET /api/webui/emoji/stats/summary` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.emoji_stats` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` |
| `GET /api/webui/emoji/stats/vector-coverage` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.emoji_vector_coverage` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` |
| `POST /api/webui/emoji/thumbnail-cache/cleanup` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.thumbnail_cache_cleanup` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `DELETE /api/webui/emoji/thumbnail-cache/clear` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.thumbnail_cache_clear` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `POST /api/webui/emoji/thumbnail-cache/preheat` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.thumbnail_cache_preheat` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `GET /api/webui/emoji/thumbnail-cache/stats` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.thumbnail_cache_stats` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` |
| `POST /api/webui/emoji/upload` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.upload_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `DELETE /api/webui/emoji/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.delete_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `GET /api/webui/emoji/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 projection` |
| `PATCH /api/webui/emoji/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.update_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `POST /api/webui/emoji/{identifier}/ban` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.ban_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `POST /api/webui/emoji/{identifier}/register` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_emoji.register_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `PATCH /api/webui/emoji/{identifier}/review` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.review_emoji` | `routes/learning/emoji/emoji-api.ts` | `R128 result` |
| `GET /api/webui/emoji/{identifier}/thumbnail` | `200` | `image or 202 empty` | `unknown` | `learning_workbench_emoji.media` | `routes/learning/emoji/emoji-api.ts` | `R128 media` |
| `POST /api/webui/expression/` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.create_expression` | `legacy/lib/expression-api.ts` | `R128 result` |
| `POST /api/webui/expression/batch/delete` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.remove` | `legacy/lib/expression-api.ts` | `R128 result` |
| `GET /api/webui/expression/chat-targets` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.chats` | `routes/learning/overview/text-learning-data.ts` | `R128 projection` |
| `GET /api/webui/expression/chats` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.chats` | `legacy/lib/expression-api.ts` | `R128 projection` |
| `POST /api/webui/expression/clear` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.clear` | `legacy/lib/expression-api.ts` | `R128 result` |
| `GET /api/webui/expression/clusters` | `200` | `JSON` | `unknown` | `expression_cluster_api.workbench_list` | `legacy/lib/expression-api.ts` | `R128 projection` |
| `GET /api/webui/expression/clusters/{cluster_id}/members` | `200` | `JSON` | `unknown` | `expression_cluster_api.workbench_members` | `legacy/lib/expression-api.ts` | `R128 projection` |
| `POST /api/webui/expression/export` | `200` | `JSON download` | `unknown` | `learning_workbench_api.export` | `routes/learning/expression/expression-api.ts` | `R128 package` |
| `GET /api/webui/expression/groups` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.groups` | `legacy/lib/expression-api.ts` | `R128 projection` |
| `POST /api/webui/expression/import` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.import_entries` | `legacy/lib/expression-api.ts` | `R128 result` |
| `POST /api/webui/expression/legacy-import/import` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.legacy_import` | `legacy/lib/expression-api.ts` | `R128 result` |
| `POST /api/webui/expression/legacy-import/preview` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.legacy_path_preview` | `legacy/lib/expression-api.ts` | `R128 result` |
| `POST /api/webui/expression/legacy-import/preview-file` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.legacy_preview` | `legacy/lib/expression-api.ts` | `R128 result` |
| `GET /api/webui/expression/list` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.listing` | `legacy/lib/expression-api.ts` | `R128 projection` |
| `GET /api/webui/expression/runtime/vectors/spaces` | `200` | `JSON` | `unknown` | `expression_vector_api.workbench_list` | `legacy/lib/expression-api.ts` | `R128 projection` |
| `GET /api/webui/expression/stats/summary` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.stats` | `legacy/lib/expression-api.ts` | `R128 projection` |
| `GET /api/webui/expression/vector-build-progress` | `200` | `JSON` | `unknown` | `expression_vector_api.workbench_progress` | `routes/learning/expression/expression-api.ts` | `R128 projection` |
| `DELETE /api/webui/expression/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.delete` | `routes/learning/expression/expression-api.ts` | `R128 result` |
| `GET /api/webui/expression/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.detail` | `routes/learning/expression/expression-api.ts` | `R128 projection` |
| `PATCH /api/webui/expression/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.update_expression` | `routes/learning/expression/expression-api.ts` | `R128 result` |
| `POST /api/webui/jargon/` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.create_jargon` | `routes/learning/jargon/jargon-data.ts` | `R128 result` |
| `POST /api/webui/jargon/batch/delete` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.remove` | `routes/learning/jargon/jargon-data.ts` | `R128 result` |
| `POST /api/webui/jargon/batch/set-jargon` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.classify` | `routes/learning/jargon/jargon-data.ts` | `R128 result` |
| `GET /api/webui/jargon/chat-targets` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.chats` | `tests/web/test_learning_workbench_api.py` | `R128 projection` |
| `GET /api/webui/jargon/chats` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.chats` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` |
| `POST /api/webui/jargon/clear` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.clear` | `tests/web/test_learning_workbench_api.py` | `R128 result` |
| `POST /api/webui/jargon/export` | `200` | `JSON download` | `unknown` | `learning_workbench_api.export` | `routes/learning/jargon/jargon-data.ts` | `R128 package` |
| `GET /api/webui/jargon/groups` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.groups` | `legacy/lib/jargon-api.ts` | `R128 projection` |
| `POST /api/webui/jargon/import` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.import_entries` | `routes/learning/jargon/jargon-data.ts` | `R128 result` |
| `GET /api/webui/jargon/list` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.listing` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` |
| `GET /api/webui/jargon/stats/summary` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.stats` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` |
| `DELETE /api/webui/jargon/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.delete` | `routes/learning/jargon/jargon-data.ts` | `R128 result` |
| `GET /api/webui/jargon/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.detail` | `routes/learning/jargon/jargon-data.ts` | `R128 projection` |
| `PATCH /api/webui/jargon/{identifier}` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.update_jargon` | `routes/learning/jargon/jargon-data.ts` | `R128 result` |
| `POST /api/webui/learning/text/extract` | `200` | `JSON` | `Record<string, unknown>` | `text_learning.extract` | `routes/learning/overview/text-learning-data.ts` | `R128 result` |
| `POST /api/webui/learning/text/prepare` | `200` | `JSON` | `Record<string, unknown>` | `text_learning.prepare` | `routes/learning/overview/text-learning-data.ts` | `R128 result` |
| `POST /api/webui/session/disable-language` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.disable_session_language` | `tests/web/test_learning_workbench_api.py` | `R128 result` |
| `GET /api/webui/workbench-ids/status` | `200` | `JSON` | `Record<string, unknown>` | `learning_workbench_api.workbench_ids_status` | `routes/learning/api.ts` | `R128 projection` |
