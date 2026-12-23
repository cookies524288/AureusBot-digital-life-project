# Phase 3 · Final review

## Current baseline

The maintainer accepted all work through `13b80d9de`, including 3.275, D501 and the worker startup repair. The [task register](tasks/README.md) points to the original Git revisions. Local copies are under `docs/archive/tasks/`. The dated review statuses in the [roadmap](08-roadmap.md#phase-3--memory-and-relationships-final-review) are historical.

[Interaction context](02-architecture.md#shared-interaction-context) follows D500. [D501](10-decisions.md#d501--separate-short-term-autonomous-thoughts-from-long-term-manual-memos-2026-12-23) separates decaying autonomous thoughts from manually maintained memos on schema `0032_memos`. Historical image indexing defers unsupported MPO attachments and continues with subsequent images.

## Phase 3 review findings

Offline checks used temporary data, a manual clock and synthetic inputs. These findings are pending prioritization.

- [Worker readiness](../aureus/cli/worker.py) returned 503 with a ready worker and no scheduler, the configuration produced by disabling background refresh. The [supervisor](../aureus/host/supervisor.py) requires a ready response before its startup deadline.
- [Export and restore](../aureus/core/portability.py) reproduced a missing image when an attachment was saved between file enumeration and SQLite backup. A separate forced import replaced a synthetic newer database and produced an automatic backup that this version refused to restore.
- [Memo edits](../aureus/web/memo_api.py) accepted a stale update and deletion after another writer changed the entry. The first list read after lowering capacity permanently prunes overflow by design. Clarify when that write belongs.
- D312 flags [navigation](../aureus/heartbeat/heartbeat_navigation.py) and [timeline routes](../aureus/web/timeline_api.py). Review [outcome handling](../aureus/heartbeat/heartbeat_outcomes.py) and the 204 cross-module bindings in [Heartbeat](../aureus/heartbeat/main_loop.py) alongside the file limits.
- Reconcile the public import rule, model reload, QQ transport, persona materials and energy allowances with the current implementation. The generated HTTP reference describes inbox media as JSON even when the response contains an image.

## Next steps

Agree on Phase 3 closure scope before implementation. The next decision number is D502. Core validation E1–E7 remains a separate scheduling decision under [D89](08-roadmap.md#finalization--core-validation).

## Pitfalls

- Preserve `findings.open_loop_id` when changing the legacy `open_loops` table. Migrations enable SQLite foreign keys.
- Keep `docs/10-decisions.md` in CRLF. The roadmap has 419 of 420 lines.
- Retain the [earlier measurements and deferred work](https://github.com/cookies524288/AureusBot-digital-life-project/blob/54e423ab42b6a5c8cdfb1b02b20df445eab29bff/docs/tasks/3.246-governance.md#explicitly-deferred--maintainer-owned) and [developer guide](11-dev-guide.md). Launcher restarts belong to the maintainer.
