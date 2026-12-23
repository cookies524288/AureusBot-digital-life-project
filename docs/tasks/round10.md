# Phase 3 · Round 10 · Heartbeat ownership and delivery

Status: Complete · P1 · R119–R123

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

- [x] Record the R119 and R123 inventories, reduced internal bindings and host-private dependencies, and a reason for each retained group.
- [x] R120. The task-slot, draft, maintenance and activity suites verify single ownership, exception identity and cancellation order.
- [x] Show the adopted, stale, partially confirmed and duplicate receipt traces including final window generation.
- [x] Run the [shared checks](README.md#verification-and-evidence), QQ replays and D312. Record outstanding Web findings against Round 11 only.

## Known Pitfalls

Class assignments bypass the current direct method count. Moving a block to a module that still reaches every host field preserves the coupling. `await` during a source check allows a new owner to take over. Callback closures may outlive the window that created them.

## Out of Scope

Rewriting the scheduler, replacing asyncio, changing prompts or behavior budgets, introducing new memory isolation, rewriting every legacy entry point or adopting a new transport.

## Open Design Questions

Record any external caller that depends on a candidate private alias and the cost of retiring it. Keep compatibility until the decision is recorded. Any requested behavioral change discovered by trace comparison needs its own decision and reproduction.

## Acceptance Review

### R119 · Before extraction

`88c0aa2a1` → `529813e3d`. The parent has the same Heartbeat tree as `07366594f`. The [binding inventory](evidence/round10-bindings.md) uses the source at `07366594f`. Count direct function definitions in the class body and resolve each assignment to its module-level function, unwrapping `staticmethod`. This gives 18 direct methods, 204 assignments (3 static) from 18 modules. Of 47 public entry points, 44 have production references, two serve test drivers and one has no in-tree caller. Of 157 private bindings, 31 are local candidates, 57 have test references and 69 connect modules. The inclusive syntax-tree span of `_collect_outcome` is 725 lines. The 901-line navigation module touches 32 distinct private attributes on `host`, `self.host` or `heartbeat`. A call to another owner counts even when it only forwards an argument.

The five test groups above and supplemental suites reproduced three D501 fixture mismatches. Production exploration and its caller both accept `thought`. The lobby double and coordinator assertion still named `open_loop`. Aligning those two names preserved the empty-slot check, argument values and call count. The rerun passed 439, skipped zero, exit 0 with 90 SQLite adapter deprecation warnings. Reproduce from the root with the following command.

```text
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short tests/heartbeat/test_thought_slot.py tests/heartbeat/test_maintenance_progress.py tests/heartbeat/test_chat_window_clear.py tests/test_guardrails.py tests/heartbeat/test_adopted_recall.py tests/heartbeat/test_recall_continuation.py tests/heartbeat/test_dialogue_receipts.py tests/heartbeat/test_reply_continuation_receipts.py tests/heartbeat/test_wait_accounting.py tests/heartbeat/test_planner_navigation.py tests/heartbeat/test_navigation_activity.py tests/heartbeat/test_navigation_continuation.py tests/heartbeat/test_callback_priority.py tests/heartbeat/test_pseudo_cli_viewport.py tests/test_inbox_timeline_delivery.py tests/web/test_chat_receipts.py tests/heartbeat/test_draft_recall.py tests/heartbeat/test_thought_deadline.py tests/heartbeat/test_conflict_receipts.py tests/heartbeat/test_autonomous_reflection.py tests/heartbeat/test_exploration_flow.py tests/heartbeat/test_learning_progress.py tests/heartbeat/test_coordinators_isolation.py tests/heartbeat/test_consolidation_gates.py tests/heartbeat/test_interaction_journey.py
```

| Trigger and suite | Ordered baseline observations |
|---|---|
| `test_draft_recall`, hold the selected source check | Finished task stays in the slot → clear or revoke invalidates it → one interruption, no send, no reply reference. Storage failure leaves the slot empty and propagates the original exception or its cause. |
| `test_thought_slot` and `test_thought_deadline` | Replaced task rejects stale updates and claims. Maintenance takes the original task → cancellation count one → shutdown drains it or the late callback releases it. A deadline interrupts generation while already queued parts can finish. |
| `test_exploration_flow`, `test_autonomous_reflection`, `test_consolidation_gates` and `test_learning_progress` | Claim precedes outcome handling. Exploration finishes before thought settlement and lobby return. Reflection and consolidation finish through their owners. Completion of a background task leaves the next foreground turn available. |
| `test_reply_continuation_receipts` and `test_dialogue_receipts` | First text acknowledgment leaves one plan → duplicate final success queues one continuation → second plan carries the answer receipt. A failed tail clears pending navigation. Confirmation precedes feedback attribution. Re-entry increments the generation by one and leaves no old continuation. |
| `test_planner_navigation`, `test_callback_priority` and `test_interaction_journey` | The lobby releases its slot before exploration. New foreground work takes precedence over waiting callbacks. Session and lobby transitions carry dispatched history and the current viewport. |

D77 baseline review passed. Keep the unreferenced public `memos_snapshot` callable until compatibility is settled. R120–R123 must compare the same paths after extraction. R117 remains a separate maintainer choice under D503.

### R120 · Claim and dispatch

`529813e3d` → `a879e71d6`. D77 passed. `_collect_outcome` now spans 87 lines. The [slot](../../aureus/heartbeat/thought_slot.py) retains the task until the selected-source check finishes. [Collection](../../aureus/heartbeat/heartbeat_outcomes.py) claims it by identity, handles interruption first and passes completed work to the [activity owner](../../aureus/heartbeat/activity_outcomes.py). Each handler selects the current store and event hub at dispatch. The 516-line foreground path is the input to R121.

The [successor test](../../tests/heartbeat/test_draft_recall.py) paused validation, handed the original to maintenance and completed a same-named successor. Releasing the first check produced one interruption, zero old sends, then one new send and reference. [Slot tests](../../tests/heartbeat/test_thought_slot.py) preserved the original failure object and cancelled an untransferred sticker selection once on cancellation, exception, interrupted settlement and text delivery. The old text path cancelled it twice. Clearing the trace's ownership on cancellation removed the duplicate request.

The R119 command passed 444 after adding five tests. The isolated review matched with 90 SQLite warnings. The supplemental run passed 254 with 232 SQLite warnings. Both exited 0 with zero skips. Use the same pytest options for `test_autonomous_inbox.py`, `test_inbox_attention.py`, `test_diary_flow.py`, `test_persona_growth_flow.py`, `test_nightly_reflection.py`, `test_profile_refresh.py`, `test_working_memory.py`, `test_daytime_consolidation.py`, `test_memory_summary.py` and `test_language_maintenance.py` under `tests/heartbeat/`. Ruff, Pyright and 11 import contracts passed. D312 findings remain assigned to R122 and R125.

### R121 · Adoption, delivery and receipt settlement

**Adoption.** `a879e71d6` → `4d653f715`. [AdoptedReply](../../aureus/heartbeat/reply_adoption.py) holds the selected original and the actual residence after applying the plan. Source rejection, target membership, current history, window generation and permission checks precede delivery preparation. The host retains the live permission, interruption and window callbacks. A rejected proposal produces no outgoing message. A stopped or disabled destination suppresses outstanding parts after zero or one confirmed segments. Existing confirmation remains visible.

D77 passed the adoption slice. Run the R121 five files plus `test_conflict_receipts.py`, `test_reply_outbox.py`, `test_navigation_continuation.py` and `test_thought_slot.py` under `tests/heartbeat/` with the R119 flags. Both the implementation and independent review passed 109, skipped zero, exit 0, 67 SQLite warnings. Four new session-disable and halt cases also passed against R120. The expanded run passed 280 and failed two legacy initiative expectations, also reproduced on R120. Recheck shared source invalidation during generation and independent queued destinations separately under D433 and D500.

**Preparation.** `4d653f715` → `de4e9e9f0`. [Delivery preparation](../../aureus/heartbeat/reply_preparation.py) freezes the clear guard before asynchronous authorization. It prepares the actual segments and their source metadata, rechecks any selected motive, records the draft and reserves the contact receipt. Sticker selection transfers only after registration succeeds. Per-part checks still read the live route, grant, residence, original, history and clear state. A successful typo recall changes history, so a resend checks the incoming original. The host supplies the live channel and defer callbacks.

D77 passed. The adoption command plus `test_reply_splitting`, `test_reply_reconciliation`, `test_emoji_followups`, `test_emoji_selection`, `test_typo_generator`, `test_initiative_unhanded` and `tests/channels/test_sticker_play_replay.py` passed 277 twice (172 warnings). The 14-file QQ matrix passed 370 (256 warnings). `-m qq_integration` passed 333 (8,874 deselected, 446 warnings). All exited 0 with zero skips. Ruff, Pyright, all 11 dependency contracts and D312 passed on the integration tree with R122 and R125 present.

**Receipts.** `de4e9e9f0` → `902decd4`. [ReplyProgress and reply_receipt](../../aureus/heartbeat/reply_receipts.py) track original text segments and standalone effects. The receipt reads live arrivals, deferred writers and window ownership on the host. A duplicate acknowledgment leaves one continuation. A failed tail, new arrival or either exhausted planning budget prevents resumption. A confirmed text with a pending tail keeps its first effects. [Destination tests](../../tests/heartbeat/test_proactive_multitarget.py) cover both clear operations. Independent queued work and drafts without selected evidence survive another destination’s clear. A stale acquired source invalidates the draft without cost. A new plan may send.

[Delayed waits](../../tests/heartbeat/test_reply_continuation_receipts.py) reproduced a race between confirmation and flushing channel records. Re-entering the same key changed a new 30-second wait to 5 seconds and opening another key reset page 2 to 0. Check the original generation at local wait execution. Both new windows now keep their own state. The independent QQ timer still registers 5 seconds. D77 passed. The R119 set passed 450 before the guard. After the guard the R119 flags with `test_reply_continuation_receipts.py`, `test_wait_accounting.py`, `test_proactive_multitarget.py`, `test_chat_window_clear.py` and `test_dialogue_receipts.py` passed 62 (47 warnings, zero skips, exit 0). See R123 for combined verification.

### R122 · Navigation ownership

`902decd4` → `e9a6dca80`. [PlannerNavigation](../../aureus/heartbeat/heartbeat_navigation.py) owns entry, generation, wait and continuation. [Rendering](../../aureus/heartbeat/navigation_render.py) takes explicit display inputs. [Lobby startup](../../aureus/heartbeat/navigation_lobby.py) reads live strategy, thoughts, memos, reflection and pending input before requesting the shared thought slot. The action executor receives capabilities for the selected action. Window changes retain both inspection notifications.

Count private attribute nodes in the Python syntax tree on `host`, `self.host`, `heartbeat`, `navigation.host` and `self.navigation.host`. The main file fell from 901 to 770 physical lines with 40 direct methods. Distinct attributes and total references fell from 32/99 to 22/48. Including `navigation_*.py`, the counts fell from 49/185 to 42/105.

D77 passed. The [native viewport suite](../../tests/test_inbox_native_viewport.py) reproduced a pre-existing D500 mismatch on the parent. Page text belongs on the current screen and the tool receipt references it. Verified both full sequences (2 and 10 entries), a single current page, the selected text and the actual recall target. All 22 passed. The R122 suites with viewport, handoff and notification coverage passed 134 with zero skips. See R123 for the combined run.

### R123 · Supplemental replay fixtures

`e9a6dca80` → `3376d217d`. The [legacy QQ](../../tests/heartbeat/test_legacy_qq_receipts.py) and [agenda](../../tests/heartbeat/test_agenda_flow.py) tests reproduced four earlier failures (25 passed, exit 1), including on R120. Inspecting `_result_metadata` confirmed the additional `action_memory` receipt. The equality check now covers all seven fields and the original message ID and answer status for live, recovered and expired cases. D500 sends the agenda once in the Planner prompt and once in the preceding user messages for the Replyer. The current task omits the duplicate. Exercise both enabled and disabled states. D77 passed. Both runs with the R119 flags passed all 29, exit 0, zero skips.

### R123 · Final binding comparison

`3376d217d` → `adfa13042`. D77 passed. The R119 extraction on the final class gives 18 direct definitions, 173 assignments (2 static) and 47 public bindings. The 31 removed names match the `local` rows exactly. Their defining modules call the functions directly, binding the receiver for callbacks. The original 69 shared and 57 fixture bindings remain private. Five shared bindings also serve as test seams. Keep the receiver for cross-module calls, instrumented fixtures and the 47 established public operations including `memos_snapshot`. See the [per-function inventory](evidence/round10-bindings.md) for individual roles.

| Module | R119 | R123 |
|---|---:|---:|
| `focus_runtime` | 12 | 11 |
| `heartbeat_channels` | 17 | 16 |
| `heartbeat_controls` | 5 | 5 |
| `heartbeat_delivery` | 10 | 10 |
| `heartbeat_idle_tasks` | 7 | 7 |
| `heartbeat_inbox` | 29 | 26 |
| `heartbeat_indexing` | 11 | 8 |
| `heartbeat_judgments` | 14 | 12 |
| `heartbeat_learning` | 15 | 13 |
| `heartbeat_lifecycle` | 16 | 10 |
| `heartbeat_navigation` | 1 | 1 |
| `heartbeat_observation` | 16 | 13 |
| `heartbeat_outcomes` | 2 | 2 |
| `heartbeat_rounds` | 13 | 11 |
| `heartbeat_social` | 14 | 8 |
| `heartbeat_trace` | 18 | 17 |
| `heartbeat_typo_delivery` | 3 | 2 |
| `subagent_callbacks` | 1 | 1 |

Replayed the R119 paths with the following expanded set in an isolated Windows checkout. Before the final wait guard, 1,225 passed with 585 warnings and the QQ integration selection passed 333 with 446 warnings. The revised wait path passed the 62-case check above. The R119 suite passed 453 (97 warnings), the delivery extension 291 (197 warnings), the QQ matrix 370 (256 warnings) and `-m qq_integration` 333 (8,893 deselected, 446 warnings) after that guard. Each exited 0 with zero skips. The replays preserve Web receipts, QQ native payloads, quote decisions, vision handoff, GIF motion, continuation budgets and shutdown ownership.

```text
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short --disable-warnings tests/heartbeat/test_thought_slot.py tests/heartbeat/test_maintenance_progress.py tests/heartbeat/test_chat_window_clear.py tests/test_guardrails.py tests/heartbeat/test_adopted_recall.py tests/heartbeat/test_recall_continuation.py tests/heartbeat/test_dialogue_receipts.py tests/heartbeat/test_reply_continuation_receipts.py tests/heartbeat/test_wait_accounting.py tests/heartbeat/test_planner_navigation.py tests/heartbeat/test_navigation_activity.py tests/heartbeat/test_navigation_continuation.py tests/heartbeat/test_callback_priority.py tests/heartbeat/test_pseudo_cli_viewport.py tests/test_inbox_timeline_delivery.py tests/web/test_chat_receipts.py tests/heartbeat/test_draft_recall.py tests/heartbeat/test_thought_deadline.py tests/heartbeat/test_conflict_receipts.py tests/heartbeat/test_autonomous_reflection.py tests/heartbeat/test_exploration_flow.py tests/heartbeat/test_learning_progress.py tests/heartbeat/test_coordinators_isolation.py tests/heartbeat/test_consolidation_gates.py tests/heartbeat/test_interaction_journey.py tests/heartbeat/test_reply_outbox.py tests/heartbeat/test_reply_splitting.py tests/heartbeat/test_reply_reconciliation.py tests/heartbeat/test_emoji_followups.py tests/heartbeat/test_emoji_selection.py tests/heartbeat/test_typo_generator.py tests/heartbeat/test_initiative_unhanded.py tests/channels/test_sticker_play_replay.py tests/heartbeat/test_proactive_multitarget.py tests/heartbeat/test_lobby_motive_adoption.py tests/heartbeat/test_residence.py tests/heartbeat/test_proactive_entry_identity.py tests/test_inbox_native_viewport.py tests/heartbeat/test_memory_clear.py tests/heartbeat/test_focus_lifecycle.py tests/test_quote_distance_realtime.py tests/organs/test_vision_messages.py tests/cli/test_maibot_emoji.py tests/channels/test_gif_normalize.py tests/channels/test_native_chat_actions.py tests/channels/test_qq_components.py tests/channels/test_qq_private_quotes.py tests/heartbeat/test_background_image_runtime.py tests/heartbeat/test_image_reindex.py tests/heartbeat/test_image_description_worker.py tests/heartbeat/test_reply_image_handoff.py tests/heartbeat/test_vision_selection.py tests/heartbeat/test_vision_image.py tests/heartbeat/test_vision_flow.py tests/heartbeat/test_main_loop.py tests/heartbeat/test_heartbeat_assembly.py tests/web/test_web_pseudo_cli_api.py tests/web/test_live_round_api.py
```

Ruff format and lint, Pyright, D311, both contract checks and all 11 import contracts passed. The Heartbeat findings are clear. D312 passes across the integration tree with R125 present. The two remaining pre-R125 Web findings belong to Round 11. Live observations remain with the maintainer.
### R121 · J07 follow-up

At `501acd38b` an HTTP batch removal between the final successful resource read and ownership transfer left no searchable source but still produced one send and one citation. In `c63aeb06c` the memory owner checks selected resources across overlapping maintenance commits. The Heartbeat claims the exact original slot synchronously after the last check. This covers instances in the same process resolving the same database path. Direct SQL and other processes retain snapshot semantics.

The two store and two HTTP reproductions passed in 3.09 seconds with no send, no citation, one interruption and no leftover task on withdrawal. [Regression coverage](../../tests/heartbeat/test_draft_resource_changes.py) includes rollback, commit refusal, read failure, cancellation, replacement, independent writes, bundles and observer errors. The isolated file passed 27 in 8.19 seconds. The integrated selection below passed 260 with five warnings and zero skips in 46.44 seconds, exit 0, with the fixed source from R132. D77 accepted the commit ordering and task ownership.

```text
uv run --offline --no-sync python -B -X utf8 -m pytest -p no:cacheprovider -q -rs --tb=short --disable-warnings tests/common/test_sqlite.py tests/common/test_sqlite_pool.py tests/common/test_sqlite_store.py tests/common/test_write_queue.py tests/heartbeat/test_draft_resource_changes.py tests/heartbeat/test_draft_recall.py tests/heartbeat/test_thought_slot.py tests/heartbeat/test_maintenance_progress.py tests/heartbeat/test_chat_window_clear.py tests/heartbeat/test_recall_continuation.py tests/memory/test_memory_index.py tests/memory/test_memory_correction_and_reinforcement.py tests/memory/test_graph_query.py tests/memory/test_bundle_generation.py tests/memory/test_bundle_interop.py tests/web/test_resource_api.py tests/web/test_memory_graph_api.py tests/web/test_memory_operations_api.py tests/web/test_memory_transfer_api.py tests/test_guardrails.py
```
