# Production dependencies through R121 / J07

[Round 12](../round12.md) · [State ownership](../../handbook/backend.md#state-ownership-and-imports) · [R119 dependency groups](round10-bindings.md)

## Counting scope

For each revision enumerate `git ls-tree -r --name-only REV -- aureus` and parse tracked `.py` contents with `ast.parse`. Use the first component below `aureus` as the owner, removing the suffix on a top-level file. Walk all nodes, including function bodies. Count each absolute `ImportFrom` whose module starts with `aureus.` and whose owner differs from the caller once, regardless of the number of names. A submodule has another component after the owner. Group by caller and owner, then by module. For the original review scope omit `__main__.py` and nodes below a `TYPE_CHECKING` condition. Keep late imports. For the extended inventory also resolve relative names from the containing package and count each explicit `Import` target.

| Scope | 5fc5b6d6e | a9b572fcd |
|---|---:|---:|
| Production files | 580 | 612 |
| Original scope, statements | 1,411 | 1,453 |
| Original scope, submodule statements / files | 701 / 281 | 726 / 298 |
| All absolute from statements | 1,423 | 1,468 |
| All absolute from submodules / files | 705 / 282 | 731 / 299 |

The 45 additional absolute statements come from Web (+39), Heartbeat (+5) and Core (+1). The 1,468 statements span 402 files, 114 directed pairs and 197 target modules. The submodule subset covers 75 pairs and 177 modules. `cli/monitor_command.py` imports `aureus.monitor` directly, bringing the combined inventory to 1,469 references across 115 pairs and 198 modules. There are zero cross-owner relative imports, underscore-prefixed targets or wildcard imports. Nine `from aureus import __version__` references read package metadata. File-based plugin loading in `plugins/runtime.py` and `plugins/subprocess_entry.py` is a separate extension boundary.

## Integrated update after R132

The table below includes the J07 follow-up from parent `bc615a388`. Four Memory maintenance modules now reach the SQLite gate via one shared `memory.resource_changes` import of `common.sqlite`. Only the Memory → Common row changes, from 44 to 41. The 613-file inventory has 1,450 original-scope statements (723 submodule statements across 296 files), 1,465 absolute from statements (728 submodule statements across 297 files) and the existing CLI direct import. The 1,466 references span 400 files, 115 directed pairs and 198 target modules. The original measurements above remain the R129 baseline.

## Reading the register

The left column consumes the right owner's named exports. `root` counts package entries. Other paths are relative to `aureus.<owner>`, followed by their combined statement count. Support covers the named imports used at this revision by that caller. Check the owner's contract and tests before expanding the set. The owner retains all writes. No private crossing required migration. The assembly label covers Core and CLI composition and command dependencies, `__main__`, and Web's `assemble`, `app_context` and `schema_app`. Flags overlap the path counts.

The 14 type-only references occur in Core's `cognitive_layer`, Heartbeat's `focus_runtime`, `heartbeat_channels`, `inbox_queries`, `initiative_receipts`, `interaction_page` (two), `lobby_motives`, `navigation_lobby`, `reply_preparation`, `reply_receipts` and `thought_slot`, and Hormones' `hormones`. The late call in `heartbeat/inbox_queries.py` imports `ActorType`. Two initializers cross a boundary. Skills consumes `AureusPaths` internally. Organs re-exports `PromptTemplate`, `PromptTemplateError`, `join_prompt` and `prompt_template_keys` from Common. Existing prompt builders including `heartbeat/context_templates.py` and `heartbeat/context.py` consume this compatibility surface. Core exposes the cognitive pair to Heartbeat and the state type to Web views.

| Caller | Owner | Total | Package or supported submodules | Special use |
|---|---|---:|---|---|
| __main__ | cli | 1 | main (1) | assembly 1 |
| actions | common | 1 | root 1 | — |
| agenda | common | 13 | root 5 / clock, limits, sqlite (8) | — |
| attention | common | 8 | root 1 / async_cleanup, config_heartbeat, qq_names, sqlite, token_estimate (7) | — |
| attention | organs | 4 | root 3 / context_window (1) | — |
| attention | people | 2 | directory, robot_marks (2) | — |
| attention | timeline | 13 | root 5 / database, focus_archive, focus_memory, qzone_exclusions (8) | — |
| background | common | 5 | root 3 / sqlite (2) | — |
| body | common | 6 | root 4 / clock, sqlite (2) | — |
| body | organs | 1 | root 1 | — |
| body | safety | 1 | root 1 | — |
| body | timeline | 1 | root 1 | — |
| builtin_plugins | plugins | 1 | sdk (1) | — |
| channels | common | 24 | root 4 / async_cleanup, chat_documents, image_signatures, qq_moderation, qq_names, sqlite, subscriptions, web_identity (20) | — |
| channels | heartbeat | 28 | root 9 / inbox_media_archive, inbox_queries, inbox_store, maintainer_commands, perception, platform_directory (19) | — |
| cli | agenda | 2 | root 2 | assembly 2 |
| cli | attention | 1 | action_memory (1) | assembly 1 |
| cli | channels | 4 | root 3 / onebot (1) | assembly 4 |
| cli | common | 35 | root 17 / async_cleanup, logging_setup, paths, sqlite, time_format, vault (18) | assembly 35 |
| cli | core | 18 | crash_report, migrations, portability, runtime, snapshots (18) | assembly 18 |
| cli | heartbeat | 2 | root 1 / events (1) | assembly 2 |
| cli | host | 5 | app, config, proxy, supervisor (5) | assembly 5 |
| cli | identity | 5 | root 5 | assembly 5 |
| cli | lab | 1 | root 1 | assembly 1 |
| cli | memory | 2 | root 1 / meme_wiki (1) | assembly 2 |
| cli | monitor | 1 | root 1 | assembly 1, direct 1 |
| cli | organs | 3 | api_keys, interface, model_config (3) | assembly 3 |
| cli | safety | 2 | root 2 | assembly 2 |
| cli | skills | 1 | root 1 | assembly 1 |
| cli | timeline | 4 | root 3 / focus_memory (1) | assembly 4 |
| cli | tools | 9 | migrate.maibot, migrate.maibot_catalog, migrate.maibot_emoji, migrate.maibot_language, migrate.maibot_memory, migrate.maibot_memory_events, migrate.maibot_package, migrate.maibot_people, migrate.maibot_staging (9) | assembly 9 |
| cli | web | 9 | assemble, core_bridge, runner (9) | assembly 9 |
| core | actions | 2 | search, web (2) | assembly 2 |
| core | agenda | 5 | root 1 / findings, interests, memos, thoughts (4) | assembly 5 |
| core | attention | 1 | root 1 | assembly 1 |
| core | background | 1 | root 1 | assembly 1 |
| core | body | 2 | root 1 / energy (1) | type 1, assembly 2 |
| core | channels | 5 | root 2 / onebot_transport, qq_action_prepare, qq_desktop (3) | assembly 5 |
| core | common | 24 | root 4 / clock, config, feedback_response_schema, inbox_media_files, inbox_media_schema, inbox_message_schema, language_maintenance_schema, logging_setup, memory_exclusions_schema, owner_grants_schema, plugin_manifest, plugin_state, qq_moderation, sqlite, vault, web_identity, write_queue (20) | assembly 24 |
| core | feedback | 3 | root 3 | type 1, assembly 3 |
| core | heartbeat | 20 | root 1 / chat_assets, deps, diary_runner, emoji_selection, inbox_images, inbox_media_archive, inbox_store, language_runner, maintainer_commands, platform_directory, public_gallery, qq_native_actions, qzone_operations, qzone_platform, session_notes, style_guard, typo_generator (19) | assembly 20 |
| core | hormones | 1 | root 1 | assembly 1 |
| core | identity | 3 | root 2 / service (1) | assembly 3 |
| core | memory | 8 | root 2 / emoji, emoji_types, expression_index, meme_catalog, meme_wiki, workbench_id_backfill (6) | assembly 8 |
| core | mood | 1 | root 1 | assembly 1 |
| core | organs | 6 | root 2 / api_keys, context_window, llm_adapter, model_breaker (4) | assembly 6 |
| core | people | 2 | root 1 / social_ledger (1) | assembly 2 |
| core | plugins | 1 | root 1 | assembly 1 |
| core | safety | 2 | root 1 / permissions (1) | assembly 2 |
| core | timeline | 1 | root 1 | assembly 1 |
| feedback | common | 4 | root 1 / clock, feedback_response_schema, sqlite (3) | — |
| heartbeat | actions | 9 | search, web (9) | — |
| heartbeat | agenda | 26 | root 11 / findings, interests, memos, thoughts (15) | type 1 |
| heartbeat | attention | 51 | root 14 / action_memory, experience, focus_memory, focus_render, working_memory (37) | — |
| heartbeat | body | 26 | root 25 / signals (1) | — |
| heartbeat | common | 172 | root 73 / async_cleanup, chat_documents, clock, config, config_heartbeat, image_signatures, inbox_media_files, inbox_media_schema, inbox_message_schema, language_prompts, limits, profile_retention, prompt_text, qq_moderation, qq_names, sqlite, sqlite_script, subscriptions, time_format, token_estimate, web_identity, write_queue (99) | — |
| heartbeat | core | 1 | root 1 | — |
| heartbeat | feedback | 12 | root 7 / store (5) | — |
| heartbeat | hormones | 11 | root 11 | — |
| heartbeat | identity | 13 | root 13 | — |
| heartbeat | memory | 61 | root 34 / bundle_images, consolidation, emoji, emoji_recognition_store, expression_index, expression_ranking, history, index_store, language_import, language_matching, meme_catalog, meme_wiki, summary_protocol, summary_store (27) | — |
| heartbeat | mood | 8 | root 8 | — |
| heartbeat | organs | 89 | root 69 / context_window, llm_organ, llm_tools, prompts, topology (20) | type 4 |
| heartbeat | people | 37 | root 25 / robot_marks, social_ledger (12) | — |
| heartbeat | safety | 52 | root 47 / permissions (5) | — |
| heartbeat | timeline | 118 | root 102 / database, events, focus_memory, platform_history (16) | type 6, late 1 |
| hormones | common | 4 | root 3 / clock (1) | — |
| hormones | heartbeat | 1 | judging (1) | type 1 |
| hormones | timeline | 2 | root 1 / focus_memory (1) | — |
| host | web | 2 | auth, console_assets (2) | — |
| identity | common | 7 | root 3 / clock, limits, sqlite, toml_edit (4) | — |
| lab | body | 1 | root 1 | — |
| lab | common | 3 | root 3 | — |
| lab | feedback | 1 | root 1 | — |
| lab | organs | 1 | root 1 | — |
| lab | safety | 1 | root 1 | — |
| lab | timeline | 1 | root 1 | — |
| memory | common | 41 | root 6 / clock, config, image_signatures, language_maintenance_schema, language_prompts, memory_exclusions_schema, sqlite, sqlite_script, write_queue (35) | — |
| memory | timeline | 6 | root 5 / qzone_exclusions (1) | — |
| monitor | body | 2 | root 2 | — |
| monitor | common | 4 | root 2 / clock, time_format (2) | — |
| monitor | heartbeat | 1 | events (1) | — |
| monitor | hormones | 3 | root 2 / hormones (1) | — |
| monitor | identity | 1 | history (1) | — |
| mood | common | 2 | root 2 | — |
| mood | hormones | 2 | root 2 | — |
| mood | timeline | 1 | root 1 | — |
| organs | common | 19 | root 1 / clock, config, paths, prompt_text, toml_edit, vault (18) | init 1, re-export 1 |
| people | common | 14 | root 5 / owner_grants_schema, sqlite, web_identity, write_queue (9) | — |
| plugins | common | 10 | root 2 / plugin_manifest, plugin_scope, plugin_state (8) | — |
| plugins | organs | 1 | root 1 | — |
| plugins | safety | 1 | errors (1) | — |
| safety | common | 6 | root 3 / clock, sqlite (3) | — |
| safety | organs | 2 | root 2 | — |
| safety | timeline | 1 | root 1 | — |
| skills | common | 1 | root 1 | init 1 |
| timeline | common | 7 | root 1 / clock, sqlite, web_identity, write_queue (6) | — |
| tools | common | 2 | root 2 | — |
| tools | identity | 1 | root 1 | — |
| tools | memory | 9 | root 6 / emoji, history, language_import (3) | — |
| tools | people | 1 | root 1 | — |
| web | agenda | 6 | memos, thoughts (6) | assembly 1 |
| web | attention | 1 | experience (1) | — |
| web | background | 4 | root 4 | assembly 2 |
| web | channels | 9 | root 8 / web (1) | assembly 4 |
| web | common | 50 | root 28 / async_cleanup, budget_calendar, clock, config, logging_setup, plugin_manifest, plugin_state, qq_moderation, sqlite, vault, web_identity (22) | assembly 3 |
| web | core | 17 | root 2 / crash_report, embedding_progress, model_runtime, runtime (15) | assembly 6 |
| web | heartbeat | 73 | root 6 / events, expression_recall, heartbeat_observation, history_retention, impulse_arbiter, inbox_attention, inbox_images, inbox_media, inbox_projection, inbox_store, language_curation, language_runner, live, memory_summary_source, planner_limits, profile_refresh, pseudo_cli_context, reply_records, round_timing, session_notes, social_observer (67) | assembly 10 |
| web | identity | 7 | root 7 | assembly 2 |
| web | memory | 77 | root 29 / bundle_format, bundle_sources, correction, emoji, emoji_package, expression_index, expression_quality, expression_ranking, graph_access, history, imported_messages, language, language_matching, language_package, learning_workbench_ids, lifecycle, meme_catalog, meme_wiki, removal_operations, resources, summary_store, transfer, workbench_id_backfill (48) | assembly 2 |
| web | organs | 18 | root 10 / api_keys, context_window, llm_adapter, model_catalog, model_config, model_probe, topology (8) | assembly 3 |
| web | people | 16 | root 10 / person, profile_maintenance, social_ledger (6) | assembly 3 |
| web | plugins | 7 | root 3 / marketplace (4) | assembly 2 |
| web | safety | 7 | root 6 / gateway (1) | assembly 1 |
| web | timeline | 21 | root 19 / platform_history (2) | assembly 2 |
