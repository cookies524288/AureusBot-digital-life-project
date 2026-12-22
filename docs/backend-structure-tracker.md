# Round 7 · Backend structure and lobby delegation

**R80–R97 implemented · D494 · Phase 3 · D77 reviewed**

The maintainer selected Option B. The lobby delegate now receives an explicit no-memory binding. All 23 selected keys meet the default thresholds. The [joint results](#joint-results) distinguish the two known J13 failures from new regressions. The [performance comparison](#measured-workloads) uses offline fixtures. See the [review record](#final-review-record) and task evidence for measured outcomes.

[Decision log](10-decisions.md) · [Roadmap](08-roadmap.md#L349) · [Handoff](handoff.md) · [Task format and D77](tasks/README.md) · [Round 6 evidence](cross-system-tracker.md#integrated-review) · [QQ counterexamples](tasks/qq-regression-audit.md)

## Scope and evidence

The static comparison uses production Python under `aureus/` and the unchanged [D312 rule](../scripts/check_backend_guardrails.py) and [historical caps](../scripts/backend_guardrails_baseline.json). Measure by path and qualified symbol. Count physical lines, directly defined methods and declared arguments following the checker's receiver convention. A file and its class or function can fail separately.

| Source revision | Python files | Above defaults | Failing files / classes / functions | Blocking keys | Distinct affected files |
|---|---:|---:|---:|---:|---:|
| Round 6 `0f10d48ae` | 525 | 36 | 13 / 3 / 4 | 20 | 15 |
| Round 7 start `4d470597b` | 532 | 38 | 15 / 3 / 5 | 23 | 18 |
| Integrated `23b4b927a` | 553 | 13 | 0 / 0 / 0 | 0 | 0 |

At the start of Round 7 all 20 prior keys remained. D479 and the QQ quote change brought delivery from 874 to 910 lines. Adaptive context wiring moved the main loop from 1050 to 1058 lines and the proactive constructor from 12 to 13 parameters. The 15 other above-default measurements still fit their historical caps. The limit for each unlisted key is 900 lines, 40 methods or 12 arguments. Preserve D312. No bulk baseline refresh.

**F01 · P1 · original failure.** At `3d61fdf69` the [lobby](../aureus/heartbeat/conversation_planning.py) passed a bare dispatcher to [SubagentRunner.run](../aureus/heartbeat/subagent.py). The child omitted the required retrieval argument. Both completion formats failed before the first child call. [R80](tasks/R80.md) bound the existing lobby no-op explicitly. The [dispatcher](../aureus/heartbeat/planner_tools.py) requires [PlannerOperations](../aureus/heartbeat/planner_tool_queries.py) even after R95. Conversation delegates retain their own access and budgets. D432 shared memory and privacy rules are unchanged. This is internal D339 delegation.

## Finding ledger

| Functional finding | Owner | Completion evidence |
|---|---|---|
| F01 | [R80](tasks/R80.md) | Reproduced lobby binding failure, passing delegation and both conversation controls. Replayed after R95 and R96 and in the integrated suites. |

Cap gives the gate at the start of Round 7. Final gives the integrated measurement. Task records include receiving symbols. The task links below contain baseline code locations, test files and expected assertions.

| ID | Production file or symbol under `aureus/` | Start | Cap | Goal | Final | Owner |
|---|---|---:|---:|---:|---:|---|
| S01 | `heartbeat/conversation_planning.py` | 1093 | 900 | ≤900 | 724 | [R96](tasks/R96.md) |
| S02 | `heartbeat/planner_tools.py` | 1086 | 900 | ≤900 | 884 | [R95](tasks/R95.md) |
| S03 | `heartbeat/conversation_recall.py` | 1053 | 900 | ≤900 | 800 | [R94](tasks/R94.md) |
| S04 | `channels/qq.py` | 1144 | 1003 | ≤900 | 808 | [R93](tasks/R93.md) |
| S05 | `heartbeat/heartbeat_navigation.py` | 1020 | 900 | ≤900 | 822 | [R91](tasks/R91.md) |
| S06 | `memory/expression_index.py` | 1074 | 986 | ≤900 | 881 | [R84](tasks/R84.md) |
| S07 | `heartbeat/inbox_store.py` | 1003 | 921 | ≤900 | 784 | [R88](tasks/R88.md) |
| S08 | `heartbeat/context.py` | 954 | 912 | ≤900 | 693 | [R90](tasks/R90.md) |
| S09 | `heartbeat/conversation_round.py` | 941 | 900 | ≤900 | 836 | [R87](tasks/R87.md) |
| S10 | `organs/http_transport.py` | 939 | 900 | ≤900 | 855 | [R82](tasks/R82.md) |
| S11 | `people/history.py` | 1337 | 1322 | ≤900 | 827 | [R85](tasks/R85.md) |
| S12 | `heartbeat/heartbeat_delivery.py` | 910 | 900 | ≤900 | 755 | [R92](tasks/R92.md) |
| S13 | `heartbeat/planner_tool_catalog.py` | 906 | 900 | ≤900 | 748 | [R86](tasks/R86.md) |
| S14 | `heartbeat/main_loop.py` | 1058 | 1053 | ≤900 | 894 | [R97](tasks/R97.md) |
| S15 | `web/resource_api.py` | 901 | 900 | ≤900 | 776 | [R83](tasks/R83.md) |
| S16 | `heartbeat/heartbeat_navigation.py::PlannerNavigation` | 45 | 40 | ≤40 | 38 | [R91](tasks/R91.md) |
| S17 | `heartbeat/inbox_store.py::InboxStore` | 47 | 42 | ≤40 | 38 | [R88](tasks/R88.md) |
| S18 | `memory/index_store.py::MemoryIndexStore` | 41 | 40 | ≤40 | 37 | [R81](tasks/R81.md) |
| S19 | `heartbeat/context.py::build_plan_prompt` | 21 | 18 | ≤12 | 12 | [R90](tasks/R90.md) |
| S20 | `heartbeat/planner_tools.py::dispatch_planner_tools` | 20 | 18 | ≤12 | 11 | [R95](tasks/R95.md) |
| S21 | `heartbeat/context.py::build_reply_request` | 20 | 19 | ≤12 | 12 | [R90](tasks/R90.md) |
| S22 | `heartbeat/initiative.py::decide` | 13 | 12 | ≤12 | 8 | [R89](tasks/R89.md) |
| S23 | `heartbeat/proactive_coordinator.py::ProactiveCoordinator.__init__` | 13 | 12 | ≤12 | 11 | [R89](tasks/R89.md) |

### Historical exceptions

Of the 15 initially nonblocking items, R90 reduced `build_system_context` to ten arguments and R93 reduced `QQChannel.__init__` to 12. The other 13 remain. Values below are start / cap.

- Files include `debug_restart.py` 1135/1135, `migration_schema.py` 1088/1088, `learning_workbench_api.py` 984/985 and `server.py` 1089/1133.
- The `PeopleDirectory` class has 51/62 direct methods. Its file already fits the default.
- Signatures include `create_app` 64/64, `register_resource_routes` 17/17, `build_system_context` 16/16, `QQChannel.__init__`, `ReplyOutbox.enqueue`, `PluginBackendHost.__init__` and `register_inbox_routes` each 15/15, `register_people_routes` 14/14, `QzonePlatform.__init__` and the nested learning listing each 13/13.

Leave unrelated exceptions for separate work. Watch receivers already close to 900 lines, especially `language.py` 898, `conversation_context.py` 897, `heartbeat_outcomes.py` 896, `inbox_queries.py` 895, `qzone_platform.py` 893 and `summary_store.py` 875. An existing exception cannot move to a new symbol.

## Task register

Each task records its current status and evidence. The prerequisite is the preceding integrated batch unless a narrower serial dependency is shown. Numbers in the acceptance column refer to this round only.

| Batch | Task | Scope | Findings | Joint acceptance |
|---|---|---|---|---|
| 0 | [R80](tasks/R80.md) | Repair synchronous lobby delegation | F01 | J01–J03 |
| 1 | [R81](tasks/R81.md) | Move consolidation operations to the summary index | S18 | J20 |
| 1 | [R82](tasks/R82.md) | Extract chat response conversion | S10 | J22 |
| 1 | [R83](tasks/R83.md) | Separate media resource reads | S15 | J24 |
| 2 | [R84](tasks/R84.md) | Separate expression ranking from index storage | S06 | J12, J13 |
| 2 | [R85](tasks/R85.md) | Separate profile reading and editing | S11 | J21 |
| 2 | [R86](tasks/R86.md) | Extract static Planner tool argument models | S13 | J05, J06, J25 |
| 3 | [R87](tasks/R87.md) | Extract conversation identity checks | S09 | J02, J11, J21 |
| 3 | [R88](tasks/R88.md) | Split inbox evidence and attention queries | S07, S17 | J11, J18–J20 |
| 3 | [R89](tasks/R89.md) | Group initiative conditions and reply dependencies | S22, S23 | J07, J19 |
| 4 | [R90](tasks/R90.md) | Separate prompt templates and group request inputs | S08, S19, S21 | J08–J10, J13, J15, J25 |
| 4 | [R91](tasks/R91.md) | Give page state a single navigation owner | S05, S16 | J06, J11, J18, J19 |
| 4 | [R92](tasks/R92.md) | Separate scheduled typo corrections from delivery | S12 | J16, J17, J23 |
| 5 | [R93](tasks/R93.md) | Separate QQ inbound enrichment and native action preparation | S04 | J11, J12, J14–J17, J23 |
| 5 | [R94](tasks/R94.md) | Extract candidate retrieval and ranking | S03 | J02, J03, J09–J13 |
| 5 | [R95](tasks/R95.md) | Narrow Planner dispatch and separate tool selection | S02, S20 | J01–J06, J09, J10, J25 |
| 6 | [R96](tasks/R96.md) | Separate conversation planning permissions and request assembly | S01 | J01–J10, J13, J15, J19, J25 |
| 6 | [R97](tasks/R97.md) | Extract heartbeat assembly and close Round 7 | S14 | J07, J18, J19, J23 and final J01–J25 |

## Integration order

```text
R80  reproduce and repair F01 separately
  ↓
R81  |  R82  |  R83       3 keys   → 20 remaining
  ↓
R84  |  R85  |  R86       3 keys   → 17
  ↓
R87  |  R88  |  R89       5 keys   → 12
  ↓
R90  |  R91  |  R92       6 keys   →  6
  ↓
R93  |  R94  |  R95       4 keys   →  2
  ↓
R96  →  R97               2 keys   →  0
  ↓
Integrated replay, baseline reductions and D77 closure
```

Counts are projections for the original keys. Start each batch on the reviewed merged parent. Use up to three independent worktrees for the parallel columns. The main session owns shared documents, the baseline, D77 review and serial local merges in numeric order. Each implementer owns the task's source, affected tests and task evidence. Coordinate shared test fixtures and handbook edits before merging. Apply a shared change once and recheck dependent branches on the new parent.

| Handoff | Dependency and reason |
|---|---|
| R80 → R95 → R96 | Keep the required child executor contract through signature migration and lifecycle extraction. R80 can bind on the existing line. |
| R83 → R84 → R94 | Settle media imports before moving shared expression helpers. Keep workbench visibility separate from recall. |
| R85 → R87 → R94 | Profile projection, speaker identity and candidate selection must agree on the same account and source. |
| R86 → R90 → R95 → R96 | Stabilize the catalog before prompt inputs, dispatch and request construction. These tasks share planning call sites. |
| R88 → R91 and R93 | Establish transaction and unread query boundaries before page navigation or channel enrichment moves. |
| R89 → R92 → R97 | These tasks edit main-loop wiring. Preserve the same live allowance map, due queue and heartbeat callbacks. |
| R91 and R92 → R93 → R96 | Lock navigation and first-text receipts before moving QQ actions. Recheck the merged Planner, recall and channel together. |

For R93–R95 keep channel, search and executor edits separate. If a caller overlaps, one task owns the migration and the other rebases its planned change on that result. Integrate R96 fully before starting R97. Use small runnable commits with a focused replay at each ownership transfer. Never merge a partial signature migration or a failing reproduction alone.

### Hold and recovery

Stop the affected increment on changed permissions, duplicate operations, budget drift, a stale source accepted, a new violation or an unexplained regression. Retain the failing synthetic case and record the owner, input and first differing boundary. Return it for revision under D77. Independent work may continue. Hold downstream consumers until their prerequisite passes. If a merged increment has to be backed out, undo only its reviewed commits in reverse dependency order with a normal revert and repeat affected checks. Preserve the F01 fix when rolling back a later extraction. Never reset the worktree, roll back application data or relax assertions to recover.

## Joint acceptance

The [results](#joint-results) record the integrated observations and test names for these scenarios. The last column names the lead tasks, with adjacent tasks responsible for checking their side of each contract.

| ID | Synthetic exercise | Required observations | Leads |
|---|---|---|---|
| J01 | Lobby delegates, child finishes, next parent stops | Exactly one summary reaches the same continuation. No conversation retrieval, private offer, recursive delegate, send or share. Disabled mode hides the tool. | R80, R95, R96 |
| J02 | Authorized synchronous conversation delegate, then revoke | Scoped evidence survives on the valid path. Lost authority prevents adoption. Recheck group owner and mixed-speaker restrictions. | R80, R87, R94–R96 |
| J03 | Background child while foreground switches and a sibling completes | Child retains its own query budget and origin. Recheck receipt in the correct conversation. Invalid siblings do not cancel valid ones. | R80, R94, R96 |
| J04 | Revoke permission before dispatch and after an effect | No blocked action begins. A completed effect is never reissued. Reject stale results and preserve the reason. | R95, R96 |
| J05 | Timeout or cancel while recording a tool | Exactly one terminal status per attempted action, correct cost and no duplicate retry. Preserve tool order for malformed inputs. | R86, R95 |
| J06 | Multi-round tool sequence across navigation and wait | Preserve result pairs, duplicate counters, query and time limits, continuation and explicit wait. | R86, R91, R95, R96 |
| J07 | Change effective model windows after initialization | Conversation, proactive, idle and focus resolve current limits from the same updated mapping. Preserve zero target, unknown route and explicit target behavior. | R89, R96, R97 |
| J08 | Hit the hard input ceiling with summary and new selections | Protect D489 priorities, allow resumable previews and fit the complete request. No partial compaction commit. | R90, R96 |
| J09 | Two equal text leaves, only one retained | Register only sources of the actual dispatched fragments. A preflight denial registers none. | R90, R94–R96 |
| J10 | Invalidate retained and trimmed material separately | Only invalid used evidence interrupts adoption. Keep a specific source reason and do not invent a failed query. | R90, R94–R96 |
| J11 | QQ withdrawal before first text, after focus and during history reads | Preserve acquired D490 working memory where allowed. Block withdrawn targets, live evidence and disallowed public drafts. Hard clear still invalidates. | R87, R88, R91, R93, R94 |
| J12 | Show groups, then recall with partial grants and stale vectors | Same 0.92 grouping, one valid selection per usage, no broader source or embedding permission. Preserve D492 partial sticker fields. | R84, R93 |
| J13 | Restart after synthetic jargon and expression learning | Compare both known recall-enabled variants and disabled controls by node ID, prompt and evidence. Record any changed outcome separately. | R84, R90, R94, R96 |
| J14 | Resolve forwarded images after an edit, withdrawal or higher notice | Preserve tickets, attachments, captions and identity. Reject stale completion. Verify original bytes and transmitted GIF motion. | R93 |
| J15 | Unresolved sticker at first Planner and Replyer dispatch | Check visual and text routes, D485 handoff, descriptions completed during planning and no wait for recognition. | R90, R93, R96 |
| J16 | Adjacent and distant private and group targets | Keep original quote policy through the first text, including slow planning and earlier nontext parts. | R92, R93 |
| J17 | Typo recall success, failure and permission loss before resend | Exact fake-clock delays, no resend after failure or revocation and no duplicate contact charge. | R92, R93 |
| J18 | Flip a page, clear, switch and reenter the same key | Reject late reviews and snapshots. Keep correct generation, through-ID, unseen counts and timeline anchors. | R88, R91, R97 |
| J19 | Overlap foreground work, reminder, callback, motive and patrol | One thought slot. Preserve wait, owner priority, explicit reminder opportunity, no duplicate lobby and first-contact vs sharing receipts. | R88, R89, R91, R96, R97 |
| J20 | Fail audited consolidation and replay the batch | Candidate, audit and cursor commit together. Same-transaction inbox evidence sees exclusions. Replays cannot advance twice. | R81, R88 |
| J21 | Change account, alias or source after profile preview | Recheck on apply and undo. Preserve manual override, evidence anchors, group trust and append-only history. | R85, R87 |
| J22 | Direct and streamed model response with interleaved calls, late usage and cancellation | Same parsed arguments, reasoning flag, usage, timeout classification, cancellation and close behavior. | R82 |
| J23 | Stop with focus activity, pending corrections, sends and index work | No new work after shutdown admission closes. Preserve ordered drain, cancellations, wake deadline and D381 terminal failure propagation. | R92, R93, R97 |
| J24 | Browse media and request bytes with authorized and invalid inputs | Preserve route list, session checks, response schemas, bounds, fallback order for existing sources, headers, path containment and errors. | R83 |
| J25 | Compare tool directory, prompt preview and dispatched monitor view | Preserve dynamic arguments, preset ordering, exact visible targets and redaction. A later page or memory change cannot alter the original monitor snapshot. | R86, R90, R95, R96 |

J24 and J25 extend the 23 audit scenarios to cover the Web and monitor contracts. Reuse existing assertions where equivalent. Also rerun the [24 Round 6 checks](cross-system-tracker.md#joint-acceptance) and its [four combined scenarios](cross-system-tracker.md#combined-scenarios) on the final revision. Map any renamed test by behavior. Keep the Round 6 J20 capacity observation separate from Round 7 J20.

## Shared gates

The following protocol was used for implementation and acceptance. See the [review record](#final-review-record) for actual results.

1. **Freeze the comparison.** Before changing runtime code, capture the actual parent commit, gate output, exception caps, test identities and synthetic behavior. Reconcile any drift from `4d470597b` by key. Record the failing F01 case against that parent. Compare the [two existing restart failures](tasks/expression-cluster-console.md#acceptance-review) in `tests/test_language_runtime.py::test_language_normal_inbound_across_group_and_private_after_restart` at the same revision. Reproduction on `07ee8cd10` is historical evidence only.
2. **Review each increment.** Use disposable fixtures, fake clocks and organs, offline dependencies and mock transports. No live accounts, external requests, personal data or real models. Preserve D432 shared recall with non-disclosure, owner-only identity, append-only timelines, clock injection and nonblocking heartbeat work. Run the task's linked suites with `uv run --offline --no-sync python -m pytest -q <paths>` and check the relevant joint assertions. Defer only cases whose other owners are pending and explicitly track them for integration. Check formatting, Ruff, Pyright, import contracts and changed documentation. Review live owners, actual side effects and long functions under D77.
3. **Measure structural progress.** Run `uv run --offline --no-sync python scripts/check_backend_guardrails.py` against the unchanged baseline after each increment. Until closure, compare the residual key set with the ledger and require the completed task's keys to clear. Reject new offenders, worsening unrelated debt, moved exceptions, catch-all argument bags, chains of forwarding methods, cosmetic trimming or a giant replacement function. Track spans of `_plan` (684), `dispatch_planner_tools` (808 including its nested 656-line round), `_send` (309), `Heartbeat.__init__` (449) and the resource registrar (733). Record actual caller and receiver measurements. No new numerical gate.
4. **Replay delivery.** For a QQ delivery or routing change, include `uv run --offline --no-sync python -m pytest -q -m qq_integration` with synthetic OneBot, plus the [historical regressions](tasks/qq-regression-audit.md). Include the CLI and deployment cases selected by that marker. Do not treat ordinary heartbeat tests as evidence for the replay.
5. **Integrate.** Use the final merged code for `uv run --offline --no-sync python scripts/check.py --daily`, the synthetic QQ selection, the full joint matrix and the prior Round 6 coverage. Record independent results for any checks skipped by an earlier failure. Verify the OpenAPI and handbook exports with `--check`, run documentation hygiene and inspect the diff. Update handbook links and attribution in the same change as a moved interface. No expected endpoint, configuration, UI, persona or database change.
6. **Report and tighten.** First demonstrate zero blockers against the original caps. Then the main session may remove obsolete touched exceptions and lower measured caps for touched symbols still over default. Show the baseline diff and repeat the gate. Never use `--update-baseline` to adopt the outstanding violations. Report remaining default excess separately, including any selected keys above default and the justification. Keep historical unrelated reductions separate. A pre-existing test failure can be classified only with paired evidence. Preserve the actual non-green result and hold any unexplained change for review.

### Performance comparison

Use the [Round 6 foreground workload](cross-system-tracker.md#foreground-measurements) as a fixture guide. Collect a fresh parent run and a candidate run on the same machine with the same fake model sequence, clock, settings and data. Warm up once and compare at least five paired samples. Separate queue delay from execution. Include a busy 100-message group, ten idle beats six seconds apart with 120 unchanged unread items, tight-window planning, multi-round retrieval and a split QQ reply.

Report SQL reads at plan, reply and end, page and mention reads, fake model and embedding counts, input size, tool and send count, foreground latency, receipt order and pending tasks. Compare raw samples, medians and ranges. Explain additional calls or reads before acceptance. Isolate the newly reachable F01 child from unchanged workloads. Investigate repeatable slowdowns without asserting live performance or inventing a new fixed threshold.

## Final review record

Parent `3d61fdf69` produced the 23 keys above with the original guardrails. The two J13 failures already occurred on that parent at `tests/test_language_runtime.py:1334` with `True-True` and `False-True`. The recall-off control passed. Pyright was clean. The original formatter reported `heartbeat_delivery.py`, `web/people_api.py` and `tests/web/test_console_layout.py`. Ruff identified seven E501 lines in the layout and console model candidate tests. Keep these distinct from new regressions.

| Batch | Reviewed scope | Remaining original blockers |
|---|---|---:|
| 0 | R80. The real lobby failed on missing `retrieve` before dispatch. Disabled delegation passed. With the explicit binding, a bounded summary returns to the same Planner and no conversation tool is granted. | 23 |
| 1 | R81–R83 at `60155f168`. Removed S18, S10 and S15. The summary index has 39 direct methods. Transport and resource routes now have 855 and 776 lines. | 20 |
| 2 | R84–R86 at `f20c664cb`. Cleared S06, S11 and S13. The expression index, history and catalog contain 881, 827 and 747 lines respectively. | 17 |
| 3 | R87–R89 at `454bb9fc8`. Cleared S09, S07, S17, S22 and S23. Conversation round has 836 lines and the inbox has 784 lines with 38 direct methods. Contact selection and coordinator construction use 8 and 11 arguments. | 12 |
| 4 | R90–R92 at `ed0b1ea32`, plus R91 local timeline controls in `8306eec5c`. Cleared S08, S19, S21, S05, S16 and S12. Context, navigation and delivery now have 693, 822 and 755 lines. Both request builders take 12 arguments and navigation defines 38 methods. | 6 |
| 5 | R93–R95 at `54b498bfc`. Cleared S04, S03, S02 and S20. QQ, recall and tools contain 808, 800 and 884 lines. Dispatch takes 11 arguments. The QQ constructor also reaches the default of 12. | 2 |
| 6a | R96 at `f3775de2f`. S01 cleared. Planning now has 724 lines and `_plan` spans 314. Stale conversation and lobby requests are rejected before the first dispatch. | 1 |
| 6b | R97 at `23b4b927a`. S14 cleared. The main loop has 894 lines and a 305-line constructor. The original unmodified checker and caps passed before any exception removal. | 0 |

### Behavioral findings during integration

- **Lobby delegation (R80).** Both explicit finish and plain child output used to fail before a first child request. Binding the existing no-memory callback at the two lobby dispatch sites keeps the conversation tools unavailable. Each permitted child can deliver one bounded summary. R95 now requires retrieval on `PlannerOperations` and preserves a typed child executor.
- **Window ownership (R91).** At `454bb9fc8` the late-review, late-refresh and late-scroll probes all failed after either a clear or same-key reentry. Ordinary paging passed. The navigation and focus files matched the original parent. Check ownership after asynchronous reads, under the selection write transaction and before consuming a continuation. Tests cover rejection without marking IDs seen, carrying retry delays into the replacement or clearing its wait. An intermediate build retained a count of two in a latest-page snapshot after resetting the counter. Both now reset together. Acquired memories keep their original permissions.
- **Tool execution (R95).** Isolated replays of `ed0b1ea32` and `8cbde0ef5` matched across 21 scripts, 33 fake Planner calls and 14 visible tool pairs per revision. Compared action order and reasons, timing, effects, activity, request history, continuation and outcome. The ordered traces shared SHA-256 `fb5fe095ffdfaef0cb93e74364b5eba3173787223fe3d6c19f573cee33d35f80`. Cancellation terminates the task. A separate normal continuation verifies rejection of reused IDs.
- **Final authorization (R96).** On `3d61fdf69`, three repeats of five isolated probes produced one call each for ordinary conversation and a pending replan, zero for a disabled route, and one each for allowed and revoked lobby access. The same two stale dispatches occurred on `54b498bfc`. Revalidate after the last awaited source check. A stale preparation must not charge recall or publish a dispatched input.

### Joint results

Reviewed the merged runtime at `23b4b927a`. The only later test correction at `05cbb0531` targets the QQ marker and changes three fixture references. Production code and daily-selected tests did not change. The D77 conclusion is **Round 7 accepted within scope, repository checks still non-green**. No observed new failure remains. Live acceptance by the maintainer is pending.

| Check | Evidence and disposition |
|---|---|
| Original and tightened guardrails | The checker and baseline matched `3d61fdf69` at the first zero-blocker run. All selected keys meet 900 lines, 40 methods and 12 arguments. `87226c621` deleted 12 caps without additions. Both the repeated check and nine guardrail tests passed. |
| Exception diff | Removed file caps on QQ, context, inbox, main loop, expression index and profile history, the inbox class cap and the five function caps for QQ construction, plan, reply, system and dispatch. The remaining 14 entries include 13 measured excesses and the unrelated obsolete `people/directory.py` file entry. No unrelated cap changed. |
| Long functions | `_plan` 684 → 314, dispatch 808 → 44, nested round 656 → 76 in its new owner, QQ send 309 → 176, heartbeat constructor 449 → 305 and resource registrar 733 → 614. The catalog finished at 748 after R95 added a shared type. The constructor, conversation planner and resource registrar remain large enough to warrant care in future work. |
| Batch smoke runs | Independent integrated selections passed 231, 132, 308, 188, 244 and 165 tests. These overlap the final suites and must not be summed. |
| Daily | `uv run --offline --no-sync python scripts/check.py --daily` returned nonzero. Pytest ran 8,259 cases in 1,478.34 s with 8,252 passes, four skips and three failures. The four skips were two Windows symlink restrictions, Unix-only file mode checks and a fixed public source interoperability fixture. |
| J13 baseline | Both recall-enabled restart variants failed on missing synthetic jargon at [line 1334](../tests/test_language_runtime.py#L1334). The two 937-character failure bodies match the original parent exactly. No change to eligibility, wording or assertions. |
| Web baseline | [The Web thread check](../tests/web/test_no_direct_core_access.py#L106) flagged [progress.expression_index](../aureus/web/server.py#L767) outside the bridge. An isolated parent run matched the full 289-character failure body. Both files were untouched. Track this separately from media routing. |
| QQ | The first integrated selection had 313 passes and two missing-attribute failures. [The fixture](../tests/channels/test_chat_plugin_replay.py#L384) was still patching the old image classifier. Changed only the import and references to `qq_action_prepare.image_mime`. The 40 focused controls and the full `uv run --offline --no-sync python -m pytest -q -m qq_integration` replay passed. All 315 IDs passed in 294.47 s, including all 313 comparison IDs plus withdrawal after sticker read and draining both lookups before disconnect. No external account was contacted. |
| Static checks | Full Pyright initially caught the same QQ fixture. Recheck on `05cbb0531` reported zero errors and warnings. All 11 import contracts, OpenAPI, handbook and core document checks passed. Ruff lint and format passed on all 127 changed Python files. The repository still reports formatting in `aureus/web/people_api.py` and `tests/web/test_console_layout.py` and seven E501 findings in the layout and model candidate tests. These three files match the parent. |
| Scope | No production launch, external model, private account, user database, console rebuild, separate browser or CLI suite. The QQ marker includes the CLI and deployment replays it selects. |

The following 25 rows map to 169 distinct parameterized test IDs in the daily and QQ reports. All 167 controls outside the two known failing variants passed. Names omit module paths and parameter suffixes. Each task links its supporting suites.

| Case | Result | Observation | Representative tests |
|---|---|---|---|
| J01 | Pass | Both child completion formats return to the correct lobby. Disabling delegation hides the tool. | `test_lobby_subagent_finishes_without_conversation_lookup` |
| J02 | Pass | Recalled profiles are rechecked before the next child request. Group authority stays tied to the speaker. | `test_delegated_queries_revalidate_before_repeating_results`, `test_speaker_identity_matrix_preserves_authority` |
| J03 | Pass | Sibling budgets and destinations remain independent when the foreground changes. | `test_background_queries_keep_separate_budgets_and_original_destination` |
| J04 | Pass | Revocation and replan block stale calls. A previously completed native effect cannot run again. | `test_revoked_during_first_query_discards_result_and_skips_write_and_reply`, `test_native_effect_and_cost_survive_screen_change`, `test_replanned_request_tracks_only_dispatched_fragments`, `test_lobby_authorization_after_continuation_check` |
| J05 | Pass | Cancellation and timeouts retain the first settlement. A pending query cannot remain requested. | `test_settled_transition_timeout_does_not_replay_or_omit_siblings`, `test_cancelled_query_does_not_remain_requested`, `test_dispatched_action_is_not_replayed_after_late_cancellation` |
| J06 | Pass | Navigation carries paired results, counters and elapsed tool time. Terminal wait stops dispatch. | `test_navigation_continues_with_one_budget_and_history`, `test_tool_seconds_survive_window_transitions` |
| J07 | Pass | Applied model limits propagate after initialization, including the initially empty mapping. | `test_pressure_rechecks_only_changed_inputs_and_honors_reloaded_limits`, `test_proactive_plan_uses_refreshed_route_limits`, `test_heartbeat_assembly_shares_refreshed_allowances_and_owners` |
| J08 | Pass | Protected originals and summaries remain usable under the hard input ceiling. | `test_oversized_summary_has_a_readable_original_and_never_disappears`, `test_curated_rows_and_omission_marker_respect_the_hard_limit` |
| J09 | Pass | Of two equal text fragments, only the fitted fact is registered. Denial publishes no request. | `test_context_grouping_preserves_same_text_distinct_sources` |
| J10 | Pass | Only retained sources can block adoption. Switching the embedding space cannot publish stale vectors. | `test_rejected_child_depends_only_on_dispatched_sources`, `test_trimmed_brief_unused`, `test_search_space_switch_does_not_publish_stale_candidates`, `test_background_batch_keeps_its_original_embedding_space` |
| J11 | Pass | Withdrawal prevents live use. D490 still permits acquired working memory, subject to clear. | `test_group_withdrawal_distinguishes_working_memory_from_live_target` |
| J12 | Pass | Partial grants, stale vectors and incomplete sticker fields preserve the 0.92 grouping boundary. | `test_usage_groups_keep_workbench_and_recall_permissions_distinct`, `test_emotion_only_sticker_keeps_partial_progress_across_passes` |
| J13 | Paired failure | Two recall-enabled variants still lack the synthetic jargon after restart. The recall-off control passes. | `test_language_normal_inbound_across_group_and_private_after_restart` |
| J14 | Pass | Forward enrichment keeps the author's attachments. A withdrawn original is rejected after reading. | `test_json_forward_uses_official_resource_only_and_never_inline_content`, `test_resending_sticker_original_rechecks_the_same_catalog_entry_at_send`, `test_forward_images_keep_original_authors_without_automatic_vision` |
| J15 | Pass | Unresolved stickers reach visual calls. Text handoff keeps later scene details. | `test_unknown_qq_sticker_reaches_first_plan_without_vlm`, `test_unresolved_sticker_reaches_visual_routes_without_vlm` |
| J16 | Pass | Quote checks use the first delivered text and its actual distance, including preceding nontext parts. | `test_quote_first_text_segment`, `test_first_text_rechecks_distance_after_before_text_emoji` |
| J17 | Pass | The second delay starts at successful recall. Failure, lost permission or stop suppresses resend. | `test_recall_resend_cancelled_when_invalidated_during_delay`, `test_failed_recall_neither_corrects_nor_changes_delivered_history` |
| J18 | Pass | Reentry and clear reject stale reads, reviews and continuation claims. Normal pagination still works. | `test_late_page_review_cannot_replace_reentered_window`, `test_late_page_read_keeps_replacement_snapshot`, `test_stale_focus_result_does_not_block_selection_in_new_window`, `test_replaced_entry_keeps_new_continuation_and_wait`, `test_page_callbacks_survive_other_clear_only` |
| J19 | Pass | Foreground work, reminders and motives share one slot with no duplicate lobby. | `test_foreground_during_lobby_wait`, `test_one_lobby_for_motives` |
| J20 | Pass | Audit failure rolls back the cursor and candidates. Transactional evidence sees the writer's exclusions. | `test_consolidation_rollback_keeps_cursor_and_audit_together`, `test_query_split_observes_transaction_and_keeps_cursors` |
| J21 | Pass | Profile edits and undo revalidate bindings, aliases and original evidence. | `test_profile_preview_cannot_apply_after_binding_change`, `test_profile_maintenance_uses_stable_source_and_rejects_stale_undo` |
| J22 | Pass | Direct and streaming chat conversions agree. Cancellation closes the response once. | `test_direct_response_preserves_stream_tool_usage`, `test_cancel_direct_chat_stream_closes_response_once` |
| J23 | Pass | Stop prevents new work. Lookup tasks settle before disconnect, with focus and index cleanup covered. | `test_shutdown_focus_compaction_grace_and_zero_cancel`, `test_close_settles_forward_and_group_lookups_before_disconnect` |
| J24 | Pass | Ordered routes and read contracts are unchanged. Resolved paths outside the archive are rejected. | `test_media_routes_preserve_read_contract`, `test_media_rejects_resolved_paths_outside_archive` |
| J25 | Pass | Visible targets, available tools and captured request content agree with the fitted dispatch. | `test_catalog_split_preserves_dynamic_tool_contracts`, `test_recent_originals_survive_dispatch_and_monitor` |

### Round 6 replays

All 465 cases across the following 22 modules passed in the integrated reports. The four combined scenarios cover a foreground interruption of the lobby, topic handoffs, a tired timeout with one receipt and two windows, and simultaneous background motives. The gateway probe was run separately.

| Round 6 checks | Evidence modules under tests, omitting the test_ prefix |
|---|---|
| J01–J04 | mood_recovery, dialogue_receipts |
| J05–J08, J21 | foreground_priority, callback_priority, wait_accounting, tired_reminder |
| J09–J13 | speaker_profile_recall, recall_composition, recall_dispatch |
| J14–J15 | language_curation, topic_handoffs, social_ledger_integration |
| J16–J19 | autonomous_inbox, exploration_flow, open_loops, group_flow |
| J22–J24 | initiative_lobby, lobby_motive_adoption, flow_and_coupling, feedback_hormones |
| Combined controls | joint_foreground_lobby, topic_handoffs, dialogue_receipts, joint_background_motives |

For Round 6 J20, (capacity, occupied background permits) of (1, 0), (1, 1), (5, 0), (5, 1) and (5, 5) gave 0, 250, 0, 0 and 250 ms of queue delay. Each fake execution took 13 ms. Ledger row counts were 1, 2, 1, 2 and 6 respectively. Parent and candidate matched. Saturation still delays foreground work.

### Measured workloads

Paired `3d61fdf69` with `05cbb0531` on the same Windows host. Two isolated Python workers alternated which revision started each pair. Omit one warmup per worker per workload. Five pairs use identical fixture hashes, fake clock, scripted calls and disposable databases. The harness rejected network connections. These are offline comparisons. F01 has its own replay because the old child could not start.

The busy group received 100 messages. Idle used ten beats six seconds apart with 120 unchanged unread messages. The tight-window case uses a 12,000-token Planner ceiling. Its large third input belongs to the Replyer. Recall issues three searches. The split reply confirms and records each of two segments separately. SQL counts cover SELECT and WITH statements. Tokens are estimates per model request. All non-timing fields matched in all pairs, including write counts (113, 0, 13, 21 and 17), request sizes, returned tool calls, events and empty pending-task lists at completion and after shutdown.

| Workload | SQL at first plan / reply / end | Page / mention reads | Model / embedding / search / tool / send | Input tokens | Observed order |
|---|---|---|---|---|---|
| Busy group | 351 / 360 / 373 | 4 / 2 | 2 / 0 / 0 / 2 / 1 | 5306, 3749 | plan1 → reply1 → send1 |
| Idle | – / – / 50 | 0 / 0 | 0 / 0 / 0 / 0 / 0 | – | – |
| Tight window | 24 / 39 / 45 | 3 / 1 | 4 / 0 / 0 / 3 / 0 | 3481, 4327, 56587, 3616 | plan1 → plan2 → reply1 → plan3 |
| Recall | 33 / 82 / 90 | 0 / 0 | 4 / 0 / 3 / 3 / 1 | 3121, 3406, 3688, 2938 | plan1 → plan2 → plan3 → reply1 → send1 → delivered1 |
| Split reply | 29 / 38 / 63 | 2 / 1 | 2 / 0 / 0 / 1 / 2 | 4056, 2521 | plan1 → reply1 → send1 → confirm1 → delivered1 → send2 → confirm2 → delivered2 |

Times below are milliseconds since the fixture's foreground start. Each cell gives the median and range. Delta is the median of within-pair differences, so it can differ from the difference between column medians.

| Workload | Checkpoint | Parent | Round 7 | Paired delta |
|---|---|---:|---:|---:|
| Busy group | plan1 | 424.1 (421.6–476.2) | 415.3 (405.9–419.9) | -15.7 |
| Busy group | reply1 | 453.2 (447.5–504.0) | 439.7 (432.0–445.4) | -15.5 |
| Busy group | send1 | 478.4 (470.7–529.2) | 462.7 (456.0–468.4) | -14.7 |
| Busy group | end | 482.7 (474.9–534.0) | 466.5 (460.1–472.4) | -14.8 |
| Idle | end | 41.7 (40.4–44.9) | 40.1 (39.5–44.8) | -2.2 |
| Tight window | plan1 | 50.5 (48.1–56.2) | 55.9 (49.9–69.5) | 5.3 |
| Tight window | reply1 | 88.0 (83.8–98.5) | 96.9 (90.6–112.2) | 6.7 |
| Tight window | end | 105.8 (101.0–116.9) | 115.5 (107.3–130.9) | 6.3 |
| Recall | plan1 | 29.0 (23.9–391.1) | 23.9 (22.6–26.6) | -3.6 |
| Recall | reply1 | 75.0 (67.3–1002.3) | 64.6 (61.6–73.3) | -10.4 |
| Recall | send1 | 85.1 (77.0–1013.9) | 73.2 (69.2–83.5) | -11.3 |
| Recall | end | 101.9 (91.8–1030.5) | 86.7 (83.4–100.6) | -10.9 |
| Split reply | plan1 | 52.7 (50.2–60.4) | 53.0 (51.0–63.6) | 0.9 |
| Split reply | reply1 | 76.3 (70.1–84.1) | 72.5 (70.4–89.0) | 0.1 |
| Split reply | send1 | 98.4 (88.9–109.2) | 93.4 (91.6–114.4) | 2.0 |
| Split reply | end | 121.3 (109.7–136.2) | 116.0 (111.8–139.3) | 2.2 |

| Workload | Raw end times on parent | Raw end times on Round 7 |
|---|---|---|
| Busy group | 534.0, 505.0, 474.9, 482.7, 478.0 | 464.5, 472.4, 460.1, 471.7, 466.5 |
| Idle | 40.4, 44.6, 41.1, 41.7, 44.9 | 44.3, 40.0, 44.8, 39.5, 40.1 |
| Tight window | 105.8, 116.9, 113.0, 105.5, 101.0 | 121.3, 115.5, 130.9, 110.5, 107.3 |
| Recall | 299.9, 1030.5, 91.8, 94.3, 101.9 | 95.6, 85.2, 86.7, 83.4, 100.6 |
| Split reply | 121.3, 122.3, 109.7, 109.7, 136.2 | 139.3, 116.0, 118.5, 111.8, 114.3 |

Accumulated worker timings include overlapping jobs and can exceed elapsed time. Write queue, gate acquisition and time holding the gate measure different intervals.

| Workload | Revision | Worker queue | Worker execution | Write queue | Write gate | Write held |
|---|---|---:|---:|---:|---:|---:|
| Busy group | Parent | 2.53 (2.14–2.57) | 270.52 (265.34–310.98) | 0.00 (0.00–0.00) | 0.14 (0.14–0.16) | 151.95 (149.49–169.85) |
| Busy group | Round 7 | 1.92 (1.86–2.22) | 264.57 (255.67–268.33) | 0.00 (0.00–0.00) | 0.15 (0.14–0.15) | 148.56 (142.09–152.46) |
| Idle | Parent | 1.42 (1.28–1.47) | 30.80 (28.88–32.56) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) |
| Idle | Round 7 | 1.35 (1.18–1.54) | 30.55 (29.31–32.84) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) | 0.00 (0.00–0.00) |
| Tight window | Parent | 1.57 (1.26–1.68) | 65.18 (63.16–72.29) | 0.00 (0.00–0.00) | 0.02 (0.02–0.02) | 15.15 (14.62–16.40) |
| Tight window | Round 7 | 1.77 (1.28–1.95) | 71.95 (66.50–83.85) | 0.00 (0.00–0.00) | 0.02 (0.02–0.03) | 17.69 (15.59–21.28) |
| Recall | Parent | 5.83 (5.42–7.15) | 115.41 (100.13–131.03) | 0.00 (0.00–0.00) | 0.04 (0.03–0.04) | 43.23 (37.72–46.33) |
| Recall | Round 7 | 5.25 (4.71–5.54) | 102.28 (95.45–113.93) | 0.00 (0.00–0.00) | 0.03 (0.03–0.04) | 36.85 (35.09–42.05) |
| Split reply | Parent | 1.56 (1.37–1.74) | 58.68 (54.23–67.84) | 0.45 (0.42–0.59) | 0.02 (0.02–0.03) | 11.47 (10.15–13.61) |
| Split reply | Round 7 | 1.66 (1.27–2.01) | 57.30 (56.47–68.70) | 0.44 (0.40–0.49) | 0.02 (0.02–0.03) | 11.25 (10.62–12.55) |

**Repeatability check.** The first tight-window run showed a +6.3 ms paired median, with higher worker execution and write-hold times. The parent recall run had a 1,030.5 ms outlier. Split reply varied in both directions. An extra warmup and 11 alternating pairs for each of these workloads produced the same non-timing signatures. The tight-window worker medians were 64.93 and 66.52 ms and write-hold medians were 15.58 and 15.26 ms. The first timing gaps did not repeat at their original size. The samples cannot establish production latency or a speedup.

| Workload | Checkpoint | Parent | Round 7 | Paired delta |
|---|---|---:|---:|---:|
| Tight window | end | 106.3 (98.9–112.6) | 108.7 (102.4–116.4) | 0.6 |
| Recall | end | 86.0 (81.0–88.9) | 85.1 (80.5–88.3) | -0.5 |
| Split reply | end | 118.9 (111.1–130.2) | 115.4 (112.0–120.8) | -2.0 |

| Workload | Additional parent end times | Additional Round 7 end times |
|---|---|---|
| Tight window | 109.2, 106.1, 112.6, 105.4, 102.6, 98.9, 107.6, 110.3, 109.5, 106.3, 105.2 | 109.6, 102.9, 116.4, 104.9, 102.4, 108.2, 108.9, 108.7, 110.0, 109.9, 107.2 |
| Recall | 81.9, 85.9, 87.5, 88.9, 86.8, 86.7, 81.0, 82.9, 81.3, 87.0, 86.0 | 85.1, 87.3, 84.8, 85.7, 85.4, 88.3, 80.5, 81.8, 82.6, 84.8, 86.0 |
| Split reply | 119.5, 120.4, 115.8, 114.5, 118.9, 130.2, 121.2, 114.9, 111.1, 114.9, 119.4 | 120.8, 113.9, 112.0, 112.9, 116.9, 118.6, 116.2, 115.4, 115.6, 114.6, 114.6 |
