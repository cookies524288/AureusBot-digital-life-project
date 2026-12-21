# Phase 3 · Monitor first read and dispatched working memory

Status: In progress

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
- [ ] Compare captured Planner inputs to the monitor, including time, distinct sources, fresh and compacted selections, and tight budgets. Verify no fabricated rows.
- [ ] Run focused static checks, handbook and documentation checks.

## Acceptance Review

Pending.
