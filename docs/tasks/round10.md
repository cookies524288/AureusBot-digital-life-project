# Phase 3 · Round 10 · Heartbeat ownership and delivery

Status: Planned · P1 · R119–R123

Design: [D502](../10-decisions.md), D312, D382, D389–D390, D432, D437, D494–D495 and D497–D501. See [Round 9](round9.md) for shared fixtures and the accepted memo contract.

## Read First

- [Interaction context](../02-architecture.md#shared-interaction-context), [delivery](../handbook/behavior.md#incoming-messages-and-delivery), [runtime](../handbook/backend.md#runtime-and-extensions) and [QQ regressions](../../AGENTS.md#qq-regression-checks).
- [Heartbeat](../../aureus/heartbeat/main_loop.py), [HeartbeatDeps](../../aureus/heartbeat/deps.py), [ConversationDeps](../../aureus/heartbeat/conversation_deps.py), [thought_slot](../../aureus/heartbeat/thought_slot.py), [outcomes](../../aureus/heartbeat/heartbeat_outcomes.py) and [navigation](../../aureus/heartbeat/heartbeat_navigation.py). Follow each bound method to the actual caller.

## Goal and Acceptance

Make it possible to review cancellation, adopting a reply, delivering it and moving to another conversation independently. Keep the same observable state transitions and order of effects.

At `5fc5b6d6e` the Heartbeat class defines 18 methods directly and binds 204 functions from 18 modules. `_collect_outcome` spans 725 lines. Navigation touches roughly 32 private host members and its file reaches 901 lines. Record the counting method and the pre-change values again on the implementation parent.

| ID | Owner and deliverable | Acceptance |
|---|---|---|
| R119 | Lifecycle and dependency inventory | Map each binding to its defining module, actual callers, reads, writes and retained compatibility reason. Capture ordered traces for the cases below. |
| R120 | Finished-task collection | One owner takes a matching finished task. Cancellation, maintenance transfer, failure and non-reply results finish exactly once. |
| R121 | Adoption and delivery | Separate eligibility checks, outgoing material and receipt settlement. A stale target cannot be sent to. Only confirmed effects are settled. |
| R122 | Planner navigation | Separate window state from rendering, starting a turn and executing lobby actions. D312 passes for changed Heartbeat files. |
| R123 | Public surface and joint replays | Move internal calls to their owners, retire obsolete bindings, justify remaining ones and compare with R119. Test Web, QQ and shutdown together. |

## Change Summary

- Keep `main_loop.py` responsible for assembly, scheduling, the beat lock and supported entry points. Preserve `Heartbeat.from_deps` and established construction paths. Group collaborators by the existing dependency objects.
- Keep task acquisition and the cleanup boundary explicit in `heartbeat_outcomes.py`. Dispatch existing result types to existing owners. Extract cohesive reply preparation and receipt responsibilities where an existing owner cannot absorb them.
- Keep `PlannerNavigation` authoritative for the current entry, generation, wait and continuation state. Reuse its pages, directory, dispatch recorder and motive review. Supply only the reads or actions needed by extracted collaborators. Update handbook links when owners move.

## Interfaces

| Boundary | Inputs | Outputs and lifetime |
|---|---|---|
| `_collect_finished_thought` → `_take_and_collect` | Current `_Thought` identity, completion and selected recall | Revalidate while ownership is still revocable. `thought_slot.take_finished` claims a matching task once. A replacement remains untouched. |
| Result dispatch | Claimed task, typed result or original exception, trace | Route cancellation, timeout, selection, summary, consolidation, persona, diary, reflection, exploration, maintenance and foreground results to their existing effects. Preserve error propagation. |
| Reply preparation | Selected target, plan, source references, current permissions, recall and window generation | Produce the required delivery material or a specific discard reason. Keep the checks that must run again at send time callable. |
| Receipt handling | Accepted segments, acknowledged actions, captured generation and continuation budget | Track confirmation per original part, close pending work, schedule allowed follow-up and resume at most once after full confirmation. |
| Navigation | Authorized directory entry, Planner action, clock, current generation | Update state under its existing owner. Deliver snapshots to Web and Planner through supported accessors. |

Use the narrowest existing type at each boundary. An extracted helper taking the entire mutable Heartbeat object must document the specific ownership reason. Avoid a second mutable copy of foreground state.

## Configuration

Reuse `planner_max_rounds`, `planner_max_total_calls` and existing chat, recall, reply, image, fatigue and session switches. Exercise their current limits and disabled paths. Preserve the active clock and current scheduling semantics.

## Behavioral Details and Edge Cases

1. Pause recall validation after a task finishes. Clear the chat, revoke the route or replace the task. Releasing the read must neither claim a successor nor deliver the discarded draft. Preserve the original storage error when the read itself fails.
2. Exercise cancellation before completion, during collection and during maintenance handoff. Assert sticker selection is cancelled or transferred exactly once. Shutdown drains transferred tasks using existing ownership rules.
3. Test an edited or withdrawn original, changed memory source, revoked session, halted state and a destination switch between preparation and delivery. Keep acquired memories shared under D432. Check authorization at the action and current original at use time.
4. Exercise text only, action only, emoji only, text plus deferred sticker, partial delivery, duplicate acknowledgements and delayed callbacks. Compare actual channel payloads, timeline order, confirmed counts, feedback, costs and follow-up attempts. A failed tail cannot turn partial delivery into complete success.
5. Under D498, default stop and explicit continue must diverge only after confirmation. Exercise exhausted budgets, a newer window, delayed recheck and high fatigue. An old callback cannot close or resume the new window. Verify resting, returning to lobby and silent browsing.
6. Compare the D500 request context, title path, selected history, current page and tool trace before and after the move. Preserve D501 memo visibility separately from thought competition.

## Tests

Use deterministic events around adoption and receipts. Compare ordered effects and persisted rows through the public entry points. Extend the nearest suite only for missing cases.

| Area | Suites under `tests/heartbeat/` unless noted | Observable assertion |
|---|---|---|
| R119–R120 | `test_thought_slot.py`, `test_maintenance_progress.py`, `test_chat_window_clear.py`, `tests/test_guardrails.py` | One claimant, expected cleanup and correct successor after cancellation or handoff. |
| R121 | `test_adopted_recall.py`, `test_recall_continuation.py`, `test_dialogue_receipts.py`, `test_reply_continuation_receipts.py`, `test_wait_accounting.py` | Rejected material stays unsent. Duplicate receipts leave one effect and one eligible continuation. |
| R122 | `test_planner_navigation.py`, `test_navigation_activity.py`, `test_navigation_continuation.py`, `test_callback_priority.py`, `test_pseudo_cli_viewport.py` | Window ownership, budgets, title, pages and pending work match the recorded traces. |
| R123 | `tests/test_inbox_timeline_delivery.py`, `tests/web/test_chat_receipts.py`, the QQ matrix in AGENTS and `pytest -m qq_integration` | Decode synthetic OneBot outputs. Compare delivery, quote decisions, retraction, image handoff, GIF motion and post-delivery state. |

## Substeps

1. R119. Record the binding inventory and baseline traces in the review. Identify callers using the class through its public surface and callers using internal assignments.
2. R120. Isolate task lifecycle and non-reply dispatch. Keep acquisition and cleanup in one readable path. Rerun task and maintenance suites.
3. R121. Separate adoption checks first, then preparation and receipt handling in runnable slices. Compare full and partial delivery after each slice.
4. R122. Separate rendering and turn startup from navigation state. Move each read or write to the owner identified in R119. Verify navigation and dispatch together.
5. R123. Remove internal-only aliases after migrating callers. Record remaining bindings by owner, before/after counts and changed dependencies. Pass the inventory to [Round 12](round12.md).

## Self-Check

- [ ] Record the R119 and R123 inventories, reduced internal bindings and host-private dependencies, and a reason for each retained group.
- [ ] Verify sole ownership by `thought_slot` and compare pre/post ordering for every outcome category, including exceptions.
- [ ] Show the adopted, stale, partially confirmed and duplicate receipt traces including final window generation.
- [ ] Run the [shared checks](README.md#verification-and-evidence), QQ replays and D312. Record outstanding Web findings against Round 11 only.

## Known Pitfalls

Class assignments bypass the current direct method count. Moving a block to a module that still reaches every host field preserves the coupling. `await` during a source check allows a new owner to take over. Callback closures may outlive the window that created them.

## Out of Scope

Rewriting the scheduler, replacing asyncio, changing prompts or behavior budgets, introducing new memory isolation, rewriting every legacy entry point or adopting a new transport.

## Open Design Questions

Record any external caller that depends on a candidate private alias and the cost of retiring it. Keep compatibility until the decision is recorded. Any requested behavioral change discovered by trace comparison needs its own decision and reproduction.

## Acceptance Review

Pending. For each of R119–R123 record the owner, removed dependency, test trace, commit and D77 result. Reconcile retained bindings with Round 12 before closing the structural review.
