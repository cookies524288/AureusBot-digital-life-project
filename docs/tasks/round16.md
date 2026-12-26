# Phase 3 · Round 16 · SQLite write latency and short verification

**Status** R151–R158 implemented and reviewed. **Runtime performance failed** on one of 519 large Inbox inserts. [Correctness and evidence](#r158--d77-verdict) passed within the short scope. [Comparison tables](evidence/round16-performance.md) retain both revisions and the original exits.

**Baseline** Local main at `2c941eb03`. [R150](round15.md#short-diagnostics) measured `2baa5da4e`. Only documentation changed between those revisions. The plan was committed as `7d428f597`. The review records the parents of the runnable increments.

**Design** [D512](../10-decisions.md#d512--plan-short-checks-for-write-latency-2026-12-25) scopes this plan. [D505](../10-decisions.md#d505--limit-phase-3-to-the-current-day-run-2026-12-25) closes Phase 3 day runs. The maintainer authorized implementation, short verification and publication to main. Deployment, user data, durability and release policy stay unchanged.

## Read First

- [Phase 3 goals and status](../08-roadmap.md#phase-3--memory-and-relationships-final-review), [task workflow](README.md#implementation-and-self-check), [engineering handbook](../handbook/README.md), [backend ownership](../handbook/backend.md) and [development guide](../11-dev-guide.md). The short selection below governs this round.
- [D121, D126, D145 and D187](../decisions-archive-d1-d200.md) cover session activity, accounting, unread state and the per-database write gate. [D209, D244 and D245](../decisions-archive-d201-d300.md) define durability, evaluation and queued cancellation.
- [D382, D387 and D388](../decisions-archive-d301-d400.md) cover sample validity, peak attribution and candidate provenance. [D405, D421, D424 and D425](../decisions-archive-d401-d500.md) cover the checkpoint experiment, intake evidence, session flushing, reader pooling and writer reuse.
- Read [R142 write peaks](round14.md#r142--final-review), [overlapping writes](round14.md#r142--overlapping-writes-and-requests), [the separate read peak](round14.md#r142--request-latency-across-endpoints) and [R150 million-message results](round15.md#million-message-results) before comparing numbers.

## Goal and Acceptance

Reduce the time for which one write prevents others from proceeding, while preserving committed data, delivery order, responsiveness and visible failures. Demonstrate where time went and whether callers benefited.

| ID | Priority and dependency | Evidence required for review |
|---|---|---|
| R151 · Timing | P0 · first | Distinguish queue wait, connection setup, gate wait, gate occupancy, transaction work, exit and caller completion. Show one passing, one slow and one failed operation with deterministic timings. |
| R152 · Benchmark assembly | P0 · R151 | Capture a pre-optimization baseline. Exercise the production queue and pool wiring and keep the original standalone mode reproducible. Verify which path each writer actually took. |
| R153 · Attribution | P0 · R151–R152 | Compare idle, competing Python work and native work. Match real code paths to pauses with a bounded synthetic trace. Separate confirmed mechanisms, suspected contributors and unobserved events. |
| R154 · Connection reuse | P0 · baseline first | Reuse the existing queue for eligible Inbox and Web writes. Show fewer opens and closes, preserved ordering and no hidden backlog. Record reasons for every deferred writer. |
| R155 · Shorter transactions | P0 · R153–R154 | Remove measured, independent work from the critical section. Preserve all snapshot-dependent reads, atomic mutations, callbacks and results. |
| R156 · Compute isolation | P1 · conditional on R153 | Compare one identified compute task in place and in isolation. Adopt the smallest proven improvement or record why production remains unchanged. |
| R157 · SQLite checkpoints | P2 · R153 | Correlate commit delays with checkpoint progress, storage and scheduling. Keep the current production policy. Record the outcome of any justified, isolated comparison. |
| R158 · Integrated review | P1 · R151–R157 | Verify one reviewed candidate with the focused cases and short samples below. Publish separate correctness, timing, comparison and evidence verdicts. |

### Evidence at planning time

| Source | Observation | Interpretation and limit |
|---|---|---|
| [R142](round14.md#r142--final-review) | 111 of 1,440 minutes exceeded 250 ms. There were 113 retained operation peaks. The longest phase was exit in 45, opening in 29, body in 29 and close in 10. Peak hold was 880.606 ms. | One peak per operation per minute. The number of individual overruns is unknown. Both original process exits are missing. Later read-only checks exited 0 and 1. Preserve the failed verdict. |
| [R150](round15.md#million-message-results) | The two 60-second windows passed. On one million messages, the slowest `inbox.add` committed after a 379.002 ms hold. Gate wait was 0.003 ms. Opening took 48.829 ms, BEGIN 0.010 ms, body 8.875 ms, exit 301.286 ms and close 20.003 ms. Writer CPU was 78.125 ms. | Exit alone exceeded 250 ms. Conversation P95 was 471.245 ms and serial `expression_list_24` P95 was 76.347 ms. Other tests ran on a different disk of the same machine. The CPU difference cannot identify a disk stall. |
| Local timing summaries, December 23–25, 2026 | In the inspected active log, 287 recorded holds above 250 ms committed. Opening dominated 151, body 116, close 15, exit 3 and BEGIN 2. All 45 over-limit queued `inbox.add` samples were body-dominated. In 40, body alone exceeded 250 ms. | Selected slow events, with no denominator for all writes and no verified deployed revision. Use these aggregates for prioritization only. Keep private records local. |
| Exploratory memory comparison | On a synthetic million-message copy, queued Inbox median hold was about 0.09 ms idle, 0.12 ms with two native compression workers, 123 ms with one busy Python thread and 304–395 ms with two. Each two-thread Python sample had four writes. | Contention reproduced without database disk I/O. These small artificial samples do not identify a live offender. The memory database used a different journal mode. Repeat in R153 before attributing a production incident. |

Every over-limit peak in the final R142 report used the standalone timing scope. Summing body and exit for those same peaks still exceeds 250 ms in 38 cases. Subtracting phases from an old sample cannot predict the effect of a different execution path.

## Change Summary

The following owners define the scope of each increment.

| Area | Entry points and ownership |
|---|---|
| Storage | [SQLite](../../aureus/common/sqlite.py) owns the normalized path gate, phases, observers and connection policy. [DatabaseWriteQueue](../../aureus/common/write_queue.py) owns thread affinity, priority, receipts and drain. Reuse [SqliteStoreBase](../../aureus/common/sqlite_store.py) where already applicable. |
| Assembly | [Core](../../aureus/core/runtime.py) owns the queue and shared readers. [Web assembly](../../aureus/web/assemble.py) passes dependencies to [SessionStore](../../aureus/web/session.py). [Schema assembly](../../aureus/web/schema_app.py) retains its standalone lifecycle. |
| Inbox | [InboxStore](../../aureus/heartbeat/inbox_store.py) owns inserts, unread advancement and heard records. [Inbox queries](../../aureus/heartbeat/inbox_queries.py) own row conversion. Audit [channel intake](../../aureus/heartbeat/heartbeat_channels.py) and [heartbeat callers](../../aureus/heartbeat/heartbeat_inbox.py) for waits on the loop. |
| Other writers | Inspect [accounting](../../aureus/safety/ledger.py), [jobs](../../aureus/background/jobs.py), [read models](../../aureus/background/read_models.py), [Timeline](../../aureus/timeline/database.py), [language](../../aureus/memory/language.py) and [emoji review](../../aureus/memory/emoji.py). Record ownership and timing before proposing changes. |
| Diagnostics | Extend [bench_web_load](../../scripts/bench_web_load.py), [window validation](../../scripts/check_soak.py) and the existing [release evaluators](../../scripts/release_gate.py) only as needed for compatible evidence. Keep attribution probes outside normal startup. |
| Documentation | Update the handbook entry and index with changed interfaces. Document benchmark arguments and interpretation in the developer guide. Keep results and D77 feedback in this task. |

## Interfaces

### R151 · What each clock measures

Use the existing `write_transaction`, `WriteTiming`, `WritePhases` and observer registration. Keep the five phase keys, their units and the existing `held_seconds` calculation. Add optional fields at the end of the timing record with defaults of `None`. Expose extra observations alongside the existing report fields. Older reports must remain readable.

| Measurement | Start and end | Required handling |
|---|---|---|
| Queue wait | Submission to worker pickup | Existing `queue_waited_seconds`. A queued write can wait zero. Preserve the explicit `queued` flag. |
| Writer setup | Worker pickup through `_ensure_connection` | Record cold open, reuse and reopen separately. A failed open before gate acquisition must be visible in the attempt outcome. |
| Gate wait | Request for the normalized database gate through acquisition or timeout | Keep separate from occupancy. A timeout has no acquired interval. |
| Existing hold | Direct `gate_acquired_to_release` or queued `begin_to_transaction_exit` | Direct writes include connection work. Queued timing starts after successful BEGIN and ends after commit or rollback. Apply the original 250 ms check to the original field. |
| Common gate occupancy | Actual acquisition through release, on both paths | Add `gate_held_seconds: Optional[float]`. Capture the release boundary independently of the queued transaction end. Include BEGIN and any under-gate publication. Exclude observers after release. |
| Completion | Caller submission through result or exception, including post-commit work | Measure in the caller or benchmark wrapper. For coalesced Web activity, record request return and persistence completion separately. Track pending count and oldest pending age. |
| CPU and scheduling | Same interval as the named sample | Preserve optional `writer_cpu_seconds` and record timer resolution. Match any independent scheduler or disk trace by process, thread and monotonic interval. Leave unobserved categories unknown. |

Use a run-local numeric sample ID to correlate observations. Avoid payloads, SQL values, credentials, chat IDs, database paths and stack locals. The existing package provenance field stays in local reports. Aggregate per operation and window with bounded storage. Keep count, failures, over-limit count, P50, P95, P99, maximum and the complete slowest sample for each new distribution. Document percentile calculation and any approximation. Exact maxima and counts are required. A missing observation stays missing.

Keep the original `max_held_sample` tied to a single write, including its waits, phases and CPU. A different gate peak or longest caller wait gets its own sample. Use deterministic first-on-tie selection. Retain interval overlaps as timing evidence. Never add maxima from separate writes. Record late completions once, including those crossing a window boundary. Account for cancellation before pickup, setup failures and shutdown drain outside committed counts.

### R152 · Comparable benchmark modes

Extend `open_environment(workdir: Path, scale: Scale, *, wiring: Literal["standalone", "runtime"] = "standalone")` and the corresponding benchmark CLI. Preserve the context manager and `BenchEnvironment` lifetime. Reject unknown modes before opening a database. Keep old invocations and historical report readers working.

- `standalone` keeps the R150 constructors, transient direct writers and existing behavior without a registered shared pool. Keep this as the control.
- `runtime` uses one `DatabaseWriteQueue` and the registered eight-connection `ReadOnlyConnectionPool` for the synthetic database. Match Core injection for Timeline, Inbox, Language and Emoji. Mirror Web session injection when R154 lands. Verify actual operation timing and priorities, including direct writers such as index maintenance where applicable. Avoid a second worker, account, real model or external endpoint.
- Persist `wiring`, candidate identity, scale, seed, enabled writer set, pool size, operation counts by observed path and timing scope in both JSON and windowed JSONL. Require consistent identity throughout a run. Older unlabelled reports remain historical evidence. Require explicit mode evidence for a new comparison.
- Preserve endpoint mix, concurrency, approval rotation, write intervals, warm-up, seed generation and sampling boundaries. Keep startup, warm-up, steady work and drain separate. Capture failure during setup, observation and teardown. Stop producers, drain session work and accepted receipts, close owners and unregister the pool even on exceptions. Check for leaked threads, connections and observers.
- The existing HTTP load does not drive every Inbox intake path. Add [`test_runtime_intake_short_replay`](../../tests/web/test_bench_web_intake.py) to the benchmark smoke suite for sample E. Replay 30 fixed cycles across three synthetic QQ conversations. Each cycle adds two incoming messages, captures the upper ID, admits a later message, reads and clears through the captured ID, records actual intake and verifies the later message stays unread. Advance the manual clock beyond the session throttle. For cycles 1–29, touch and wait for `flush_pending()`. On cycle 30, pause the flush before gate acquisition, revoke from another caller and release the flush. Compare the same trace across revisions and verify persisted results with an independent reader. Keep the historical control workload unchanged.

### R154–R155 · Storage contracts

Preserve `DatabaseWriteQueue.submit(operation, priority, change, *, after_commit=None) -> Future` and its one-connection-per-worker ownership. Use `run_queued_write` for suitable existing stores. Pass a borrowed queue through Core to Web by an explicit typed dependency, such as an optional trailing `Core.write_queue` field and keyword-only `SessionStore(..., *, write_queue: DatabaseWriteQueue | None = None)`. Keep old constructors valid. Reject a mismatched database with `ValueError` before use. The borrower never closes Core's queue.

Keep all public Inbox return types, optional `through`, clocks, operation names, transaction exceptions and Web responses. A deliberate standalone construction uses the existing direct path. A failed queue submission must surface through the owning error path without a second direct attempt. Preserve `transaction_ended(committed)` under the gate and `after_commit` on the queue worker after release. An error after commit cannot trigger replay.

## Configuration

Keep application configuration, `identity.toml`, schema, HTTP contracts and console unchanged. Preserve WAL, `synchronous=NORMAL`, automatic checkpointing, `cache_size=-32000`, `temp_store=MEMORY`, query-only reader enforcement and all timeout values. Use the project clock for application time and monotonic clocks for elapsed durations.

The `--wiring` option is benchmark-only. Keep additional tracing opt-in, bounded and disabled for ordinary runs. Record a trace-off control to quantify measurement overhead. If a production compute option becomes necessary, specify its source, independent off switch, defaults, validation, failure behavior and documentation before adopting it. This plan introduces no persisted setting.

## Behavioral Details and Edge Cases

### R153 · Locate the delay before choosing a fix

1. Use the same frozen clock, generated messages and warmed worker-owned connection in memory. Compare idle, one Python loop, two Python loops, two native compression workers and idle again. Limit each condition to 4 seconds of admission or 40 completed writes, whichever comes first. Use the same start barrier, count work done, stop competitors in cleanup and account for any in-flight write. Run the sequence once in each order. Keep native work and Python work free of database calls.
2. Use the existing Inbox entry point with simple messages. Use separate deterministic test cases for quotes, attachments and forwarded components. Distinguish input conversion, exclusion checks, conversation upsert, reply lookup, insert, readback, row conversion and transaction exit. Keep timings optional and preserve SQL binding. Test query plans on the generated million-message fixture. The planning inspection found indexed lookups for the principal ID queries. Do not add an index without a measured access problem.
3. Use a fixed pair of disk-backed replays of up to 10 seconds each with tracing off and on. Match the worker's timing with samples of runnable threads, Python execution, I/O and loop delay. Use local process-scoped tooling without private argument capture. Store only aggregate phase, module and function names, relative times and counts. Measure the busiest candidates during ordinary windows too. Do not infer cause from a coincident HTTP request or a low writer CPU reading alone.
4. Select the busiest plausible code path observed in the synthetic trace. Hold the input constant and vary only its competition with the writer. Compare one original and one altered schedule of up to 10 seconds each, completing the same work in both. For each finding record the expected signature, matching and counterexamples, and what evidence would disprove it. If traces are unavailable or no task qualifies, leave the owner unknown. Proceed with independent work.

The [CPython SQLite call](https://github.com/python/cpython/blob/v3.13.18/Modules/_sqlite/cursor.c#L493-L503) can release the interpreter lock while SQLite executes. Returning to Python can involve another wait. [Native compression](https://docs.python.org/3.13/c-api/init.html#thread-state-and-the-global-interpreter-lock) provides a useful control. Thread scheduling, disk I/O and actual computation can all contribute to elapsed time.

### R154 · Move eligible writes onto the existing queue

| Operation | Planned handling | Required counterexample |
|---|---|---|
| `inbox.add` | Keep foreground queue ownership in Core. Measure it as an existing queued control. | A duplicate or excluded delivery produces no second message. A failure before commit cannot advance the committed high-water mark or notify listeners. |
| `inbox.read_latest_and_clear` | Use foreground priority when a queue is supplied. Keep the read-only empty check. Re-evaluate eligibility, `through` and the read boundary inside the write transaction. | A concurrent arrival beyond `through` stays unread. An empty read or zero limit takes no write gate. Return the newest eligible batch in the existing order. |
| `inbox.heard` | Freeze the input once and use foreground priority. Keep insert, eligibility and bounded cleanup atomic under D421. | Preserve actual QQ intake order, existing cap, duplicate handling and withdrawal cleanup even with out-of-order message IDs. |
| `session.touch` | Keep the existing coalescing worker. Submit its persistence step at background priority. Retain D424's in-memory response and 30-second throttle. | Revoke, revoke-all, expiry and close racing a pending flush cannot restore a session, lose the final eligible timestamp or hang shutdown. |
| `ledger.record_with_retry` | Measure separately. Preserve D126's 5-second busy timeout, two lock-only retries, delay and timestamp. Keep the independent path unless all semantics can be preserved without delaying unrelated writes. | Full disk and read-only errors surface immediately. One accepted batch remains atomic. Retrying a failed attempt cannot double-charge or change the next writer's timeout. |
| Other direct operations | Inventory `inbox.mark_read`, job leases, read model publication and [expression indexing](../../aureus/memory/expression_index.py). Record the volume, longest phase, deadline, priority and reason for keeping or migrating each. | Preserve empty polling, lease ownership, replacement checks, atomic publication and existing error behavior. A store receiving a queue does not imply that every method uses it. |

Keep one queue per Core database. Block neither the heartbeat nor Web loop. Submit from the existing off-loop boundary or await the receipt. Do not wait on a receipt from its own worker, inside a same-database transaction or while holding a lock needed by the worker. Reject misuse before enqueueing. Preserve priority among pending items, FIFO within a priority and non-preemption after start.

Cover cancellation before pickup, cancellation during execution, rollback, callback failure, connection invalidation after SQLite errors, orderly close and startup failure. Drain the Web flush producer before shutting down the borrowed queue. Drain accepted writes before closing resources their callbacks need. Preserve explicit errors for late submissions. Keep D245 cancellation behavior for each caller and document any unresolved call site before moving it.

### R155 · Reduce the work inside the gate

- In `InboxStore._add`, retain the existing precomputed route, timestamp and attachments. Profile component conversion, JSON encoding and result construction. Prepare immutable, database-independent values before submission once a trace establishes the cost. Never resolve a quoted sender against a stale or differently scoped conversation.
- Keep exclusion and duplicate checks, reply resolution, conversation changes, sequence allocation, insertion and any read required for the committed snapshot in the same transaction. Do not expose an uncommitted ID. Preserve ordering with QQ notification, timeline append and the intake watermark.
- Move conversion after commit only if an owned snapshot suffices and a conversion failure cannot change the original rollback contract. Otherwise leave it inside. No second lookup of mutable data after releasing the gate. Preserve the existing distinction between a failed write and a failure after commit.
- For read and clear, keep selection and cursor movement atomic. Test an injected conversion error, a rolled-back update, a late new arrival, reversal of the fake clock and a simultaneous recall. Compare returned messages, persistent rows, cursor values and notification counts across both paths.

### R156 · Isolate only demonstrated compute work

First reduce redundant work in the identified owner. Consider a separate process only when R153 shows repeatable contention during an actual project operation and the simpler change falls short. Compare the same useful work and outputs twice in opposite orders, at most 10 seconds per condition. Record serialization, startup, CPU, memory, throughput, queue age, caller P95 and maximum hold. A lower hold obtained by dropping work fails this comparison.

If justified, use a bounded worker with the Windows spawn model and a single owner. Send only the minimum immutable input to a pure function. No database handles, private credentials, network calls, state writes or application startup in a child. Apply results in the owner after revalidating source identity and freshness. Exercise a full queue, stale result, cancellation, child failure, supervised shutdown and the off path. Preserve the original exception. No silent rerun of failed work. If no owner qualifies, record the evidence and leave production unchanged.

### R157 · Separate checkpoint cost from waiting

Observe the current [WAL policy](https://www.sqlite.org/wal.html#performance_considerations) first. Align transaction exit, per-thread scheduling, file I/O, active readers and available checkpoint progress in a common interval. File length measures allocated space. It cannot establish how many frames were copied during one commit. A passive checkpoint performs work and must never be used as a read-only observation.

[D405](../decisions-archive-d401-d500.md#d405--test-bounded-sqlite-checkpoint-scheduling-before-any-adoption-2026-12-18) recorded 35 busy truncation attempts. Do not repeat that schedule. If independent evidence implicates checkpoint work, compare ordinary behavior with a bounded passive checkpoint experiment only on disposable homes. Keep automatic checkpoints enabled. Use a fresh equal fixture per arm, at most two 15-second samples per arm in opposite orders, one change at a time. Record busy results, progress, throughput, latency and disk growth. No immediate retries.

Use short fixtures for a long-lived reader, a blocked checkpoint, interrupted synthetic writer, clean reopen and shutdown. Check integrity, foreign keys, exact committed IDs and rollback after recovery. Preserve WAL data during recovery. Any durability, latency or recovery regression rejects the experimental policy. Production adoption requires a separate decision with evidence.

## Tests

### Focused regression cases

Names in the middle column describe cases to add or extend. Use existing fixtures and synchronization events. Deterministic tests verify boundaries and results. Wall-clock thresholds belong to the short observations.

| Item and existing suite | Proposed case | Required assertion |
|---|---|---|
| R151 · [SQLite](../../tests/common/test_sqlite.py), [queue](../../tests/common/test_write_queue.py) | `test_gate_occupancy_survives_writer_migration` | Inject distinct times for cold open, waiting, BEGIN, body, exit, callback and close. Verify both original scopes and the common interval. Exercise failed open, failed BEGIN, timeout, rollback and absent thread clock. |
| R151–R152 · [windows](../../tests/web/test_bench_web_windows.py), [smoke](../../tests/web/test_bench_web_load_smoke.py) | `test_runtime_wiring_reports_actual_writers` | Check standalone defaults, runtime injection, one queue, read reuse, observed paths, warm-up exclusion, bounded samples, independent maxima, window reset, producer drain and cleanup after failure. |
| R152 · [checker](../../tests/test_check_soak.py), [release evaluation](../../tests/test_release_gate.py) | `test_mixed_wiring_and_incomplete_samples_fail_review` | Reject mixed modes, duplicate windows, invalid values, missing writers, failed non-peak writes and wrong sources. Read historical records. Exactly 250 ms passes. A larger value fails even if the process exited zero. |
| R153 · [timing](../../tests/web/test_request_timing.py), [loop watchdog](../../tests/common/test_loop_watchdog.py) | `test_trace_overlap_does_not_assign_cause` | Known interval overlaps, disjoint intervals, unavailable CPU, timestamp alignment, teardown and redaction. Include a slow read with all holds within budget. |
| R154 · [store base](../../tests/common/test_sqlite_store.py), [pool](../../tests/common/test_sqlite_pool.py), [Core](../../tests/core/test_runtime.py), [Timeline](../../tests/test_timeline.py) | `test_borrowers_drain_before_queue_close` | Mismatched paths, self-wait, same-database nesting, priority and FIFO, cancellations, accepted work at shutdown, SQLite error and exactly one reopen. No callback after dependent resources close. |
| R154 · [sessions](../../tests/web/test_session.py), [assembly](../../tests/web/test_assemble.py) | `test_queued_flush_cannot_restore_revoked_session` | Use a blocked queue, fake clock and concurrent revoke. Check immediate response, coalescing, expiry, revoke-all, last eligible flush, error visibility and reopen. |
| R154 · [ledger](../../tests/safety/test_ledger.py), [jobs](../../tests/background/test_jobs.py), [read models](../../tests/background/test_read_models.py) | `test_writer_timeout_does_not_leak_to_next_operation` | Preserve lock-only retries, failure boundaries, lease renewal, atomic publication and no duplicate accounting. |
| R154–R155 · [Inbox](../../tests/heartbeat/test_inbox_store.py), [QQ intake](../../tests/channels/test_qq_inbox.py) | `test_queued_intake_matches_standalone_snapshot` | Run both ownership modes. Verify empty checks, through-boundary race, heard ordering, cap, duplicate, excluded and recalled originals, quoted senders, attachments, rollback, commit order and post-commit failure. |
| R156 · identified owner's test module | `test_isolated_result_requires_current_source` | If introduced, compare outputs and cover saturation, stale input, child exit and clean shutdown. Otherwise record the no-change decision and its comparison. |
| R157 · [SQLite](../../tests/common/test_sqlite.py), [windows](../../tests/web/test_bench_web_windows.py) | `test_checkpoint_diagnostics_preserve_committed_rows` | Sampling causes no checkpoint. A held reader, interrupted synthetic writer and reopen preserve all committed rows. Report missing trace data honestly. |

Run only the relevant selections per increment. For R158, repeat affected short cases on the integrated revision. Use disposable homes, manual clocks for functional cases, fake organs, mock transports and in-process synthetic traffic. Record selected identities, deselections, skips, elapsed time and direct exit for each command.

```powershell
uv run --offline --no-sync python -X utf8 -m pytest -q -rs --tb=short tests/common/test_sqlite.py tests/common/test_sqlite_store.py tests/common/test_sqlite_pool.py tests/common/test_write_queue.py
uv run --offline --no-sync python -X utf8 -m pytest -q -rs --tb=short tests/web/test_bench_web_windows.py tests/web/test_bench_web_load_smoke.py tests/test_check_soak.py tests/test_release_gate.py
uv run --offline --no-sync python -X utf8 -m pytest -q -rs --tb=short tests/heartbeat/test_inbox_store.py tests/channels/test_qq_inbox.py tests/web/test_session.py tests/web/test_assemble.py::test_normal_web_emoji_approval_writes_on_the_dedicated_queue
uv run --offline --no-sync python -X utf8 -m pytest -q -rs --tb=short tests/core/test_runtime.py::test_core_shutdown_drains_the_shared_timeline_queue_before_closing_stores tests/test_timeline.py::test_timeline_writes_and_notifications_follow_submission_order tests/safety/test_ledger.py tests/background/test_jobs.py::test_claim_empty_expired_and_concurrent
```

Add the new cases by node ID when outside these selections. Apply the [QQ regression matrix](../../AGENTS.md#qq-regression-checks) to affected boundaries. If delivery or routing changes, include the required offline `-m qq_integration` selection. Keep live QQ and real providers out of acceptance. Check changed Python files with Ruff and Pyright, relevant import contracts and D312. Check affected handbook exports, D311, links and whitespace. No general daily run, full suite, remote workflow or full release gate for R158.

### R158 · Short performance acceptance only

Use one clean baseline after R152 and before optimization, then one clean integrated candidate. Record the harness revision as well as the application revision. Verify that changes before the baseline leave the production workload and write semantics intact. If the harness changes later, compare both revisions with the same reviewed measuring code or label the comparison incomplete. R150 supplies historical context only.

Run the following schedule **once per revision**, sequentially on the same host, volume, power profile and interpreter. Avoid concurrent builds and test suites. Record OS, Python and SQLite versions, storage, free space, competing activity, seed, imported package path and sample sizes. Use new output paths. Reuse only the verified million-message home for the serial check immediately following its own concurrent run.

| Sample | Wiring and workload | Budget and review |
|---|---|---|
| A · Runtime trial | Runtime, 20,000 messages, standard background writers, 18 endpoints | 120 seconds total in two 60-second windows. Run the matching strict checker. |
| B · Large Inbox | Runtime, 1,000,000 messages, same writers and endpoints | 60 seconds. Apply `_evaluate_backend(report, mode="default")`. Capture all violations. |
| C · Serial lists | Runtime, B's home, 12 list endpoints | One pass of 100 requests per list. Stop and mark incomplete if the measured pass exceeds 120 seconds. Apply `_evaluate_serial(report)`. |
| D · Historical control | Standalone, fresh 1,000,000 messages, original R150 concurrent workload | 60 seconds. Apply the same backend evaluator. Keep its verdict separate and visible. |
| E · Targeted intake | Runtime, [30 intake cycles](#r152--comparable-benchmark-modes) on fresh synthetic data | One replay of at most 30 seconds. Compare completed operations, queue age, caller latency and final rows with the baseline. |
| F · Negative control | Existing [strict fixture](../../tests/test_check_soak.py) with two valid windows and an injected breach | No timed load. Verify the strict child exits 1 and retains the failing sample. Also check an incomplete report fails and an exact-limit fixture passes. |

A–E budget at most 390 seconds of measured activity per revision. Stop admitting new work within 120 seconds for each sample. Track preparation, startup and drain separately. R153, R156 and R157 have their own short diagnostic limits. Never concatenate samples into an endurance test, extend a failed sample or run until green. If a deadline expires, stop admission, settle accepted work safely and preserve the incomplete evidence.

After R152, use the following command templates from the repository root. Set `$out` to a fresh local directory outside tracked files. Capture every direct child return code immediately, including failures. Run E by its separate test node and F by `tests/test_check_soak.py::test_short_strict_controls`. Deselect F from the checker group when collecting its receipt separately. Count each once. Implement the serial deadline in the test harness so preparation cannot consume the measurement budget.

```powershell
$scale = @('--expressions','5000','--jargons','1000','--emojis','2000','--vectors','5000','--seed','20261129')
uv run --offline --no-sync python -X utf8 -m scripts.bench_web_load @scale --wiring runtime --workdir "$out/trial" --inbox 20000 --duration 120 --window-seconds 60 --jsonl-report "$out/trial.jsonl"
uv run --offline --no-sync python -X utf8 -m scripts.check_soak "$out/trial.jsonl" --duration 120 --window-seconds 60 --strict --expect-wiring runtime
uv run --offline --no-sync python -X utf8 -m scripts.bench_web_load @scale --wiring runtime --workdir "$out/runtime" --inbox 1000000 --duration 60 --json-report "$out/runtime.json"
uv run --offline --no-sync python -X utf8 -m scripts.bench_web_load @scale --wiring runtime --workdir "$out/runtime" --inbox 1000000 --serial --serial-requests 100 --json-report "$out/serial.json"
uv run --offline --no-sync python -X utf8 -m scripts.bench_web_load @scale --wiring standalone --workdir "$out/control" --inbox 1000000 --duration 60 --json-report "$out/control.json"
```

The `--wiring` flag requires R152. Confirm the selected source and `bench-state.json` before reuse. Use a local receipt per invocation with command, revision, mode, timestamps, duration, exit, report location and SHA-256. Verify each digest after reading back the report. Keep the original benchmark receipt, evaluator findings and strict checker receipt separate. Include direct output from the existing evaluators for B, C and D. A benchmark exit of zero confirms measurement completion only.

### Decision rules for R158

| Verdict | Requirement |
|---|---|
| Correctness | All selected behaviors exercised. Zero failed writes or non-2xx requests in positive samples. No lost or duplicate committed messages, stale notifications, missed callbacks, incorrect cursors, session revival, pending receipts at shutdown or leaked workers. Verify reopen and integrity. |
| Evidence | Complete requested durations, two ordered windows for A, every expected endpoint and writer, 1,200 serial responses for C, correct source, seed, mode, timing scopes, valid counts, digest and direct exit. Missing or invalid evidence gives **incomplete**. A known failure remains a failure. |
| Existing thresholds | For each measured write operation the maximum original hold must be ≤250 ms, including each window of A. Evaluate B and D separately. Concurrent non-list endpoint P95 must be ≤500 ms. Serial list P95 must be ≤150 ms for each list. Retain concurrent list P95 and all P99 and maxima as diagnostics. |
| Comparable performance | Compare each operation in the same mode across revisions. Report gate occupancy, end-to-end P50/P95/P99/max, queue and gate waits, pending age, throughput, counts, opens, failures, loop delay and resource peaks. Show differences in absolute units. Explain any regression and declines in completed work before accepting an optimization. |
| Interpretation | A narrower timing scope, work shifted into a queue or a smaller workload cannot establish improvement. Flag full gate occupancy above 250 ms for review alongside the original metric. If control and runtime disagree, report both. Any outstanding threshold violation on the integrated candidate prevents an unconditional performance pass. |

Report affected windows and observed operation peaks separately. Preserve [minute 302](round14.md#r142--request-latency-across-endpoints) as a read-latency counterexample even if it does not recur. A passing short result describes those samples only. It cannot reverse R142 or prove sustained performance.

## Substeps

1. Freeze the baseline, map the call sites and check the affected handbook entries. Implement R151 and R152 as separate reviewable increments. Capture the pre-optimization schedule before changing any production writer.
2. Run R153. Record the observed phase and confidence for each suspect. Split R154 into Inbox, Web and any independently justified owner change. Review each increment serially. Compare the operation trace before and after R155.
3. Record the R156 and R157 decisions separately. A justified no-change result includes the evidence, rejected alternative and condition for reopening. Unavailable observations remain explicit gaps.
4. Run R158 once on the integrated candidate. Attach failures, skips, corrective actions and any unverified items. Update affected handbook entries and the handoff. Apply D77, D102 and D104 to each future runnable increment. Keep local review, maintainer observation and remote publication separate.

## Self-Check

- [x] R151. Deterministic timing tests demonstrate both legacy scopes, full gate occupancy, caller completion, error paths, clock availability and single-sample attribution.
- [x] R152. Smoke and window tests verify both modes, actual queue and reader usage, cleanup, provenance and the recorded baseline before optimization.
- [x] R153. Bounded contention and disk observations distinguish a reproduced mechanism from a confirmed project workload. Counterexamples and unavailable traces are recorded.
- [x] R154. The writer inventory and queue, session, Core, ledger and Inbox checks prove connection reuse, safe standalone behavior, cancellation, priority and shutdown.
- [x] R155. Snapshot equivalence, injected failures, receipt ordering and QQ intake tests pass. Evidence identifies the work removed from the gate and its effect.
- [x] R156. The identified owner passes result and lifecycle comparisons, or a documented evidence review supports leaving execution unchanged.
- [x] R157. Checkpoint observations, current production settings, short recovery cases and any rejected experiment are documented without weakening D405.
- [ ] R158. Focused functional results, A–F receipts, limits, comparison, negative controls and D77 disposition are present. All required short checks must pass before performance acceptance. **Open** — the [candidate hold](#r158--d77-verdict) reached 315.033 ms against 250 ms.
- [x] R158. Documentation, affected exports, D311, relevant D312 checks, import contracts, local links and Git whitespace pass. No long run was started or scheduled.

## Known Pitfalls

- The retained maximum wait and maximum hold may belong to different operations or calls. Per-window percentiles cannot be averaged into an overall percentile.
- A queued connection opens before `write_transaction`. The existing queued hold omits BEGIN. The callback that publishes commit status and the later receipt callback execute at different boundaries.
- `--no-writers` disables periodic writers. HTTP operations can still write. Preserve the normal load for acceptance.
- A quiet disk average can hide a short stall. A coarse thread clock can report zero CPU. Timestamp overlap alone cannot identify an offending task.
- Keep deterministic synchronization checks independent of machine speed. Avoid modifying global interpreter scheduling, lowering durability, extending timeouts or changing the input scale to make a sample pass.

## Out of Scope

Database replacement, rewrites of unrelated stores, schema or persona changes, memory policy changes, new user-facing settings, real model calls, real QQ traffic, real data mutation, launching or restarting the deployed program, full-day or repeated endurance runs, full release certification, commercial distribution, Phase 3 closure and E1–E7 scheduling.

## Open Design Questions

The maintainer selected short checks only. No product choice is pending. D513 establishes queue ownership. D514 keeps compute and checkpoint policies unchanged. The physical cause of the long transaction exit remains unresolved.

If a proposed change affects delivery order, cancellation, accounting guarantees, durability, user configuration or a new process lifetime, record the trigger, evidence, choices, consequences and recommendation here before changing that behavior. Pause the dependent change and continue independent items under D503.

## Acceptance Review

### R151 · Timing review

Reviewed `157e0a96e` on `7d428f597`. The original direct and queued measurements disagree by design. A deterministic four-second gate interval retained four seconds of direct hold and one second of queued hold. In another case the callback took five seconds after a one-second transaction. The receipt showed six seconds and a callback error. The committed row survived once. Missing clocks and pre-admission failures stayed distinguishable. The queue rejects same-database nesting and worker self-wait before accepting a receipt.

The first focused command passed 45 cases in 4.37 s. Additional post-commit memo failure, withdrawal observation, claim cancellation and Timeline lifecycle and notification cases passed 13 in 3.55 s. Both exited 0 with no skips or deselections. Ruff, Pyright, whitespace and handbook export checks passed. D77 requested preservation of the original write error when a second observer fails. The tests verify failure ordering and redaction. The write API measures result readiness before the measurement callback. E also times the outer calls.

### R152 · Benchmark review

Parent `157e0a96e`. Only benchmark, validation, tests and documentation changed. The original approval rotation, workload, scale, concurrency, writer intervals and control constructors remain. Both modes now observe activity. Timing and metadata add overhead, so use this baseline for the comparison. Windows and smoke passed 34 cases in 19.46 s. Checker and evaluator passed 252 in 4.16 s, with only F deselected for its separate process receipts. Both commands exited 0 without skips. Ruff, Pyright and handbook export checks passed.

A two-second assembly check returned 318 responses, 19 writes and 20 pooled reads. The strict child accepted the matching runtime evidence. D77 found that the 12 serial lists never borrow Inbox readers. A separate 24-response fixture confirmed this. An initial assumption that every concurrent run also uses this pool failed on the larger fixtures. The correction below distinguishes the two read paths. Fault cases reject inconsistent revisions, mixed paths, missing writers, duplicate windows, changed counters, non-peak failures and cutoff violations.

### R152 · Frozen baseline and evaluator correction

Revision `533d58bad` on `157e0a96e` ran A–F once. The 13 receipts include the three strict children. Re-reading each digest, source, scale, window, operation and direct exit succeeded. Reopen found intact foreign keys and contiguous, unique inserts in A, B and D (952, 518 and 321 respectively). E independently verified 90 inserts, 60 heard rows, three unread messages and no restored session. F returned 0 at exactly 250 ms, 1 on a breach and 1 for one missing window. The six measurement commands exited 0. The original strict A and B evaluator each exited 1. C and D evaluators exited 0.

B contained one real violation at 5,724.824–6,037.112 ms. Sample 64, a reused foreground `inbox.add`, waited 0.293 ms for the queue and 0.003 ms for the gate. Its 312.287 ms hold included a 3.800 ms body and 308.487 ms exit. The gate stayed occupied for 312.325 ms. The caller waited 317.294 ms. The reported 0 ms CPU is inconclusive. The slowest Emoji review overlapped this write for 241.580 ms. It joined the same serial queue and could have waited for the insert.

Both A and B also reported zero pooled reads. The [page handler](../../aureus/web/inbox_api.py) requests the first 50 messages plus one lookahead. [InboxStore](../../aureus/heartbeat/inbox_store.py) uses short connections for this page and the conversation list. Only an incomplete page requests older Timeline entries and borrows a reader. The small smoke fixture needed that path. The normal fixtures already had 667 or 33,334 initial rows in group zero. The evaluator now considers seed rotation and completed inserts across windows. It still rejects a missing counter, wrong pool size or no lease when one is required. The counter and the timed workload are unchanged. The independent full-page test also issues an explicit pooled read. No samples were repeated or edited.

### R153 · Diagnostic results

The evaluator fix `4dd02c587` on `533d58bad` passed 262 checker, release and first-page tests in 5.69 s. Only F was deselected. No skips, exit 0. Review on `4aa11f9fb` verified all four baseline hashes and the historical revision, mode and writers before using the corrected evaluator in historical mode. Direct A/B/C/D exits were **0/1/0/0** in 1.569/1.627/1.651/1.592 s. Only B's hold failed. The original results remain in the receipts. No active threshold or measurement changed.

Diagnostic revision `4aa11f9fb` on `4dd02c587` passed six probe cases in 2.92 s, exit 0 without skips or deselections. Ruff and Pyright passed. D77 required real bound plans, cleanup on failure, equivalent starting rows and the same warmed worker connection across arms. The probes use disposable homes only. Reports and receipts are under `D:/p3-results-4aa11f9fb-r16`, with historical evaluation in the sibling directory ending in `-review`.

Memory and phase setup returned 1 before admission because B still had a 201,912-byte WAL. A read-only SQLite backup to a fresh home preserved all 1,000,518 rows and passed integrity and foreign-key checks in 4.716 s. The probes used that closed snapshot. No original WAL was modified or discarded. Measured runs of memory, phases, trace and compare each exited 0 once, in 24.896, 1.991, 9.576 and 3.477 s respectively including setup. The two memory sequences are in execution order. Times in the last three columns are ms. The 4 s limit applies to admission. The last accepted call drained in at most 0.569 s beyond it.

| Competitors | Writes | Competitor iterations | Elapsed s | Process CPU s | Hold P95 | Hold max | Caller P95 |
|---|---:|---|---:|---:|---:|---:|---:|
| Idle | 40 | 0 | 0.019 | 0.016 | 0.133 | 0.167 | 0.562 |
| One Python | 18 | 49,543 | 4.006 | 3.984 | 170.340 | 170.954 | 298.423 |
| Two Python | 9 | 27,398 + 26,840 | 4.397 | 4.375 | 395.874 | 452.467 | 584.749 |
| Two native | 40 | 27 + 27 | 0.020 | 0.094 | 0.119 | 0.138 | 0.529 |
| Idle | 40 | 0 | 0.018 | 0.016 | 0.109 | 0.128 | 0.498 |
| Idle | 40 | 0 | 0.019 | 0.031 | 0.110 | 0.121 | 0.546 |
| Two native | 40 | 26 + 26 | 0.019 | 0.047 | 0.145 | 0.170 | 0.562 |
| Two Python | 9 | 28,341 + 27,342 | 4.569 | 4.578 | 421.967 | 436.141 | 620.034 |
| One Python | 18 | 50,624 | 4.159 | 4.109 | 198.418 | 278.984 | 311.206 |
| Idle | 40 | 0 | 0.019 | 0.016 | 0.100 | 0.124 | 0.504 |

Synthetic Python contention can reproduce the breach without disk writes. Reversing order retained the effect. Two compression workers and the closing idle controls did not reproduce it. This supports contention for interpreter access as a mechanism. An equal slowdown under native competition, or a pause with no competing Python activity in an independently timed trace, would weaken that explanation for a particular event. The experiment does not identify a production caller.

Each disk arm completed 320 requests and 16 writes. Trace off/on took 3,306.511/3,356.191 ms (+49.680 ms). CPU rose from 38,796.875 to 41,796.875 process ms and peak resident memory from 132,890,624 to 141,783,040 bytes. Loop peaks were 20.480/15.910 ms. Hold maxima were 10.266/9.865 ms and caller P95 was 12.681/13.250 ms. Sampling can perturb execution. There were 108 intervals. Connection setup was the most frequent shared frame (599 observations). Emoji browsing was the busiest identifiable list implementation (338 observations, 8,593.750 ms of preceding thread CPU deltas). These include blocked threads and work before the sampled frame. The largest unfiltered Emoji page also had the highest P95 of its three sizes. See the [schedule comparison](#r156--compute-disposition).

The million-row bound plans used the exclusion covering index, the conversation/message unique index for replies and integer primary keys for the sequence and message/conversation readback. The upsert returned no extra plan rows. No observed full scan justified a new index. Twelve warmed writes per case separate the small conversion cost from the unexplained 308.487 ms baseline exit.

### Writer inventory

A test-only timing observer on `157e0a96e` covered priority confirmation and concurrent acknowledgement, ledger lock retries, claim, lease renewal, attempt ownership and refresh, cancellation and publication of read models. Eleven cases passed in 2.56 s, exit 0, no skips or deselections. These are direct writes with no queue priority. Counts and longest phases describe these synthetic cases only.

| Operation | Attempts | Longest hold (ms) and leading phase | D77 disposition |
|---|---:|---|---|
| `inbox.mark_read` | 3 | 7.075 exit | Keep the empty precheck and adjacent confirmation separate from reading through an upper bound. No measured need to change this path. |
| `ledger.record_with_retry` | 2 | 5.976 exit | Keep the dedicated five-second timeout, two lock-only retries 0.5 s apart and a single timestamp per batch. Waiting on the shared worker would also delay unrelated writes. |
| `background.claim`, `renew` | 9, 9 | 12.290 exit, 11.835 close | Preserve the owner, attempt and lease deadline checks. Empty polls must stay read-only. |
| `background.enqueue`, `complete` | 7, 8 | 13.593 close, 11.611 close | Preserve key coalescing and settlement under the current lease. |
| `background.read_model_publish`, `refresh` | 4, 1 | 11.886 close, 10.648 close | Keep building outside the gate and recheck the source revision in the publication transaction. The old snapshot survives a failed build. |

The normal heartbeat uses `asyncio.to_thread` for read-through and `async_note_heard` for intake. Muted QQ also uses these boundaries on a running loop. Its synchronous branch runs only without an active loop. [Timeline](../../aureus/timeline/database.py) schedules notifications after commit. [Language](../../aureus/memory/language.py) observes at background priority and [Emoji](../../aureus/memory/emoji.py) reviews at user priority in Core. [Expression indexing](../../aureus/memory/expression_index.py) prepares rows and labels outside the gate, then rechecks generation and publication under its own state lock. Keep these direct staging and publication writes independent of the queue to avoid introducing a lock dependency. The comparison records their counts and longest phases.

### R154 · Connection reuse review

[Inbox](../../aureus/heartbeat/inbox_store.py) revision `7b9ebafc0` on `4aa11f9fb` moved read-and-clear and heard updates to the foreground worker. E had opened 30 temporary connections for each. The [two-path cases](../../tests/heartbeat/test_inbox_queue.py), existing Inbox store and QQ intake cases passed 53 tests in 5.79 s. Cancellation of the async waiter after acceptance preserved exactly one write. Failed conversions, failed cursor updates and cleanup errors rolled back. A queued read rechecked recalls and preserved later arrivals. The empty case took no write gate.

[Web](../../aureus/web/session.py) on `7b9ebafc0` moved the other 30 temporary updates to the shared background writer. D77 found that a timed join could drop ownership while an update was still in flight. Close now stops admission under the cache lock, releases it and joins the producer before releasing the queue. Startup failure leaves no published worker. Pending touches coalesce. A late UPDATE cannot restore revoked, expired or cleared rows. Worker self-waits and same-database nesting fail before blocking. An unreported failure reaches the next drain or close without replay. The [assembly](../../aureus/web/assemble.py) and benchmark borrow the same dependency. The only change to measured harness code is the matching session constructor argument.

Session tests plus Web drain, workbench shutdown, failed teardown, runtime writer assembly, failed setup cleanup, Core shutdown and store serialization passed 43 tests in 6.05 s. Both selections exited 0 with no skips or deselections. Ruff, Pyright and D312 passed. The ledger cases below retain the independent owner. See [D513](../10-decisions.md#d513--reuse-the-existing-writer-for-intake-and-session-activity-2026-12-25).

Web revision `77fdf27a9` followed Inbox. Ledger tests in `2b27c450f` on that Web revision exercised two partial failures followed by one successful batch. Each ledger attempt saw 5,000 ms and the two delays were 0.5 s each with the original timestamp retained. Ordinary queue and direct writes still saw 1,000 ms. Storage and permission errors surfaced on the first attempt. The combined ledger and recovery selection passed 42 cases in 2.47 s, exit 0 without skips or deselections.

### R155 · Shortening the transaction

Parent `2b27c450f`. The [Inbox change](../../aureus/heartbeat/inbox_store.py) prepares independent components and timestamp strings before submission. Empty components use a constant. D77 required preserving exclusion precedence, so a preparation failure is raised at the binding point only when the original transaction would have consumed that input. Replies still resolve against the same conversation and visibility after recall checks. Row conversion stays in the transaction. If it fails the insert and sequence roll back. On a failed publication the committed row remains, the exception reaches the caller and there is no second publication.

The two Inbox suites and QQ intake passed 60 cases in 5.52 s. Component parsing, forward lookup and history plus the three vision identity and forward cases passed 75 in 4.22 s. Both exited 0 with no skips or deselections. Two existing datetime adapter warnings remained. Ruff, Pyright and D312 passed. These cases include backdated clocks, withdrawal after submission, duplicate suppression, images, nested forwards, return values and high-water marks on both ownership paths.

The reviewed Inbox revision is `6bad98242`. The phase comparison below uses the original synthetic snapshot and the unchanged probe.

On `7f5bcdcdb` the probe exited 0 in 2.045 s. Plans were identical. Each row contains 12 calls per revision on the restored snapshot. These are instrumented microseconds, so compare within each case. The caller column includes preparation and the receipt. The reported worker JSON covers component encoding only.

| Message | Hold median | Hold P95 | Preparation median | Outer caller median | Worker component JSON median |
|---|---:|---:|---:|---:|---:|
| Simple | 117.4 → 109.5 | 139.7 → 125.8 | 11.5 → 20.1 | 500.2 → 481.6 | 5.2 → absent |
| Image and forward | 158.2 → 116.5 | 181.4 → 137.4 | 15.2 → 43.5 | 567.0 → 504.6 | 9.7 → absent |
| Quoted | 173.4 → 176.5 | 197.8 → 195.9 | 13.5 → 18.9 | 526.3 → 571.5 | 9.4 → 9.9 |

For non-reply components, the original median conversion took 20.4 µs before encoding. That work now executes on the caller. The quote helper now includes encoding, so its old and new totals have different boundaries. Reply lookup execution remained 4.7 → 4.8 µs and result conversion 35.2 → 35.2 µs. The quoted caller median rose by 45.2 µs. There is no demonstrated improvement for that case. Its extra preparation checks for a reference and the transaction still performs the scoped lookup and serialization. The gain on independent inputs is too small to explain the B peak.

### R156 · Compute disposition

Keep execution in process. The synthetic loops in R153 have no production role. Connection setup is shared across reads and critical sections and cannot be extracted as a pure calculation. Comparing the busiest plausible list path, `emoji_list_96`, held all inputs fixed. Both schedules produced 40 identical response bodies by digest and 40 committed writes. All 40 writes overlapped requests in the first schedule and none in the second. The measured effect on maximum hold was 0.162 ms. This does not explain the baseline breach.

| Schedule | Work ms | Pairs/s | CPU ms | Peak bytes | Sampled pending age ms | Caller P95 ms | Hold P95 / max ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| Concurrent | 285.174 | 140.265 | 171.875 | 121,270,272 | 0.559 | 1.037 | 0.269 / 0.403 |
| Sequential | 210.483 | 190.039 | 218.750 | 129,585,152 | 0.049 | 0.612 | 0.169 / 0.241 |

The compare command completed in 3.477 s including preparation and teardown. No process or serialization cost was introduced. Do not infer a general scheduling benefit from a single ordered pair. Reopen if independent samples identify a repeatable CPU-bound operation spanning the long holds, and removing redundant work there still leaves contention. Only then compare isolation in both orders and require lifecycle tests.

### R157 · Checkpoint disposition

Keep WAL, NORMAL synchronization, busy timeouts and automatic checkpoints. The largest traced hold spanned 825.323–835.188 ms. Its 9.709 ms body and 0.156 ms exit fell in an approximately 31 ms sampling interval with 972,367 bytes read and 24,816 written across the process. The longest traced transaction exit was 1.281 ms at the beginning of the run, within an interval with 583,732 bytes read and 24,720 written. The observed WAL length remained 4,264,232 bytes. No shared readers were leased at the observation points. Short connections are outside that count.

There was no independently observed increase in copied frames during a long exit. No per-file I/O, scheduler ready time or precise writer CPU interval was available for the B outlier. File size cannot establish checkpoint progress. R153 also reproduced long holds in memory. R157 therefore has no basis for a passive scheduling trial. D405's truncation experiment remains rejected. Reopen when progress and storage waits can be attributed to the same long exit and separated from ordinary writes. A slow interval without copying would argue against this hypothesis.

The [recovery tests](../../tests/common/test_sqlite_recovery.py) observed no checkpoint statement during sampling. A separate forced checkpoint with a reader holding a snapshot returned busy and copied fewer frames than were available. The old reader saw ID 1 until release. A new reader saw 1 and 2. A synthetic process exited 73 mid-transaction with its WAL intact. The unchanged main file recovered IDs 1 and 2. A failed foreign key rolled back the whole batch. Reopening after another commit returned exactly 1, 2 and 5, with integrity and foreign keys clean. No tuning changed.

### R158 · Integrated checks

On `7f5bcdcdb549a574dff75e1d17651ca75c133811` the six selections passed 663 cases. The exact node IDs, commands, elapsed times, exits and output digests are in `D:/p3-results-7f5bcdcdb-r16-checks`. The selections use the [short commands](#tests) with the additions below. All six exited 0 with no skips. Only F was deselected from group 2 for its own process receipt. E and F each ran separately once per revision. The candidate total including those two cases is 665.

| Group | Selection | Passed | Pytest s | Process s |
|---|---|---:|---:|---:|
| 1 | SQLite, store base, pool, queue and [recovery](../../tests/common/test_sqlite_recovery.py) | 47 | 3.75 | 4.464 |
| 2 | Windows, smoke, checker and release evaluators | 296 | 23.61 | 24.619 |
| 3 | Inbox, [both writer paths](../../tests/heartbeat/test_inbox_queue.py), QQ intake, sessions and four assembly cases covering approval, drain, failed drain and workbench shutdown | 100 | 9.61 | 10.554 |
| 4 | Core startup migration failure and queue shutdown, Timeline ordering, ledger and concurrent job claims | 47 | 2.30 | 3.456 |
| 5 | [Probe](../../tests/web/test_write_contention.py), request timing, loop watchdog, snapshot publication, lease renewal and ownership, memo post-commit failure, withdrawal, cancellation, Timeline lifecycle and two attention cases | 37 | 6.35 | 7.605 |
| 6 | Vision selection, QQ components, forward lookup and history, private quote and quote distance, plus [native actions](../../tests/channels/test_native_chat_actions.py) for forwarded images, unlabelled stickers and quoted mentions | 136 | 18.73 | 19.621 |

Pytest reported 2 and 24 datetime adapter warnings in groups 3 and 6. The environment also emitted the existing pytest-asyncio fixture-scope warning. No QQ routing, delivery or protocol contract changed. No live services, real accounts, deployment or full-suite checks were used. Ruff format and lint passed for 28 changed Python files. Pyright reported zero findings in 5.536 s. D312 passed in 0.949 s, all 11 dependency contracts passed in 0.424 s, and handbook exports matched in 2.285 s. Every direct exit was 0. All 11 check receipts including the phase comparison matched their digests.

### R158 · Measurement conditions

Both Windows 11 build 26200 runs used disk 1, the same NTFS NVMe volume, high-performance profile, i9-13900HX with 32 logical processors, Python 3.13.18, SQLite 3.53.1 and the repository's `aureus/__init__.py`. Initial free disk was 75,425,492,992 and 74,351,271,936 bytes. Free memory was 35,384 and 35,277 MiB. Host CPU load snapshots were 3% and 8%. No parallel build or other suite ran during A–F. External host scheduling was uncontrolled. The seed was 20261129. See the [workload and scale](#r158--short-performance-acceptance-only) and [report tables](evidence/round16-performance.md).

Measurement and application revisions were `533d58badd7228787205574028bb0d4dcac41b44` and `7f5bcdcdb549a574dff75e1d17651ca75c133811`. The measured scripts, endpoints, intervals, deadlines, distributions and E replay were identical except for the reviewed Web dependency injection that tracks production. The R152 fix affects only evaluation. The historical comparison used the same corrected validation logic as the candidate. Each concurrent sample had 18 endpoints. C immediately reused its own B fixture for 100 requests per list. Seeds, modes, import paths and receipt hashes were independently checked.

### R158 · D77 verdict

**Runtime performance failed.** B shows one over-limit write per revision. The baseline peak was 312.287 ms. The candidate peak was 315.033 ms, 65.033 ms above the unchanged 250 ms threshold. Its full gate was 315.057 ms. On the candidate, foreground sample 46 held the transaction from 4,104.314 to 4,419.347 ms. It reused the connection, waited 0.151 ms in the queue and 0.002 ms at the gate. Its body took 5.369 ms, exit took 309.664 ms and the caller waited 317.102 ms. The same exit phase dominates both peaks. A 0 ms CPU reading and no overlap with a retained peak cannot identify the wait.

The peaks occurred before the first 30 s expression index publication. That periodic job cannot explain these two events. Only the baseline peak overlapped the retained worst Emoji review. A connection open or a long queue wait cannot explain either slow hold. The earlier [R150](round15.md#million-message-results) standalone peak had 301.286 ms in exit. The next useful observation would align the first seconds of a large synthetic fixture with independent thread scheduling, file I/O and checkpoint progress. Preserve the original evidence. Do not extend or repeat this schedule to obtain a pass.

A passed both windows. It served 14,213 → 15,361 requests with 952 → 967 inserts. The Inbox hold maxima fell from 171.738/114.735 to 127.157/110.328 ms. Session persistence used the background queue in both candidate windows. The trigger counts were 2 and 2 and the corresponding HTTP completion counts were 1 and 3. One response crossed the boundary, with four responses and four successful updates overall. The oldest sampled pending age rose from 76.723 to 101.735 ms in A2. Both candidate loop peaks rose to about 17 ms. The window measurements do not establish a uniform latency improvement.

B completed 5,098 → 5,476 requests with 518 → 519 inserts. Inbox hold P95 rose from 11.188 to 12.351 ms while caller P95 changed from 14.610 to 14.549 ms. The peak pending age rose from 248.416 to 262.434 ms, with two observed pending items at peak and none remaining after drain. Two session writes per revision are too few to estimate a stable tail. Their maximum hold fell from 72.278 to 3.294 ms and caller maximum from 77.509 to 4.254 ms. B's highest concurrent non-list P95 fell from 467.972 to 434.258 ms. C finished in 27.145 → 26.931 s. Its worst P95 was 71.588 → 71.654 ms, below the 150 ms limit.

The elapsed delay reached a second caller. The candidate's slowest `memory.language.observe_samples` spent 251.536 of 258.331 ms waiting in the queue, from 4,168.312 to 4,419.849 ms. Its own hold was 6.058 ms. Its queue wait covers the remaining part of the Inbox transaction. In A1 the worst Timeline caller rose from 23.221 to 55.045 ms, including 46.968 ms waiting at the gate. Direct index staging P95 also rose in both A windows with only two and four calls. No persistent backlog remained. Background wait and session response latency must be assessed separately from the writing time. In B the trigger-to-response maximum rose from 228.821 to 290.943 ms even as the slowest flush fell from 77.859 to 4.821 ms. Different requests can trigger each flush.

**Standalone control passed.** D's original hold maximum fell from 218.422 to 127.329 ms. Its request count fell from 5,239 to 5,178 and writes from 473 to 470. The control still opened a connection per write. Its Inbox gate-wait P95 rose from 30.147 to 41.954 ms and hold P95 from 87.981 to 89.490 ms. Caller P95 rose from 117.27 to 123.71 ms. The closed-loop driver waits for each operation, so slower completions reduce its count even at fixed concurrency. Its worst non-list P95 rose from 451.320 to 457.041 ms. Neither the improved maximum nor this small throughput decline identifies a specific change in host scheduling. Concurrent list P95 reached 612.661 ms in B and 656.602 ms in D. Only C has a list threshold.

**Intake improved on the measured path.** E took 266.556 → 162.868 ms for 30 cycles, with 181 committed writes per revision. It changed 30 read-through, 30 heard and 30 session writes from direct to reuse. The one cold Inbox connection and one direct revoke remained. The number of opens fell from 92 to 2. Application P95 fell from 2.204 to 1.041 ms for read-through, 2.230 to 0.841 ms for heard records and 1.808 to 0.711 ms for the 29 normal flushes. The momentary pending count at result readiness stayed at one. The maximum age rose from 2.085 to 2.382 ms with 90 → 180 queue observations. The last revoke drained and no activity remained. The fixed workload verified 90 messages, 60 heard rows, three unread rows and no restored session in each home.

**Correctness and evidence passed for the selected cases.** Baseline and candidate returned 25,750 → 27,215 successful responses and 2,735 → 2,761 successful measured writes across distinct fixtures. There were no non-2xx responses or failed writes. Reopen checked database integrity, foreign keys and exact contiguous unique additions for candidate A, B and D (967, 519 and 319). All original A–F process exits were 0. The independent evaluators returned 0/1/0/0 for A/B/C/D on the candidate. Both F runs retained the breach and incomplete samples, each exiting 1 as required, while the exact-limit child exited 0. E and F passed in 1.66/6.07 s on the baseline and 1.59/5.54 s on the candidate. No cases were skipped. The 13 receipts per revision were checked against their original reports. Summed reported sample durations were 267.559 and 267.186 s including A's final drain, within 390 s. Preparation and direct process times appear separately in the [evidence tables](evidence/round16-performance.md#timing-and-session-activity).

[R142 minute 302](round14.md#r142--request-latency-across-endpoints) recorded a `jargon_list_96` P99 of 1,002.046 ms with a maximum write hold of only 138.512 ms. In the candidate A1, A2 and B the same endpoint had P99 values of 541.880, 568.280 and 378.426 ms. A write-only alert can miss problematic reads. Treat these concurrent list figures as diagnostics. The original 111 failed minutes, 880.606 ms peak and missing day-run exits remain unchanged under D505.

D311 and handbook export checks passed after the documentation update. The nine reviewed Markdown files had 1,016 local references including 350 anchor references, with no broken targets. All 12 evidence tables had consistent column counts. The decision file retained CRLF, the roadmap stayed at 419 lines and the handoff at 26. Git whitespace checks passed. The review commit after `7f5bcdcdb` contains only documentation.

D77 accepts the connection reuse, rollback and lifecycle safeguards and the evidence collection for this engineering increment. The storage owner retains responsibility for all mutations. The existing queue remains the sole Core writer worker. Measurement tools are opt-in. No new tables, network calls, persona changes, release actions, production worker processes or application settings were introduced. The implementation review and the performance verdict are separate. Defer unconditional performance approval and commercial release. The review did not invoke the daily or full suite, dispatch a remote workflow, run the release gate or schedule an endurance test.
