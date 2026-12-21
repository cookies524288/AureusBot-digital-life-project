# Round 6 · Cross-system repairs and acceptance

**Planning baseline** · 2026-12-20 · Local main `2175b788c` · Phase 3 audit

[Static evidence](cross-system-audit.md) · [Choice mapping](cross-system-questions.md) · [Phase 3](08-roadmap.md#L350) · [Decision log](10-decisions.md) · [Task process](tasks/README.md)

The maintainer approved D474–D478. Implementation started from `0726579de`. All 13 findings passed independent D77 review and offline joint acceptance. See [results and limitations](#integrated-review). Live observation remains separate.

## Finding ledger

| ID | Priority | Risk | Accountable task | Joint checks | Disposition |
|---|---|---|---|---|---|
| [CS01](cross-system-audit.md#cs01) | P1 | One outcome can exceed the mood limit | [R69](tasks/R69.md) | J01, J02, J04 | Fixed |
| [CS02](cross-system-audit.md#cs02) | P1 | The current owner can lose priority at handoff | [R70](tasks/R70.md) | J05, J06 | Fixed |
| [CS03](cross-system-audit.md#cs03) | P1 | A successful wait can look like another rejection | [R71](tasks/R71.md) | J08 | Fixed |
| [CS04](cross-system-audit.md#cs04) | P1 | Mixed speakers can lose personal facts | [R72](tasks/R72.md) | J09 | Fixed |
| [CS05](cross-system-audit.md#cs05) | P1 | Trimmed material can remain a draft dependency | [R73](tasks/R73.md) | J12, J13 | Fixed |
| [CS06](cross-system-audit.md#cs06) | P2 | Two feedback categories can amplify a single continuation | [R69](tasks/R69.md) | J03, J04 | Fixed |
| [CS07](cross-system-audit.md#cs07) | P2 | Two schedules can reconsider unchanged work | [R77](tasks/R77.md) | J16, J17 | Fixed |
| [CS08](cross-system-audit.md#cs08) | P2 | Empty explicit recall can hide usable automatic evidence | [R74](tasks/R74.md) | J10 | Fixed |
| [CS09](cross-system-audit.md#cs09) | P2 | Recall limits apply to different slices | [R74](tasks/R74.md) | J11 | Fixed |
| [CS10](cross-system-audit.md#cs10) | P2 | A stale persona can drive automatic curation | [R75](tasks/R75.md) | J14 | Fixed |
| [CS11](cross-system-audit.md#cs11) | P2 | A closed social topic can survive async work | [R76](tasks/R76.md) | J15 | Fixed |
| [CS12](cross-system-audit.md#cs12) | P2 | Scoped curiosity can be selected but never closed | [R78](tasks/R78.md) | J18 | Fixed |
| [CS13](cross-system-audit.md#cs13) | P2 | A callback can start during foreground debounce | [R70](tasks/R70.md) | J07 | Fixed |

## Task register

The prerequisites describe the integration order for shared paths. Independent baseline collection ran in parallel. The review column links each D77 review to its integrated revision. Follow-up reviews are listed in the task and below.

| Task | Responsibility | Decisions from round 6 | Prerequisites | Coverage | Status | Review |
|---|---|---|---|---|---|---|
| [R69](tasks/R69.md) | Feedback attribution and mood limits | — | Independent | J01, J02, J03, J04 | Integrated | [D77](tasks/R69.md#acceptance-review) · `b3dae4d49` |
| [R70](tasks/R70.md) | Owner priority and callback admission | — | Independent | J05, J06, J07 | Integrated | [D77](tasks/R70.md#acceptance-review) · `b8241ff4c` |
| [R71](tasks/R71.md) | Wait accounting and explicit reminders | D477 | R70 | J08, J21 | Integrated | [D77](tasks/R71.md#acceptance-review) · `94c1c3938` |
| [R72](tasks/R72.md) | Speaker-specific natural recall | — | Independent | J09 | Integrated | [D77](tasks/R72.md#acceptance-review) · `b23788575` |
| [R73](tasks/R73.md) | Recall dependencies at dispatch | — | R72 | J12, J13 | Integrated | [D77](tasks/R73.md#acceptance-review) · `b4bf9d831` |
| [R74](tasks/R74.md) | Explicit and automatic recall composition | — | R73 | J10, J11 | Integrated | [D77](tasks/R74.md#acceptance-review) · `c0afb6605` |
| [R75](tasks/R75.md) | Persona freshness at expression mutation | — | Independent | J14 | Integrated | [D77](tasks/R75.md#acceptance-review) · `d259c33fc` |
| [R76](tasks/R76.md) | Social topic validity across asynchronous handoffs | — | R70, R73, R74 | J15 | Integrated | [D77](tasks/R76.md#acceptance-review) · `ccfe4f568` |
| [R77](tasks/R77.md) | Unified lobby timing and real motives | D478 | R70, R71, R76, R78 | J16, J17, J22 | Integrated | [D77](tasks/R77.md#acceptance-review) · `d2db43532` |
| [R78](tasks/R78.md) | Scope-safe curiosity exploration | — | Independent | J18 | Integrated | [D77](tasks/R78.md#acceptance-review) · `53b788cbe` |
| [R79](tasks/R79.md) | Participation, energy and directional surprise | D474–D476 | R69, R70, R71 | J19, J23, J24 | Integrated | [D77](tasks/R79.md#acceptance-review) · `4b62b9503` |

## Integration order

1. Start with R70 for foreground ownership, R69 for feedback identity and R72 for speaker attribution. Gather independent evidence in parallel. Review the single-outcome fix separately so the later CS06 comparison cannot block the P1 correction.
2. Follow R70 with R71 for wait and reminder semantics. Follow R72 with R73 for final prompt dependencies. Complete all five P1 paths before accepting changes to their downstream consumers.
3. Apply R74 to recall composition. Review R75 and R78 independently. Integrate R76 after callback ownership and recall dependencies are stable. Preserve R78 scope checks when collecting exploration findings.
4. Integrate R77 after R70, R71, R76 and R78. Integrate R79 after R69–R71. Replay shared paths on one combined revision. Each task owns its listed evidence. The main session owns cross-task comparisons, J20 and the final review.

Serialize overlapping edits to heartbeat_outcomes, heartbeat_delivery, heartbeat_inbox, conversation_planning, conversation_recall and navigation. Rebase the next task on the accepted behavior and rerun both sides of each overlap. Do not integrate a partial behavioral contract just to resolve a file conflict.

## Design boundaries

The implementation follows the five approved decisions within these engineering boundaries.

| Question | Implementation rule | Evidence required before changing the policy |
|---|---|---|
| CS06 and separate deadlines | Preserve independent confidence and timing. Bound only identifiable duplicate affect. | Compare one response, two genuinely different observations, opposite outcomes and missing legacy links. Any new weighting or timeout policy needs a decision. |
| CS08 and CS09 | Prefer explicit hits, deduplicate by identity and keep eligible automatic context in its own allowance. | Inspect the complete Planner and Replyer payloads with mixed hits, low budgets and withdrawn sources. Preserve D172 and D402. |
| CS07 and D478 | A routine zero interval requires fresh unread evidence. A separately enabled new motive may wake early. A deliberate wait holds against ordinary patrol and idle motives. | Compare the two settings, wait deadlines, priority overrides and unchanged reasons after stop. Resolve any conflict with established setting meaning before changing it. |
| D474–D476 | Bound passive gains and use structured per-event direction. | Show low, default and high threshold examples, opposing signs, replay and tired output before selecting numerical gains or combination rules. |

If a reproduction fails, record the exact control and branch in the task. Close by evidence only after review or narrow the finding. If a policy conflict remains, record it under Open Design Questions and pause the affected change. Continue independent work.

## Joint acceptance

The linked task records the baseline, result and counterexample or disabled control. J20 measures foreground waiting under shared capacity. There is no pass threshold for latency.

| ID | Owner | Scope | Trigger | Expected behavior and control | Evidence |
|---|---|---|---|---|---|
| J01 | [R69](tasks/R69.md) | CS01 | Freeze stress at zero and apply one 0.5 expectation miss at −0.09. | One bounded −0.20 change yields −0.29. Check a smaller miss below the cap and two unrelated simultaneous misses separately. | [Evidence](tasks/R69.md#self-check) · `b3dae4d49` |
| J02 | [R69](tasks/R69.md) | CS01 | Disable hurt before a new miss, then toggle after a recorded miss. | Only the new stimulus is blocked. Direct feedback remains and prior mood continues to decay. | [Evidence](tasks/R69.md#self-check) · `b3dae4d49` |
| J03 | [R69](tasks/R69.md) | CS06 | Deliver one unsolicited timed continuation in two parts with initiative on. Answer inside both windows, then repeat with a later answer and with no answer. | One sent allowance and one settlement per category. Identify the same response once for affect. Preserve different deadlines and record separate late evidence. | [Evidence](tasks/R69.md#self-check) · `b3dae4d49` |
| J04 | [R69](tasks/R69.md) | CS01/06 | Restart before settlement, after the first receipt and inside the caution band. Include partial failure and legacy records. | Replay matches uninterrupted mood, caution, source visibility and allowance for known history. Never infer an unknown legacy crossing. | [Evidence](tasks/R69.md#self-check) · `b3dae4d49` |
| J05 | [R70](tasks/R70.md) | CS02 | Keep A resident with verified owner input. Send an ordinary mention in B during a split delivery. | Finish the protected delivery boundary. A gets its opportunity before B. Repeat with withdrawn, expired or unverified A and allow B. | [Evidence](tasks/R70.md#self-check) · `b8241ff4c` |
| J06 | [R70](tasks/R70.md) | CS02 | Repeat B and C mentions through debounce, cursor changes and bounded overflow. | No fresh owner input is lost. After owner service rotate other eligible rooms. Assert batch bounds and no compulsory speech. | [Evidence](tasks/R70.md#self-check) · `b8241ff4c` |
| J07 | [R70](tasks/R70.md) | CS13 | Queue a ready callback during debounce or Web wait. Inject input again during callback preparation. | Foreground keeps its slot and wait. Callback remains eligible exactly once after release. Already started work follows existing cancellation rules. | [Evidence](tasks/R70.md#self-check) · `b8241ff4c` |
| J08 | [R71](tasks/R71.md) | CS03 | At high conflict register a wait, revisit its anchor, then supply a genuinely new message. | Waiting adds zero declines. A terminal refusal counts once. Only a distinct eligible input can trigger the existing anti-ignore behavior. | [Evidence](tasks/R71.md#self-check) · `94c1c3938` |
| J09 | [R72](tasks/R72.md) | CS04 | Mix two verified speakers with conflicting first-person facts. Select the earlier one with explicit tools disabled. | The Planner can associate only the correct fact with that candidate. Reverse order and use unknown identity. Enforce the common cap and no automatic Replyer facts. | [Evidence](tasks/R72.md#self-check) · `b23788575` |
| J10 | [R74](tasks/R74.md) | CS08 | Supply a valid automatic memory and an explicit zero-hit query. Repeat with overlap, withdrawal, denial and transport error. | Eligible automatic context survives a genuine empty search. Duplicates appear once. Invalidations, denials and errors remain distinct. | [Evidence](tasks/R74.md#self-check) · `c0afb6605` |
| J11 | [R74](tasks/R74.md) | CS09 | Use two tool rounds with complete entries spanning 900 characters. Try 100, 4000 and 20000 with loose and tight token budgets. | One explicit limit across rounds per context. No hidden 900 ceiling on explicit hits. Automatic input keeps its separate cap. D454 holds throughout. | [Evidence](tasks/R74.md#self-check) · `c0afb6605` |
| J12 | [R73](tasks/R73.md) | CS05 | Force removal of the only recalled brief before first dispatch. Withdraw its source while planning. | No cancellation or use credit solely for that source. Keep a separate retained source as a positive control. | [Evidence](tasks/R73.md#self-check) · `b4bf9d831` |
| J13 | [R73](tasks/R73.md) | CS05 | Deliver a brief in round one, trim it from round two, then withdraw before adoption and again after adoption in separate runs. | Pre-adoption invalidation stops dependent work. D443 protects adopted delivery. D433 clearing still cancels unsent parts. | [Evidence](tasks/R73.md#self-check) · `b4bf9d831` |
| J14 | [R75](tasks/R75.md) | CS10 | Hold the judge response, edit each persona layer separately, then release. Compare unchanged, report and exact modes. | Stale judgments cannot mutate expressions. Fresh authorized application works. Preserve manual edits, protection and audit history. | [Evidence](tasks/R75.md#self-check) · `d259c33fc` |
| J15 | [R76](tasks/R76.md) | CS11 | Close a selected topic during delegation, callback preparation and a legacy proposal. Repeat with an unrelated closure. | Stale topic content cannot reach adoption. Drop a sole obsolete motive. Independent current tasks and valid adopted delivery survive. | [Evidence](tasks/R76.md#self-check) · `ccfe4f568` |
| J16 | [R77](tasks/R77.md) | CS07 | Stop with unread material and advance through both patrol and natural clocks, including zero interval. Change the unread set once. | No repeated paid decision solely for unchanged input in the fresh-only mode. A new eligible reason gets one opportunity. Preserve positive interval semantics. | [Evidence](tasks/R77.md#self-check) · `d2db43532` |
| J17 | [R77](tasks/R77.md) | CS07 | Choose a 180-second lobby wait, patrol after 60 seconds and supply verified priority input in a separate run. | Routine work leaves the wait intact. Its deadline wakes once. Real priority input retains the existing fast path. | [Evidence](tasks/R77.md#self-check) · `d2db43532` |
| J18 | [R78](tasks/R78.md) | CS12 | Offer scoped and unscoped curiosity, then change eligibility during selection. Exercise FOUND, BORING and NO_RESULTS. | Rejected candidates spend no search or allowance. Each eligible terminal outcome closes exactly its own unscoped item once. | [Evidence](tasks/R78.md#self-check) · `53b788cbe` |
| J19 | [R79](tasks/R79.md) | D474 | Burst unread group chatter, read once and reread, then add verified contact and confirmed reciprocal turns. | No passive high flow or duration refresh from duplicates. Real engagement can reach high flow. Failed sends and extra segments supply no extra credit. | [Evidence](tasks/R79.md#self-check) · `4b62b9503` |
| J20 | Integration | O1 | Hold background permits with fakes at a tight limit and the default, then enqueue a foreground request. | Record admission order, queue duration and progress after release against an idle control. Report evidence separately. No threshold or scheduler change is assumed. | [Measured](#background-observations) |
| J21 | [R71](tasks/R71.md) | D477 | Compare a due authorized reminder, automatic wait and follow-up under high fatigue. Repeat with revoked permission, silence and missing target. | One normal judgment opportunity for the valid reminder. No forced output, duplicate recheck or leaked window. Existing automatic rules remain. | [Evidence](tasks/R71.md#self-check) · `94c1c3938` |
| J22 | [R77](tasks/R77.md) | D478 | Offer each motive alone and all together before the next patrol. Stop, wait, enter, withdraw a source, then repeat with a gate closed. | At most one eligible lobby decision per opportunity. No direct send or repeated unchanged offer per beat. Recheck before adoption and account once on first receipt. | [Evidence](tasks/R77.md#self-check) · `d2db43532` |
| J23 | [R79](tasks/R79.md) | D475 | Replay identical interactions at high and low fatigue. Toggle fatigue at fixed time after six minutes. | Equal gain and decay. Recovery alone causes no jump. Tired expression stays restrained. Real negative cooling remains. | [Evidence](tasks/R79.md#self-check) · `4b62b9503` |
| J24 | [R79](tasks/R79.md) | D476 | Compare equal positive and negative gaps, unknown legacy events, concurrent opposing signs and a replay. | Same salience at equal magnitude. Adverse events add no cheer. Keep threshold and switches. Surprise adds no direct mood or durable caution. | [Evidence](tasks/R79.md#self-check) · `4b62b9503` |

## Combined scenarios

- **R70 + R71 + R77** · [Foreground overlap](../tests/heartbeat/test_joint_foreground_lobby.py) at `92ca32b20` started a 180 s wait, passed a 60 s patrol and admitted five simultaneous events at 91 s. The same thought slot survived an extra beat while the owner was blocked. The owner, outside mention, reminder and callback ran in order. There was no early lobby at the final microsecond. Two lobby decisions including the original wait and five conversation plans including outreach produced one draft and one send. Duplicate confirmation charged one contact and one share. Withdrawing the mention or reminder removed one plan. A new owner arrival preceded the callback. Exhausting quota after planning produced one draft and zero sends. An ordinary greeting charged one contact and zero shares.
- **R72 + R73 + R74 + R76** · [Topic handoffs](../tests/heartbeat/test_topic_handoffs.py) exercised two successive turns in one group. Mixed speakers supplied verified personal facts and a single short topic. The long topic was removed. Only an authorized single-speaker turn could perform an explicit search or delegate. Its empty query retained valid automatic material. Closing the selected topic prevented stale work or adoption. Closing only the trimmed topic left the result valid. A later closure preserved adopted segments. A hard clear still cancelled pending delivery.
- **R69 + R71 + R79** · [Dialogue receipts](../tests/heartbeat/test_dialogue_receipts.py) used the `tired_timeout` case. High fatigue at generation allows one part, so a rested high-interest turn generated the split before six deliveries raised fatigue. Two parts ten seconds apart gave one contact and one dialogue anchor. The 600 s and six-hour deadlines settled independently. Mood reached −0.30 and signed surprise −0.40. Both values survived restart. Transient interest reset.
- **R75 + R76 + R78 + R77** · [Background motives](../tests/heartbeat/test_joint_background_motives.py) at `b052e5b77` blocked an expression review, changed a synthetic persona layer, closed a selected topic and transferred a curiosity before admission. The expression pool stayed intact with a `stale_review` audit. No search, exploration allowance, message or contact occurred. An independent finding changed the number of lobby calls from zero to one. It remained unshared when the Planner stopped.

## Shared checks

- Use fabricated identities, in-memory or disposable stores, injected clocks, fake organs and mock transports. Drive actual ingress, scheduling, prompt assembly, adoption and receipts where relevant. Keep paid models, networks, personal data and live accounts out of verification.
- Capture effective settings, source or receipt IDs, selected prompt fragments, calls, charges and final state using synthetic fixtures. Compare both sides of each switch and relevant boundaries immediately before, at and after expiry. Record error paths without suppressing exceptions or adding retries.
- Compare foreground delay, busy-group database reads and model calls on identical workloads. Separate queue time from fake execution time. Explain added work, including legitimate D477 and D478 decisions. For O2 record the expected fatal versus recoverable contract before proposing any exception policy change.
- Preserve append-only history, owning subsystem writes, D432 shared memory and non-disclosure, D433 clear commands, D443 adoption and D453 owner protection. Keep blocking operations off the heartbeat loop.
- Use each task's focused files first. Record exact commands, outcomes and skips in that task. Run relevant Ruff, Pyright and import contract checks on changed code. Update the handbook and index with any changed interface or setting. Regenerate affected contracts and verify exports when required. Check existing Chinese controls and monitor readings for R73, R74, R77 and R79. No new console page is planned.

## Background observations

**O1 / J20** · Use the [gateway harness](../tests/safety/test_gateway.py), disposable database, a manual clock and two scripted organs. Submit optional embedding requests until the desired occupancy, block them on one event, then enqueue a user-reply Planner request. With all permits held, assert no Planner admission and advance the clock by 250 ms before release. Otherwise let the Planner finish before release. Advance by 13 ms inside the Planner only. Capture `SafetyGateway.call` wait and execution spans separately. Assert one ledger entry per completed fake call. The five trials gave identical results at `0726579de` and `43824bcaa`.

| Capacity | Background active | Planner wait (ms) | Planner execution (ms) | Ledger rows |
|---|---|---|---|---|
| 1 | 0 | 0 | 13 | 1 |
| 1 | 1 | 250 | 13 | 2 |
| 5 (default) | 0 | 0 | 13 | 1 |
| 5 | 1 | 0 | 13 | 2 |
| 5 | 5 | 250 | 13 | 6 |

Each occupied trial admitted all requested background calls first. When saturated the Planner entered after release. The injected delay isolates shared capacity contention. It cannot estimate production latency, frequency or starvation.

**O2** · [IndexSupervisor](../aureus/heartbeat/background_tasks.py) retries only eligible organ failures for a rerunnable index batch, with delays of 1, 5 and 30 seconds. [Index construction](../aureus/heartbeat/heartbeat_indexing.py) defers budget, energy, runaway and circuit restrictions. Exhausted errors and unexpected state failures reach the heartbeat through `IndexLifecycle.collect_error` or shutdown. [Heartbeat lifecycle](../aureus/heartbeat/heartbeat_lifecycle.py) reports the error and shuts down. This explicit D381 ownership contract is covered by `test_failed_auto_builder_wakes_the_main_loop_and_stops_it` and cancellation controls. Baseline `python -m pytest -q tests/heartbeat/test_background_tasks.py tests/heartbeat/test_index_building.py tests/safety/test_gateway.py` passed 96 cases. Preserve the existing scheduler and exception policy.

## Findings during integration

- On `4b62b9503` the first broad selection reported 4,143 passes, six failures, one skip and 39 deselections. Four failures exposed an existing foreground read cost, also reproduced on the starting tree. [Image preflight](tasks/round6-image-reads.md) passed review at `d25768fd3`. The exact and vector paths still enforce eligibility. An empty caption source set no longer incurs an attachment lookup for each input. The original read assertions stand.
- Two earlier expectations conflicted with bounded feedback and explicit wait accounting. [R69](tasks/R69.md#acceptance-review) and [R71](tasks/R71.md#acceptance-review) added paired controls at `1ae06598e` and `85baec6c6`. The 84-case focused replay passed.
- Configuration coverage exposed an old asynchronous subagent label on `0726579de` and the candidate. The approved console wording dates to `c097e473c`. [Metadata tests](../tests/common/test_config_metadata.py) at `1e2bc9c19` assert the full current title and hint, parent switch, restart semantics and both R77 intervals. A nonzero inbox idle delay must be at least 30 s. The six focused checks passed.
- [R77 timing](tasks/R77.md#self-check) at `648f92941` compared ten idle beats, six seconds apart. With zero natural interval, store method counts for full lists / mentions / unread changed from 10 / 10 / 12 to 0 / 0 / 10 for an empty inbox and from 10 / 10 / 11 to 0 / 0 / 10 for 120 unchanged incoming messages. The busy case avoided one repeated lobby call. These are aggregate method counts, separate from the SQL trace.
- The first final replay had a single failure on `d2db43532`. The mock in [the rolling summary withdrawal case](../tests/heartbeat/test_rolling_summary_recovery.py) lacked the new keyword on `FocusMemory.context`. Test-only follow-up `43824bcaa` forwards the keyword, asserts an empty reflection on this screen and keeps the 0 / 1 / 2 request assertions for withdrawal during read / after dispatch / never. All 17 cases in that file passed. No runtime file changed during the rerun.

## Foreground measurements

A paired local run used [the 100-message busy group](../tests/heartbeat/test_busy_group_debounce.py), the same interpreter, disposable stores, a fake clock and scripted organs. Start the timer and SQLite statement count at the first `busy-0` arrival. Count SELECT and WITH statements until the first Planner, the Replyer and completion. Discard one warmup and report five trials in sequence without the broad suite running.

| Revision | Planner / Replyer / final SQL reads | Calls per trial | Time to Planner, median (range) |
|---|---|---|---|
| `0726579de` | 349 / 358 / 372 | 1 Planner, 1 Replyer | 410.3 ms (397.2–446.6) |
| `d2db43532` runtime | 349 / 358 / 372 | 1 Planner, 1 Replyer | 411.6 ms (398.0–443.1) |

The counts were constant in each run. The ranges overlap. This comparison cannot establish a speedup or production latency. Earlier baseline samples varied with machine load. The repeated page reads from Round 3 remain. [Mixed-speaker lookup](tasks/R72.md#evidence) now conducts two local candidate searches for the two verified accounts in both six- and 96-record inputs where the old guard skipped retrieval. An authorized tired reminder or newly eligible motive can now incur a genuine decision. Sending still requires the normal action checks.

## Integrated review

**D77 and offline joint acceptance passed** · 2026-12-20 · Local main runtime `d2db43532` · Test-only follow-up `43824bcaa`. The main reviewer accepted R69–R79 in dependency order across parallel worktrees and serialized integration. All five P1 and eight P2 findings have fixes. All five decisions D474–D478 and the four combinations were exercised. J01–J19 and J21–J24 passed their behavior controls. J20 recorded the matched capacity comparison. O2 retained the existing D381 error contract. No change to priorities for shared provider capacity, fault policy, external services or persona content.

| Verification | Observed outcome |
|---|---|
| Backend selection | **4,814 passed, 1 skipped, 0 failed, 0 errors** across 4,815 distinct test IDs. The whole-scope collection selected 4,815 of 4,854 cases. |
| Console | **484 passed** in 91 files. TypeScript, UI structure and independent rebuild passed. All 154 packaged files matched. The R75 report component remains outside the current memory page. |
| Static and contracts | Ruff formatting, Ruff checks and Pyright passed on 112 changed Python files. All 11 import contracts, OpenAPI, handbook export and core document hygiene passed. |
| Backend structure | **Still fails** with 20 existing limit violations compared with 21 at `0726579de`. No new offending symbol or relaxed threshold. See below. |

Run the same selection in the project environment with network access disabled for package managers. The command below combines the disjoint groups.

```powershell
uv run --offline --no-sync python -m pytest -q --tb=short --disable-warnings -m "not browser and not cli_integration and not qq_integration" tests/heartbeat tests/agenda tests/attention tests/feedback tests/hormones tests/mood tests/body tests/people tests/memory tests/core/test_migrations.py tests/safety/test_gateway.py tests/channels/test_chat_plugin_replay.py tests/web/test_curation_report_api.py tests/test_export_handbook.py tests/test_roleplay_mode.py tests/common/test_config_metadata.py tests/common/test_config.py tests/web/test_config_api.py tests/web/test_config_defaults.py tests/web/test_config_pairs.py
uv run --offline --no-sync python scripts/build_console.py --check
```

The first five groups contained 258 files. Seven additional configuration, handbook and roleplay files formed a sixth group. All 40 modified Python test files were covered. The initial combined pass had 4,813 passes, the one signature failure above and one skip. The complete affected group was replayed with the same 1,006 IDs and passed. XML comparison found no repeated test IDs between groups. Final passes by group were 771, 1,006, 655, 983, 865 and 534. Earlier targeted runs and the replaced result are excluded. The fixed-source v1/v2 interoperability test requires an explicitly supplied public source tree and was skipped. The marker filter excluded 39 integration cases, including an entirely excluded QQ replay module. Pytest reported 809 warnings across the six groups, including SQLite adapter deprecations. The pytest-asyncio scope notice also remains. No live platform, real organ, production data or browser end-to-end test was used.

Run `python scripts/check_backend_guardrails.py` to reproduce the outstanding structural check. Comparing both source trees using the unchanged limits, `heartbeat_delivery.py` returned under 900 lines. `conversation_planning.py` decreased from 1,131 to 1,086 lines and `planner_tool_catalog.py` from 948 to 905. Six large modules grew relative to the starting tree. `conversation_recall.py` gained 33 lines, `heartbeat_navigation.py` 30, `main_loop.py` 8, `conversation_round.py` 3, `inbox_store.py` 2 and `planner_tools.py` 1. The main loop remains within its repository baseline. A proposed extra planning parameter and an over-limit outcome collector were removed during review. No broad structural cleanup was included.

## Maintainer observation

Pending live observation. Restart the root launcher once when ready. Use disposable examples and existing permissions. The first upgrade applies [0031](tasks/R69.md#verification) for linked response identifiers. It leaves unlinked history untouched. Downgrade refuses to discard accumulated links.

- Compare unread group traffic, a single read and a sustained exchange. Watch interest and pacing through fatigue. Adverse surprises should get attention without a cheerful boost.
- Keep the owner window open during another mention and a pending callback. A valid explicit reminder can be considered while tired. Silence remains possible.
- Compare a fresh finding with an unchanged one. Check a long wait, then an authorized private reply. Verify one confirmed share, no automatic public disclosure and no second charge for another part.
- In mixed conversation, check that replies target the right speaker. Withdraw a selected topic before adoption and compare an unrelated edit. No change to real persona content is required.
