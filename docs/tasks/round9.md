# Phase 3 · Round 9 · Worker readiness, recoverable data and concurrent memo edits

Status: R114–R118 reviewed · Q1–Q3 implemented and verified in Round 15 · P1

Design: [D502 and D501](../10-decisions.md), D28, D31, D280, D381, D392, D432. See the [round register](README.md#phase-3-governance).

## Read First

- [User data](../14-user-data.md), [runtime and Web](../handbook/backend.md), [memo behavior](../handbook/behavior.md#effective-activity) and [release checks](../11-dev-guide.md).
- Trace [open_core](../../aureus/core/runtime.py), [worker health](../../aureus/cli/worker.py), [supervision](../../aureus/host/supervisor.py), [host aggregation](../../aureus/host/app.py) and [release evidence](../../scripts/release_gate.py).
- Inspect [transfer](../../aureus/core/portability.py), [media ownership](../../aureus/heartbeat/inbox_media_archive.py), [the memo store](../../aureus/agenda/memos.py), [HTTP writes](../../aureus/web/memo_api.py), [the editor](../../frontend/aureus-console/src/routes/monitor/memo-card.tsx) and [expected-state checks](../../aureus/heartbeat/session_notes.py).

## Goal and Acceptance

A supported configuration starts reliably, a successful export can be restored, and an old editing session cannot silently overwrite a newer memo. Reproduce each observation with temporary homes, deterministic barriers and a manual clock.

| ID | Baseline at `5fc5b6d6e` | Acceptance evidence |
|---|---|---|
| R114 | With background refresh disabled a ready worker reported HTTP 503, `starting/missing`. A running scheduler yielded 200. | A disabled deployment reaches readiness through the host. Unexpected absence, stopped, starting and failed cases remain distinguishable. |
| R115 | A save between file enumeration and SQLite backup restored an available row without the image. | Restore each successful archive to a fresh home. Verify available links, MIME type and original bytes. |
| R116 | Forced import replaced a newer target database. The same build refused the resulting automatic backup. | Check the target and staged package independently. Refuse unsafe replacement before displacing files. Prove a valid backup restores. |
| R117 | A stale PATCH returned 200 and a stale DELETE returned 204 after intervening edits. | One write succeeds against a shared revision. A stale operation preserves newer content and reports a conflict. |
| R118 | Reducing capacity from three to two permanently removes overflow on the next list read. | Record the retention decision and exercise its exact trigger, order, disabled state and persistence after reopen. |

## Change Summary

- R114 owns the relationship between the runtime switch, worker health, host forwarding and strict release policy.
- R115–R116 own export consistency, import preflight and recovery. Reuse snapshot, manifest, staging, single-instance lock and rollback machinery. Trace callers of `collect_export_files` and automatic backups.
- R117 crosses Agenda, tool writers, Web schemas, generated types, monitor queries and dialogs. R118 owns retention semantics. Update handbook entries and packaged console assets with each affected increment.

## Interfaces

- `GET /api/health` derives expected scheduler presence from active configuration. Carry that expectation into `_health_payload`. Proposed `scheduler="disabled"` denotes deliberate omission. A missing object alone carries insufficient information. Preserve schema, version, queue, read-model and restart fields.
- Keep `export_data`, `collect_export_files` and `import_data` as entry points. Report inconsistent snapshots and incompatible targets via `PortabilityError` with the original cause where applicable. Keep CLI exit codes truthful.
- Proposed memo contract pending Q2. Return a store-owned revision in `MemoSummary`. Compare the revision seen by the editor with the current row inside the same transaction as `update_memo` or `delete_memo`. Return the committed revision after editing. Preserve creation 201, update 200, deletion 204, missing 404 and validation 422. A stale 409 needs a distinct machine-readable reason because disabled writes already use 409.

## Configuration

Exercise `background.enabled`, `heartbeat.memos_enabled` and `heartbeat.memos_max_items` (default 20, range 1–100) using loaded values. Preserve explicit import backup opt-out as a separate case. Reuse the current switches.

## Behavioral Details and Edge Cases

### R114 · Worker and host

| Worker | Expected scheduler | Observed scheduler | Worker response |
|---|---|---|---|
| Initializing | Either | Absent or starting | 503 until initialization completes |
| Ready | Disabled | Absent | 200 with deliberate omission visible |
| Ready | Enabled | Started and healthy | 200 with ready scheduler |
| Ready | Enabled | Missing or stopped | 503 with actual scheduler state |
| Any | Enabled | Scheduler error | 503 with failed state and safe error text |

Pass a real absent value through the fixture. The current helper can substitute a healthy fake. Exercise initial wait and later probes. Verify zero startup timeouts or restarts in valid modes and the existing failure path on a failed queue or read-model query.

### R115 · Export snapshot

1. Save a known image and link it to an inbox message. Run a control export and import. Read the restored bytes through `InboxMediaArchive.read`.
2. Pause transfer between file selection and database copy. Commit a second save, then resume. Repeat with eviction or cleanup during copying and two links to one digest. Use deterministic events instead of timed sleeps.
3. Check database availability before any read that might repair a flag. A save may fall on either side of the snapshot. For each linked asset marked available, require the matching digest, size and readable bytes. Preserve intentionally unavailable entries.
4. If consistency cannot be established, fail before publication. Preserve the source and any pre-existing destination. Apply the same invariant to automatic backups. Keep disk work off the heartbeat loop and release the SQLite writer before ZIP compression.

### R116 · Replacement and recovery

- Prepare a supported package and populated target with a synthetic future schema. Test the inverse separately. Existing unknown-revision coverage checks the incoming archive.
- Under existing locks, check the target before moving files. Verify the automatic backup against the restore reader, schema rules and import limits. In tests restore it into a third home and compare synthetic identity files, timeline rows and media bytes. Keep target validation read-only.
- Inject backup failure, partial placement, rollback failure and a locked target. Assert database and journal recovery, preservation of unrelated files, plugin conflict handling and a recovery location if rollback fails. Exercise the supported damaged-source recovery path and a package with no database.

### R117–R118 · Writers and retention

- Open the same row in two clients. Have B edit first, then submit A's draft or A's old delete confirmation. Repeat with a tool write, equal clock times, changed-then-restored text, a deleted row and capacity eviction.
- Preserve A's draft on conflict. Show a Chinese explanation and a deliberate reload/review action. Invalidate the stale delete confirmation, refresh the row and require fresh confirmation. Check keyboard focus, cancellation, pending buttons and isolation between rows during refresh. Notify `memos` only on committed changes.
- Trace `manage_memos` in Planner and subagents. Preserve bot write filters, global sharing and enablement. Record the behavior for previously opened clients and existing databases before requiring version data.
- Characterize listing, overview, tool reads and subsequent writes after reducing capacity. Reopen, raise the limit and check survivors. Retain D501 ordering by `updated_at ASC, id ASC` and independence from autonomous thoughts. Changing the pruning trigger requires Q3.

## Tests

| ID | Extend or rerun | Required assertion |
|---|---|---|
| R114 | `tests/host/test_health.py`, `tests/host/test_supervisor.py`, `tests/test_release_gate.py` | Disabled and accidentally missing fixtures diverge. Host and strict report expose the intended states. |
| R115 | `tests/core/test_export_import.py`, `tests/core/test_migration_export_lock.py`, `tests/heartbeat/test_inbox_media_archive.py` | Control, concurrent creation, eviction, shared digest and failed publication produce verifiable outcomes. |
| R116 | `tests/core/test_import_recovery.py`, `tests/core/test_export_import.py`, `tests/cli/test_portability_commands.py` | Both incompatible directions fail safely. Valid backup, rollback, interruption and retry survive reopen. |
| R117 | `tests/agenda/test_memos.py`, `tests/web/test_memo_api.py`, `tests/heartbeat/test_memo_tool.py`, `monitor/memo-card.test.tsx` and `monitor/refresh.test.tsx` in console routes | Race a PATCH and DELETE with another writer. Assert stored text, HTTP reason, notification count, retained draft and fresh confirmation. |
| R118 | `test_list_memos_prunes_overflow_when_limit_is_reduced` plus Web and tool tests | Verify the approved trigger under tied timestamps, disabled mode and reopening. |

## Substeps

1. R114. Capture the startup matrix, pass configured expectations to health and exercise both host and release consumers.
2. R115. Add the deterministic interleaving and verify the exported snapshot by restoring it.
3. R116. Reuse the verified transfer path for backups. Add target preflight and interruption tests.
4. R117. Settle Q2, then deliver store, callers, generated contract and monitor behavior together. Include an upgrade test if storage changes.
5. R118. Record Q3 and pin the selected behavior across callers. If D501 stands, close with characterization evidence.

## Self-Check

- [x] R114. The [health tests](../../tests/host/test_health.py), [host probes](../../tests/host/test_supervisor.py) and [release tests](../../tests/test_release_gate.py) cover the matrix below.
- [x] R115. [Controlled saves and restores](../../tests/core/test_export_media.py) compare the untouched rows and the actual archive reader.
- [x] R116. [Recovery](../../tests/core/test_import_recovery.py), [third-home restore](../../tests/core/test_export_media.py) and [CLI](../../tests/cli/test_portability_commands.py) covered both revision checks and interrupted replacement.
- [x] R117–R118 observations. See the writer matrix and [retention tests](../../tests/agenda/test_memos.py) below.
- [x] Applied Q2 and Q3 under D506–D508. [J06 on 2baa5da4e](round15.md#integrated-checks) verified conflict handling, draft preservation, confirmation, startup overflow and ordinary replacement.
- [x] Shared checks for delivered changes. Ruff, Pyright, 11 import contracts, both export checks, D311 and Git whitespace passed. D312 findings belong to R122 and R125. Console tests used the current assets.

## Known Pitfalls

A valid ZIP checksum covers included members only. A first media read can change availability. A timestamp can repeat within a manual-clock tick. An existing disabled response also uses 409.

## Out of Scope

Redesigning the archive format, adding a backup service, changing the thought model or persona content, migrating real homes and using live providers.

## Open Design Questions

The maintainer settled the product choices in [Round 15](round15.md#goal-and-acceptance). The following options and observations describe the original review.

The maintainer reserved these choices under [D503](../10-decisions.md#d503--proceed-with-independent-governance-work-2026-12-23).

1. **R114 deployment evidence.** Requiring `scheduler=ready` proves a scheduler ran and excludes disabled deployments from a successful probe. Accepting explicit `disabled` would let those deployments qualify and require a separate enabled run to demonstrate background work. The release probe currently requires `ready` whenever a health URL is supplied. Strict mode additionally requires zero restarts.
2. **R117 edits and deletes.** An integer revision in each list item, update body, delete query and tool argument lets all writers share one check. An HTTP entity tag and `If-Match` would use standard conditional requests and still need a per-item token in lists and tool inputs. Both need an atomic store comparison and a new revision on every successful edit. Time and text can repeat. Requiring a revision immediately protects all rows but forces older tabs to reload before writing. A compatibility window keeps old clients usable and allows them to overwrite newer edits. The existing disabled and missing cases require separate handling. Defer the mutation contract, migration and editor until this is settled.
3. **R118 reduced capacity.** D501 currently makes the first enabled list enforce the cap, so opening Overview can permanently discard rows before a user reviews them. Applying the change on settings activation could show the affected rows in advance and requires coordinating saved and running limits. Pruning on a later write allows recovery by raising the cap first and needs an explicit rule for counts and rows shown while over capacity. Characterize today's trigger and ordering until the maintainer selects a policy.

## Acceptance Review

### R114 · Health

`18c89fd2d` → `5931b410a`. The original ready worker with refresh disabled gave 503 `starting/missing`. Loaded temporary configurations now give 503 during initialization, then 200 `ready/disabled` or `ready/ready`. Both supervisor runs observed 503 → 200 → 200, one process, zero restarts. Missing and stopped expected schedulers give 503 `starting` with the matching label. Scheduler failure gives 503 `failed/failed`. Queue and read-model failures give 503 `failed/ready` with unavailable summaries. Malformed 503 responses yield a generic failed probe. The supplied disabled host fails `process.worker.health` with strict mode both on and off (Q1).

D77 passed. The worker uses active configuration, the host exposes recognized states and safe public errors, and the gate still checks readiness independently. `uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short tests/host/test_health.py tests/host/test_supervisor.py tests/test_release_gate.py` passed 157 with zero skips, exit 0. Live deployment evidence belongs to R141.

### R115 · Transfer snapshot

`5931b410a` → `07366594f`. A paused save before rename exported only the earlier committed original. A save after enumeration restored the second PNG alongside the first or with the first marked unavailable at capacity one. A second export and restore preserved both outcomes. Two links shared one file. Before reading, the digest, MIME, length and availability matched. The reader returned the expected original bytes or absence. Eviction after database copy, missing bytes, corruption and incorrect size or MIME stopped publication. Failed automatic backups preserved the target. Existing destination and unrelated file tests passed.

D77 passed. Shared verification reads the copy without mutating availability. Concurrent saves completed during the export barriers and compression runs after snapshot acquisition. `uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short tests/core/test_export_media.py tests/core/test_export_import.py tests/core/test_migration_export_lock.py tests/heartbeat/test_inbox_media_archive.py tests/core/test_import_recovery.py tests/cli/test_portability_commands.py` passed 82 with zero skips, exit 0. Repeat on the integrated candidate in J03.

### R116 · Replacement and recovery

`07366594f` → `3c54a6faf`. A future target revision committed only in WAL stopped both backup modes before displacement. CLI checks returned 1 and preserved the target. An unsupported incoming revision and a separately injected incompatible backup also failed before replacement. A valid backup restored the old identity, timeline, availability flags and original bytes to a third home. Physical corruption required explicit backup opt-out. Locked, oversized, plugin-conflict and database-free cases passed.

D77 passed. Each attempted placement is recorded before its first rename. Interruptions after displacing or installing a database restored the original and allowed retry. A second interruption during restoration kept the displaced database with its journals and reported the recovery path. The R115 six-file command passed 97 on an isolated copy using the project interpreter. The implementation run including `tests/test_portability.py` passed 110. Both exited 0 with zero skips. Ruff format, lint, Pyright and 11 import contracts passed. D312 still reports the three R122/R125 findings. Repeat on the integrated candidate in J04.

### R117 · Conflicting edits

`3c54a6faf` → `8228591f`. D77 accepted the reproduction. The conflict and editor requirements were open at this revision. [R144](round15.md#increment-review) resolved Q2. In a temporary [Web fixture](../../tests/web/test_memo_api.py) with a manual clock, let clients A and B list one memo. Keep A's ID and draft. Apply B's change before A's request. Repeat with a [tool operation](../../aureus/heartbeat/memo_runtime.py) on the same store. Inspect the row and change events after each request.

| Interleaving | Observed result |
|---|---|
| B edits, then A submits an older draft | PATCH 200 replaces B's text. Both writes commit. |
| B edits, then A confirms an earlier deletion | DELETE 204 removes B's version. |
| B edits and restores the original text without advancing the clock | The original text and time match again. The old editor can still write. |
| Web and tool take turns updating one ID | The later operation wins in either order. Both paths lack a revision check. |
| Delete the row or evict it first | PATCH and DELETE return 404 with no further change notification. |

Use this sequence for J06. A passing CRUD test covers today's requests only. The protected-write and draft-retention assertions depend on the chosen revision contract.

### R118 · Capacity reduction

`8228591f` → `88c0aa2a1`. D77 accepted characterization under D501. Q3 was open at this revision. [R145–R146](round15.md#increment-review) resolved it. After reducing the limit from three to two, disabled or unauthorized reads kept all three. The first enabled list, including Overview or an authorized tool read, permanently removed the lowest ID at a tied timestamp. A later edit before listing changed the order. Inserting then evicted to the current limit. Reopening at three retained only the survivors. Autonomous thoughts remained independent. Web pruning during GET emitted no console event.

Run `uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short tests/agenda/test_memos.py tests/web/test_memo_api.py tests/heartbeat/test_memo_tool.py tests/core/test_runtime.py::test_core_applies_configured_thought_and_memo_limits tests/web/test_config_api.py::test_thought_and_memo_limits_are_editable_and_validated`. The store, Web and tool group passed 15 and the configuration pair passed two. From `frontend/aureus-console` run `npm run test -- src/routes/monitor/memo-card.test.tsx src/routes/monitor/refresh.test.tsx`. Six passed. All exited 0 with zero skips. Repeat current retention and revisit Q2/Q3 in J06.
