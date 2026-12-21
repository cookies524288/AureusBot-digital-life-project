# Phase 3 · Monitor first read and dispatched working memory

Status: Complete. D77 passed. Live observation pending.

Design: D345, D434, D454, D456, D487 and R53 FC33. Read the [handbook](../handbook/README.md), [handoff](../handoff.md) and [roadmap steps 3.208–3.209](../08-roadmap.md#L309).

## Goal and Acceptance

Open the monitor without manual recovery after a transient network failure. Show the redacted text of the latest attempted Planner request with the original times of selected messages. Keep live viewport data separate.

## Change Summary and Interfaces

1. Web. Add optional include_memory to GET /api/monitor/pseudo-cli, default true. False reads the authorized viewport using the existing bridge without resolving live memory. Return the existing empty memory shape. Preserve idle and full responses and regenerate contracts.
2. Console. Use include_memory=false on the monitor. Guard the result against cancelled or replaced sessions. Allow one short automatic repeat for a transport failure (ApiError status zero) on this read only. Show pending until resolved. Keep explicit error and manual retry on persistent failure. Never repeat authorization failures, cancellations or other HTTP errors. Identify the redacted Planner input in the existing origin line. Preserve the exact projected body and clipboard, empty state, layers and source. Rebuild packaged assets after review.
3. Context. Use the original record timestamp with offset in each curated row for shared and tiered contexts. Preserve Qzone publication and viewing times. Preserve existing chat times and include time on delivery status lines. When D454 would drop the entire working block, retain recent whole curated rows that fit, in order, in chat and lobby. Mark omitted selections when space permits. Use structured producer data, no parsing arbitrary prompt text. Keep essential input, time budgets, permission and source checks. No new model call.

## Configuration and Boundaries

No new settings. Keep existing redaction, including private offers, dispatch outcome checks and clearing. Never join newer selections to an older request. No changes to model routing, selection rules, storage, or the global retry policy.

## Tests and Self-Check

- [x] The new failing-reader assertion caught the full read on the previous route. Both query modes, authorization, idle and default responses passed with the timeline and core bridge suites (63 cases).
- [x] Eight new console cases cover loss, HTTP errors, cancellation and session changes. The packaged browser test holds the automatic second read, verifies pending state, then exercises sustained loss and manual recovery. All eight monitor browser cases passed, including desktop and mobile layout checks. The build verified 154 files.
- [x] test_dispatched_focus_matches_the_monitor compares the rendered Planner user input with the recorded body for chat and lobby. test_curated_capacity covers the 12,000 target and a larger window. Equal inbox and timeline IDs retain distinct source times. All 363 focused checks passed.
- [x] Ruff, formatting and Pyright passed on all 12 touched Python files. All 11 import contracts, OpenAPI, handbook and documentation checks passed.

## Acceptance Review

The old capacity test expected every selection to disappear at 300 rows. The updated case checks recent whole records, ordering, omitted count, current input and budget. The D432 reminder stays with retained rows. Review requested one final estimate of the assembled request because multiple references could duplicate a restored block. Tests reproduced overflow at limits 35 and 120 and passed after the recheck. A limit of 5 leaves only the question.

The packaged console also passed an isolated Chromium replay with a mocked clipboard. The terminal and copied text each matched the 153-character synthetic projection, including whitespace and markup characters. Later live memory stayed out. The exact transport failure on the maintainer installation remains unverified.

The 26-file joint run passed 441 cases. Its one release preflight required a clean checkout. After committing the reviewed changes, all 25 package tests including the preflight passed. All 307 synthetic QQ cases and 494 console tests passed. The independent console rebuild matched 154 files. Local main includes 58f7a2f1, c9c3680e8 and e2415a89. No real model call or personal data was used.
