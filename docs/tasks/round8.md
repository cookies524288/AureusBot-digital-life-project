# Round 8 · Historical defects and backend structure

Status: Ready for Implementation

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
