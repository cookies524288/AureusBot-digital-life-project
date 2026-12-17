# Phase 3 supplement · Memory and learning reliability

Status: P1 reviewed. Navigation follow-up and P2 in progress.
Design: [D401](../10-decisions.md). Applies to 3.4, 3.5, 3.11, 3.155, 3.197, 3.218, 3.220, 3.226, 3.232, 3.238 and 3.239.

## Read first

Read the [roadmap](../08-roadmap.md), [handbook](../handbook/README.md), [development guide](../11-dev-guide.md) and decisions D80, D118, D125, D151, D172, D176, D185, D218, D294, D296, D337, D354, D356, D359, D360, D372, D373, D385, D390 and D399. Inspect the memory, language, media and heartbeat entry points and their callers.

## Goal and acceptance

Aureus should use eligible memories in a busy conversation, process independent chats fairly, respect withdrawals and show archived pictures accurately. Preserve originals, previous accepted memories, settings, provenance and existing account, model and energy checks. Use the existing clock, thought slot, write queue and scoped evidence interfaces.

## Substeps and behavioral details

Implement regression tests first. Work in priority order with separate runnable commits and serial review on local main.

### P0 · Recall and source integrity

1. In conversation recall and planning, reserve the existing natural recall budget for recalled material alone. Respect the smaller of the 900-character natural limit and the configured limit. Charge formatted memories, facts and brief profiles for their own output, without deducting working memory or jargon. Keep complete entries, explicit multi-query limits, automatic speaker restrictions and reinforcement once per actual Planner exposure. Replay one, nine and fifteen activities, large working context, small budgets and an explicit query.
2. In platform summary selection, treat the configured batch size as a maximum. A full window is ready immediately at eligible nighttime idle checks. After an hour without a new eligible message, allow a short final window so quiet conversations make progress without sending every new message to the summarizer. Preserve per-route and visibility cursors. A rejected window retains its cursor and waits for the existing one-minute recheck per affected scope. Let other ready scopes proceed first, even after repeated failures. Do not busy-loop or advance on invalid output, cancellation, changed evidence or a failed write.
3. Resolve exact previously accepted facts as duplicates after validating the proposal and current originals. Do not write another copy or repeat indefinitely when a duplicate falls outside the last 16 references. Preserve new supported facts in mixed batches. Keep conflicting changes and ambiguous replacements subject to the existing strict checks. Report the actual outcome.
4. Recheck withdrawn language evidence at inference and decision time. A withdrawn fragment must never return to a model through old evidence or a stale previous meaning. Only valid evidence can qualify for inference and recall. If a decision lost support, allow a fresh decision once enough valid examples exist. Preserve audit history, existing model gates, global corpus semantics and original consent checks. Verify withdrawal both between batches and during inference.
5. In conversation planning and delivery track profile hits as well as summaries. Revalidate current effective profile text including changes beyond the display prefix, ownership and authorization before reuse, including explicit, prefetched and mixed-speaker paths. Keep the 180-character display limit. A 181-character current profile remains usable. A changed or revoked one must not reach the next model request. Follow explicit `query_memory` results carried in `PlannerContinuation` through lobby and conversation navigation. Verify previously displayed and pending results on every resumed call, including paged or retained tool history. Stop the affected round when a source is stale, and keep valid history, tool limits and reinforcement unchanged. Check delegated memory queries for the same issue.

### P1 · Learning and image memory

1. Filter unavailable learning samples before applying the twenty-message expression limit and ten-message threshold. Retire permanently invalid pending samples, preserve valid samples on failure or cancellation and honor the cooldown. Session changes may cancel only that session's learning task. Resolve online evidence by its actual source key and route for curation, including group jargon counts. Cover colliding inbox and timeline IDs and legacy observations.
2. Show saved incoming images on Image Memory without requiring a vector. Search verified captions, conversation names and attachment identifiers. Preserve archive status, authorization, paging, imported images, source links and similarity for indexed rows only. Explain unavailable similarity in Chinese on the existing page. Reuse each completed description once in conversation context. Pass ordinary picture descriptions as labeled, untrusted context tied to their actual message and attachment when summarizing. Never treat an image caption alone as human confirmation, use hidden catalog labels, or call vision again for summarization.
3. Rebuild stale incoming image vectors on demand and during background work when the configured embedding space changes. Keep existing similarity IDs stable, compare only compatible vectors, and guard against stale completions. Preserve backoff, throttling and opt-outs. Verify with deterministic image bytes, fake embeddings and a configuration change.

### P2 · Performance and diagnostics

1. Filter paragraph and jargon candidates before expensive source verification. Restrict summary rechecks to the requested sources, including every fact in a selected paragraph. Preserve edits, disabling, corrections, current provenance, Unicode matching, ranking and global learning semantics. Check query work and compare synthetic no-match lookups at 100, 1,000 and 5,000 entries. Keep timings informational and assert behavior and operation counts. A 5,000-paragraph replay also found 5,000 source checks on an empty vector space and on graph misses. Limit verification there too, retaining live ranking, fingerprint checks, same-scope graph edges and two-hop results. On the learning workbench, avoid rechecking every term on a ten-row unfiltered page and avoid verifying unrelated terms on a text miss. Keep filtered totals and visibility correct.
2. Reuse existing state and console surfaces to show why recall, consolidation or learning waited, was rejected, or produced fewer entries. Give actionable Chinese status text. Show only reason categories and aggregate counts. No conversation text, identifiers or new activity logs. Expose picture indexing status alongside the affected item. On the existing overview and Monitor state text, distinguish recall candidates from included results, explicit queries from automatic recall, and insufficient space from a lack of matches. Give the last substantive consolidation outcome and its current scheduling gate, including nighttime, optional budget, cooldown and short-window waits. For learning, show separate expression and jargon queue counts and explain the applicable threshold, cooldown, consent, missing model or retained work. Read only in-memory status on the heartbeat thread.

## Interfaces and configuration

Keep the existing memory and language switches, defaults, per-session opt-in, night schedule, energy limits, optional model budgets and expression quality gates. The separate automatic fact quota defaults to zero under D176. Migration `0023_jargon_support` adds `language_jargon_support`, keyed by the historical decision identity, with the eligible source keys used for new judgments. Keep old evidence and decisions intact. If a legacy decision has no source list and withdrawals make its support uncertain, it cannot justify a later judgment. A replacement observation can qualify a new decision at the same live count. Reject downgrade when it would discard populated support records. Use internal helpers for live evidence, scheduling and queries. Keep HTTP changes additive, update the handbook and regenerate affected references. In the existing picture catalog, use the inbox message and attachment position as the display identity. The similarity ID remains numeric for indexed rows and is null for new unindexed rows. Return `index_status` separately from archive availability. No new service or model calls during tests.

## Tests and self-check

- [x] P0 recall and profiles. Exercise actual Planner and Replier inputs with fake organs, late withdrawal and a long profile.
- [x] P0 consolidation. Exercise independent scopes, a quiet tail, exact duplicates, mixed new facts, cancellation and fresh-source checks.
- [x] P0 learning evidence. Replay withdrawal before and during inference, requalification and correct user-visible eligibility.
- [x] P1 learning. Exercise a blocked expression queue, session isolation, real group evidence and conflicting numeric IDs.
- [x] P1 images. Verify unindexed archives, caption search and reuse, current-space replacement and cancellation.
- [ ] P2 lookups and diagnostics. Check source reads, search equivalence, status accuracy and content boundaries.
- [ ] Integrated offline backend tests, focused type and style checks, dependency and size checks, console tests and build verification, handbook and documentation checks. Record exact coverage and limitations.

## Known pitfalls

Use temporary synthetic databases and mock transports only. Preserve CRLF in the decision log, LF in new Python files and UTF-8 for Chinese UI text. Avoid live services. A previous Pyright run stalled on planner_tools.py.

## Out of scope

Persona edits, enabling learning without permission, unverified model suggestions as facts, changing release acceptance, deleting originals, altering a live data root, launching or restarting Aureus and live model or QQ calls.

## Open design questions

None at planning.

## Acceptance review

### P0

- Reviewed `0d4775f8` and `d069d1e6`. All 17 new recall cases passed. An expanded run caught a revoked paragraph being silently dropped before the required round cancellation. The correction preserves cancellation for selected paragraphs and filters only stale profile suggestions at that point. The existing revocation assertion is unchanged.
- Reviewed `5e33e40e`. A combined nine-file run passed 182 tests across recall, history, timing gates and consolidation. `tests/heartbeat/test_consolidation_progress.py` covers the one-hour boundary on both sources, changed evidence, isolated write failures, retry fairness, older duplicates, mixed batches, suppression, corrected values and new confirmation after withdrawal. An interrupted write that already began retains its existing transactional semantics.
- Reviewed `e16f2d4f`. Two overlapping runs covered 294 distinct cases, including `tests/heartbeat/test_jargon_evidence.py` and migration checks. Eligible replacements restore support at the original threshold and at capacity. Old decisions remain available for audit. A workbench performance check found repeated validation of the same records, included in P2.

### P1

- Reviewed `d9a83133`. All 156 focused tests passed, including 13 new cases. A second withdrawal check between observation and extraction prevented a disappearing tenth message from triggering a request. Verified temporary routes, numeric collisions, legacy pointers and independent session cancellation.
- Reviewed `43d600c4`, `3e3d882f` and `7a3a571e`. The image-note group passed 205 tests and the picture browser and API group passed 22. A mobile replay opened two different photos with no vector IDs. The Planner and Replier saw each distinct attachment description once, including identical descriptions attached to different pictures. Truncated and off-page reply targets retained the full material. Generated attachment placeholders cannot justify a fact.
- Reviewed `4bd64c93`. A combined 108 tests passed for indexing, model routes, inbox and picture APIs. Validated stable similarity IDs through a model change, duplicate attachment positions, support for secondary routes, late completions, opt-outs, invalid vectors and retry intervals. Console checks passed 365 tests and verified 182 packaged files.

Counts above overlap. Navigation follow-up, P2 and the integrated run remain pending.
