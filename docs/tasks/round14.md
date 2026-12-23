# Phase 3 · Round 14 · Integrated Windows acceptance

Status: In Progress · P1 · R138–R143

Design: [D502](../10-decisions.md), D77, D89, D103–D104, D174, D381–D392, D403–D405. Candidate inputs come from [Rounds 9–13](README.md#phase-3-governance).

## Read First

- [Phase 3 acceptance](../08-roadmap.md#phase-3--memory-and-relationships-final-review), [developer guide](../11-dev-guide.md), [user data](../14-user-data.md) and [QQ regression checks](../../AGENTS.md#qq-regression-checks).
- [Unified checks](../../scripts/check.py), [Windows workflow](../../.github/workflows/quality.yml), [release gate](../../scripts/release_gate.py), [installation checks](../../scripts/check_installed.py), [source delivery](../../scripts/release_source.py), [load generator](../../scripts/bench_web_load.py) and [soak report checker](../../scripts/check_soak.py).

## Goal and Acceptance

Demonstrate what one identified Windows candidate can do under normal use, interrupted operations and sustained load. Record separate conclusions for offline correctness, maintainer observation and distribution readiness.

| ID | Evidence required | Completion condition |
|---|---|---|
| R138 | Candidate identity and prerequisites | Clean isolated checkout, exact commit, locked dependencies, both frontend trees and independent plugin console verified. |
| R139 | Storage and startup | Fresh creation, supported upgrades, recovery, restore, disabled background and failure cases verified on synthetic homes. |
| R140 | Cross-system replays | Every joint scenario below has an observed result and corresponding suite or reproducible steps. |
| R141 | Windows and package | Complete suite, browser coverage, strict report, wheel installation, matching source and license review for the proposed distribution. |
| R142 | Sustained use | Retain trial and full window reports, strict write results, resource trends and load process exit codes. |
| R143 | Decision record | Identify passed, failed, blocked and unobserved items, evidence locations and owner for each remaining decision. |

## Change Summary

Use this document's acceptance section as the index for results. Store only small, sanitized evidence in the task record. Keep large reports, synthetic homes and binaries outside tracked source. Route a reproducible defect back to its owner with the failing candidate and first failing step. Validate the replacement candidate again.

## Interfaces

- For every run record commit, OS, Python and Node versions, dependency locks, command, exit code, selected and skipped counts, duration and evidence location. Capture the workflow run ID and artifact name where applicable.
- Use the real migration, transfer and installed-package entry points against disposable fixtures. Read host status through the worker and host test clients. Only an already isolated candidate host can supply live `--health-url` evidence. Retain the redacted result.
- For each joint case capture trigger, expected observation, actual observation, final persisted state, remaining asynchronous work and owning task. Never include personal payloads, credentials or raw chat logs.

## Configuration

Use unique temporary homes, an injected clock, fake organs, mock HTTP and synthetic loopback OneBot. Exercise both values of `background.enabled`, relevant session permissions, memo capacity and the supported legacy configuration conversions. Record the chosen scale and seed with each benchmark. Keep candidate outputs outside the clean checkout where required by preflight.

## Behavioral Details and Edge Cases

### R138 · Candidate preparation

1. Confirm the intended checkout with `git rev-parse --show-toplevel`, `git rev-parse HEAD` and `git status --porcelain --untracked-files=all`. Record the integrated revisions for R114–R137 and their open decisions.
2. In the isolated Windows copy prepare locked dependencies as described in 11, including all Python extras and both `frontend/aureus-console` and `frontend/maibot-learning`. Use cached offline installations for local checks. Verify `uv pip check`.
3. Supply an absolute `AUREUS_PLUGIN_TEST_CONSOLE` path to an independent build for the same commit. Check files and manifest. Verify the actual browser preconditions and selected tests. Resolve missing prerequisites before interpreting a skipped suite.

### R139–R140 · Joint scenarios

| Case | Trigger | Required observation |
|---|---|---|
| J01 | Create, reopen, upgrade a supported 0023 fixture and a pre-0032 fixture | Current head schema, preserved historical data, indexes and sender metadata. Check D501 migration and `findings.open_loop_id` with foreign keys active. |
| J02 | Interrupt migration, then reopen and retry using the recovery fixture | A supported database boots through the normal recovery path. Check backups, journal handling and repeat execution. |
| J03 | Export during media creation or eviction, then restore and re-export | Every available link resolves to its original bytes. An inconsistent attempt fails before publishing. |
| J04 | Force import against a newer target, then inject a placement failure on a supported one | Refusal protects the future schema. Rollback recovers old files or retains the documented recovery location. Verify the automatic backup independently. |
| J05 | Start with refresh enabled and disabled. Simulate absent, stopped and failed scheduler states | Host reports the approved R114 matrix, with zero unexpected restarts in valid modes. Strict evidence follows Q1 in Round 9. |
| J06 | Edit or delete a memo after another browser or tool writes, lower capacity and reopen | Conflict preserves the newer value and the user's draft. Verify selected retention behavior and notification counts. |
| J07 | Withdraw a source or change permission while adoption is suspended | Discard the obsolete draft, protect a replacement task and preserve the actual error path. |
| J08 | Deliver text and delayed sticker, duplicate a receipt, then switch windows before a callback | Settle effects once, respect D498 budgets and leave the new foreground window intact. Include a failed final part. |
| J09 | Replay QQ private/group quotes, forwarded images and captions, an unresolved sticker, GIF and mixed MPO/PNG backfill | Check decoded payloads, first visual request, original validity, continuing index progress and enabled/disabled vision paths. |
| J10 | Enter Inbox directly, switch conversations with pending reads, expire a media reference and reconnect | No stale scope is displayed. Verify image/JSON decoding, live-round correlation, error recovery and independent Overview entry. |
| J11 | Inspect Planner and Monitor during active and idle turns, then change settings | Match D500 context, active query flags, exposed tools, configuration receipts, navigation and packaged UI. |
| J12 | Close during maintenance transfer or delayed delivery and reopen synthetic data | Confirm one owner per task, terminal receipts, observable failures, released resources and a usable database. |

### R141 · Distribution evidence

- Run `uv run --no-sync python scripts/check.py --all --release` on the isolated candidate. Inspect static results, unfiltered tests, browser and plugin coverage, independent console rebuild, wheel checks, companion source and strict gate. Preserve failures and skipped test reasons. Run the focused synthetic QQ marker for traceability.
- For the manual Windows workflow use the [documented procedure](../11-dev-guide.md) and check its actual HEAD against R138. Save the strict report before artifact expiry. An automatic daily run covers a smaller selection.
- Verify the release wheel and companion source from the same commit, record SHA-256 values and check the installed origin outside the source tree. Use the installed interpreter for `python -I scripts/check_installed.py <environment-directory>` and validate the installed source via `scripts/release_source.py --check`. Check an independent clean installation with the dependencies actually delivered for an offline distribution.
- Verify notices, [project license](../../LICENSE), [third-party inventory](../../THIRD_PARTY.md), access to corresponding source and console assets. Record remaining distribution-specific review by the responsible person.

### R142 · Performance and recovery evidence

- Follow D382 and D388. Run a 120-second trial with 60-second windows, then a fresh 86,400-second run with the same window size. Choose new work and JSONL paths for every attempt. Use the documented workload, record seed and scale, and preserve the original exit code.
- Example full run from an isolated copy with unused paths:

```text
uv run --no-sync python -m scripts.bench_web_load --workdir .bench/phase3-day --duration 86400 --window-seconds 60 --jsonl-report .bench/phase3-day.jsonl
uv run --no-sync python -m scripts.check_soak .bench/phase3-day.jsonl --duration 86400 --window-seconds 60 --strict
```

- Expect two complete trial windows and 1,440 full-run windows. Require contiguous windows, all endpoints, successful requests, zero failed writes and a maximum hold of 250 ms or less for each observed operation. An interrupted report remains incomplete. Retain the failure and start a fresh run after diagnosis.
- Compare operation counts, slowest samples, request timing, event-loop delay, task and heap trends, resident memory when available and simultaneous database, WAL and SHM size. Account for shutdown in the last sample. Review the earlier large-inbox serial and concurrent scenarios at comparable scale. Preserve D405's experimental status for checkpoint scheduling.

## Tests

| Area | Existing evidence sources |
|---|---|
| J01–J05 | `tests/core/test_migrations.py`, `test_migration_backups.py`, `test_import_recovery.py` and `test_export_import.py` under `tests/core/`, host and R114 suites |
| J06–J12 | Round 9 memo tests, Round 10 lifecycle and receipt suites, Round 11 HTTP and console tests, `tests/heartbeat/test_image_reindex.py` and `pytest -m qq_integration` |
| R141 | `tests/test_check_wheel.py`, `tests/test_check_installed.py`, `tests/test_release_source.py`, `tests/test_release_gate.py` and the actual installed candidate |
| R142 | `tests/test_check_soak.py` including missing evidence and boundary values, plus the original trial and full-run reports |

## Substeps

1. R138. Freeze the candidate identity for this run. Confirm the previous rounds' reviews and list any missing inputs.
2. R139. Run J01–J05 before relying on restored fixtures.
3. R140. Run J06–J12 with the same candidate and capture observable effects.
4. R141. Complete Windows and distribution checks. Resolve failures before a long run.
5. R142. Validate the short trial, then run and inspect the full soak. Keep each attempt identifiable.
6. R143. Summarize offline results, outstanding maintainer observations and release approval separately. Update the roadmap and rewrite the handoff when the maintainer closes Phase 3.

## Self-Check

- [ ] Match commit and environment across the acceptance report, workflow, package, companion source and performance evidence.
- [ ] Record J01–J12 individually with the actual result and reproduction path for any failure.
- [ ] Inspect test selection, skips, strict report, installed origin and offline recovery evidence.
- [ ] Record both process exit codes and strict summaries for trial and full duration, including any slow operations.
- [ ] Identify remaining live observations, unresolved design decisions and the maintainer's release disposition.

## Known Pitfalls

A synthetic supervisor cannot establish deployment health. A report can be structurally complete while failing strict write checks. A later run on a different commit cannot fill a missing candidate result. A workflow dispatch targeting a moving branch requires checking the resolved commit.

## Out of Scope

Deployment, launching or restarting the maintainer's application, real QQ or provider traffic, changing CI policy, adopting a checkpoint strategy, beginning Phase 4 or scheduling E1–E7 automatically.

## Open Design Questions

Which isolated deployment, if any, will supply live worker evidence? Which distribution method is being evaluated? Record the maintainer's release decision and the separate [D89 scheduling choice](../08-roadmap.md#finalization--core-validation) for E1–E7.

## Acceptance Review

Pre-candidate reproduction at `501acd38b` returned 199 passes and a J07 failure in the six grouped selections. After `PATCH /api/resources/memory/batch` returned 200 and `changed=1`, the obsolete draft still reached delivery. [R121 follow-up](round10.md#r121--j07-follow-up) records the fix at `c63aeb06c`. Repeat the grouped checks and both original timing probes on the clean candidate.

| Evidence | Status | Record at review |
|---|---|---|
| R138 candidate | Pending | Commit, environment and inputs |
| R139–R140 joint cases | Pending | J01–J12 observations and reruns |
| R141 Windows and package | Pending | Workflow, reports, hashes, installed paths and review |
| R142 sustained operation | Pending | Trial, full run, strict results and resource trends |
| R143 maintainer and release | Pending | Observations, exceptions, owner, release decision and next phase |
