# Phase 3 supplement · Memory and learning reliability

Status: Navigation and lookup changes reviewed. Diagnostics and integrated checks in progress.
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
4. Recheck withdrawn language evidence at inference and decision time. A withdrawn fragment must never return to a model through old evidence or a stale previous meaning. Only valid evidence can qualify for inference and recall. If a decision lost support, allow a fresh decision once enough valid examples exist. Preserve audit history, existing model gates, global corpus semantics and original consent checks. Verify withdrawal both between batches and during inference. If the last open slot is filled and the inference fails before recording a decision, a newly extracted matching example must still trigger evaluation of the eligible set. Keep the limit of 100 active examples. No repeated inference on an already judged set or an identical replay. Check each current source once per term when deciding whether a batch fits. Recheck selected jargon at each Planner, delegated reasoning and Replier request boundary. Cover a source withdrawn between tool calls and another withdrawn during reply preparation. Revalidate only selected terms, including the meaning shown. Queued delegated results, status lookups and their retained history must still respect withdrawals after completion. Keep the selected evidence in memory and avoid changes to the public payload. Verify both successful delivery and rejection of stale results, including memory queries made during the delegated task.
5. In conversation planning and delivery track profile hits as well as summaries. Revalidate current effective profile text including changes beyond the display prefix, ownership and authorization before reuse, including explicit, prefetched and mixed-speaker paths. Keep the 180-character display limit. A 181-character current profile remains usable. Check full versions of long summary facts and paragraphs as well. A correction after character 180 must invalidate an earlier result even when the visible excerpt stays the same. Check text, graph and vector paths without changing the source key or display length. A changed or revoked one must not reach the next model request. Include the separate brief profile block. Recheck the owner and displayed sources if an account is unlinked after the Planner saw the brief, including the handoff to the Replier and delegated work. Changes to an omitted profile must not cancel the round. Follow explicit `query_memory` results carried in `PlannerContinuation` through lobby and conversation navigation. Verify previously displayed and pending results on every resumed call, including paged or retained tool history. Stop the affected round when a source is stale, and keep valid history, tool limits and reinforcement unchanged. Check delegated memory queries for the same issue.

### P1 · Learning and image memory

1. Filter unavailable learning samples before applying the twenty-message expression limit and ten-message threshold. Retire permanently invalid pending samples, preserve valid samples on failure or cancellation and honor the cooldown. Session changes may cancel only that session's learning task. Resolve online evidence by its actual source key and route for curation, including group jargon counts. Cover colliding inbox and timeline IDs and legacy observations. Resolve consumed, scope-bound aliases before selecting the first twenty. An ineligible replay with a different record ID cannot occupy a slot or consume an unprocessed legacy original. Keep distinct originals with equal numeric IDs separate through extraction and acceptance. A collision must never shorten a qualifying request below ten, misattribute an observation or discard an unprocessed sample. Count a legacy and current projection of the same verified original only once. Preserve different originals with the same text.
2. Show saved incoming images on Image Memory without requiring a vector. Search verified captions, conversation names and attachment identifiers. Preserve archive status, authorization, paging, imported images, source links and similarity for indexed rows only. Explain unavailable similarity in Chinese on the existing page. Reuse each completed description once in conversation context. Pass ordinary picture descriptions as labeled, untrusted context tied to their actual message and attachment when summarizing. Never treat an image caption alone as human confirmation, use hidden catalog labels, or call vision again for summarization.
3. Rebuild stale incoming image vectors on demand and during background work when the configured embedding space changes. Keep existing similarity IDs stable, compare only compatible vectors, and guard against stale completions. Preserve backoff, throttling and opt-outs. Verify with deterministic image bytes, fake embeddings and a configuration change.

### P2 · Performance and diagnostics

1. Filter paragraph and jargon candidates before expensive source verification. Restrict summary rechecks to the requested sources, including every fact in a selected paragraph. Preserve edits, disabling, corrections, current provenance, Unicode matching, ranking and global learning semantics. Check query work and compare synthetic no-match lookups at 100, 1,000 and 5,000 entries. Keep timings informational and assert behavior and operation counts. A 5,000-paragraph replay also found 5,000 source checks on an empty vector space and on graph misses. Limit verification there too, retaining live ranking, fingerprint checks, same-scope graph edges and two-hop results. On the learning workbench, avoid rechecking every term on a ten-row unfiltered page and avoid verifying unrelated terms on a text miss. Keep filtered totals and visibility correct. A 100-conversation replay found 3,170 unnecessary evidence checks on an idle summary scan. Select a ready scope before loading its prior references. Preserve the same cursor, complete authorized references, fairness and commit-time rechecks. If the cursor changes during selection, discard obsolete material.
2. Reuse existing state and console surfaces to show why recall, consolidation or learning waited, was rejected, or produced fewer entries. Give actionable Chinese status text. Explain the separate recall limit and quiet-hour condition in the corresponding setting hints. Show only reason categories and aggregate counts. No conversation text, identifiers or new activity logs. Expose picture indexing status alongside the affected item. On the existing overview and Monitor state text, distinguish recall candidates from included results, explicit queries from automatic recall, and insufficient space from a lack of matches. Give the last substantive consolidation outcome and its current scheduling gate, including nighttime, optional budget, cooldown and short-window waits. For learning, show separate expression and jargon queue counts and explain the applicable threshold, cooldown, consent, missing model or retained work. Read only in-memory status on the heartbeat thread.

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

### Navigation and P2 lookups

- Reviewed `44815cb9` after a synthetic replay exposed a withdrawn profile in the lobby. Six cases failed on the old path. The revised suite passed all 11 continuation cases and 183 broader checks, including valid continuations, paged results, delegated work and revoked sources. The replay stopped before the next lobby request.
- Reviewed `b67ffd64` and `835d3ea8`. The focused groups passed 163 language and 255 retrieval tests. The operation-count assertions in [summary lookup](../../tests/heartbeat/test_summary_lookup_work.py) and [jargon lookup](../../tests/memory/test_jargon_lookup.py) run against synthetic sources. A separate cosine ranking calculation agreed on all 1,512 combinations of query, limit, content type, speaker, time and evidence state. Counts across development runs overlap.

#### Lookup measurements

Local temporary SQLite databases held one fact per paragraph or four separate inbox observations per accepted term. Each keyword miss is the median of three timed runs after a warm-up. The numbers below are milliseconds, measured before the repairs and after the corresponding P2 change. These are local measurements with fabricated data. They exclude model calls and network time.

| Entries | Paragraph miss before → after | Jargon miss before → after | Recheck one paragraph before → after, single run |
|---:|---:|---:|---:|
| 100 | 7.1 → 2.3 | 22.5 → 2.9 | 6.2 → 2.1 |
| 1,000 | 50.2 → 3.3 | 135.2 → 5.4 | 51.1 → 1.9 |
| 5,000 | 242.3 → 8.3 | 683.1 → 18.6 | 226.3 → 2.2 |

At 5,000 entries, paragraph and jargon misses went from 5,000 and 20,000 original-message checks respectively to zero. Rechecking one paragraph took one check. A unique term required four. On the learning workbench, a ten-row unfiltered page went from 60,000 checks after P0 to 40 after P2. A text miss took zero.

A graph miss and a query against an empty vector space each went from 5,000 original checks to zero. Single runs took 295.7 → 43.6 ms and 408.6 → 2.6 ms respectively. Among 4,999 equally ranked vectors, three valid top results took three source checks. When every source was withdrawn, the search correctly examined all candidates and returned none. Arbitrary substrings and graph relationships can still require a scan. Filters that depend on current evidence still require validation.

### Diagnostics and follow-up checks

- Reviewed `3044e2e8` and `36cbedd8`. A combined 214 tests passed, including status through the overview API, consent, thresholds, cooldowns, empty and rejected searches, repeated source keys, partial failures and paging. A wider run had exposed two early-return checks whose order had changed. The original order and the unmodified budget regression tests now pass. The linked-profile test covers both a long working context with the default allowance and a genuinely constrained allowance.
- Reviewed `c97b5701`. Four new scan regressions failed before the fix. All five scan tests and the broader 152-test group passed. An authorized synthetic corpus contained 100 groups with 1,585 accepted facts. With every group up to date, the scan went from 3,170 source checks to zero and from 1,017.8 to 9.8 ms. With one group ready, it went from 3,170 checks to two and from 990.6 to 13.0 ms. Times are medians of three runs. A withdrawal, a permission change or a competing cursor update during selection prevents reuse of the stale window.
- Reviewed `e85889b4` and `4d22f168`. The focused mixed-source group and related tests passed 61 cases. Two different messages can have the same numeric ID, while two records can represent one original. Verified both conditions through extraction, quality checks, word frequencies and storage. A replay with nine distinct originals cannot reach the threshold by presenting one of them twice. Eight separate close-and-reopen checks covered both replay directions, both learning kinds and equal or unequal IDs.
- Upgraded a populated temporary SQLite database from `0022_qzone_messages` using the normal migration entry point. Verified that the backup retained the previous schema and decision. After withdrawing one supporting message, a valid replacement restored the term with four current keys and preserved both decisions. Three reopens retained those keys. A further withdrawal hid the term. SQLite integrity and foreign-key checks passed. The live database was never opened.
