# Round 7 · Backend structure and lobby delegation

**Implementation in progress · D494 · Phase 3 · 2026-12-21**

The maintainer selected Option B. Repair the missing lobby delegate binding first. Then remove all 23 violations of the existing backend gate in six batches, aiming for the default limits wherever the split naturally permits. Keep all other behavior intact. The register defines scope. See the [review record](#final-review-record) and task evidence for measured outcomes.

[Decision log](10-decisions.md) · [Roadmap](08-roadmap.md#L349) · [Handoff](handoff.md) · [Task format and D77](tasks/README.md) · [Round 6 evidence](cross-system-tracker.md#integrated-review) · [QQ counterexamples](tasks/qq-regression-audit.md)

## Scope and evidence

The static comparison uses production Python under `aureus/` and the unchanged [D312 rule](../scripts/check_backend_guardrails.py) and [historical caps](../scripts/backend_guardrails_baseline.json). Measure by path and qualified symbol. Count physical lines, directly defined methods and declared arguments following the checker's receiver convention. A file and its class or function can fail separately.

| Source revision | Python files | Above defaults | Failing files / classes / functions | Blocking keys | Distinct affected files |
|---|---:|---:|---:|---:|---:|
| Round 6 `0f10d48ae` | 525 | 36 | 13 / 3 / 4 | 20 | 15 |
| Round 7 start `4d470597b` | 532 | 38 | 15 / 3 / 5 | 23 | 18 |

All 20 prior keys remain. D479 and the QQ quote change brought delivery from 874 to 910 lines. Adaptive context wiring moved the main loop from 1050 to 1058 lines and the proactive constructor from 12 to 13 parameters. The 15 other above-default measurements still fit their historical caps. The limit for each unlisted key is 900 lines, 40 methods or 12 arguments. Preserve D312. No bulk baseline refresh.

**F01 · P1 · original failure.** [Lobby tool exposure](../aureus/heartbeat/conversation_planning.py#L240) depends on the existing delegation switch. The [lobby delegate](../aureus/heartbeat/conversation_planning.py#L329) passes a bare dispatcher. [SubagentRunner.run](../aureus/heartbeat/subagent.py#L261) supplies three positional inputs and omits the [required retrieval callback](../aureus/heartbeat/planner_tools.py#L283). The original call failed before the child's first organ call in both R80 reproduction cases. The parent lobby already supplies `no_memory`. The in-conversation delegates bind separate callbacks at lines 889 and 927. Reproduce with the real runner, explicitly bind the existing lobby no-op and establish a typed executor contract in [R80](tasks/R80.md). No change to D432 shared memory or the private disclosure rules. This concerns internal Planner delegation under D339, outside Phase 5 external delegation.

## Finding ledger

| Functional finding | Owner | Completion evidence |
|---|---|---|
| F01 | [R80](tasks/R80.md) | Reproduced lobby binding failure, passing delegation and both conversation controls. Recheck after R95 and R96. |

The cap is the current gate. The goal is the default threshold or better. Record final values for both donor and receiving symbols. The task links below contain baseline code locations, test files and expected assertions.

| ID | Production file or symbol under `aureus/` | Start | Cap | Goal | Owner |
|---|---|---:|---:|---:|---|
| S01 | `heartbeat/conversation_planning.py` | 1093 | 900 | ≤900 | [R96](tasks/R96.md) |
| S02 | `heartbeat/planner_tools.py` | 1086 | 900 | ≤900 | [R95](tasks/R95.md) |
| S03 | `heartbeat/conversation_recall.py` | 1053 | 900 | ≤900 | [R94](tasks/R94.md) |
| S04 | `channels/qq.py` | 1144 | 1003 | ≤900 | [R93](tasks/R93.md) |
| S05 | `heartbeat/heartbeat_navigation.py` | 1020 | 900 | ≤900 | [R91](tasks/R91.md) |
| S06 | `memory/expression_index.py` | 1074 | 986 | ≤900 | [R84](tasks/R84.md) |
| S07 | `heartbeat/inbox_store.py` | 1003 | 921 | ≤900 | [R88](tasks/R88.md) |
| S08 | `heartbeat/context.py` | 954 | 912 | ≤900 | [R90](tasks/R90.md) |
| S09 | `heartbeat/conversation_round.py` | 941 | 900 | ≤900 | [R87](tasks/R87.md) |
| S10 | `organs/http_transport.py` | 939 | 900 | ≤900 | [R82](tasks/R82.md) |
| S11 | `people/history.py` | 1337 | 1322 | ≤900 | [R85](tasks/R85.md) |
| S12 | `heartbeat/heartbeat_delivery.py` | 910 | 900 | ≤900 | [R92](tasks/R92.md) |
| S13 | `heartbeat/planner_tool_catalog.py` | 906 | 900 | ≤900 | [R86](tasks/R86.md) |
| S14 | `heartbeat/main_loop.py` | 1058 | 1053 | ≤900 | [R97](tasks/R97.md) |
| S15 | `web/resource_api.py` | 901 | 900 | ≤900 | [R83](tasks/R83.md) |
| S16 | `heartbeat/heartbeat_navigation.py::PlannerNavigation` | 45 | 40 | ≤40 | [R91](tasks/R91.md) |
| S17 | `heartbeat/inbox_store.py::InboxStore` | 47 | 42 | ≤40 | [R88](tasks/R88.md) |
| S18 | `memory/index_store.py::MemoryIndexStore` | 41 | 40 | ≤40 | [R81](tasks/R81.md) |
| S19 | `heartbeat/context.py::build_plan_prompt` | 21 | 18 | ≤12 | [R90](tasks/R90.md) |
| S20 | `heartbeat/planner_tools.py::dispatch_planner_tools` | 20 | 18 | ≤12 | [R95](tasks/R95.md) |
| S21 | `heartbeat/context.py::build_reply_request` | 20 | 19 | ≤12 | [R90](tasks/R90.md) |
| S22 | `heartbeat/initiative.py::decide` | 13 | 12 | ≤12 | [R89](tasks/R89.md) |
| S23 | `heartbeat/proactive_coordinator.py::ProactiveCoordinator.__init__` | 13 | 12 | ≤12 | [R89](tasks/R89.md) |

### Historical exceptions

Keep the following 15 nonblocking items separately visible. Values are start / cap. R90 and R93 may simplify their adjacent signatures when covered by the same migration.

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

All cases are planned. Use the actual collaborating production paths with fake inputs. Record the exercise, revision, observed values, test IDs and disposition per row. The last column names the lead tasks, with adjacent tasks responsible for checking their side of each contract.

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

These commands and measurements are for the later implementation phase. During planning only documentation consistency is checked.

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
