# Round 1 repair tracker

[Audit report](core-audit.md) · [Project handoff](handoff.md) · [Task workflow](tasks/README.md) · [Decision index](10-decisions.md)

Audit baseline `54e423ab42b6a5c8cdfb1b02b20df445eab29bff`. The linked report is the historical snapshot. This file tracks dispatch, review, integration and acceptance. The main review session maintains it so parallel implementers can edit their own packets independently.

## Dispatch

All six original packets passed D77 through `3c3dd201`. All 15 assigned findings are approved. R16 resolved M05 under D437. The [follow-up ledger](#follow-up-ledger) covers the prior regression list and additional defects exposed during verification. Live observations remain separate. P0/P1 indicate packet priority, independent of individual H/M/L severity.

| Packet | Priority | Wave | Scope | IDs | Session / branch | Status |
|---|---|---:|---|---|---|---|
| [R1](tasks/R1.md) | P0 | 1 | Empathy sources and affinity defaults | H01, L01 | `codex/r1-empathy` | Approved · local main `7b862f9b` · observation pending |
| [R2](tasks/R2.md) | P0 | 1 | Identity and accounting on proactive entry | H02 | `fix/r2-proactive-identity` | Approved · local main `2b6b52fa` · observation pending |
| [R3](tasks/R3.md) | P0 | 1 | Fatigue, priority and autonomous inbox reading | H03, H04, M01 | `codex/r3-inbox` | Approved · local main `d9234e20` · observation pending |
| [R4](tasks/R4.md) | P0 | 2 | Feedback reliability and delivery evidence | H07, M03, M04, M06 | `codex/r4-feedback` | Approved · local main `8ff4fc28` · observation pending |
| [R5](tasks/R5.md) | P1 | 2 | Hormone switches, energy reserve and sleep context | H06, M02, L02 | `codex/r5-hormones-energy-sleep` | Approved · local main `38336966` · observation pending |
| [R6](tasks/R6.md) | P1 | 2 | Lobby release and accurate self-observation | H05, H08 | `docs_tasks_r6_md` | Approved · local main `3c3dd201` · observation pending |

- R1 and R5 share the judgment and working-context paths. Keep source eligibility and the hormone switch independently testable.
- R2 owns the person on entry, R3 owns entry eligibility, R4 owns receipt timing, and R6 owns window release. Coordinate edits to navigation_enter.py, heartbeat_inbox.py and heartbeat_outcomes.py. Validate the combined result on the merged revision.
- R4 and R5 both affect the feedback-to-mood chain. Do not suppress independent outcomes while filtering disabled hormone inputs.
- R16 retired the independent group trigger and verified lobby group delivery and historical outcomes.

## Per-finding ledger

Each link opens the original evidence and acceptance criteria. A dash means no evidence recorded. Keep separate fields for a code verdict, local integration and maintainer acceptance. A completed checklist alone does not establish any of the three.

| ID | Packet | Acceptance IDs | Implementation commit / evidence | Main review | Local main revision | Maintainer acceptance |
|---|---|---|---|---|---|---|
| [H01](core-audit.md#h01) | [R1](tasks/R1.md) | H01.1–5 | `acd072f6`, `ed03eb3b`, `be0bbf86` | Approved | `7b862f9b` | Pending |
| [H02](core-audit.md#h02) | [R2](tasks/R2.md) | H02.1–4 | `efe810c8`, `642a5e3f` | Approved | `2b6b52fa` | Pending |
| [H03](core-audit.md#h03) | [R3](tasks/R3.md) | H03.1–3 | `c72f109c` | Approved | `d9234e20` | Pending |
| [H04](core-audit.md#h04) | [R3](tasks/R3.md) | H04.1–3 | `6578c714` | Approved | `d9234e20` | Pending |
| [H05](core-audit.md#h05) | [R6](tasks/R6.md) | H05.1–3 | `95c86cf0`, `1c5e7f59` | Approved | `3c3dd201` | Pending |
| [H06](core-audit.md#h06) | [R5](tasks/R5.md) | H06.1–3 | `0bc9e612` | Approved | `38336966` | Pending |
| [H07](core-audit.md#h07) | [R4](tasks/R4.md) | H07.1–3 | `c25c55ef` | Approved | `8ff4fc28` | Pending |
| [H08](core-audit.md#h08) | [R6](tasks/R6.md) | H08.1–3 | `3ff7f119`, `1c5e7f59` | Approved | `3c3dd201` | Pending |
| [L01](core-audit.md#l01) | [R1](tasks/R1.md) | L01.1–2 | `7f386ef4` | Approved | `7b862f9b` | Pending |
| [L02](core-audit.md#l02) | [R5](tasks/R5.md) | L02.1–2 | `2c456f9e` | Approved | `38336966` | Pending |
| [M01](core-audit.md#m01) | [R3](tasks/R3.md) | M01.1–3 | `8f36844b` | Approved | `d9234e20` | Pending |
| [M02](core-audit.md#m02) | [R5](tasks/R5.md) | M02.1–2 | `15ddba69` | Approved | `38336966` | Pending |
| [M03](core-audit.md#m03) | [R4](tasks/R4.md) | M03.1–3 | `648f760a` | Approved | `8ff4fc28` | Pending |
| [M04](core-audit.md#m04) | [R4](tasks/R4.md) | M04.1–3 | `541346d6` | Approved | `8ff4fc28` | Pending |
| [M05](core-audit.md#m05) | [R16](tasks/R16.md) | M05.1–2 | `e2d95f90`, `7fe3dbe4` | Approved | `94683ee5` | Pending observation |
| [M06](core-audit.md#m06) | [R4](tasks/R4.md) | M06.1–3 | `2e569f29` | Approved | `8ff4fc28` | Pending |

## Follow-up ledger

The follow-up started from `c18ecac4`. The 13 failures documented in [3.269](tasks/3.269.md) comprise one cancelled tool and two activity counts in R7, six delegated argument checks in R8, and two removed-memory and two expression cases in R9. R7 also covers the separate compaction failure. The packet links include the source paths, before-and-after evidence, controls, checks and D77 reviews. Counts in individual reviews overlap.

| Packet | Scope and outcome | Implementation or test commits | Integrated revision | D77 |
|---|---|---|---|---|
| [R7](tasks/R7.md) | Ten-entry window, valid compaction after withdrawal, terminal tool status, maintenance and shutdown | `c8e80cec`, `46f24e10`, `a91b0c9e`, `f674c505` | `617f8b51` | Approved |
| [R8](tasks/R8.md) | Distinct task arguments and conclusions, deterministic callback replay. Test changes only | `46d5c663`, `86bde0ab` | `886f0eb8` | Approved |
| [R9](tasks/R9.md) | Query and paged results, removal, restoration, compaction after restart and actual expression choices | `5d9c4782`, `624c63bb`, `a8174596` | `238fb540` | Approved |
| [R10](tasks/R10.md) | Current-turn result handles, delegated conclusions and status reads before and after withdrawal | `d1e17f09`, `684afb5a` | `4ba352f7` | Approved |
| [R11](tasks/R11.md) | Selected live and imported evidence during planning, generation and continuation | `3aeae54e` | `5ee68555` | Approved |
| [R12](tasks/R12.md) | Scroll pages and directory previews in the active exchange, clear, reopen and compaction | `8b213c21` | `ece53929` | Approved |
| [R13](tasks/R13.md) | Cleared QQ originals in background tools, queued callbacks, status and later delegation | `c9367ae1`, `b80efade` | `9dc41197` | Approved |
| [R14](tasks/R14.md) | Recheck selected evidence between generation and adoption of a conversation draft | `4486d6f9`, `cd28ca71`, `d7ed7068` | `ab3ecca0` | Approved |
| [R15](tasks/R15.md) | Proactive contact and roleplay when a previous idle association still owns the task slot. Test changes only | `3050dbe0` | `4aebd15b` | Approved |

## Decisions

The maintainer approved DQ01–DQ09 on 2026-12-20. D437–D443 govern these packets. R20 precedes R21. Maintainer observation remains separate from code review.

| Decision | Task | Approved rule | D77 | Reviewed revision |
|---|---|---|---|---|
| DQ01 · D437 | [R16](tasks/R16.md) | The lobby decides when to explore or enter. Only a genuine pending incoming message qualifies as a reply. Gate unsolicited speech from every route before dispatch and account once on first confirmed delivery. Retire the separate legacy group trigger because it cannot supply a valid reason. Preserve the private route, browsing and reply permissions. | Approved | `32bb821a` |
| DQ03 · D438 | [R17](tasks/R17.md) | A diary is optional context. Each mutable persona proposal must have independently eligible, relevant evidence still valid at adoption. A mixed diary may describe events from ineligible sources. An unrelated identifier cannot authorize a change. | Approved | `e326fc32` |
| DQ04 · D439 | [R18](tasks/R18.md) | Disabling a hormone stops new stimuli. Existing mood effects decay naturally over elapsed time. Restore the full eight-half-life window so traffic volume cannot change mood or caution after restart. Preserve D436 temporary empathy eligibility. | Approved | `46db8be1` |
| DQ06/DQ07 · D440 | [R19](tasks/R19.md) | Amend D432 for model-visible history. Preserve the original audit and actual execution arguments. Show only action, status and necessary safe structured fields on later reads. Exclude unverifiable historical tool copies and affected rolling summaries from prompts and further compaction. This limits repeated disclosure without isolating sessions. | Approved | `90e77e7b`, `72610569` |
| DQ09 · D441 | [R20](tasks/R20.md) | Keep normal night processing and allow one idle daytime batch at a time. After a successful daytime commit, wait at least one elapsed hour before the next daytime batch across restarts. This supports machines switched off at night. A completed batch creates candidate material without invoking reflection. | Approved | `2a1af4b8` |
| DQ02 · D442 | [R21](tasks/R21.md) | An idle Aureus may reflect on new eligible experience at any hour. Do not depend on diary completion or a night session. Count actual reflection organ calls, including unsuccessful calls, across restart. Avoid invented offline activity, daily catch-up and self-triggered work. | Approved | `a282e3db` |
| DQ05/DQ08 · D443 | [R22](tasks/R22.md) | Keep confidence indirect through expectation error and mood. Adoption makes a reply an independent action. Recheck selected memory until adoption. Its later change alone does not cancel a queued first part or later parts. This preserves the approved delivery contract while retaining D433 controls. | Approved | `c1d8df85` |

### Design implementation review

At `8f10351c` R1–R15 were complete and M05 was held. The [implementation contracts](10-decisions.md#d437--dq01--autonomous-speech-and-m05-2026-12-20) were committed in `b86c9418` before implementation. Each packet records its own D77 evidence. R17 and R18 entered the integration branch at `fdf1aa99` and `a7ce1fd5`. R19 followed at `95ea573f` and its test-only correction at `29d6b697`. R16 was reviewed in two increments, with final approval at `94683ee5`. R20 passed at `bb7fa442` before R21 began. R22 passed at `48844756` without production changes.

The pre-implementation comparison passed 1,617 tests with five obsolete tool-catalog assertions. A separate comparison exposed two private-send cases that read the result before platform acknowledgment. R19 retained the exact catalog assertions under the D297 and D339 capability rules. R16 verified actual owner binding and delivery in the QQ loopback. In the six-packet integration, three maintenance or deadline tests failed because their pauses still matched the former activity kind. R19 corrected the instrumentation without changing the expected outcomes.

The first R21 integration at `140d1c28` passed 2,568 cases and failed 12. After `702e4259`, `f412032a` added sharing checks and excluded share receipts as fresh experiences. The same 12 failures reproduced at `6fbbefbc` after the implementation review at `70dbeb39`. Starting a reflection during startup or while collecting a completed thought displaced existing idle work. The review also found incomplete channel and local account checks. At `a282e3db`, R21 waits one minute after startup and requires a fully idle beat. It rechecks the route and ownership of originals. The three failing regression files are unchanged.

D77 approved R16–R22 at `218265af`. All 2,589 cases passed across 139 selected files with 283 warnings and no skips. Ruff lint, formatting and Pyright passed on all 109 changed Python files. All 11 import contracts passed. The run used synthetic data, simulated organs and local OneBot traffic. Live observation remains with the maintainer.

<details>
<summary>Reproduce the 139-file R16–R22 selection on Windows with an existing development environment</summary>

```powershell
$files = @(
    'tests/agenda/test_open_loops.py'
    'tests/body/test_energy.py'
    'tests/channels/test_qq_test_group.py'
    @(
        'budget_calendar', 'config_metadata', 'config'
    ) | ForEach-Object { "tests/common/test_$_.py" }
    @(
        'model_runtime', 'runtime_feedback'
    ) | ForEach-Object { "tests/core/test_$_.py" }
    @(
        'dialogue_feedback', 'simulation', 'store'
    ) | ForEach-Object { "tests/feedback/test_$_.py" }
    @(
        'adopted_recall', 'agenda_flow', 'autonomous_inbox', 'autonomous_reflection',
        'boredom_drive', 'chat_capabilities', 'chat_window_clear', 'confidence_effects',
        'consolidation_gates', 'consolidation_progress', 'conversation_preference',
        'coordinators_isolation', 'cortisol', 'daytime_consolidation', 'delegated_history_clear',
        'delegated_recall', 'dialogue_feedback_failures', 'dialogue_receipts', 'diary_flow',
        'draft_recall', 'empathy_flow', 'empathy_inbox', 'exploration_flow', 'feedback_hormones',
        'focus_lifecycle', 'focus_memory_store', 'focus_working_memory', 'heuristic_impression',
        'hormone_switches', 'hormones_acceptance', 'hormones_behavior', 'hormones_flow',
        'image_note_context', 'imported_association_material', 'impulse_arbiter',
        'initiative_flow', 'initiative_inbox_recovery', 'initiative_lobby', 'initiative_parse',
        'initiative_recovery', 'initiative_rules', 'initiative_unhanded', 'legacy_qq_receipts',
        'lobby_release_h05', 'main_loop', 'maintainer_commands', 'memory_clear', 'memory_summary',
        'mood_flow', 'mood_recovery', 'navigation_activity', 'navigation_continuation',
        'nightly_material', 'nightly_reflection', 'persona_growth_flow', 'persona_growth_rules',
        'persona_growth_upgrade', 'planner_arguments', 'planner_navigation', 'planner_slimming',
        'planner_tool_loop', 'planner_tools', 'planning_flow', 'platform_history_tools',
        'proactive_entry_identity', 'proactive_multitarget', 'profile_refresh',
        'prompt_cache_ordering', 'prompt_cache_stability', 'qq_native_actions',
        'qzone_idle_replay', 'recall_continuation', 'recall_flow', 'recall_integrity',
        'reply_outbox', 'reply_reconciliation', 'reply_robustness', 'reply_splitting', 'residence',
        'rolling_summary_recovery', 'round_gateway_timing', 'self_observation_h08',
        'sleep_working_memory', 'social_ledger_integration', 'subagent_manager', 'subagent',
        'summary_lookup_work', 'thought_deadline', 'thought_slot', 'tool_history_projection',
        'unified_lobby_wakeup', 'web_memory_summary', 'working_memory'
    ) | ForEach-Object { "tests/heartbeat/test_$_.py" }
    @(
        'effects', 'empathy', 'hormones', 'state'
    ) | ForEach-Object { "tests/hormones/test_$_.py" }
    'tests/lab/test_energy.py'
    @(
        'diary_book', 'history', 'memory_correction_and_reinforcement', 'memory_index',
        'message_boundary'
    ) | ForEach-Object { "tests/memory/test_$_.py" }
    'tests/monitor/test_hormone_curves.py'
    'tests/mood/test_mood.py'
    @(
        'prompt_cache_transport', 'topology'
    ) | ForEach-Object { "tests/organs/test_$_.py" }
    'tests/safety/test_gateway.py'
    @(
        'export_handbook', 'expression_vector_runtime', 'inbox_timeline_delivery',
        'initiative_runtime', 'persona_growth_runtime', 'roleplay_mode', 'stale_message_handling',
        'timeline_slimming_and_focus_memory'
    ) | ForEach-Object { "tests/test_$_.py" }
    @(
        'chat_receipts', 'config_api', 'config_defaults', 'inbox_retention',
        'memory_correction_api', 'overview_idle_choices', 'overview_vital_signs',
        'planner_tools_api', 'prompt_api', 'prompt_http_integration', 'session_settings_api',
        'timeline_api'
    ) | ForEach-Object { "tests/web/test_$_.py" }
)
uv run --offline --no-sync python -m pytest -q --disable-warnings --tb=short -rs --show-capture=no @files
```

</details>

## Cross-session procedure

1. **Dispatch.** Provide the packet path and audit baseline. Record the session or branch and actual starting revision. If a later change already addresses a finding, supply current evidence for review.
2. **Implementation.** The assignee updates their packet from Ready for Implementation to In Progress. Record changed files, commits, numbered checks, commands, outcomes, unresolved questions and untested limits in the packet. No live models, private data, remote pushes or application restarts are authorized by this tracker.
3. **Return.** Mark Ready for Review only when all applicable checks have evidence. Return the packet ID, branch, base and head revisions, named check results, remaining risk and shared-file conflicts. The reviewer updates the ledger serially.
4. **D77 review.** Check the actual diff and production callers, fake-clock and transport boundaries, success and failure behavior, controls, source validity, state ownership and unnecessary changes. Record the reviewed revision and verdict in Acceptance Review. For Changes Requested, list failed IDs and required corrections. Recheck the replacement revision.
5. **Integration.** After approval, integrate serially into local main under project rules. Record the merge revision and the checks run on that revision. Track maintainer takeover, live observations and explicit acceptance independently. Mark Complete only against the accepted scope.

## Combined acceptance

| Cross-packet scenario | Required evidence on integrated revision | Revision / verdict |
|---|---|---|
| R1 + R5 | Same-number QQ and timeline originals, high and low affinity, disabled kind, later mood and prompt, removal and restart | Passed · `8ff4fc28` · hurt off gave zero for both DM orders |
| R2 + R3 | Known private entry, correct authority, disabled browsing and directed high-fatigue controls | Passed · `2b6b52fa` and integrated suites · friend unread off/on 1/0 |
| R2 + R4 + R6 | Confirmed, rejected and partial sends update relationship and conflict state once where eligible, with no stranded window | Passed · `3c3dd201` · full, partial and rejected receipts, including diary overlap |
| R3 + R6 | High-fatigue recheck and later recovery without a new incoming message, including a newer active session | Passed · `3c3dd201` · recovery, distinct sessions and newer same-key turn |
| R4 + R5 | Immediate peer response, failure injection and subsequent confidence, hormone and mood changes under individual switches | Passed · `8ff4fc28` · timed continuation and sticker, see review evidence |
| R6 + diary | Actual task, focus sample, broadcast and resulting synthetic diary material agree | Passed · `3c3dd201` · private event count 1/0 with broadcasting on/off |

## Review history

| Packet / finding | Reviewed revision | Reviewer | Evidence / outcome | Next owner |
|---|---|---|---|---|
| Round 1 baseline | `54e423ab42b6` | Main audit | Static review only. 15 findings in six packets, M05 on hold, five questions open. | Maintainer for dispatch |
| R1 | `7fdd99e5` | D77 | H01.1 depends on Replyer timing. [Rework details](tasks/R1.md#acceptance-review) on branch at `9f1966cc`. | R1 implementer |
| R2 | `12c6f224` | D77 | Stale owner effects after in-flight rebind or revocation. [Rework details](tasks/R2.md#acceptance-review) on branch at `e367b38b`. | R2 implementer |
| R3 | `d9234e20` | D77 | All nine checks approved. 202 passes in isolation. Integrated by fast-forward. | Maintainer observation |
| R1 | `e2efed40` | D77 | Both reply orders now record one event, with correct eligibility. | Maintainer observation |
| R2 | `8b70b773` | D77 | Rebind and revocation prevent stale writes. Confirmed transport evidence survives. | Maintainer observation |
| R5 | `3405be3b` | D77 | All seven checks passed. Integrated after R1 and R2. | Maintainer observation |
| R4 | `fa9ec4b0` | D77 | All twelve checks passed with R2 authority checks and R5 switches. | Maintainer observation |
| R6 | `ba8f3805` | D77 | Window still stranded on rejection during diary work. Two Pyright errors and a vacuous event check. | R6 implementer · `d4c01c57` |
| R6 | `674539ec` | D77 | All six checks passed. [Re-review](tasks/R6.md#acceptance-review) includes the diary overlap, corrected fixtures and private event assertion. | Maintainer observation |

## Review evidence

### Integrated follow-up review

**All 1,992 cases in 135 files passed in one run at `018f6904`.** No cases in the selection failed, skipped or were deselected. Pytest reported 445 warnings. The application and tests were identical to `4aebd15b`. All 37 changed Python test files were included. All 84 Python files changed since `54e423ab` passed Ruff lint, format and Pyright. All 11 import contracts, the handbook export, core document hygiene and whitespace checks passed.

The earlier 133-file selection passed 1,942 cases and excluded ten `qq_integration` cases. Those ten cases and 39 additional channel checks passed using a synthetic OneBot service on `127.0.0.1`. The previously skipped public-source comparison also passed for bidirectional v1 and v2 bundles. The final run included all of these cases with the pinned service file and external connections blocked. No real QQ account, model or private data was involved.

The first combined run at `ab3ecca0` covered all 36 changed test files and adjacent callers. Of 118 files, only the proactive contact runtime test failed. The run passed 1,735 cases, skipped one optional reference comparison and excluded two synthetic OneBot integrations. An independent delivery selection passed 65 cases and excluded eight synthetic OneBot integrations. [R15](tasks/R15.md) traces the remaining failure to collection timing. The final selection includes both groups and 11 related files. Counts from earlier checks overlap and must not be added to the final result.

Independent replays with both local and imported evidence suppressed all eight obsolete replies during automatic planning, explicit planning, reply generation or the interval before draft adoption. Each unmodified control delivered once. A second set of six synchronous delegation replays distinguished valid current conclusions from later copies. A gated background task completed once without a clear and produced no stale callback after either clear or withdrawal. Both Web read paths retained authorized output in the active exchange and omitted it from new activity, private events and later requests after both clear commands.

For the same four selected hits, the independent SQLite replay measured 599 virtual machine steps with 32 imported records and 599 with 4,096. The synthetic dataset contained one selected local entry and three selected imported entries. Removing the local entry left all three imports valid. This checks the lookup shape on those two datasets only.

<details>
<summary>Reproduce the integrated selection in PowerShell</summary>

Run from a clean checkout with its prepared Python environment. The ten marked OneBot cases use a local loopback service. To include the interoperability case, point `AUREUS_FIXED_BUNDLE_SOURCE` to a temporary copy of the [public service file](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/A_memorix/core/runtime/services/bundle_admin_service.py) pinned in [THIRD_PARTY.md](../THIRD_PARTY.md). The file used here had SHA-256 `2a0f4453c1c2b2900fda84defd4457773bdc27c052b32a3f8981470e07709d71`. Without that variable the comparison is skipped. The test uses synthetic knowledge and image data. It does not require a local MaiBot installation.

```powershell
$cases = @(
    'tests/body/test_global_boredom.py'
    'tests/channels/test_qq_behavior_replay.py'
    'tests/channels/test_qq_directory.py'
    'tests/channels/test_qq_people_history.py'
    'tests/core/test_cognitive_layer.py'
    'tests/core/test_runtime_feedback.py'
    'tests/feedback/test_dialogue_feedback.py'
    @(
        'affinity_flow', 'agenda_flow', 'associative_thoughts', 'async_subagent', 'autonomous_inbox',
        'body_behaviors', 'body_sampling', 'body_summary', 'boredom_drive', 'brief_profile_delivery',
        'busy_group_debounce', 'chat_capabilities', 'chat_window_clear', 'conflict_receipts',
        'conversation_energy', 'conversation_preference', 'delegated_history_clear',
        'delegated_recall', 'dialogue_feedback_failures', 'dialogue_receipts', 'diary_flow',
        'draft_recall', 'emoji_label_maintenance', 'empathy_flow', 'empathy_inbox',
        'exploration_flow', 'expression_delivery', 'expression_recall', 'expression_rerank_flow',
        'fatigue_priority', 'feedback_hormones', 'focus_lifecycle', 'focus_memory_store',
        'focus_working_memory', 'heuristic_impression', 'heuristic_recall', 'hormone_switches',
        'hormones_acceptance', 'hormones_behavior', 'hormones_flow', 'imported_association_material',
        'impulse_arbiter', 'inbox_attention', 'inbox_reply_review', 'initiative_flow',
        'initiative_inbox_recovery', 'initiative_parse', 'initiative_recovery', 'initiative_rules',
        'initiative_unhanded', 'jargon_delivery', 'jargon_evidence', 'judging_flow',
        'language_maintenance', 'legacy_qq_receipts', 'lobby_release_h05', 'main_loop',
        'maintainer_commands', 'memory_clear', 'memory_summary', 'mood_flow', 'navigation_activity',
        'navigation_continuation', 'people_flow', 'planner_arguments', 'planner_navigation',
        'planner_slimming', 'planner_tool_loop', 'planner_tools', 'planning_flow',
        'platform_directory', 'platform_history_tools', 'proactive_entry_identity',
        'proactive_multitarget', 'profile_refresh', 'prompt_cache_ordering', 'prompt_cache_stability',
        'pseudo_cli_viewport', 'qq_native_actions', 'qzone_idle_replay', 'recall_continuation',
        'recall_flow', 'recall_integrity', 'recall_merge', 'recall_resources', 'recall_status',
        'reply_outbox', 'reply_reconciliation', 'reply_robustness', 'reply_splitting', 'residence',
        'rolling_summary_recovery', 'round_timing_details', 'round_trace', 'self_observation_h08',
        'sleep_working_memory', 'speaker_profile_recall', 'subagent', 'subagent_manager',
        'summary_lookup_work', 'thought_deadline', 'thought_slot', 'unified_lobby_wakeup',
        'web_memory_summary', 'working_memory'
    ) | ForEach-Object { "tests/heartbeat/test_$_.py" }
    'tests/hormones/test_effects.py'
    'tests/hormones/test_empathy.py'
    @(
        'bundle_generation', 'bundle_interop', 'graph_query', 'history', 'hybrid_recall',
        'memory_correction_and_reinforcement', 'memory_index', 'message_boundary'
    ) | ForEach-Object { "tests/memory/test_$_.py" }
    'tests/organs/test_prompt_cache_transport.py'
    @(
        'd109_expression_recall_gate', 'expression_vector_runtime', 'initiative_runtime',
        'roleplay_mode', 'stale_message_handling', 'timeline_slimming_and_focus_memory'
    ) | ForEach-Object { "tests/test_$_.py" }
    @(
        'chat_receipts', 'inbox_retention', 'overview_subagents', 'prompt_api',
        'prompt_http_integration', 'recall_feedback_api'
    ) | ForEach-Object { "tests/web/test_$_.py" }
)
uv run --offline --no-sync python -m pytest -q --disable-warnings --tb=short -rs --show-capture=no @cases
```

</details>

### Final R6 review

On `3c3dd201`, 721 cases across 47 files passed with two QQ integration cases excluded. This selection overlaps previous runs. The original diary overlap now yields two lobby wake-ups in two eligible intervals, matching the control. Split delivery during diary work preserved one success and one failure without stranding the window. Full and partial proactive delivery each settled once. A completely rejected send settled no success effects. The real private event query and both corrected fixture types passed. All nine changed Python files passed Ruff and Pyright and all 11 import contracts held.

The six original implementation reviews are complete. Record live observations and explicit maintainer acceptance separately in the ledger. [R7](tasks/R7.md) subsequently resolved the separate compaction assertion. R16 resolved M05 under D437.

### Second review

The isolated candidate with all five submissions passed 717 cases with two integration cases excluded. The independent overlap probe failed both there and on R6 alone. The approved tree `8ff4fc28` excludes R6. In a separate 51-file selection on that tree, 794 passed and 10 QQ integration cases were excluded. These selections overlap. Ruff lint and formatting and Pyright passed on 39 changed Python files. All 11 import contracts, handbook export, core document hygiene and whitespace checks passed in a clean checkout. Verification used synthetic data and offline channels.

With R4 and R5, a same-second response to each of a sticker and timed continuation gave one confidence sample. Mood valence was 0.175 with joy enabled and 0.05 with joy disabled. An injected outcome update failure left feedback unknown, confidence samples at zero and valence at zero. With R1 and R5, disabling hurt suppressed empathy for both delayed and immediate DM replies and the already-retained control.

R5 moved the six historical Planner instruction assertions to the actual system context. They passed. The separate baseline compaction test still fails at `tests/test_timeline_slimming_and_focus_memory.py:170` on `8ff4fc28`. No live acceptance has been inferred.

### First review

The isolated combination of `7fdd99e5`, `12c6f224` and `d9234e20` passed 323 focused cases. The only import conflict required keeping R3's `Priority` while removing R1's obsolete `PeopleConfig` import. The two additional timing probes above failed both in combination and on each affected branch. The combination was excluded from main.

The adjacent selection returned 152 passes and the same seven failures on both the combination and clean `0f1e29f2`. These were the original baseline failures. In `tests/heartbeat/test_hormones_flow.py` they were the four cases of `test_judgment_affects_only_the_next_round`, `test_judge_does_not_reuse_private_or_other_group_evidence` and `test_roleplay_disallows_state_guidance_for_judgment`. The seventh was `tests/test_timeline_slimming_and_focus_memory.py::test_focus_rejects_recall_during_compaction_and_rechecks_after_reopen`. No live model, platform or maintainer acceptance is implied.
