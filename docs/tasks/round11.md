# Phase 3 · Round 11 · Web boundaries and console contracts

Status: Contract and Windows reviews passed · Q4 resolved in D510 · P2 · R124–R128

Design: [D502](../10-decisions.md), D312, D317, D369, D381, D495, D499–D501. Integrate the [Round 9](round9.md) memo responses and [Round 10](round10.md) snapshot accessors.

## Read First

- [Web and observability](../handbook/backend.md#web-and-observability), [frontend](../handbook/frontend.md), [generated HTTP reference](../handbook/http.md), [Inbox contract](../../frontend/aureus-console/src/routes/inbox/contract.md).
- [Context](../../aureus/web/app_context.py), [server](../../aureus/web/server.py), [timeline routes](../../aureus/web/timeline_api.py), [inbox routes](../../aureus/web/inbox_api.py), [schema assembly](../../aureus/web/schema_app.py) and [generator](../../scripts/export_openapi.py).
- [Overview](../../frontend/aureus-console/src/routes/overview.tsx), [Inbox activity](../../frontend/aureus-console/src/routes/inbox/inbox-activity.tsx) and [Monitor requests](../../frontend/aureus-console/src/routes/monitor/monitor-data.ts).

## Goal and Acceptance

Make each fixed response consumable from the generated contract and keep authorization and presentation behavior stable when routes move.

| ID | Deliverable | Acceptance |
|---|---|---|
| R124 | Contract inventory | Account for every generated method/path, success status, representation and consumer. Identify the owner and reason for each generic response. |
| R125 | Route responsibilities | Remove both D312 findings in `timeline_api.py` while preserving registered methods, paths, parameters, operation names relied on by consumers and status codes. |
| R126 | Media and descriptions | A real request, OpenAPI, generated TypeScript and the HTTP handbook agree on image bytes and description JSON for one Inbox URL. |
| R127 | Typed live round and shared rendering | Overview and Inbox use a generated response type and shared display component. Neither route imports another route to infer network types. |
| R128 | Other fixed responses and joint acceptance | Each generic result from R124 has a typed replacement or a documented, tested dynamic or non-JSON reason. Record counts and remaining issues. |

## Change Summary

At `5fc5b6d6e` the generated table has 235 operations. Counting top-level `response` declarations gives 107 `Record<string, unknown>` and 45 `unknown`. Recount after Round 9. Classify fixed JSON, open maps and extension payloads, multiple representations, streams, files and empty successes. Group findings by module so related schemas ship together. Keep the inventory with the review evidence.

- Split route registration into timeline paging, overview composition, Planner inspection and live-round projection. Keep the overview snapshot cache with its owner. Reuse shared readers and the existing bridge. Keep one registration site per operation.
- Obtain dependencies from `WebAppContext.core`, `stores`, `services` and `flags` at assembly. Pass a narrow explicit group or existing protocol to each registrar. Preserve the supported legacy factory and the schema-only app.
- Define response models alongside existing Web schemas. Use `scripts/export_openapi.py` for `openapi.json` and `api-types.ts`, then `scripts/export_handbook.py`. Share requests near the existing console data helpers and move `RoundFlow` with its direct display dependencies into a shared module.

## Interfaces

| Endpoint | Contract to document and verify |
|---|---|
| `GET /api/timeline` | Preserve pagination, filters, conversation visibility, deltas and optional monologues. Test both populated and empty pages. |
| `GET /api/overview` | Retain `OverviewResponse`, omission of unset fields and the split between cached core fields and fresh, permission-sensitive values. |
| `GET /api/monitor/pseudo-cli` and `/images/{image_ref}` | Preserve `include_memory`, `memory_before`, 409 for changed focus, 422 for invalid paging and 404 for expired images. Preserve cache headers. |
| `GET /api/inbox/messages/{identifier}/images/{position}` | Default and `view=image` return allowed image media types. `view=description` returns nullable `description`, `source`, `reason` and conditional `vlm_available`. Declare both in the 200 response. |
| `GET /api/live-round` | Optional `conversation` filters a response with `active` and nullable `round`. Specify identity, timing, conversation, calls, tools, suggestion, background-only and matched background fields against actual producers. |

The generator already handles multiple success representations, binary media and empty statuses. Test existing conversion before changing it. Keep the same query-specific binary and JSON decoders. Treat open plugin fields as extensible only where the producer owns an open schema.

## Configuration

Reuse current feature flags, query keys, refresh periods and request cancellation. Keep overview snapshot caching both enabled and disabled in tests. No new UI settings are needed.

## Behavioral Details and Edge Cases

1. Compare route sets from the running test app and schema assembly. For the same synthetic traces compare decoded JSON including omitted versus null fields, statuses, media types and policy headers. A schema model can silently strip populated fields.
2. Revoke a conversation during a media read, withdraw the original or replace the attachment. Expect the existing unavailable response. Check description from VLM, eligible sticker catalog, missing caption, unavailable reader and invalid view. Preserve access rechecks and `no-store`.
3. Exercise an idle round, foreground only, background only and a matching combined round. A different route or round ID cannot contribute background details. Preserve explicit forbidden-scope 404 and the inactive projection for a filtered-out snapshot.
4. Keep global and conversation query keys distinct. Switch conversations during a pending response, abort, navigate away, reconnect and simulate a delayed error or permission change. Verify the current page shows only its own records, timings, errors and recovery. Preserve Overview's timeout and failure threshold and Inbox's own refresh policy.
5. Check full and narrow widths, keyboard navigation, empty and loading states and long tool traces in Chinese. Verify shared styling loads when Inbox is opened directly. Preserve the Monitor request with `include_memory=false` and the separate server paging capability.

## Tests

| IDs | Files | Required observations |
|---|---|---|
| R124–R125 | `tests/test_openapi_export.py`, `tests/web/test_timeline_api.py`, `test_overview_vital_signs.py`, `test_overview_planner_ui.py` and `test_web_pseudo_cli_api.py` under `tests/web/` | No missing or doubled route. Stable projected fields, paging and cache isolation. |
| R126 | `tests/web/test_inbox_api.py`, `tests/test_openapi_export.py`, `tests/test_export_handbook.py` | Compare actual image bytes and JSON with both generated media branches. Include revoked, missing and malformed requests. |
| R127 | `tests/web/test_live_round_api.py`, console `overview.test.tsx`, `inbox/inbox-activity-refresh.test.ts` and `monitor/monitor.test.tsx` | Assert active and inactive shapes, background correlation, stale-result removal and direct route entry. Add a scoped activity rendering case if missing. |
| R128 | Each affected route's behavior tests, `tests/web/test_console_live_recovery.py` and both export checks | Every conversion preserves real payloads. Each remaining open response has representative consumer coverage. |

## Substeps

1. R124. Capture the method/path inventory with counts, representative responses and consumer ownership. Reconcile endpoints absent from schema assembly.
2. R125. Move registrars one responsibility at a time, keeping route behavior stable. Run comparison and D312 after assembly changes. The baseline file is 912/900 lines and `register_timeline_routes` has 13/12 arguments.
3. R126. Correct Inbox media declarations and test both representations through the generated client. Regenerate references in the same increment.
4. R127. Publish the live-round schema, consume it in both views and extract the shared rendering. Test both routes independently.
5. R128. Convert remaining fixed families in runnable owner-specific slices. Regenerate, test consumers and verify packaged assets for each affected slice. Record the final inventory.

## Self-Check

- [x] Attach the R124 and R128 counts and dispositions by method/path. Explain any changed operation count.
- [x] Compare response bodies and headers for each moved route, including omitted fields, errors and permission changes.
- [x] Show image and JSON representations in both generated artifacts and the handbook.
- [x] Verify Overview, Inbox and Monitor via independent entry points, scoped refresh and reconnect tests.
- [x] Pass D312 and all [shared checks](README.md#verification-and-evidence) for Web and frontend changes.

## Known Pitfalls

A generated snapshot can reproduce the wrong annotation perfectly. A generic dictionary may be intentional. A successful type check alone misses a response model dropping fields or an Inbox page depending on styles imported by Overview.

## Out of Scope

Changing endpoint URLs, adding a new transport, redesigning the console, constraining third-party payloads to observed examples or changing permission rules.

## Open Design Questions

The maintainer settled the product choices in [Round 15](round15.md#goal-and-acceptance). The following options and observations describe the original review.

**Q4 · Overview before the first successful live read.** With no cached result the next fetch clears the current error. This resets the counter in `overview.tsx`. In the [threshold replay](../../tests/web/test_live_round_browser.py), start with three slow 500 responses, holding the third instead of the fourth, and observe for five seconds. The warning can stay hidden. After a successful sample three failures display the warning. Keeping the current behavior limits transient startup alerts and can hide a persistent outage. Counting settled requests across in-flight retries would expose the third cold-start failure and increase startup alerts. The maintainer owns this choice under D503.

## Acceptance Review

### R124 · Contract inventory

`adfa13042` → `9df4663bc`. The [method and path inventory](evidence/round11-contracts.md) reconciles 235 generated operations with 239 registered HTTP pairs. The four additional static asset operations and the separate WebSocket are intentional. The schema contains 107 generic objects, 45 unknown results and 47 mappings or arrays of mappings. Check the two 202 branches, the rejected legacy GET and the revision header separately. D77 passed. Both exporters in check mode exited 0 on the pre-split copy. All reference paths in the inventory resolve at the parent.

### R125 · Route assembly

`9df4663bc` → `f43e68144`. D77 passed. `timeline_api.py` fell from 912 to 426 lines and from 13 registration parameters to 9. Overview, inspection and live-round registrars use 11, 5 and 5 parameters. The cache belongs to one app and only reuses approved values. Permission-sensitive fields are rebuilt. The D501 memo argument had invalidated a fixed 64-field test. Now compare all 65 names with the legacy declaration and check their destinations.

Legacy, context and schema assemblies registered the five GET operations once each, in order with the same names. Comparing 16 synthetic cases preserved bodies, omission, statuses and policy headers. Both generated artifacts matched the pre-split files. The implementation replay passed 119. Independent review passed 99 with `uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short tests/test_openapi_export.py tests/web/test_timeline_api.py tests/web/test_overview_vital_signs.py tests/web/test_overview_planner_ui.py tests/web/test_web_pseudo_cli_api.py tests/web/test_app_context.py tests/web/test_live_round_api.py tests/web/test_chat_receipts.py`. Zero skips, exit 0. Ruff, Pyright, all 11 import contracts, both exporter checks and D312 passed.

### R126 · Inbox representations

`f43e68144` → `ea9d37904`. D77 passed. One success declaration changed, leaving 235 operations, 107 generic objects and 44 unknowns. The default and explicit image requests retain GIF, JPEG, PNG and WebP bytes with private caching. The description includes nullable values and conditionally omits `vlm_available`. Caption lookup covers VLM, eligible sticker, absent and failed lookups. The reader rechecks authorization, attachment identity and withdrawal. A revoked or expired request returns an uncached error.

`uv run --no-sync --offline python -X utf8 -m pytest -q -rs tests/web/test_inbox_api.py tests/test_openapi_export.py tests/test_export_handbook.py` passed 38 twice. Focused console checks passed 31 and the independent `npm run test -- src/routes/inbox/inbox-data.test.tsx` passed 23. The full console check passed 515. `scripts/build_console.py --check` matched 154 files. No skips, exit 0. Both generated references, Ruff, Pyright, dependency contracts, D311 and D312 passed.

### R127 · Live round

**Wire contract.** `ea9d37904` → `dbb040134`. The [producer replay](../../tests/web/test_live_round_api.py) compares a foreground snapshot with the response including a matched image trace. Check both route identity and originating round. Background-only snapshots omit `total_end_to_end_ms`. Idle and filtered reads return an inactive result. Forbidden explicit reads return 404. Sparse doubles now supply the same required fields as the producer. D77 passed. The implementation selection passed 31 and `uv run --no-sync --offline python -X utf8 -m pytest -q -rs tests/web/test_live_round_api.py tests/web/test_app_context.py tests/test_openapi_export.py tests/test_export_handbook.py` passed 27, zero skips, exit 0. Both exporter checks, Ruff and Pyright passed.

**Console.** `dbb040134` → `d896fbb3d`. The [reader](../../frontend/aureus-console/src/routes/live-round-data.ts) derives the non-null round from `EndpointResponse`. Both lazy routes use [RoundFlow](../../frontend/aureus-console/src/routes/round-flow.tsx) with its own styles. D77 passed. `uv run --no-sync --offline python -X utf8 -m pytest -q -rs tests/web/test_live_round_browser.py tests/web/test_inbox_candidate_browser.py` passed 18 in 91 seconds (exit 0, zero skips). Direct entry at 390 and 1,200 pixels covered keyboard operation, loading and idle, long tool output, cancelled requests, stale and current 404s, reconnect, three errors after a successful read, and recovery. Monitor retains `include_memory=false`. See Q4 for the cold-start observation. The combined build and independent `scripts/build_console.py --check` each passed 515 tests across 92 files and verified 158 packaged files. The release assets passed `--verify-only` in `6e023e41c`.

### R128 · Response families

**Language regression.** Parent `6e023e41c`. `tests/test_language_runtime.py` reproduced two older failures with expression clustering enabled and disabled. A D500 self-activity entry includes the verified source of the preceding reply attempt. Check every occurrence against the ordered source, timestamp, action and tentative status. The three turns have 0, 1 and 2 such entries respectively. The language inputs still exclude source labels. The complete file passed 26 twice (independent run 152 warnings, zero skips, exit 0). D77 passed.

**Memory transfer and generation.** Parent `8f2dd8b87`. Checked 13 changed responses against the previous schema. Request parameters, bodies and operation IDs matched. All 29 tests in `test_openapi_export`, `test_export_handbook` and `test_memory_transfer_api` passed. The typed client and transfer tests passed 7. A console rebuild matched 158 files after 515 tests. Both exporters, Ruff, Pyright and D312 passed. Zero skips, exit 0. D77 passed.

**Memory maintenance and recall.** Parent `4d87a1d9f`. All 22 changed responses kept their request shapes and operation IDs. Graph reads expose revision and cache headers. The access probe and grant update send `{}`. Profile evidence retains historical JSON. The callback fixture now returns the actual plan, source and state. Passed 48 with `tests/web/test_memory_graph_api.py tests/web/test_memory_inspection_api.py tests/web/test_memory_correction_api.py tests/web/test_memory_operations_api.py tests/web/test_recall_feedback_api.py tests/web/test_curation_report_api.py tests/web/test_live_console_events.py tests/web/test_console_recall_tuning.py tests/test_openapi_export.py` under the R125 pytest flags, 515 console tests, 158 packaged files, both exporters, Ruff, Pyright and D312. Zero skips, exit 0. D77 passed.

**Resources and pictures.** Parent `22df731c8`. Verified 26 changed responses across all 235 stable operations. Original bytes use six formats including BMP and TIFF with `nosniff`. Checked archive null columns, profile history and independent coverage callbacks. The R125 pytest invocation over `test_resource_api`, `test_unified_resources`, `test_picture_archive`, `test_memory_transfer_api`, `test_live_console_events` and `test_openapi_export` passed 51. Rebuild matched 158 packaged files. Both export checks, Ruff, Pyright and D312 passed. Zero skips, exit 0. D77 passed.

**Memory consumers.** Parent `9209635ff`. Verified `graph-data`, `picture-data` and `transfer-data` against the generated operation responses. Restored type agreement on confidence, archived references and installation state. `scripts/build_console.py --check` passed TypeScript, UI checks, 517 tests in 93 files and an independent 158-file comparison. Zero skips, exit 0. D77 passed.

**Materials and language files.** Parent `fc2a4f167`. Six responses. Confirmed no-store attachment names and memory-owned readers and writers for both language kinds and emoji materials. Passed 68 with the R125 pytest flags on `test_emoji_materials`, `test_learning_package`, `test_learning_attribution`, `test_learning_workbench_api`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. Zero skips, exit 0. D77 passed.

**Language workbench.** Parent `74bd8ecc6`. Thirteen operations. Verified omitted selections, empty grant acknowledgements, missing measurements and queued jobs. Passed 37 with the R125 pytest flags on `test_expression_workbench_alias_api`, `test_expression_quality_api`, `test_expression_cluster_api`, `test_expression_vector_api`, `test_assemble::test_normal_web_grants_and_revokes_only_selected_expression`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. Zero skips, exit 0. D77 passed.

**Learning workbench.** Parent `e91e6d255`. 32 responses. During review a duplicate model name renamed the existing classification request. Renamed the new workbench output and compared all referenced request components. Confirmed both permanent clear rejections (409), retired path preview (422), legacy database selection, aliases and downloads. Passed 81 with the R125 pytest flags on `test_learning_workbench_api`, `test_learning_workbench_wire`, `test_session_settings_api`, `test_workbench_consistency`, `test_workbench_read_gate`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. Zero skips, exit 0. D77 passed.

**Workbench emoji.** Parent `02930552a`. 17 responses. Confirmed individual batch outcomes, registration decisions, media types, pending bodies and conditional requests. Passed 101 with the R125 pytest flags on `test_learning_workbench_api`, `test_learning_workbench_thumbnail`, `test_learning_workbench_wire`, `test_workbench_consistency`, `test_workbench_read_gate`, `test_resource_api`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. Zero skips, exit 0. D77 passed.

**Background, chat and Inbox.** Parent `8cc4cce76`. 16 responses. Compared background 200 and 202, timeline record and page branches, empty archived components, avatar bytes and conditional requests. Passed 141 with the R125 pytest flags on `test_background_status`, `test_chat_receipts`, `test_timeline_api`, `test_inbox_api`, `test_inbox_operations`, `test_inbox_retention`, `test_inbox_group_avatar`, `test_inbox_stable_avatar`, `test_meme_catalog_api`, `test_live_console_events`, `test_web_pseudo_cli_api`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. Zero skips, exit 0. D77 passed.

**Sessions, settings and prompts.** Parent `88348a658`. 24 responses. Matched available and unavailable QQ and Qzone, five limits, SQL flags, note audit history and optional grants. Passed 199 with the R125 pytest flags on `test_session`, `test_session_settings_api`, `test_settings_api`, `test_prompt_api`, `test_config_api`, `test_qq_key_activation`, `test_qzone_config_api`, `test_qq_status_api`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. Zero skips, exit 0. D77 passed.

**Plugin operations.** Parent `b57c70990`. 7 responses. Verified manifest aliases, per-entry failures, activation, install and uninstall responses. Passed 44 with the R125 pytest flags on `test_plugin_assets`, `test_plugin_marketplace`, `test_plugin_state`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. One skip for Windows symlink creation (WinError 1314), exit 0. D77 passed.

**Contacts and relationships.** Parent `9123a1434`. Ten responses. Compared account pairs, conditional ledger entries, absent and null profile refresh, linked persons and idempotent edits. The browser-inclusive run (add `test_console_people_profiles`, `test_console_people_candidate` and `test_console_memory_profiles` to `test_people_api`, `test_live_console_events` and `test_openapi_export`) failed the 1,000 ms cold People budget twice. First run 46 passed and 2 failed on dark 1280 and 390, second 47 passed and 1 failed on dark 390 at 1,015.7 ms. Both exited 1. `test_people_details_open_profiles_and_cached_routes_meet_budget` against clean parent `9123a1434` also failed at 1,053.7 ms with overview complete at 327.3 ms, reveal at 802 ms and first card at 1,053.7 ms. Track rendering performance separately through R141. HTTP review only. Passed 37 with the R125 pytest flags on `test_people_api`, `test_unified_resources`, `test_memory_operations_api`, `test_live_console_events`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. Zero skips, exit 0. D77 passed.

**Configuration and model editing.** Parent `9e600f4fa`. 11 responses. Compared catalog, editable config, optional first-token timeout, probes and conditional QQ reconnect flags. Passed 220 with the R125 pytest flags on `test_config_api`, `test_config_defaults`, `test_config_pairs`, `test_qzone_config_api`, `test_qq_key_activation`, `test_models_api`, `test_model_reranker_api`, `test_live_console_events`, `test_openapi_export`. Both exporters, Ruff, Pyright, D312 and the 517-test console rebuild with 158 matching files passed. Zero skips, exit 0. D77 passed.

### R128 · Joint review at edbd92472

The [comparison](evidence/round11-contracts.md#operations) covers 235 operations on 202 paths. All operation IDs, parameters, bodies and their 94 transitively referenced schemas match the R124 parent. Exactly 199 response declarations changed. The 107 generic object, 45 unknown and 47 map-shaped results now have concrete dispositions. All representative client paths exist. Use the shared live read and the moved registrars described under R125 and R127 when tracing current call sites.

| Review | Revisions in integration order |
|---|---|
| R124–R126 | 9df4663bc, f43e68144, ea9d37904 |
| R127 | dbb040134, d896fbb3d, 6e023e41c |
| R128 language fixture and memory | 8f2dd8b87, 4d87a1d9f, 22df731c8, 9209635ff, fc2a4f167 |
| R128 learning | 74bd8ecc6, e91e6d255, 02930552a, 8cc4cce76 |
| R128 communication, settings, plugins, contacts, models | 88348a658, b57c70990, 9123a1434, 9e600f4fa, edbd92472 |

R125 pytest flags with tests/web/test_console_live_recovery.py tests/web/test_live_round_browser.py tests/web/test_live_round_api.py tests/web/test_app_context.py tests/test_export_handbook.py tests/test_openapi_export.py passed 42. npm run check passed 517 across 93 files. Both export checks, D311, D312, all 11 import contracts and the final independent 158-file comparison passed, exit 0 with zero skips in these joint checks. D77 accepted the response contracts. R141 retains the separate People cold-render budget and Windows symlink check. Q4 remains with the maintainer.

### R128 · People entry follow-up

At parent `501acd38b`, the first populated People view could wait for the full 450 ms reveal deadline even after the initial data had rendered. Source `f415e7e62` marks that point with `data-route-ready`. The controller still checks blockers, retains the animation and slow-read deadline, and cleans up on navigation. Package `1ca40e7e9` passed the normal build and an independent `--check` with 518 frontend tests and 158 matching files. The separate checkout and `--verify-only` agreed.

Run the shared pytest command on `tests/web/test_console_people_profiles.py`, `tests/web/test_console_people_candidate.py` and `tests/web/test_console_memory_profiles.py`. All 16 browser cases passed in the separate checkout (71.99 seconds) and main (71.13 seconds), including the four original 1,000 ms cold-entry budgets. Both exited 0 with zero skips. D77 accepted the fix. R141 checks the integrated package again.

### R141 · Integrated follow-up

The [fourth Windows checks](round14.md#r141--fourth-windows-results) passed at `dec5aadb1` with all 235 local browser cases, including People. The hosted runner exercised the two symlink cases skipped locally. The [timeline contract correction](round14.md#r141--timeline-compatibility) preserves per-source summaries through serialization. [Q4](#open-design-questions) still requires a decision about alerts before the first successful Overview read.
