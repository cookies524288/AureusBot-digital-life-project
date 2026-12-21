# Phase 3 · Expression clusters in the learning console

Status: Complete · Offline acceptance passed, live observation pending
Design: D493

## Read First

[Roadmap](../08-roadmap.md) 3.4, 3.15, [R28](R28.md), D451, D432, [handbook](../handbook/backend.md#state-and-source-records), expression_cluster_api.py, expression_index.py, learning_workbench_service.py and the console learning/expression route.

## Goal and Acceptance

The maintainer chose default visibility for all current usable expressions in the signed-in console. Show usage groups including singletons when there are zero display grants. Preserve access checks, source-name restrictions, actual recall and data ownership. Keep separate resource API grants intact. Never write a grant to populate the page.

## Change Summary and Interfaces

1. Separate the workbench GET /api/webui/expression/clusters and member reads from /api/resources/learning/clusters, whose explicit permission checks remain. Use the global expression pool with current IDs. Reuse D451 normalization and current vector grouping. Include unindexed expressions and support local grouping without an index. Avoid repeated full vector decoding on each read where possible. Keep SQLite work and grouping off the event loop, maintain read-only projection, active session and cross-site checks, no-store, current membership, live scope checks, stale detail rejection and bounded pagination. Do not expose unauthorized chat IDs or names. Never change embedding or model permissions.
2. Add a representative situation (string field situation) to each cluster summary. Keep members empty on list reads. Sort largest groups first with stable ties before pagination. Support optional multi_only boolean default false on list GET (size > 1) together with existing situation/style search. Counts describe filtered results. Preserve profile_marker details and return 404 on a stale selection. Keep legacy permissions independent. Update the Chinese recall setting help and scripts/handbook_config_translations.py. Regenerate relevant contracts.
3. Use the existing expression tab. Remove obsolete console per-entry grant UI and its requests. No change to the separate resource routes. Reuse controls for search, refresh, vector management, paging, viewing an expression and the new “仅看多条” filter. Reset stale selections and pages on filter changes. Coalesce rapid search input before starting a full-corpus grouping query. Distinguish no results from an empty corpus. Do not display opaque markers.
4. Keep the existing threshold pending evidence of better accuracy. Assess the 0.92 cutoff and lexical constraints offline with synthetic positive and negative controls. No extra embedding requests.

## Console Design

Use the shared Ark Pixel typography and existing tokens (light bg #fbf6e8, surface #fefbf3, text #47585e, rule #dfd7c3, gold #866400) with their dark equivalents. Use left-aligned situations and right-aligned counts. The previous three-column buttons displayed hashes and pushed members below many rows. Put the selected situation and its different styles together. Use a compact split view on wide screens or expandable rows with adjacent details. Keep details reachable on narrow screens, long text wrapping, clear keyboard focus and native controls. Reuse shared components.

    Search situation or wording      Multi only    Refresh
    Situation                 Count | Selected situation
    Selected situation            3 | Expression       Open
    Other situation               2 | Expression       Open
    Pages                           | Member pages

## Configuration and Behavioral Details

No new runtime settings. Cluster recall and display stay independent. Default display applies only to the learning workbench. No stale-grant migrations, no new persisted state. Keep actual vocabulary records separate even when text is identical.

## Tests and Substeps

Use fabricated ASGI data to verify no-grant default, auth, cross-site, IDs and sources, stale details, editing, exclusion, unindexed groups, pagination, search, multi-only and legacy grants. Test frontend request parameters, actions, filtering, source and packaged desktop/mobile workflows. Commit the backend, console source and generated release increment separately after review.

## Self-Check

- [x] Compared 0.94, 0.92, 0.90, 0.88, 0.86 and 0.84 using existing vectors and aggregate counts only. The 0.90 setting produced about 37% more multi-member groups than 0.92. That measures coverage without establishing interchangeability. Six controlled vector cases in test_usage_similarity_tradeoffs_with_controlled_unit_vectors illustrate both effects. At a constructed score of 0.91, opposite actions with the same object also merge at 0.90. Different numbers, identical wording in different situations and insufficient term overlap remain protected. Retain 0.92 until labeled accuracy evidence supports relaxing it. No provider was queried.
- [x] Passed 80 tests across 11 files, including test_expression_workbench_alias_api.py, test_workbench_read_gate.py and test_expression_cluster_api.py. A separate synthetic unindexed corpus of 7,393 entries produced 7,100 groups with list, search, multi-only and detail requests each below 0.22 s on the development machine. This does not measure vector decoding or live service latency.
- [x] test_console_expression_clusters.py passed with both source and packaged assets at 1440 × 960 and 375 × 844. Checked initial no-grant display, long lines, keyboard selection, stale page correction, member editor, paging, rapid search, multi-only and removal during refresh.
- [x] Ruff, formatting and Pyright passed for 17 changed Python files across D492–D493. All 11 import contracts held. npm run check passed 497 tests in 91 files. Five packaged browser tests passed. OpenAPI, handbook and documentation hygiene checks passed. The independent console rebuild matched 154 files.

## Known Pitfalls

Vector search partitions differ from usage groups. Source names depend on current authorization. A missing grant must still restrict the legacy resource API.

## Out of Scope

No actual corpus edits, manual approval changes, embedding calls, graph authorization changes, startup or service restart.

## Open Design Questions

None.

## Acceptance Review

D77 approved after moving projection and revalidation to the requested page, fixing overlapping long situations and coalescing rapid searches over the full corpus. Checked the light and dark layouts. Resource grants and embedding permissions remain independent. Synthetic cases cover source revocation, session loss and stale markers.

The wider 43-file run during implementation passed 609 cases and failed two recall-enabled cases in test_language_normal_inbound_across_group_and_private_after_restart at tests/test_language_runtime.py:1334. The same jargon assertion failed in both cases on an isolated export of 07ee8cd10. The recall-disabled control passed on both revisions. Jargon handling and that test are unchanged.
