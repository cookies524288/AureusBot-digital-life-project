# Phase 3 · Governance implementation

## Current baseline

The maintainer accepted all work through `13b80d9de`, including 3.275, D501 and the worker startup repair. The [task register](tasks/README.md) points to the original Git revisions. Local copies are under `docs/archive/tasks/`. The dated review statuses in the [roadmap](08-roadmap.md#phase-3--memory-and-relationships-final-review) are historical.

[Interaction context](02-architecture.md#shared-interaction-context) follows D500. [D501](10-decisions.md#d501--separate-short-term-autonomous-thoughts-from-long-term-manual-memos-2026-12-23) separates decaying autonomous thoughts from manually maintained memos on schema `0032_memos`. Historical image indexing defers unsupported MPO attachments and continues with subsequent images.

## Work in progress

[D502](10-decisions.md#d502--plan-phase-3-governance-before-implementation-2026-12-23) records the six rounds in the [register](tasks/README.md#phase-3-governance). [D503](10-decisions.md#d503--proceed-with-independent-governance-work-2026-12-23) directs independent work to continue while the maintainer considers product choices. The maintainer authorized publication to main. The original archive and planning revisions are `5fc5b6d6e` and `7701c0ad6`.

| Order | Scope | Entry point |
|---|---|---|
| R114–R118 | Worker readiness, export consistency, recoverable force import, stale memo edits and retention | [Round 9](tasks/round9.md) |
| R119–R123 | Task ownership, outcome collection, delivery receipts and navigation | [Round 10](tasks/round10.md) |
| R124–R128 | Web routes, media and live-round responses, generated types and shared rendering | [Round 11](tasks/round11.md) |
| R129–R132 | Public imports, ownership, structural checks and compatibility | [Round 12](tasks/round12.md) |
| R133–R137 | Current references, configuration activation, storage and developer guidance | [Round 13](tasks/round13.md) |
| R138–R143 | Integrated Windows candidate, recovery, joint cases, package and sustained load | [Round 14](tasks/round14.md) |

## Next steps

R114–R116 passed offline. The disabled worker starts and the host reports `disabled`. Exports verify available originals from the database copy. Forced imports check both versions and the automatic backup before replacement. R117 reproduced stale writes. R118 pinned current capacity behavior. R119 recorded 204 bindings. R120 isolated task collection and passed 444 focused tests. R121 preserved receipt ownership on window re-entry. R122 reduced navigation to 770 lines and R123 retained 173 bindings including all 47 public operations. The combined replay passed 1,225 and the QQ selection passed 333. Continue with the R124 operation inventory and R125 route split. See the [review](tasks/round10.md#acceptance-review) for the later guard and supplemental replays.

The [Round 9 questions](tasks/round9.md#open-design-questions) cover strict disabled-worker evidence, memo write compatibility and permanent pruning on reads. D501 remains current. [Round 12](tasks/round12.md#open-design-questions) covers public submodules and binding checks. The next decision number is D504. E1–E7 retain a separate scheduling decision under [D89](08-roadmap.md#finalization--core-validation).

## Pitfalls

- R125 owns the remaining 912-line timeline module and its 13 registration arguments. Preserve the empty baseline and the 900/40/12 limits.
- Preserve `findings.open_loop_id` when changing the legacy `open_loops` table. Migrations enable SQLite foreign keys.
- Keep `docs/10-decisions.md` in CRLF. The roadmap has 419 of 420 lines.
- Retain the [earlier measurements and deferred work](https://github.com/cookies524288/AureusBot-digital-life-project/blob/54e423ab42b6a5c8cdfb1b02b20df445eab29bff/docs/tasks/3.246-governance.md#explicitly-deferred--maintainer-owned) and [developer guide](11-dev-guide.md). Launcher restarts belong to the maintainer.
