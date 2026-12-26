# Phase 3 · Round 15 · Memo protection, runtime checks and QQ support

Status: Implementation and offline review complete · R144–R150 · Million-message write limit failed · P1

Baseline: `f42a15603` on main. The last tested candidate was `dec5aadb1`. Changes between those revisions were documentation only. The migration head at this baseline is `0032_memos`.

Design: [D501–D505](../10-decisions.md#active-decisions-d501-onward), D432, D463 and D469. The maintainer selected the five [R143 policies](round14.md#product-choices-for-the-maintainer) and a sixth rule for existing overflow. The maintainer approved [D506–D511](../10-decisions.md#active-decisions-d501-onward) before implementation.

## Read First

- [Phase 3 acceptance](../08-roadmap.md#phase-3--memory-and-relationships-final-review), [task workflow](README.md#implementation-and-self-check), [handbook](../handbook/README.md) and [development guide](../11-dev-guide.md).
- [R117 conflicting writes](round9.md#r117--conflicting-edits), [R118 capacity reduction](round9.md#r118--capacity-reduction), [R114 scheduler states](round9.md#r114--health), [cold-start warning](round11.md#open-design-questions) and [QQ transport policy](round13.md#open-design-questions).
- [R143 findings](round14.md#r143--acceptance-and-decisions) and [D505](../10-decisions.md#d505--limit-phase-3-to-the-current-day-run-2026-12-25). Preserve the historical observations. Record new evidence in this round.

## Goal and Acceptance

Prevent stale writers and routine reads from silently discarding memos. Make deployment checks, live diagnostics and published QQ support match the six choices. Verify the integrated result with focused checks on one reviewed revision.

| ID | Maintainer choice | Observable acceptance condition |
|---|---|---|
| R144 · Q2 | Enforce revisions immediately and keep the draft. | After B changes a memo, A's old save and delete fail safely. A sees the current text and can review the draft before acting again. Web and tool writes follow the same rule. |
| R145 · Q3, existing overflow | Keep every row and suspend additions while already over the limit. | With 30 rows and a limit of 20, startup, reads and reopen retain 30. Editing and explicit deletion work. Additions resume once the count is at or below the limit. |
| R146 · Q3, lowering the limit | Preview the exact removals and require confirmation. | Reducing three to two shows the one affected memo. Cancel preserves the configuration and all three rows. Confirmation removes only the reviewed version. |
| R147 · Q1 | Accept an intentionally disabled scheduler. | Both enabled and explicitly disabled healthy deployments pass J05. A required scheduler that fails to run fails the probe. |
| R148 · Q4 | Warn on the third consecutive completed live-read failure. | The warning is visible even before the first successful sample and throughout the next retry. A successful response clears it. |
| R149 · D3 | Support individually verified OneBot bridge versions. | Every supported bridge release has traceable evidence. Readers can identify the implemented protocol, simulated coverage and verified deployments. |
| R150 · Joint review | Apply D505 to the follow-up. | Replay J05 and J06, check the affected interfaces and run only short, targeted performance diagnostics. Record failures and missing evidence explicitly. |

## Change Summary

| Owner | Implementation surface and responsibility |
|---|---|
| Core and Agenda | Add [0033](../../migrations/versions/0033_memo_revisions.py) after [0032](../../migrations/versions/0032_memos.py). Update [schema definitions](../../aureus/core/memos_schema.py) and [schema verification](../../aureus/core/post_baseline_schema.py). Keep memo SQL, ordering, revision comparisons and capacity changes in [MemoStore](../../aureus/agenda/memos.py). |
| Heartbeat | Carry the observed revision through [MemoRuntime](../../aureus/heartbeat/memo_runtime.py), prompts, [tool registration](../../aureus/heartbeat/planner_tool_catalog.py), Planner and subagent callers. Keep database work off the heartbeat loop. |
| Web | Update [contracts](../../aureus/web/api_contracts.py), [memo routes](../../aureus/web/memo_api.py) and [Overview](../../aureus/web/overview_api.py), including the Heartbeat projection. Pass the existing store from [assembly](../../aureus/web/assemble.py) through [server wiring](../../aureus/web/server.py) into the settings flow. |
| Settings | Coordinate [configuration routes](../../aureus/web/config_api.py), [file writes](../../aureus/web/config_files.py), [protected resets](../../aureus/web/config_reset.py) and [field help](../../aureus/common/config_heartbeat_planning.py). Reuse expected values, reset snapshots, confirmation and change notifications. |
| Console | Extend [monitor requests](../../frontend/aureus-console/src/routes/monitor/monitor-data.ts), [memo dialogs](../../frontend/aureus-console/src/routes/monitor/memo-card.tsx), [Settings](../../frontend/aureus-console/src/routes/config/settings.tsx), [reset review](../../frontend/aureus-console/src/routes/config/reset-preview.tsx) and [Overview](../../frontend/aureus-console/src/routes/overview.tsx). Use the existing Chinese controls, notices and query invalidation. |
| Runtime and Channels | Align the [release probe](../../scripts/release_gate.py) with [worker](../../aureus/cli/worker.py) and [host](../../aureus/host/app.py) reports. Check the [QQ client](../../aureus/channels/qq.py) and [OneBot transport](../../aureus/channels/onebot_transport.py) against the [support description](../03-subsystems.md#qq-connection-and-account-checks). |

## Interfaces

### R144 · A revision belongs to one memo

Add `revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1)` to `memos`. Existing rows start at 1. Preserve IDs, text, timestamps, the next auto-increment ID and the existing index. Keep the table definition imported by migration 0032 reproducible. Give the current schema verifier the new definition separately. Verify a populated upgrade and a fresh install. Reject an incompatible existing column. Refuse a downgrade that would discard revision history on populated rows.

| Boundary | Required contract |
|---|---|
| Agenda | Add `revision: int` to `Memo`. Use `update_memo(memo_id, content, *, revision) -> Optional[Memo]` and `delete_memo(memo_id, *, revision) -> bool`. Missing rows yield `None` or `False`. Raise `MemoRevisionConflict` with the current row on a mismatch. |
| Reads and creation | Return `revision` in every `MemoSummary`, including lists, Overview, create and update responses. Creation still takes only `content` and returns HTTP 201. |
| Editing and deletion | Require a positive integer `revision` beside `content` in `PATCH /api/memos/{memo_id}` and in the query of `DELETE /api/memos/{memo_id}`. Success returns 200 with the new row or 204 with no body. A missing or malformed revision returns 422. Direct old clients to reload and review the current row. |
| Conflicts | Return 409 with `detail.code = memo_revision_conflict`, a Chinese `detail.message` and the authorized `detail.current` summary. Keep the existing disabled 409 distinct. Missing, evicted or already deleted rows return 404. Preserve session and same-origin checks before disclosing row data. |
| Heartbeat | Include ID and revision in the prompt projection and `manage_memos` list results. Require both for update and delete in `MemoOperation`. Return the committed revision for add and update. Tell a stale caller to list again and reassess the action. Never substitute a newer revision or replay the write automatically. |

Compare ID and revision in the same SQLite transaction as the mutation. Increment once per committed edit, including an edit at the same clock tick or a change back to an earlier string. On zero affected rows, distinguish absence from a mismatch inside that transaction. Preserve the 200-character limit, bot content checks, permission checks, shared visibility under D432 and the separate ownership of autonomous thoughts. Publish one `memos` change per committed mutation, zero on rejected attempts.

### R145–R146 · One capacity calculation for preview and confirmation

Use the store's effective limit everywhere. Return `max_items` and `over_capacity` with `GET /api/memos`. Add `memos_max_items` and `memos_over_capacity` to the corresponding Overview projection. Only expose counts and rows already visible to the reader. Compute overflow from the current count and limit. Recheck it inside the add transaction to cover concurrent writers.

1. In Agenda, `preview_capacity(max_items) -> MemoCapacityPreview` reads a consistent snapshot. Return the active limit, target, total count and ordered candidate summaries. Select the oldest `max(0, count - target)` rows by `updated_at ASC, id ASC`. Keep the usual newest-first display order for the full list.
2. Provide an authenticated, read-only `POST /api/config/memos/preview` with `max_items` for an edit or cleanup at the current limit and `restore_default=true` for a single reset. Return the preview plus the saved limit and a `snapshot` derived from the saved, active and target limits, count and ordered candidate ID/revision pairs. Reuse the reset snapshot convention. The server derives reset targets from defaults and the actual reset scope. Embed the same preview under `memo_capacity` in the existing bulk reset preview when applicable.
3. Accept `memo_capacity_snapshot` on `PUT /api/config`, `POST /api/config/restore-default` and `POST /api/config/restore-defaults`. Keep their existing expected-value, retention, protected-field, password and reset-snapshot checks. Require the reviewed snapshot for reductions and explicit overflow cleanup. Use the PUT with the current limit and snapshot to confirm cleanup even when the file value is already correct. A normal save of unrelated fields cannot request cleanup.
4. Recompute the target and candidate set under the settings write lock and Agenda's serialized mutation path. Reject missing or stale review with 409 and `memo_capacity_review_required` before changing settings or rows. Provide a fresh preview action. Accept deletion targets only from this server-side calculation. Validate the entire submitted settings operation before saving any part of it.
5. Apply the validated configuration via the existing atomic file replacement. Agenda rechecks the reviewed rows and removes them in one transaction. Synchronize the shared store's active limit before admitting another addition. Avoid holding the database-wide write gate during file I/O or user interaction. Acquire the settings lock before serializing memo mutations. Keep the coordination off the event loop.
6. Emit `config` for an actual settings change and `memos` once for a committed removal batch or a capacity state change. Invalidate the affected Settings, Monitor and Overview queries. A cleanup at the same limit can succeed with zero changed configuration fields. Display the affected count separately from the changed fields.

## Configuration

| Existing value | Application rule |
|---|---|
| `heartbeat.memos_max_items` | Integer 1–100, default 20. A confirmed console change updates the active limit immediately. Compare saved and running values against that effective limit. Preserve other fields' independent restart requirements. |
| `heartbeat.memos_enabled` | Default true. Respect actual runtime availability including roleplay restrictions. Disabled reads expose no memo content. A change that cannot safely preview affected rows must preserve them until authorized review is possible. |
| `background.enabled` | Use the loaded configuration to distinguish deliberate scheduler omission from a missing required worker component. |
| Overview and QQ | Reuse the live-read threshold of three, existing poll and timeout settings, account verification and connection configuration. No additional runtime switches. |

Update the limit help, retention warning and reset text together. Explain ordinary replacement at capacity, review when lowering the limit, and the pause while already over capacity. Use the established activation messages for other pending settings.

## Behavioral Details and Edge Cases

### R144 · Keeping a draft through a conflict

- Capture the ID, text and revision when opening the editor or delete dialog. A background refresh must preserve that original revision and the unsaved draft. Submit the version actually reviewed by the user.
- On an edit conflict, keep the dialog and textarea open. Label the latest saved text and the user's draft separately in Chinese. Offer an explicit action to review the latest version and save the draft against it. A further intervening edit triggers another review. Cancellation writes nothing.
- Invalidate an old delete confirmation. Refresh the row and show the latest text in a new confirmation before deleting. If the row disappeared, explain why the operation cannot complete and keep any edit draft available to copy. Never recreate the row implicitly.
- While saving, prevent double submission. Preserve keyboard focus, row identity and other open drafts across refreshes. Handle a failed refresh without inventing current content. Preserve existing access-revocation behavior.

### R145 · Capacity at startup and on ordinary operations

| State before the operation | Read or edit | Add | Exit condition |
|---|---|---|---|
| Below the limit | Read all authorized rows. Edits use R144. | Insert normally. | At the limit, apply the full-capacity rule. |
| Exactly at the limit | Read and edit normally. | Preserve D501. Insert and evict one least recently updated row in the same transaction, breaking ties by lowest ID. | Remain at the limit. |
| Above the limit | Keep every row visible to authorized readers. Allow versioned edits and explicit deletes. | Reject before insertion with `409 memo_over_capacity` or an equivalent tool message. | Resume additions when the limit is raised enough, explicit deletes reduce the count sufficiently, or R146 cleanup succeeds. |

Remove pruning from listing, Overview, prompt construction, tool reads and startup. Derive the same behavior on every reopen, including after an upgrade, an imported home or a direct configuration edit. Show the count and limit in Monitor, explain the pause in Chinese and direct the user to Settings. Disable only creation while over capacity. Recheck at the server if a draft was opened before overflow started.

### R146 · Review, cancellation and interruption

- Show old and proposed limits, the retained count and the exact text of every candidate with its ID and last update. A reduction with zero candidates shows zero removals. Preserve the normal confirmation for lowering a protected setting. Cancel leaves the saved file, active limit and rows untouched.
- The single-field reset and protected bulk reset must cover a current limit above the default of 20. Excluded fields and unrelated saves never trigger removal. Increasing a limit while still above it preserves all rows and keeps the pause in effect. Cleanup at an unchanged limit requires its own explicit review.
- A changed candidate revision, different ordered set, count or limit invalidates the preview. Require another confirmation even if the number to remove stayed the same. Never apply the old list to a newly edited row. Repeated confirmation after a successful cleanup must protect all survivors.
- If saving fails, keep the old limit and all rows. If the file was saved but the deletion transaction failed, roll back the entire deletion batch, expose the saved and effective values and report the incomplete cleanup. Apply the saved limit with the R145 pause when necessary. Reopening must preserve all rows until fresh review. Treat a known committed transaction as committed even if later notification fails.
- Recheck availability and permission at confirmation. If the running store cannot supply an authorized preview, return a clear explanation and preserve the data. A later re-enable or startup uses R145. Avoid logging memo text, credentials or private settings.

### R147 · Scheduler readiness through the host

In `_probe_health`, require HTTP 200, role `host`, ready `state`, `status` and `worker`, no reported error, and a scheduler value of `ready` or explicit `disabled`. Preserve the observed scheduler label in the report. Keep schema checks and require a nonnegative integer restart count. Strict mode requires zero restarts.

Exercise enabled and disabled configurations separately through the worker, supervisor, host and release check. Verify the enabled scheduler actually starts. A missing field, unknown label, startup, stopped or failed scheduler, worker error, malformed response or direct worker response cannot establish readiness. A disabled result only proves the disabled configuration. Retain the release procedure's distinction between synthetic probes and deployed evidence.

### R148 · Overview live-round warning

Count settled requests for the active live-round query only. Count each failed result once, including a real timeout. Ignore component rerenders, retry starts, query cancellation and stale completions from a previous trace. Keep the last displayable failure through an in-flight retry even when the query library clears its error field.

Failures one and two leave the threshold warning hidden. Failure three shows the existing Chinese live-details warning immediately. Keep it visible during subsequent retries. Success clears the count and warning. Ending the active trace cancels its request and resets the streak. Access revocation follows the existing immediate error and data-hiding path. Snapshot and recent timeline errors stay independent.

### R149 · Evidence for QQ support

Record the decision extending D3 for selected bridges. Preserve the historical D3 and D93 records and D340 temporary-session semantics. Keep the current OneBot v11 forward WebSocket path and its existing account and routing checks. The compatibility list is a documentation commitment. Add no runtime allowlist or new adapter.

Maintain a single compatibility table in the QQ section of the subsystem document. Link to it from the relevant setup instructions, developer guide and handbook. For each bridge record its exact name and version, platform and connection mode, verification date and application revision, tested features, known limits, login and reconnect checks, and a redacted evidence reference. Distinguish private, group and temporary-session coverage.

At this baseline only protocol behavior and synthetic replay are established here. Until a named build has deployment evidence, identify it as unverified and keep the supported-version list empty. A passing mock suite cannot certify a third-party build. A maintainer-supplied deployment observation may fill that row later. Never infer compatibility with all versions or publish real account identifiers.

## Tests

Use temporary homes, manual clocks, fake organs, mock transports and deterministic barriers. The following regression cases describe the acceptance criteria. Update historical characterization tests to assert the selected outcomes and keep their original observations in Rounds 9 and 14.

| ID | Test location and case | Required assertions |
|---|---|---|
| R144 | [Migrations](../../tests/core/test_migrations.py) · `test_memo_revision_upgrade_preserves_existing_rows` | Fresh head and populated 0032 converge. Reopen, verify revision 1, next ID, index, timestamps, `findings.open_loop_id` and foreign keys. Check incompatible schema and downgrade refusal. |
| R144 | [Agenda](../../tests/agenda/test_memos.py), [Web](../../tests/web/test_memo_api.py), [tools](../../tests/heartbeat/test_memo_tool.py) · `test_only_one_writer_can_commit_a_memo_revision` | Race two edits and edit versus delete, Web versus tool in both orders, Planner and subagent. Freeze time and change text A → B → A. Assert the winner, rejection reason, surviving value and exact event count. Cover missing revision, disabled, missing, unauthorized and evicted rows. |
| R144 | [Memo card](../../frontend/aureus-console/src/routes/monitor/memo-card.test.tsx) and [refresh](../../frontend/aureus-console/src/routes/monitor/refresh.test.tsx) · preserve an open draft and invalidate an old delete | Exercise refresh before submit, conflict, failed refresh, explicit retry, second conflict, cancel, focus and a different row. Inspect the actual submitted ID and revision. |
| R145 | Agenda, Web, tools and [runtime](../../tests/core/test_runtime.py) · `test_existing_overflow_pauses_additions_only` | Start at 30/20. List through each reader, reopen, edit, reject add, delete or raise the limit and resume. Check 20/20 replacement, tied timestamps, 1 and 100 limits, disabled mode, independent thoughts and zero read-side writes. |
| R146 | [Settings API](../../tests/web/test_config_api.py) and [capacity review](../../tests/web/test_config_capacity.py) · `test_memo_capacity_confirmation_binds_the_reviewed_rows` | Exercise 3 → 2, 25 → default 20, zero removals, same-limit cleanup, partial raise, unrelated save, direct PUT, single and bulk reset. Check cancellation, concurrent edits, reordered candidates, stale settings, duplicate confirmation, failed file replace, failed SQLite commit and restart. |
| R146 | [Settings draft](../../frontend/aureus-console/src/routes/config/runtime-draft.test.ts), [reset](../../frontend/aureus-console/src/routes/config/reset-preview.test.tsx) and Settings interaction tests | Check actual candidate texts, counts and Chinese warnings. Confirm the snapshot is submitted only after review. Verify stale preview, cancellation, pending restart for another setting and incomplete-cleanup feedback. |
| R147 | [Health](../../tests/host/test_health.py), [supervisor](../../tests/host/test_supervisor.py) and [release gate](../../tests/test_release_gate.py) · `test_gate_accepts_explicitly_disabled_scheduler` | Replace the previous disabled rejection assertion. Run strict and ordinary probes, enabled control, absent and invalid values, zero and nonzero restarts, failed queue and failed read model. |
| R148 | [Overview](../../frontend/aureus-console/src/routes/overview.test.tsx) and [browser replay](../../tests/web/test_live_round_browser.py) · `test_overview_warns_after_three_cold_start_failures` | Begin without cached live data. Hold the third response, release its failure, hold the fourth in flight and observe the warning. Return success and repeat after a warm read. Exercise timeout, cancellation, revoked access and a new trace. |
| R149 | [OneBot](../../tests/channels/test_onebot_transport.py), [QQ components](../../tests/channels/test_qq_components.py) and the [QQ regression matrix](../../AGENTS.md#qq-regression-checks) | Verify login before sends or events, account mismatch, reconnect and recheck, temporary-session filtering, private and group delivery. Map every compatibility claim to its evidence level. |

### R150 · Focused verification and performance evidence

From the repository root, run these selections for the delivered changes. Use the project's offline environment. Run the browser replay against freshly built console assets. Record an unavailable browser as a missing observation.

```powershell
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short --show-capture=no tests/core/test_migrations.py tests/agenda/test_memos.py tests/web/test_memo_api.py tests/heartbeat/test_memo_tool.py tests/core/test_runtime.py::test_core_applies_configured_thought_and_memo_limits tests/core/test_runtime.py::test_existing_memo_overflow_survives_startup_and_reopen tests/web/test_overview_idle_choices.py
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short --show-capture=no tests/web/test_config_api.py tests/test_openapi_export.py tests/web/test_timeline_api.py tests/web/test_config_capacity.py tests/web/test_config_defaults.py tests/web/test_config_pairs.py tests/web/test_runtime_field_policy.py tests/common/test_config_metadata.py
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short --show-capture=no tests/host/test_health.py tests/host/test_supervisor.py tests/test_release_gate.py tests/core/test_runtime.py::test_open_core_starts_and_stops_background_scheduler tests/core/test_runtime.py::test_open_core_does_not_start_background_when_disabled
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short --show-capture=no tests/web/test_live_round_api.py tests/web/test_live_round_browser.py tests/web/test_memo_browser.py tests/web/test_memo_capacity_browser.py tests/web/test_config_activation_browser.py
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short --show-capture=no tests/channels/test_onebot_transport.py tests/channels/test_qq_components.py
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short --show-capture=no -m qq_integration
uv run --no-sync --offline python -X utf8 -m pytest -q -rs --tb=short --show-capture=no tests/test_check_soak.py
```

From `frontend/aureus-console`, include any new interaction test files in the selection.

```powershell
npm run test -- src/routes/monitor/memo-card.test.tsx src/routes/monitor/refresh.test.tsx src/routes/monitor/monitor.test.tsx src/routes/config/runtime-draft.test.ts src/routes/config/reset-preview.test.tsx src/routes/config/settings-controls.test.tsx src/routes/overview.test.tsx src/lib/api.test.ts src/lib/live-query.test.ts
npm run check
```

Follow the [handbook generation order](../handbook/README.md#maintenance) for HTTP changes and rebuild affected console assets per the [release procedure](../handbook/frontend.md#verification-and-release). Verify Ruff formatting and lint, Pyright, import contracts, D312, OpenAPI, handbook, console build, D311, local links and Git whitespace using the [task register commands](README.md#verification-and-evidence).

For performance, use fresh synthetic work directories and record commit, seed, host and disk conditions, elapsed times, sample counts, skips and the direct child exit code for each command. Capture the benchmark and strict checker separately. Preserve original evidence even if a later short run passes.

| Short diagnostic | Method and interpretation |
|---|---|
| Write timing | Use the [R142 trial](round14.md#r142--windowed-trial) with 120 seconds and two 60-second windows. Run the matching strict check and [checker tests](../../tests/test_check_soak.py). Confirm a deliberately failing short fixture reports its nonzero exit. Separate gate wait, connection, transaction body, commit, close and scheduling time. Compare the longest holds with the 250 ms limit. |
| Read and write comparison | Follow the [million-message procedure](round14.md#r142--million-message-comparison) with a 60-second concurrent sample and 100 requests per serial list on the same fixture. Compare Inbox conversation P95 to 500 ms, Inbox write hold to 250 ms and serial expression list size 24 P95 to 150 ms. Report request failures and threshold violations separately. |
| Interpretation | Compare read latency with the [minute 302 observation](round14.md#r142--request-latency-across-endpoints), where a read peak occurred with write holds within budget. Distinguish directly observed timing from suspected causes. If a peak cannot be reproduced, retain it as unresolved. |

The [final day run](round14.md#r142--final-review) had 111 of 1,440 windows above the write limit. Both original exit fields were null. The later read-only reviews exited 0 and 1. Keep the failed performance verdict and the missing original exit evidence. D505 ends Phase 3 day runs.

## Substeps

1. Register the six choices in the decision log starting at the next free number, cross-reference the affected D501 and D3 clauses, add this round to the task register and reconcile the earlier pending labels. Preserve historical test outcomes. Confirm the migration head before implementation.
2. Deliver R144 across schema, Agenda, Heartbeat, Web, generated contracts and the editor as a compatible increment. Demonstrate both stale-operation failures in J06 with the new expectations.
3. After R144, implement R145 to remove read-side pruning and pause additions during overflow. Build R146 on that protection across settings and reset paths, including same-limit cleanup, failure handling and console feedback. Repeat J06 on the integrated revision and record the result against the [Round 9 self-check](round9.md#self-check).
4. Review R147, R148 and R149 independently. Record J05 in both configurations and the cold-start browser result. Keep unobserved bridge builds explicitly pending while other work proceeds.
5. Run R150 on the integrated revision. Review each runnable increment under D77, integrate serially under D102/D104 and record the evidence below. Update handbook entries, roadmap status and handoff to reflect verified outcomes. Track maintainer observations separately from offline checks.

## Self-Check

- [x] R144. Migration, stale PATCH, stale DELETE, tool races and editor tests prove that the current text and draft survive conflicts.
- [x] R145. The 30/20, 20/20 and below-limit cases pass across startup, reopen, Web, Overview, prompts and tools.
- [x] R146. Save, single reset, protected bulk reset and explicit cleanup pass cancellation, stale review, interruption and notification checks.
- [x] R147. J05 reports both healthy configurations accurately and rejects every required failure case, including strict restart violations.
- [x] R148. The browser observes the third cold-start failure, a pending retry, recovery and trace reset. The warm-start case also passes.
- [x] R149. Each supported bridge has named evidence. Protocol-only coverage, pending deployments and QQ replay results are visible separately.
- [x] R150. J05/J06, focused suites, contract exports, console assets, structural checks, documentation and whitespace have recorded results for the reviewed revision.
- [x] R150. Short diagnostics have direct exit receipts and a threshold comparison. The historical R142 failures and missing exits remain visible.

## Known Pitfalls

- Migration 0032 imports shared definitions. Editing those definitions in place can change what an old migration creates. Check both the historical and current schema paths.
- The monitor can receive new data while a modal is open. A timestamp, content comparison or refreshed row reference cannot identify the version the user reviewed.
- SQLite and the settings file commit independently. Keep the interrupted state recoverable through R145. Do not retry destructive operations automatically.
- The live query can clear its error at the beginning of a retry. The warning needs the last settled failure until success or trace termination.
- Keep the decision log in CRLF and respect D311 line limits. Use synthetic data for all examples and attached evidence.

## Out of Scope

Changes to ordinary D501 replacement at exactly full capacity, autonomous thoughts, persona or memory sharing, a new QQ adapter, automatic deployment changes, another full-day load run, commercial release approval, formal Phase 3 closure and scheduling E1–E7 belong outside this round.

## Open Design Questions

The maintainer settled all six behavior choices. Named QQ build evidence, deployed worker observations and release disposition remain outstanding. If implementation exposes another product trade-off, record its trigger, options, consequences and dependent checks here. Continue independent items under D503.

## Acceptance Review

### Increment review

D77 review covered the production entry points, tests and generated contracts. The [integrated checks](#integrated-checks) below repeat the qualifying selections on one revision. Each earlier passing selection in this table exited 0 with zero skips.

| Item and parent → revision | Trigger and acceptance result | Review findings and corrections |
|---|---|---|
| Decisions · `f42a15603` → `1372acd77` | D506–D511 registered against 0032. Earlier reproductions retain their original outcomes. | Separate the existing-overflow decision from approval of a destructive reduction. |
| R144 · `1372acd77` → `4ef3339df` | [J06](round9.md#acceptance-review) now rejects stale PATCH and DELETE with 409. The winning text and the local draft survive. A fresh review is required even if the text or timestamp repeats. Missing versions give 422, missing rows give 404. One event per winner. 159 Python, 526 console and two [browser](../../tests/web/test_memo_browser.py) tests passed. | Kept the 0032 definition independent of [0033](../../migrations/versions/0033_memo_revisions.py). Reviewed old imports, preserved IDs and foreign keys, duplicate DELETE arguments, actual Planner and subagent dispatch, repeated conflicts and cancellation after dispatch. |
| R145 · `4ef3339df` → `a7a7d7bfa` | 30 rows at 20 survived startup, Overview, tool reads, edits and reopening. Adding was refused until capacity recovered. Raising to 31 allowed an addition. Exactly full still replaced one row. 29 Python, 527 console and three browser tests passed. | Replaced pruning reads with a consistent snapshot. Verified oldest existing row selection with ties and a reversed clock, independent thoughts and retention of an unsent creation draft. |
| R146 · `a7a7d7bfa` → `3bd151efa` | [3 → 2 and 25 → default](../../tests/web/test_memo_capacity_browser.py) showed the exact rows. Cancel preserved file and data. A changed version invalidated confirmation. Explicit cleanup at the current limit reported removals independently of field changes. 127 backend, 533 frontend and six capacity browser tests passed. | Reviewed lock ordering, strict value validation, authorization on confirmation and notifications. A new preview refreshes only the limit's expected value. [Fault injection](../../tests/web/test_config_capacity.py) verified failed file replacement, transaction rollback with active saved limit and preserved overflow, and notification failure after commit. No automatic deletion retry. |
| R147 · `3bd151efa` → `475d32f58` | J05 observed worker 503 then 200. A healthy host returned `ready` with the scheduler running and `disabled` when explicitly off. Both passed the strict probe with zero restarts. 168 checks passed. | Verified startup and omission through Core separately from the simulated supervisor. The probe requires an explicit null error and validates the host, worker, schema and restart count. Ordinary mode accepted two restarts. Strict mode rejected them. Missing, stopped, failed or malformed components failed their checks. |
| R148 · `475d32f58` → `7ff0670d7` | The third settled cold failure displayed the warning. A pending fourth request preserved it. Cold and warm recovery cleared it. [Browser replay](../../tests/web/test_live_round_browser.py) verified cancellation, a new trace and immediate loss of access. | Count only completion events for the live query. Tests cover failures on the same clock tick, a real abort at the five-second timeout, unrelated queries, cancelled retries and a late response from an earlier trace. |
| R149 · `7ff0670d7` → `2baa5da4e` | [Compatibility table](../03-subsystems.md#qq-bridge-compatibility) records protocol coverage and the historical reference deployment. The local bridge replay exercised matching, mismatched and matching accounts across three connections. | Reviewed login before delivery, pre-login events, reconnect and source-group restrictions. Exact build, platform and route evidence remains pending for SnowLuma and its adapter. The qualified release list is empty. |

### Integrated checks

R150 reviewed `2baa5da4e34d9e05a44900be4a4007e7472aeb7c` on Windows 11 Pro build 26200, with `7ff0670d7` as parent. The checkout was clean when verification started. The evidence update that follows it changes documentation only. All rows below exited 0. Times for pytest are its reported seconds. Selections overlap.

| Selection | Passed | Skipped | Seconds | Scope |
|---|---:|---:|---:|---|
| J06 migration, store, Web and tools | 167 | 0 | 186.02 | Populated and fresh schema, stale PATCH and DELETE, Web versus tool in both orders, Planner versus subagent, first read and reopen |
| Settings, OpenAPI and timeline | 232 | 0 | 139.38 | Saved and effective limits, candidate order, reset, cancellation, failpoints and independent restart state |
| J05 supervisor, health and release | 168 | 0 | 19.36 | The loaded enabled and disabled configurations, readiness failures, strict and ordinary restart handling |
| Live API and built browser | 26 | 0 | 70.07 | Live trace transitions, conflict dialogs, settings activation, explicit removal review, 401 and 503 |
| OneBot and components | 40 | 0 | 2.91 | Identity and delivery boundaries |
| QQ integration | 334 | 0 | 328.82 | Simulated QQ including login, reconnect, group, private, temporary and CLI behavior. 9,013 deselected, 446 warnings |
| [Short report checker](../../tests/test_check_soak.py) | 90 | 0 | 2.90 | Sample completeness, write limits and exit behavior |
| Frontend selection | 100 | 0 | 2.22 | Nine test files including cache invalidation, editor and retry handling |
| `npm run check` | 537 | 0 | 15.5 | TypeScript, UI guardrails and all 93 test files |
| `scripts/build_console.py --check` | 160 files | 0 | 17.4 | Independent rebuild matched the published assets |
| `scripts/check.py --daily` | 8,744 | 4 | 1,775.84 | 599 deselected, 1,169 warnings. Complete daily command including static checks took 1,835.6 s. |

The [commands above](#r150--focused-verification-and-performance-evidence) include the additional files used on this revision. Python used `-X utf8` with `--tb=short --show-capture=no` for focused pytest runs. The [HTTP export](../handbook/http.md) covers 236 operations across 203 paths. Both generated contracts, Ruff format and lint, Pyright, all 11 import contracts, D312 and D311 passed. The local link and anchor check covered 2,125 links and 607 fragments across 24 changed Markdown files. Git whitespace checks passed against the baseline.

A focused `-rs` replay reproduced all four daily skips with their reasons, exit 0. The daily environment omitted the optional pinned upstream source. [Fixed-source interop](../../tests/memory/test_bundle_interop.py) ran separately with `AUREUS_FIXED_BUNDLE_SOURCE` set to the pinned [upstream file](../../THIRD_PARTY.md), Git blob `60151de71eb41c20b47cb4bb442620bdf62b1b24`. Five passed. That combined run took 2.01 s and reproduced the three platform skips, exit 0. Windows denied synthetic file symlinks in [skill listing](../../tests/cli/test_skills_command.py) and [plugin assets](../../tests/web/test_plugin_assets.py). The [vault file permission](../../tests/common/test_vault.py) case requires Unix mode bits.

### Short diagnostics

[D505](../10-decisions.md#d505--limit-phase-3-to-the-current-day-run-2026-12-25) limits this review to short samples. On 2026-12-25 the [load generator](../../scripts/bench_web_load.py) ran on the integrated commit, Python 3.13.18, a Core i9-13900HX with 32 logical processors, Windows 11 Pro build 26200 and about 64 GiB RAM. The source and concurrent daily tests used E: on disk 0. The new synthetic homes and reports used D: on disk 1, a fixed NTFS volume with 75.8 GB available before setup. These timings describe a shared machine. The two loads and the serial comparison ran sequentially.

Use the [trial](round14.md#r142--windowed-trial) with `<seconds>=120`, `<name>=trial` and a new output directory. Both [million-message commands](round14.md#r142--million-message-comparison) used a second home, first with writers for 60 seconds, then 100 serial requests per list on the same database. Seed 20261129, 5,000 expressions, 1,000 jargon entries, 2,000 emoji and 5,000 vectors were common to all three. The first home had 20,000 Inbox messages. The negative control combined windows 1 and 2 from [the checker fixture](../../tests/test_check_soak.py) and used the same 120-second strict command.

Each local receipt in `p3-results-2baa5da4e-r150` captures the command, revision, start time, elapsed seconds including setup, child process return code and report digest. The benchmark exit describes measurement completion. Evaluate the reports separately with [the strict checker](../../scripts/check_soak.py) and the [release thresholds](../../scripts/release_gate.py). All five commands ran, with zero skips.

| Receipt | Exit | Seconds | Observed result |
|---|---:|---:|---|
| `trial.json` | 0 | 124.66 | Two complete windows, 120.207 s, 18 endpoints each. 7,302 + 7,213 requests and 625 + 630 writes. Zero failures. |
| `trial-strict.json` | 0 | 1.69 | Complete write samples. Both windows met the 250 ms limit. |
| `negative-strict.json` | 1 | 1.63 | Expected failure. Sampling complete across 202 requests. The second window exceeded 250 ms at 375 and 500 ms. |
| `million-concurrent.json` | 0 | 134.07 | 5,040 requests across 18 endpoints, 460 writes. All succeeded. The write limit failed. |
| `million-serial.json` | 0 | 30.71 | 1,200 requests across 12 lists, zero failures. All serial thresholds passed. |

#### Million-message results

The benchmark loaded the reviewed checkout in both modes. `_evaluate_backend(report, mode="default")` returned one finding, `backend.default.inbox.add.max_held`. `_evaluate_serial(report)` returned none. P95 is the 95th percentile of the recorded durations. The following values are milliseconds.

| Measure | Samples | Limit | [R142](round14.md#r142--million-message-comparison) | R150 | Outcome |
|---|---:|---:|---:|---:|---|
| Concurrent `inbox_conversations` P95 | 136 | 500 | 542.400 | 471.245 | Passed |
| Longest `inbox.add` hold | 311 | 250 | 282.984 | 379.002 | Failed by 129.002 |
| Serial `expression_list_24` P95 | 100 | 150 | 160.441 | 76.347 | Passed |

The slowest Inbox write committed. It waited 0.003 ms at the gate and zero in the queue. Opening took 48.829 ms, beginning 0.010 ms, the body 8.875 ms, transaction exit 301.286 ms and closing 20.003 ms. Writer CPU was 78.125 ms. Transaction exit alone exceeded the hold limit. The 300.877 ms difference between elapsed time and CPU time spans the measured phases. Separating scheduling from storage delays would require tracing both. The highest concurrent list P95 was 657.470 ms for `expression_list_48`. The gate evaluates list latency on serial requests, where the peak was 77.574 ms for `expression_list_96`. Differences between runs on a shared system cannot establish a code-level cause.

#### Two-window timing

The following times are milliseconds for the longest individual hold in each window. [SQLite timing](../../aureus/common/sqlite.py) starts after acquiring the gate for these samples. Gate and queue waits precede the hold. Queue wait was zero. The exit interval includes commit. The loop maximum is the largest scheduled callback delay in that window.

| Window and operation | Gate wait | Open | Begin | Body | Exit | Close | Held | Writer CPU | Loop delay |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 · `memory.expression_index_commit` | 0.004 | 12.633 | 1.161 | 14.987 | 86.418 | 5.660 | 120.859 | 15.625 | 49.823 |
| 2 · `inbox.add` | 0.006 | 44.998 | 0.147 | 12.164 | 2.958 | 4.559 | 64.824 | 15.625 | 10.956 |

Elapsed hold minus measured writer CPU was 105.234 ms and 49.199 ms respectively. This includes waiting, scheduling and CPU timer granularity. The samples lack separate thread scheduling and disk traces, so the shares remain unresolved. The largest phase shifted from transaction exit to opening the connection.

The highest trial P95 was 487.281 ms in window 1. The highest P99 was 553.669 ms in window 2, across 140 `jargon_list_96` samples. Both windows peaked on that endpoint with holds inside budget. [Minute 302](round14.md#r142--request-latency-across-endpoints) had a 1,002.046 ms P99 across 102 samples of the same endpoint while its longest write held for 138.512 ms. Both runs show that high read latency can occur while writes meet their limit. The historical peak and its cause remain unresolved.

#### Report integrity and remaining observations

Each report was read back and compared with the SHA-256 in its receipt.

| Report | SHA-256 |
|---|---|
| `trial.jsonl` | `645b2172618fceac709768220edff4dcc38c25410f53ddc85eabc6a2b99b0b03` |
| `negative.jsonl` | `c7bce31cb91f6a2929842ae0f84f9e4784b12fbc5dca015763db2996e4f52d1c` |
| `million-concurrent-report.json` | `b5bf58e0e45e7caa53e0599745e209985855911c156ac7070c8587e7bbc7cc45` |
| `million-serial-report.json` | `3e5a26060123163f4e665ea8803eb1d89703ce714ecb8ef6a1ecfbc0b3f76688` |

D77 accepts the implementation and the diagnostic evidence. The write performance check failed. [R142](round14.md#r142--final-review) remains a failed performance result with 111 of 1,440 windows over budget, peak 880.606 ms, both original exit codes missing and read-only reviews exiting 0 and 1. Future investigation should correlate transaction exit with disk and scheduling observations during a short replay.

The maintainer owns the deployed worker check, real bridge qualification, distribution decision and Phase 3 closure. After restarting the root `Aureus.exe`, refresh older console tabs. Use disposable entries in a test home to observe stale edit and delete protection and cancellation of a capacity reduction. Check the host's reported scheduler mode against the loaded settings and the live details warning during an outage.
