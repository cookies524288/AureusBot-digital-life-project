# Phase 3 · Expression clusters in the learning console

Status: Ready for Implementation
Design: D493

## Read First

[Roadmap](../08-roadmap.md) 3.4, 3.15, [R28](R28.md), D451, D432, [handbook](../handbook/backend.md#state-and-source-records), expression_cluster_api.py, expression_index.py, learning_workbench_service.py and the console learning/expression route.

## Goal and Acceptance

The maintainer chose default visibility for all current usable expressions in the signed-in console. Show usage groups including singletons when there are zero display grants. Preserve access checks, source-name restrictions, actual recall and data ownership. Keep separate resource API grants intact. Never write a grant to populate the page.

## Change Summary and Interfaces

1. Separate the workbench GET /api/webui/expression/clusters and member reads from /api/resources/learning/clusters, whose explicit permission checks remain. Use the global expression pool with current IDs. Reuse D451 normalization and current vector grouping. Include unindexed expressions and support local grouping without an index. Avoid repeated full vector decoding on each read where possible. Keep SQLite work and grouping off the event loop, maintain read-only projection, active session and cross-site checks, no-store, current membership, live scope checks, stale detail rejection and bounded pagination. Do not expose unauthorized chat IDs or names. Never change embedding or model permissions.
2. Add a representative situation (string field situation) to each cluster summary. Keep members empty on list reads. Sort largest groups first with stable ties before pagination. Support optional multi_only boolean default false on list GET (size > 1) together with existing situation/style search. Counts describe filtered results. Preserve profile_marker details and return 404 on a stale selection. Keep legacy permissions independent. Update the Chinese recall setting help and scripts/handbook_config_translations.py. Regenerate relevant contracts.
3. Use the existing expression tab. Remove obsolete console per-entry grant UI and its requests. No change to the separate resource routes. Reuse controls for search, refresh, vector management, paging, viewing an expression and the new “仅看多条” filter. Reset stale selections and pages on filter changes. Distinguish no results from an empty corpus. Do not display opaque markers.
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

- [ ] Record offline threshold evaluation and selection rationale.
- [ ] Verify console and legacy API behavior, stale data and read-only tests.
- [ ] Verify desktop and narrow UI behavior on synthetic expressions.
- [ ] Pass targeted Python quality checks, npm run check, contract, handbook, hygiene and release checks.

## Known Pitfalls

Vector search partitions differ from usage groups. Source names depend on current authorization. A missing grant must still restrict the legacy resource API.

## Out of Scope

No actual corpus edits, manual approval changes, embedding calls, graph authorization changes, startup or service restart.

## Open Design Questions

None.

## Acceptance Review

Pending.
