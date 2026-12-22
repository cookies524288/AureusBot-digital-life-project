# Round 8 · Historical defects and backend structure

Status: Accepted by D77 and offline joint verification on 2026-12-22

Design: [D495](../10-decisions.md) · [Roadmap](../08-roadmap.md#L349) · [Task conventions](README.md)

## Baseline and completion

The maintainer authorized implementation, joint acceptance and publication to main. Parent `0aa91fb46` includes the [Round 7 results](../backend-structure-tracker.md#joint-results). Daily recorded 8,252 passes, four skips and three failures. Two recall-enabled J13 variants failed at the later permission/removal loop after initial success. The Web access check flagged server.py line 767. QQ passed 315 cases. Ruff reported two formatting files and seven E501 lines. Four files, one class and eight signatures exceed D312 defaults. The fourteen allowances include one obsolete directory.py cap.

Close the two defects before structural changes. Require zero failing daily and synthetic QQ cases, reviewed skips, zero actual excesses and zero allowances. Keep 900 lines, 40 direct methods, 12 arguments and the configured 100-column style. Review actual responsibility boundaries, public imports, error behavior, CPU and SQL cost, ownership, receipt ordering and authorization. Follow D77, D78, D103, D112, D203, D312, D409, D415, D432, D444, D454, D488–D489 and D493. Use injected clocks, temporary homes, fake organs, mock transports and synthetic records. Live instances, personal data and real services are outside the replay.

## Task register

| Batch | Owner task | Scope |
|---|---|---|
| 1 | [R98 · Trace learned jargon across restart](R98.md) | J01–J08 |
| 1 | [R99 · Keep Web embedding reads on the core loop](R99.md) | J09–J13 |
| 2 | [R100 · Complete typed Web application assembly](R100.md) | S24 · create_app 64 arguments · J14–J16 |
| 2 | [R101 · Separate person profiles, robot marks and recall](R101.md) | S25 · PeopleDirectory 51 methods · J17–J21 |
| 3A | [R102 · Group inbox route dependencies](R102.md) | S26 · register_inbox_routes 15 arguments · J09, J15, J22 |
| 3A | [R103 · Group people and resource registrations](R103.md) | S27–S28 · people 14 and resources 17 arguments · J17–J21 |
| 3A | [R104 · Split learning workbench routes and list filters](R104.md) | S29–S30 · 984 lines and listing 13 arguments · J05–J07, J16 |
| 3B | [R105 · Reduce Web server orchestration](R105.md) | S31 · server.py 1089 lines · J09–J16, J21 |
| 4A | [R106 · Group reply delivery and receipt options](R106.md) | S32 · ReplyOutbox.enqueue 15 arguments · J22–J24 |
| 4A | [R107 · Group QQ space operations](R107.md) | S33 · QzonePlatform constructor 13 arguments · J25 |
| 4A | [R108 · Group plugin host lifecycle policy](R108.md) | S34 · PluginBackendHost constructor 15 arguments · J26 |
| 4B | [R109 · Separate Windows process identification and control](R109.md) | S35 · debug_restart.py 1135 lines · J27 |
| 4B | [R110 · Extract baseline database definitions](R110.md) | S36 · migration_schema.py 1088 lines · J28 |
| 5 | [R111 · Clear repository formatting and long lines](R111.md) | J30 · two formatting files and seven E501 lines at baseline |
| 5 | [R112 · Retire all historical structural allowances](R112.md) | S24–S36 · J30 |
| 6 | [R113 · Integrated acceptance and release](R113.md) | J01–J30 |

## Integration order

1. Reproduce R98 and R99 independently. Compare candidate, fitted and dispatched state. Check real thread ownership in addition to the static guard.
2. Run R100 and R101 in isolated worktrees after the two fixes. The main reviewer reconciles shared caller edits and retests grouped assembly with the new people owners.
3. Parallelize R102–R104 using distinct registration blocks. Merge serially before R105 extracts the assembled routes. Compare OpenAPI and runtime behavior after each merge.
4. Parallelize R106–R108 and then R109–R110. Validate failure paths, frozen schema and control isolation with synthetic fixtures.
5. Apply R111 first. Keep the parent caps until R112 proves the production scan empty. Remove the obsolete file cap with all other caps.
6. R113 owns integrated gates. Review and commit each runnable increment separately. Return failed reviews to the owner, repeat affected checks, and publish the reviewed main by fast-forward after acceptance. Record local and remote revisions.

## Joint scenarios

| ID | Required behavior |
|---|---|
| J01 | Learn, persist, restart and match a synthetic term |
| J02 | Separate two meanings across groups and private chat |
| J03 | Use acquired vocabulary with learning off |
| J04 | Suppress injection with recall off |
| J05 | Retain valid knowledge after route changes |
| J06 | Remove, restore, edit and reopen |
| J07 | Withdraw originals and run history retention |
| J08 | Compare long, tight and roomy Planner and Replyer requests |
| J09 | Read core state through distinct Web and core loops |
| J10 | Change model binding during a read |
| J11 | Read a missing or rebuilding index |
| J12 | Change expression source grants during projection |
| J13 | Handle busy, stopped and timed-out core operations |
| J14 | Compare grouped and legacy Web assembly |
| J15 | Verify login, same origin, session and socket behavior |
| J16 | Filter, import and export language and emoji rows |
| J17 | Resolve owners and cross-account links |
| J18 | Preview, edit, undo and override profile aliases |
| J19 | Apply robot marks at learning admission |
| J20 | Recheck source-specific profiles at recall |
| J21 | Observe Web updates through core person reads |
| J22 | Split, quote and settle platform receipts in order |
| J23 | Interrupt, withdraw and correct pending sends |
| J24 | Charge proactive action at first text confirmation |
| J25 | Recheck public QQ space material and budgets |
| J26 | Start, disable, time out and recover plugin backends |
| J27 | Reject the wrong Windows process chain |
| J28 | Compare fresh and migrated database objects |
| J29 | Replay Round 6 and 7 cross-system evidence |
| J30 | Check repository quality, contracts and empty allowances |

## Evidence and release

- Run focused modules via `uv run --offline --no-sync python -m pytest -q`. Track exact revisions, commands, results, unexpected skips and any changed owner references. Use the [QQ counterexamples](qq-regression-audit.md), [Round 6](../cross-system-tracker.md#integrated-review) and [Round 7](../backend-structure-tracker.md#joint-results).
- Compare paired runs after warmup for language retrieval, fitted input, Web construction, person reads, expression clusters, receipts, schema and host construction. Capture non-timing outcomes including route, query or callback counts. Investigate repeatable regressions on equivalent inputs.
- Require `uv run --offline --no-sync python scripts/check.py --daily` including docs, backend, OpenAPI, handbook, Ruff format and lint, Pyright and import contracts. Run `uv run --offline --no-sync python -m pytest -q -m qq_integration` and check the parent ID set. Check the complete diff, explicit residuals, clean status and remote revision.
- Document decisions and reviews in English. Use Chinese for maintainer communication and commits. The main reviewer owns final handoff, roadmap, progress and links. The maintainer performs live launcher observation after delivery.

## Final structure

The unchanged D312 checker measures lines, direct methods and declared parameters excluding instance and class receivers. Measurements use 0aa91fb46 and ca0c2cd81. The last column identifies the retained responsibility or the new owner.

| ID | Measurement | Before | After | Responsibility |
|---|---|---:|---:|---|
| S24 | create_app parameters | 64 | 5 | Typed compatibility adapter with 59 optional fields. Internal callers use grouped context. |
| S25 | PeopleDirectory methods | 51 | 29 | Identity and coordination. Profiles, robot marks and recall have separate owners. |
| S26 | Inbox route parameters | 15 | 10 | Inbox dependencies and media access |
| S27 | People route parameters | 14 | 9 | Profile source and service dependencies |
| S28 | Resource route parameters | 17 | 7 | Store and service groups |
| S29 | learning_workbench_api.py lines | 984 | 572 | Emoji routes and shared models extracted |
| S30 | Language listing parameters | 13 | 1 | Validated filter model |
| S31 | server.py lines | 1,089 | 740 | Session routes, scope handling and assets separated |
| S32 | ReplyOutbox.enqueue parameters | 15 | 12 | Explicit delivery and receipt options |
| S33 | QzonePlatform constructor parameters | 13 | 10 | QQ space operations |
| S34 | PluginBackendHost constructor parameters | 15 | 11 | Host lifecycle policy |
| S35 | debug_restart.py lines | 1,135 | 277 | Launch chain, process identity and pipe control separated |
| S36 | migration_schema.py lines | 1,088 | 435 | Ordered definitions in baseline_schema.py |

The extra directory.py file allowance was already obsolete (829 lines before, 494 after). [R112](R112.md) verified the empty production scan before removing all 14 allowances. The final baseline keeps three empty sections and limits of 900, 40 and 12. At the exact boundaries all synthetic controls passed. One unit above each boundary produced three independent rejections.

## Integrated evidence

Focused selections overlap. Use the final daily and QQ counts for comparison across releases.

| Scenarios | Review evidence |
|---|---|
| J01–J04 | [R98](R98.md) at fb0cb0f66. Both recall-on variants and the recall-off control passed unchanged. Reopened storage retained the two meanings. Disabling acquisition left existing knowledge usable. |
| J05–J08 | Message 105 first lost the terms during fitting. The 12,406-token candidate now fits in 11,956 against 12,000. Removal, restoration, editing and expiry selected the expected records. The 2,000 and 24,000 controls and one-token boundaries cover dispatch dependencies. |
| J09–J13 | [R99](R99.md) and [R105](R105.md). Two-loop fixtures covered rebinding, rebuilding, missing indexes and grant removal. The independent probe recorded only core access for tracked callbacks across eight endpoints. Five operations each returned 503 when busy or stopped and 504 on timeout. |
| J14–J15 | [R100](R100.md) and [R102](R102.md). Both legacy mappings matched the parent. Missing required and unknown keys failed. Three application configurations matched in order and schema. At e79ad198d all 258 Web checks passed, including three local loopback cases. In-flight withdrawal and grant removal each returned uncached 404 in place of a private 200. |
| J16 | [R104](R104.md). Compared 50 responses, ordered routes, mixed filters and validation order. The original model reference and QQ request description survived extraction. The browser follow-up at 78786d9fd passed 40 people, learning and inbox cases. |
| J17–J21 | [R101](R101.md) and [R103](R103.md). Checked ownership, stale previews, apply and undo, aliases, uncommitted robot marks and rollback, source-specific reads in the same transaction, and Web edits observed by the core. The 58 shared caller and context checks passed together. |
| J22–J24 | [R106](R106.md). Tracking and waiting varied independently. Focused replays covered ordering, pending and rejected segments, interruptions, withdrawal, corrections and first-text accounting. |
| J25 | [R107](R107.md). Both 81-case runs passed. Disconnection and late authorization denial blocked transport. A failed operation left the successful-like allowance intact. |
| J26 | [R108](R108.md). The 67 plugin cases cover disablement, timeouts, capped backoff and separate data roots. Combined delivery, QQ space and host checks at 008a424f9 passed all 222 cases. |
| J27 | [R109](R109.md). The 92 simulated cases covered both launch chains, stale PIDs, rejected identities, locks and pipe timeouts. All 51 classes and functions matched after normalizing names and docstrings. |
| J28 | [R110](R110.md). The 139 migration checks passed. Ordered SQL, 196 trace entries, all 243 SQLite catalog rows and validation results matched the parent. Version 1 and the migration history are unchanged. |
| J29 | All 465 cases across 22 Round 6 modules and 169 case IDs for 25 Round 7 scenarios passed. Replayed five capacity controls. Only saturated permits delayed the Planner by 250 simulated ms. Execution remained 13 simulated ms. |
| J30 | [R111](R111.md), [R112](R112.md) and [R113](R113.md). The clean daily gate passed all quality stages with zero structural excesses or allowances. All 199 OpenAPI paths, 233 expanded routes and 64 legacy fields matched the parent. |

## Acceptance Review

D77 approved R98 through R113. The final runtime and test revision is ca0c2cd81. The clean daily gate at b8ed5c5c0 passed 8,313 cases with four existing skips. The 315 synthetic QQ cases and 63 selected browser cases passed separately. Across these three selections 8,691 unique cases passed. See [integrated results](R113.md#integrated-results), [measurements](R113.md#measured-workloads) and [browser limitations](R113.md#browser-evidence). Live observation follows a maintainer restart.
