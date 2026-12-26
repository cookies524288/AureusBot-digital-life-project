# Phase 3 · Round 14 · Integrated Windows acceptance

Status: Offline review finished · J06 and R142 failed · Product choices resolved in D506–D511 · Release decision pending · P1 · R138–R143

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

- Expect two complete trial windows and 1,440 full-run windows. Require contiguous windows, all endpoints, successful requests, zero failed writes and a maximum hold of 250 ms or less for each observed operation. Under [D505](../10-decisions.md#d505--limit-phase-3-to-the-current-day-run-2026-12-25), `day2` is the final 24-hour attempt. If interrupted, preserve the incomplete report and review the available evidence. Use short, focused checks for follow-up work.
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

- [x] Match commit and environment across the acceptance report, workflow, package, companion source and performance evidence.
- [x] Record J01–J12 individually with the actual result and reproduction path for any failure.
- [x] Inspect test selection, skips, strict report, installed origin and offline recovery evidence.
- [ ] Record both process exit codes and strict summaries for trial and full duration, including any slow operations. **Failed evidence check.** Both [trial](#r142--windowed-trial) exits and both summaries are verified. The [full-duration receipts](#r142--final-review) contain nulls for both original exits. D505 ends full-day testing here.
- [x] Identify remaining live observations, unresolved design decisions and the maintainer's release disposition.

## Known Pitfalls

A synthetic supervisor cannot establish deployment health. A report can be structurally complete while failing strict write checks. A later run on a different commit cannot fill a missing candidate result. A workflow dispatch targeting a moving branch requires checking the resolved commit.

## Out of Scope

Deployment, launching or restarting the maintainer's application, real QQ or provider traffic, changing CI policy, adopting a checkpoint strategy, beginning Phase 4 or scheduling E1–E7 automatically.

## Open Design Questions

The maintainer settled the product choices in [Round 15](round15.md#goal-and-acceptance). The following options and observations describe the original review.

Which isolated deployment, if any, will supply live worker evidence? Which distribution method is being evaluated? Record the maintainer's release decision and the separate [D89 scheduling choice](../08-roadmap.md#finalization--core-validation) for E1–E7.

## Acceptance Review

Pre-candidate reproduction at `501acd38b` returned 199 passes and a J07 failure in the six grouped selections. After `PATCH /api/resources/memory/batch` returned 200 and `changed=1`, the obsolete draft still reached delivery. [R121 follow-up](round10.md#r121--j07-follow-up) records the fix at `c63aeb06c`. The candidate replay below includes both timing probes.

| Evidence | Status | Record at review |
|---|---|---|
| R138 candidate | Passed | Four clean Windows checkouts prepared and identified below. |
| R139–R140 joint cases | J06 conflict protection failed | The [joint replay](#r139r140--joint-observations) reproduced stale edits and deletes. Q2 governs the fix and Q3 governs retention. |
| R141 Windows and package | Passed offline | [Fourth Windows results](#r141--fourth-windows-results) and matching package. Distribution method and approval remain with the maintainer. |
| R142 sustained operation | Performance and exit evidence failed | The [trial](#r142--windowed-trial) passed. The [first day run](#r142--interrupted-run) stopped after 321 windows. The [final run](#r142--final-review) covered all 1,440 windows with 111 over the write limit and two missing exit codes. The [million-message comparison](#r142--million-message-comparison) missed three limits. |
| R143 maintainer and release | Review recorded | [Acceptance and decisions](#r143--acceptance-and-decisions) identifies outstanding evidence, owners and product choices. Distribution and phase closure await the maintainer. |

### R138 · First Windows candidate

The detached checkout `aur-p3-477bdebaa` reported `477bdebaa3b97154da233d5a77711d893de58206` and an empty `git status --porcelain --untracked-files=all` before dependency preparation and again before the release suite. The proxy push and [manual Windows run](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/51448781976) resolved to that same commit. Input reviews cover Round 9 through `88c0aa2a1`, Round 10 through `adfa13042` plus `c63aeb06c`, Round 11 through `1ca40e7e9`, Round 12 through `bc615a388` with the J07 inventory update, and Round 13 through `640ab6f97`. Q1–Q4 and the QQ support policy remain with the maintainer.

Windows 11 build 26200, CPython 3.13.17, uv 0.13.8, Node 26.13.1, npm 11.20.0 and Chrome 159.0.8154.113. The following SHA-256 values identify the files in the Windows checkout.

| Input | SHA-256 |
|---|---|
| uv.lock | `ecefd0b2187490b381f41587a3d3124a70a1a688838f08f676329a9e74b01a39` |
| Console package-lock.json | `224d4b5b2aac1c55ff4db43cbf4a3a57b33bb335d4faa55c5aac452f68cf4f2f` |
| Workbench package-lock.json | `e274500564fda7a006299173a3af8c8afc4962417edecb501794edde801a740e` |
| Both console manifests | `08912730b449a14a48a219797e8418c41b1604010a51447928008d2a8d371761` |

`uv sync --python 3.13.17 --offline --locked --all-extras` and `uv pip check --offline --python .venv` verified 121 packages. Both frontend directories passed `npm ci --offline --no-audit --no-fund`. Applied the [workflow](../../.github/workflows/quality.yml) console build with an absolute external `AUREUS_PLUGIN_TEST_CONSOLE`. All 518 tests in 93 files passed in 8.47 s. The independent build matched 158 files and the manifest. Browser collection selected 235 of 9,282 tests in 31.55 s, including four plugin snapshot cases. The workflow media probe decoded 23 PDF characters and 3,240 MP3 bytes with pdftotext 25.07.0 and ffmpeg 8.0.1. All commands exited 0.

### R139–R140 · Joint observations

Local evidence directory `p3-results-477bdebaa` contains one log and one process summary per selection. Each summary identifies the commit, UTC start, elapsed time and exit code. The table counts 263 test executions including repeated J07 probes. Each selection exited 0 with zero skips. J06 deliberately asserts the observed stale-write behavior. Conflict protection remains open.

| Selection | Passed / seconds | Trigger, result and owner |
|---|---|---|
| storage · J01, J02, J12 | 10 / 16.58 | Core upgraded 0023 and 0031 to 0032_memos, checked the inbox index and nickname, restored independently and reopened twice. D501 removed legacy to-dos with foreign keys on and retained the ordinary finding reference. Interrupted column creation, index creation, version update and a hot journal exited 73. Recovery kept the rows and two backups per schema interruption or one for the hot journal. Two further boots succeeded. |
| J03 | 4 / 2.68 | R115 verified original media bytes through transfer. A save after snapshot selection stayed consistent, staged bytes stayed excluded and eviction after the copy prevented publication. |
| J04 | 7 / 5.97 | R116 rejected a newer target including a WAL-only revision. Failed placement restored journals or kept displaced files together on rollback failure. The automatic backup restored in a third home. |
| J05 | 20 / 5.12 | R114 returned 503 during initialization, then 200 with ready or disabled and zero restarts. Missing, stopped and failed required schedulers returned 503. The supplied disabled probe still fails the release check under Q1. |
| memo · J06 | 10 / 17.16 | R117–R118. Read in tab A, update in B or through the tool, then PATCH or DELETE from A. The old draft replaced the new value (200) or removed it (204). Two Web mutations produced two console events. Missing and evicted IDs returned 404. At capacity two, disabled or denied reads preserved three rows. The first permitted list, Overview or tool read kept IDs 3 and 2 even after reopening at capacity three. No read event. Q2–Q3 remain open. |
| J07 and J07extra | 26 / 12.78 and 31 / 8.59 | R121. Suspend after the first or last selected-resource read, withdraw through the store or HTTP, then resume. All four timings produced zero sends, zero citations, one interruption and no leftover task. Permission loss discarded the draft, a replacement retained ownership and read errors propagated. The extra selection includes the 27 committed regression cases. |
| receipts · J08, J12 | 9 / 15.45 | R121–R123. Three distinct parts settled once. Only the original eligible window resumed. Reopened and switched windows and both exhausted D498 budgets stopped at one plan. A failed last text retained one receipt. A failed delayed sticker retained both text receipts and allowed a second plan. |
| J09 | 82 / 33.38 | QQ. Decoded private and group quotes, animated GIF and unresolved first visual sticker matched the selected inputs. Forward resolution preserved authors and captions. Disabled vision avoided reads and PNG indexing continued after MPO. |
| inbox and overview · J10 | 2 / 14.67 and 1 / 7.76 | R126–R127. At 390 and 1,200 px switching conversations cancelled old scoped reads. Late 404, expired media, reconnect and retry stayed with the current conversation. Overview recovered after three failures following success. Q4 concerns cold start. |
| J11 | 61 / 60.82 | R124–R128. Fast Monitor skipped live memory. Idle and active screens matched the D500 attempt and actual tool list. Saving session days required restart, restoring cleared the pending value. One reply, no active thought or repeated delivery. |
| J12 · included above | storage and receipts | Heartbeat and QQ. Grace and cancellation each interrupted once. A late reply delivered once. A finish error propagated without recording clean shutdown. Closing during successful or failed delivery produced one terminal result before shutdown. Pools and queue closed, two reopens succeeded. |

Replay from the candidate with its own interpreter. The external probe set `aur-r140-nav-501acd38b/probes/run.py` takes one of `storage`, `memo`, `receipts` or `inbox`. The external fixture directory `aur-p3-r14-memos-501acd38b` contains the six pytest argument files and timing probes. Both directory names identify the original reproductions. Each invocation imports the candidate checkout. The additional Overview selection is `tests/web/test_live_round_browser.py::test_overview_live_round_failure_threshold_and_recovery`.

```text
.venv/Scripts/python.exe -X utf8 -B <probes>/run.py <group>
uv run --no-sync --offline python -B -X utf8 -m pytest -p no:cacheprovider -q -rs --tb=short @<fixtures>/<case>.txt
uv run --no-sync --offline python -B -X utf8 -m pytest -p no:cacheprovider -q -rs --tb=short tests/heartbeat/test_draft_resource_changes.py <fixtures>/test_j07_last_read.py <fixtures>/test_j07_http.py
```

### R141 · Installed package and source

`package.log` and `package.json` record the two local installs (88.77 s total, exit 0). Ran `uv run --offline --no-sync python scripts/release_source.py --wheel <new-directory>` and the workflow's locked default-only install. Repeated in an empty environment with `uv pip install --offline --no-cache --no-index --find-links <wheelhouse> --constraint <defaults> <wheel>`. Both passed dependency checks for 91 packages. From outside the checkout each interpreter ran `python -I -X utf8 scripts/check_installed.py <environment-directory>` using the absolute script path. Origins were under `package/{runtime,isolated}/Lib/site-packages/aureus`. Both passed fresh creation, 0023 upgrade, reopen and restore. Test clients fetched the homepage, notices and all 51 JS assets byte-for-byte. Both copies of `/console/source.zip` passed `scripts/release_source.py --check` against the same 1,281 Git files.

| Artifact | SHA-256 |
|---|---|
| aureus-0.0.1-py3-none-any.whl | `8af4cc671c1e9c387d75c78ea4e27041bd08b05235437df178b8984270238087` |
| Console source | `3fabf72e53a8b875c173b72b86bda340456e74ad5ffbaee99f67984106100a88` |
| Console notices | `d76a3b6aecd0bbfa29455100f44b8122903412b39150d4ba141886d8808ea167` |

Reviewed the AGPL-3.0 license, [ported components and notices](../../THIRD_PARTY.md) and the console notice check. The local default wheelhouse matched 90 locked names and versions, 89 locked wheel hashes and 104 default notice contents. All 54 payload files of the local jieba wheel matched the locked source. The scan found 46 native files. The all-extras inventory reported 106 runtime dependencies and 155 notice files. The maintainer must select the delivery set and review embedded components, upstream notices for jieba and tokenizers, optional Streamlit notices where applicable, and source access for that set.

### R141 · First Windows attempt

At `477bdebaa`, `uv run --no-sync python scripts/check.py --all --release` reached the unfiltered suite after the documentation, export, formatting, Pyright and 11 import checks passed. The first three failures reproduced in 3.52 s (3 failed, zero skipped, exit 1) with `uv run --no-sync --offline python -B -X utf8 -m pytest -p no:cacheprovider -q -rs --tb=short tests/cli/test_supervisor_process.py tests/cli/test_watchdog_process.py`. The [desktop fixture](../../tests/cli/desktop_window_fixture.cs) still accepted only the no-argument call after `002a45bba` introduced an optional `nativeCaption` argument in [DesktopWindow](../../scripts/DesktopWindow.cs). The [supervisor](../../scripts/LauncherWindow.cs) supplies `true` during crash waiting and retry. Compilation stopped with CS1501 before the synthetic launch, recovery and 180-second watchdog cases could execute. Keep `process14.log` with the original result.

The separate `-m qq_integration` replay passed 333, skipped zero and deselected 8,949 with 446 warnings in 415.62 s (`qq14.log`, exit 0). In `aur-p3-r141-desktop-477bdebaa` the fixture now accepts `ShowStatus(bool nativeCaption = false)`. Its navigation recording and all process assertions are intact. The same three cases passed in 225.09 s, including the original 180-second restart and shutdown deadlines. Thirteen related desktop cases passed in 10.54 s. Neither selection skipped any test. Repeat integrated acceptance at the replacement commit.

### R138–R141 · Replacement candidate

The detached Windows checkout `aur-p3-3c5d99129` and [manual workflow 51452958936](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/51452958936) resolved to `3c5d991296b89fe9cf6097ec946353750ca7b4f5`. The parent is the first Windows candidate. Only the desktop fixture signature and this task record changed. The checkout was clean before preparation and before the unfiltered suite. Evidence under `p3-results-3c5d99129` uses the same file names, commands, environment and external fixtures as the first attempt.

The three lock digests and both manifest digests matched the R138 table. Repeated the locked offline installation, both npm installations, 121-package compatibility check, 23-character PDF and 3,240-byte audio checks. The independent build passed 518 tests in 93 files in 9.84 s and matched all 158 assets and the manifest. Collection took 33.05 s for all 9,282 tests. The browser marker selected 235 in 24.28 s including all four plugin snapshot cases. All commands exited 0.

All 263 joint executions repeated the observations in the R139–R140 table with zero skips and exit 0. J06 again observed successful stale edits and deletes and permanent pruning on the first permitted read. The maintainer owns Q2 and Q3.

| Selection | Passed / seconds | Selection | Passed / seconds |
|---|---:|---|---:|
| storage | 10 / 19.52 | J03 | 4 / 6.15 |
| J04 | 7 / 11.38 | J05 | 20 / 10.60 |
| memo | 10 / 19.09 | J07 | 26 / 14.79 |
| J07extra | 31 / 12.88 | receipts | 9 / 18.08 |
| J09 | 82 / 43.38 | inbox | 2 / 15.01 |
| overview | 1 / 8.47 | J11 | 61 / 70.40 |

Repeated both 91-package installs in 102.64 s (exit 0). Both installed origins were under the corresponding environment's `Lib/site-packages/aureus`. Creation, upgrade from 0023, reopening, restoration, homepage, notices, 51 JS assets and both 1,281-file source downloads passed. The same dependency, notice and distribution review applies. The console notice digest matched the first candidate.

| Artifact | SHA-256 |
|---|---|
| aureus-0.0.1-py3-none-any.whl | `56745e8700f7caa596606de0ec60aecf1fc94a08af77c56a27bc325c7f9288d8` |
| Console source | `1ab3da03d168ed250b3f8625a20ed8c0517d0208648a49717894c26919863f15` |

### R141 · QQ process failure

At `3c5d99129`, `-m qq_integration` selected 333. The first replay returned 332 passes, one failure, zero skips, 8,949 deselections and 446 warnings in 507.91 s (exit 1, `qq14.log`). [Deployment scope replay](../../tests/channels/test_qq_persistent_scope.py) stopped in the first CLI exchange while waiting for the reply. The worker exited with a `TypeError` before the tray stage. During cognitive-state publication the focus projection asked the QQ route filter for the account owner. `AccountOwnership.find` obtained a person ID, then `_load` indexed an absent row. On the retained synthetic home `PRAGMA quick_check` returned `ok`, foreign-key violations and orphan account references were zero and the expected QQ owner and contact were present. A single replay of `test_deployment_scope_cli_then_windows_launcher` passed in 23.44 s (exit 0, `qqsingle.log`).

On CPython 3.13.17 with SQLite 3.50.4 three threads each performed 2,000 lookups against fixed synthetic accounts. `probe-current.log` records 4,184 correct results, 520 missing results, 53 wrong identities and 254 exceptions at the original line among other errors. A single JOIN still returned 168 wrong identities. Both controls, separate connections and disabled statement caching, returned 6,000 correct results each. Mixing `get` and `find` reproduced the same exception 282 times and returned 33 wrong identities. A controlled interleaving paused the first cursor after binding the platform. The second lookup used the same account string on another platform. The QQ lookup could then return the Web owner.

[PeopleDirectory](../../aureus/people/directory.py) now requests `shared_reader=True` for its persistent read-only connection. The [SQLite factory](../../aureus/common/sqlite.py) disables prepared statement caching on that connection so concurrent cursors bind independently. [Regression cases](../../tests/people/test_people_directory.py) verify platform identity, transaction visibility, rollback and propagation of errors on a closed connection. The original probes in `aur-p3-r141-people-3c5d99129/.bench/r141` each returned 6,000 correct results. The isolated selection passed 194 including the original QQ deployment test, zero skips, 11 warnings in 165.90 s (exit 0, `focused.log`). The integrated directory suite passed 33 in 7.39 s. Repeat QQ and full Windows checks at the next candidate.

### R141 · First complete local result

At `477bdebaa` the full process took 4,224.43 s and exited 1 (`p3-results-477bdebaa/r141.json` and `r141.log`). The 9,282 cases in `.release-gate/pytest-ly17a_ky/junit.xml` matched collection order. Pytest reported 9,269 passed, ten failed, three skipped and 1,618 warnings in 3,902.75 s. Windows denied two synthetic symlinks for CLI skills and plugin assets. One permission-bit check requires Unix. The three desktop failures are above. Of 235 browser cases, 228 passed including all four plugin snapshots. The failures were the 390 px transfer entry, Monitor retry, mixed-source timeline, settings at 375 and 1,280 px, workbench image switching and workbench layout. The transfer pair later passed alone in 23.31 s.

The independent rebuild passed 518 and verified 158 files. Wheel and companion source verification passed. Strict report `.release-gate/release-gate.json` (SHA-256 `9ea2d974bbd1c64ab15b098f26aaa91c3a52239f69f7f22455104bd18ec6c12a`) recorded a clean commit, successful empty migration, browser baseline and zero HTTP failures. Worker health was unobserved. The slowest of 344 `inbox.add` writes committed in a 407.31 ms hold, including 357.83 ms at transaction exit and 15.63 ms of writer CPU. Serial `expression_list_96` P95 was 173.74 ms. Limits were 250 and 150 ms respectively. The two local suites overlapped. Retain the failure and isolate subsequent performance measurements.

### R141 · Timeline compatibility

The response schema in [Round 11](round11.md#r128--response-families) listed only the `all` field. FastAPI discarded additional source keys returned by the reader. A focused API assertion reproduced the loss. [TimelinePage.summary](../../aureus/web/timeline_contracts.py) and the regenerated OpenAPI and TypeScript describe a string map. The [live reader](../../aureus/heartbeat/focus_runtime.py) still emits `all` or an empty map. The [browser checks](../../tests/web/test_console_timeline_all_summary.py) now wait for the page's own card and verify the source headings and contents, including empty strings. A separate fetch could previously finish before that card rendered. With the page request delayed by 180 ms all three cases failed before repair and passed afterwards. The isolated selection passed 75 in 48.76 s. On top of `0c0ee518d`, `tests/web/test_timeline_api.py tests/web/test_console_timeline_all_summary.py tests/test_openapi_export.py` passed 72 in 52.44 s (exit 0, zero skips). Both exporters, structure and document checks passed.

### R141 · First hosted result and browser follow-up

Windows workflow `51448781976`, job `158984668252`, resolved to `477bdebaa`. The full check exited 1 with 9,272 passed, eight failed, two skipped and 1,618 warnings in 4,482.98 s. The failures included three desktop cases, Monitor, mixed-source timeline, the CLI restart notice, the 390 px key page and the 1,600 px Overview layout. The key page spent 1,385.1 ms serving the document out of 1,812.6 ms to the first view. Overview reported missing grid coordinates for `ov-energy`. The artifact `release-gate-477bdebaa3b97154da233d5a77711d893de58206` is saved in `p3-results-477bdebaa/github` (report SHA-256 `efce587efff2acae8e6d71342d63d987b362c481b91da1e8f80202ad86b5a28f`). Its strict checks passed with zero HTTP failures, concurrent and serial peak P95 of 223.90 and 25.80 ms, maximum hold 101.20 ms, browser baseline and migration passed. Worker health was unobserved.

The [Monitor test](../../tests/web/test_console_monitor_candidate.py) queried the old to-do heading after D501. Checking `备忘录` preserved the retry count, persona and revocation assertions. Isolated replay passed once in 265.70 s, exit 0. The [workbench harness](../../tests/web/test_workbench_consistency.py) now waits for Vite to transform the synthetic module and complete dependency preparation before publishing the server address. A failed transform reports the Node exit code and diagnostic. Cold module loading took 4.33 and 4.61 s inside the five-second assertion window. Delaying the production entry scan by 5.4 s reproduced both original timeouts in 28.54 s. With the repair both passed in 31.02 s at the same delay. All five workbench cases passed in 49.78 s without delay. The original JUnit lacks resource timings. See `aur-p3-r141-workbench-3c5d99129/.bench/r141` for the trace and failure probe.

The [source console fixture](../../tests/web/test_console_model_editor_appearance.py) let a browser start during compilation and released its port before Vite could bind it. A 5.2 s delay reproduced the transfer timeout. Vite now binds its own port in the browser test range and prepares the entry and dependencies before reporting its address. Under the same delay, both widths performed the initial read and the manual refresh. Two concurrent fixtures with the first port occupied reached their respective synthetic APIs. Exhausting the range failed explicitly. All 16 related cases passed in 73.88 s (exit 0, `aur-p3-r141-timeline-3c5d99129/.bench/r141/source-final.log`). In the fixture the raw HTML also retained a launcher marker placeholder. Supplying the pattern alone still reproduced the timeout.

### R141 · Second hosted result

At `3c5d99129` the installed wheel and recovery step passed. Windows job `158998767050` in workflow `51452958936` failed the full check with 9,276 passed, four failed, two skipped and 1,618 warnings in 4,409.47 s. The summary omits individual skip reasons. Monitor and timeline reproduced the failures addressed above. At 375 px the graph first view took 1,438.9 ms. At 390 px the People first view took 1,330.2 ms, with the document requested at 2.8 ms and the first byte at 1,135.4 ms. Its single overview read took 20.7 ms. Desktop, CLI restart, key page and Overview layout passed on this attempt.

The downloaded `release-gate-3c5d991296b89fe9cf6097ec946353750ca7b4f5` report in `p3-results-3c5d99129/github` has SHA-256 `0378f83d2937fd7d6c27cf97489664dae95ec67629eb688fcdd43d11f6ee975f`. The clean commit matched. Strict checks passed including migration and browser baseline. Concurrent and serial peak P95 were 241.34 and 25.50 ms. Maximum write hold was 61.39 ms for `inbox.add`. Both modes recorded zero HTTP failures. Worker health remained unobserved.

### R141 · Second local result

At `3c5d99129` the check exited 1 in 5,221.42 s (`p3-results-3c5d99129/r141.json`). Pytest reported 9,273 passed, six failed, three skipped and 1,618 warnings in 4,947.51 s. All 9,282 JUnit entries in `.release-gate/pytest-i03j9_1q/junit.xml` matched collection order. The same three platform constraints applied. All three desktop and four plugin snapshot cases passed. Of 235 browser cases, 229 passed. Expression clusters at 1,440 px timed out on the empty source page, Monitor and timeline repeated the first failures, People at 1,280 px dark reached the title at 330.9 ms and the first card at 1,189.2 ms, Prompts at 1,280 px took 320.9 ms to open with 323 ms cached P95, and Settings at 1,280 px took 1,499 ms to appear and 2,124.9 ms to become interactive. The independent build passed 518 and verified 158 assets. The 822-file wheel and companion source passed.

The local strict report (SHA-256 `78e7675fb13b1375651873322def7f77c268e0f643786f968b96849ff162ca5e`) matched the clean commit. Browser baseline and migration passed. Worker health was unobserved. The three modes returned 5,278, 6,034 and 1,200 successful HTTP responses with zero non-2xx. Peak P95 was 516.50 ms concurrent and 27.57 ms serial. The single failing gate was a 10,027.44 ms `inbox.add` hold. The write committed, with 9,994.41 ms in connection setup, 19.43 ms in the body, 0.65 ms in transaction exit and zero measured writer CPU milliseconds. Every concurrent endpoint had a maximum between 10,025 and 10,347 ms. The estimated hold interval was 23:55:37.124–23:55:47.151 UTC on 2026-12-23. Windows recorded `stornvme` event 129 on the test volume's port at 23:55:46.689 UTC. This correlation leaves the strict failure in force. Recheck on an isolated candidate.

### R141 · Settings entry

[Global settings](../../frontend/aureus-console/src/routes/config/settings.tsx) now supplies the existing route marker when usable configuration is present and the model query has succeeded. Marking configuration alone could reveal controls before timezone, appearance and model reads started. The guarded version retains the controller's blocking queries, 450 ms deadline, animation and cleanup. The [rendering test](../../frontend/aureus-console/src/routes/inbox/qq-settings/config-data.test.tsx) covers missing data, the model handoff, the ready search and details, the embedded QQ editor and revoked configuration.

Three alternating isolated pairs ran the original search, save and reload test at 375 and 1,280 px. The control passed five of six, with 1,541.4 ms to interaction on the third mobile run. The new bundle passed all six with the original 1,000 ms paint, 1,500 ms interaction and 300 ms cached P95 limits. Worst paint, interaction and cached P95 were 774.9, 1,251.6 and 34.6 ms. Each visit read configuration once. See `aur-p3-r141-monitor-3c5d99129/.bench/r141/pair-{base,candidate}-{1,2,3}.log`. The earlier overlapping trials retain their original failures.

The integrated `scripts/build_console.py` run and separate `--check` each passed 519 tests in 93 files and verified 158 assets. Both the measured bundle and the integrated manifest had SHA-256 `bb86ae331f66796a322e7917feeeeac9478729242bb35db6343e97baba5c176f`.

A diagnostic replay created and closed eight synthetic apps before each of four cold browser cases (Keys, People, Graph and Prompts). With normal garbage collection, all four passed in 27.75 s. Collecting again before each browser launch also passed four in 27.54 s. The longest observed collection during navigation was 3.92 ms with the default policy. The experiment did not reproduce the hosted document stalls. See `gc1-{normal,before}.{log,jsonl}` in the same directory.

### R141 · Overview layout and clusters

The first [layout check](../../tests/web/test_console_layout.py) observed the existing board's masonry mode before the next frame positioned the energy and impulse cards from the snapshot. Delaying that layout by 180 ms reproduced the hosted `ov-energy` failure. The check now waits for the impulse card's column and then checks all coordinates, spacing and overlap within the original timeout. The delayed case passed. Suppressing the energy column still produced the original failure. The six layout and two expression cluster cases passed in 41.42 s (exit 0, `aur-p3-r141-timeline-3c5d99129/.bench/r141/layout-clusters.log`). Both cluster widths used the revised source fixture.

### R141 · Worker readiness and immediate EOF

The [worker](../../aureus/cli/worker.py) used to report ready one event-loop turn after launching the [heartbeat](../../aureus/heartbeat/heartbeat_lifecycle.py). Recovery could still be waiting for contact history. Terminal attachment reads downtime once. Pausing restoration after a recorded shutdown and advancing the manual clock nine minutes reproduced HTTP 200, an available terminal address and zero wake lines on immediate EOF. Recovery errors and cancellation left the ready flag set.

The worker now publishes readiness through `Heartbeat.run(on_started=...)` after restoration, before the first beat, and clears it on every task exit. A stop during recovery suppresses publication. The launch flag still classifies runtime errors. The same probe observed 503 while paused and one nine-minute wake line plus one help line after recovery. Both versions sent a single quit command and recorded two orderly stops. Replay `.bench/r141/cli_eof.py` with and without `--baseline` in `aur-p3-r141-people-3c5d99129`. The isolated `cli.xml` recorded 40 passes in 45.69 s with zero skips, including [six new cases](../../tests/cli/test_worker_errors.py), CLI restarts, host health and shutdown.

The integrated selection `tests/cli/test_worker_errors.py tests/cli/test_chat_command.py::test_restart_says_how_long_it_was_down tests/host/test_health.py` passed 27 with zero skips in 114.59 s, exit 0. Type, lint, formatting, structure, handbook export and documentation checks passed.

### R141 · Settings with cached models

At `2171d3643` a preloaded model result could trigger the fast reveal before the time zone and theme pack controls registered their reads. With 90 ms of injected delay, the original view finished its reads at 1,219 ms and revealed at 1,233 ms. The first repair revealed at 1,157 ms and completed the reads at 1,263 ms. The revised [view](../../frontend/aureus-console/src/routes/config/settings.tsx) requires successful results for all four queries before setting the marker. When child reads finish last, the existing two-frame path remains available. The [regression](../../frontend/aureus-console/src/routes/inbox/qq-settings/config-data.test.tsx) also covers a missing time zone result after a successful render and revoked configuration access.

The revised view finished the delayed reads at 1,183 ms and revealed at 1,196 ms. With a 650 ms delay, the 450 ms timer started at 678 ms, fired at 1,130 ms and revealed the view at 1,135 ms. The controls finished at 1,430 ms. See `aur-p3-r141-monitor-3c5d99129/.bench/r141/mix{1,2}.log`. Three further runs at both widths passed all six cold entries with one configuration read per entry, maximum paint 773.2 ms, interaction 1,346.3 ms and cached P95 33.9 ms (`complete{1,2,3}.log`, one anyio rewrite warning per process). The main build and independent `--check` each passed 519 tests in 93 files and verified 158 assets. The measured and integrated manifests both have SHA-256 `55736265415c485e904a918f786fb7c02ce23bfc95f233a599f18d233100a841`.

### R138–R140 · Integrated candidate

The detached clean checkout `D:/aur-p3-a2eb4ba13`, remote `main` and [manual Windows job 159066810458](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/51473049463/job/159066810458) resolved to `a2eb4ba13400e1587780f3a98807fb591df6fe40`. The previous ten-second hold coincided with a storage reset on disk 0. This run uses NTFS on disk 1 for the checkout, release gate and `D:/p3-results-a2eb4ba13`. The synthetic media tools, fixed bundle source and joint probes are the same as in the two earlier attempts.

The R138 commands verified the same three lock digests, CPython 3.13.17, uv 0.13.8, Node 26.13.1 and npm 11.20.0. All 121 packages were compatible. Both offline npm installations and both media probes passed. The independent build passed 519 tests in 93 files in 15.91 s and matched 158 assets and the manifest from the cached-model correction. Collection found 9,290 cases in 52.37 s. The browser marker selected 235 in 52.32 s including all four plugin snapshot cases. The QQ marker selected 333 in 52.33 s. All commands exited 0.

All 12 joint selections confirmed the observations in the R139–R140 table with 263 executions, zero skips and exit 0. Each log has a matching process summary in the evidence directory. J06 again observed successful stale edits, stale deletes and irreversible pruning on first permitted read. Q2 and Q3 remain open.

| Selection | Passed / seconds | Selection | Passed / seconds |
|---|---:|---|---:|
| storage | 10 / 33.58 | J03 | 4 / 4.07 |
| J04 | 7 / 11.98 | J05 | 20 / 8.39 |
| memo | 10 / 31.74 | J07 | 26 / 31.40 |
| J07extra | 31 / 28.80 | receipts | 9 / 34.04 |
| J09 | 82 / 65.28 | inbox | 2 / 20.84 |
| overview | 1 / 12.45 | J11 | 61 / 92.07 |

### R141 · Integrated package

Both installed environments passed in 120.10 s (exit 0, `package.log` and `package.json`). The locked default and empty-cache offline installations each checked 91 packages. Both isolated interpreters resolved Aureus under their own `Lib/site-packages` and passed fresh creation, 0023 upgrade, reopen, restore, homepage, notices and 51 JavaScript checks. Both console downloads matched 1,281 source files at `a2eb4ba13`. The distribution review above still applies. The hosted installation step also passed.

| Artifact | SHA-256 |
|---|---|
| aureus-0.0.1-py3-none-any.whl | `12c4b08b98de195018d5f7bcc50305af37199930af2aa1ca2107f78afe77c245` |
| Console source | `4c2ac5605f5a6cc1e10ea0bf1ac7c7202296a69c48b2e9da79227f5c5859ba6a` |
| Console notices | `d76a3b6aecd0bbfa29455100f44b8122903412b39150d4ba141886d8808ea167` |

### R141 · Integrated QQ replay

At `a2eb4ba13`, `uv run --no-sync --offline python -B -X utf8 -m pytest -p no:cacheprovider -q -rs --tb=short -m qq_integration` passed 333 including `test_deployment_scope_cli_then_windows_launcher`. Pytest recorded zero skips, 8,957 deselections and 446 warnings in 496.55 s. The process exited 0 in 498.84 s (`qq14.log` and `qq14.json`). The detached checkout was clean before the unfiltered local run. Both installations and the QQ selection had exited before it started.

### R141 · Third hosted result

[Windows job 159066810458](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/51473049463/job/159066810458) failed the complete check at `a2eb4ba13`. Pytest reported 9,286 passed, two failed, two skipped and 1,618 warnings in 3,415.86 s. The [Overview layout](../../tests/web/test_console_layout.py) at 1,600 px measured 23.203125 px between cards in column 1 against a 20 px gap and 3 px tolerance. The [Inbox switch](../../tests/web/test_live_round_browser.py) at 390 px still showed the group after the Space key sequence. The assertion required the private tool record and cancellation of the prior signal.

The downloaded `release-gate-a2eb4ba13400e1587780f3a98807fb591df6fe40` artifact reported the correct clean revision. SHA-256 of `p3-results-a2eb4ba13/github/release-gate.json` is `f70b69ace3508e8b838d8d471416fd2c52f983b27da760c4905576d2e727e1a8`. The strict check passed with zero non-2xx responses. Peak concurrent and serial P95 were 160.65 ms and 16.53 ms. The maximum hold was 51.07 ms for `inbox.add`. Migration and the browser benchmark passed. Deployed worker health was unobserved.

### R141 · Third local result

At `a2eb4ba13` the unfiltered `--all --release` process exited 0 in 4,510.03 s. Pytest reported 9,287 passed, three skipped and 1,618 warnings in 4,242.59 s. All 9,290 cases matched the collection order in `.release-gate/pytest-y7sqf_lo/junit.xml`. All 235 browser checks passed, including the four plugin snapshots and both cases that failed on the hosted runner. Windows denied synthetic symlink creation in the skill and plugin tests. The third skip requires Unix permission bits. The independent rebuild verified 158 assets. Wheel checks covered 822 files before source inclusion and 823 after. The wheel and 1,281-file source digests matched both installations above.

The clean checkout's `.release-gate/release-gate.json` (SHA-256 `ef259b90ce626f377f9da39785a2c7515d0a8782456c6b61f1a95ff088871b60`) passed. The concurrent, background-writers-off and serial runs completed 4,913, 4,616 and 1,200 requests respectively with zero HTTP or write failures. Peak concurrent and serial P95 were 550.31 ms and 28.74 ms. The longest hold was 151.32 ms for `inbox.add`. Browser maximum refresh was 252.90 ms, tab P95 34.21 ms and click P95 59.86 ms. The fresh migration reached `0032_memos`. Deployed worker health was unobserved.

### R141 · Inbox keyboard transition

The [390 px test](../../tests/web/test_live_round_browser.py) could activate Back during route entry. Even on an interactive page it could focus the private conversation before [the next frame restored focus](../../frontend/aureus-console/src/routes/inbox/InboxCatalog.tsx) to the selected group. With a frame boundary between focus and Space, the private button gained focus at 1,695 ms and the group regained it at 1,700.3 ms. Both key events and the click reached the group. The hosted cancellation assertion timed out locally with the same group still displayed.

Wait for the interactive Inbox before Back, then for focus on the selected conversation before moving to the private button. With identical probe timing the group regained focus at 1,550.7 ms. Space reached the private button, the group signal aborted at 1,632.5 ms and the private request began at 1,636.7 ms. The original cancellation, stale result, reconnect and withdrawal assertions passed. The control took 10.09 s and the uninstrumented file passed all three cases in 23.60 s. See `aur-p3-inbox-a2eb4ba13/.bench/r141/{ready-before,ready-after,suite-after}.log` in the temporary workspace.

### R141 · Overview timeline reflow

The [wide layout check](../../tests/web/test_console_layout.py) sampled the second set of gaps after appending a card. Delaying the synthetic timeline by 750 ms from entry and sampling when the empty result rendered reproduced both hosted stack frames (`61:15` and `81:23`). The recent activity card shrank from 119.1875 to 115.796875 px. Its row span was still 119 until the next [layout pass](../../frontend/aureus-console/src/routes/overview-layout.tsx), giving a 23.203125 px gap. The original test failed in 11.35 s.

The initial placement check now also requires the successful timeline refresh control and the activity card's row span to match its current height. With the same delay, the span updated to 116 before insertion, the gap measured 20.203125 px and the test passed in 8.69 s. A permanent 4 px offset failed the original 3 px tolerance at 24.203125 px. All six uninstrumented layout cases passed in 30.43 s. See `aur-p3-layout-a2eb4ba13/.bench/r141/append-{baseline,fixed,shift}.log` and `layout-suite.xml` in the temporary workspace.

### R138–R140 · Fourth candidate

The detached checkout `D:/aur-p3-dec5aadb1`, remote `main` and [Windows job 159121741751](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/51489554332/job/159121741751) resolved to `dec5aadb1b3598c689f9b7803bb48fc8ef09fb24`. The workflow list confirmed a single dispatch after a connection interruption. The changes since `a2eb4ba13` cover the two browser tests and their documentation. The clean disk 1 checkout uses `D:/p3-results-dec5aadb1` for external evidence.

Windows build 26200, CPython 3.13.17, SQLite 3.50.4, uv 0.13.8, Node 26.13.1 and npm 11.20.0. The R138 commands verified the same three locks, source origin and 121 compatible Python packages. Both npm installations and synthetic media probes passed. The independent console passed 519 tests in 93 files in 13.08 s and matched all 158 files and the third manifest. Collection took 46.48 s for 9,290 cases, 46.46 s for 235 browser cases including the four plugin snapshots, and 46.45 s for 333 QQ cases. All commands exited 0.

The J01–J12 selections repeated the observations in the joint table. All 263 executions passed with zero skips. Each process summary identifies the candidate and exit 0. J06 reproduced stale PATCH and DELETE after a second tab or tool wrote, and permanent pruning on first authorized read. Q2 and Q3 await the maintainer.

| Selection | Passed / seconds | Selection | Passed / seconds |
|---|---:|---|---:|
| storage | 10 / 27.41 | J03 | 4 / 12.23 |
| J04 | 7 / 10.01 | J05 | 20 / 109.78 |
| memo | 10 / 26.75 | J07 | 26 / 24.36 |
| J07extra | 31 / 22.09 | receipts | 9 / 27.50 |
| J09 | 82 / 52.61 | inbox | 2 / 18.38 |
| overview | 1 / 10.58 | J11 | 61 / 89.90 |

### R141 · Fourth package

The two R141 installations passed in 98.98 s (exit 0, `package.json`). Both checked 91 packages and loaded Aureus from their own installed directory. Fresh creation, 0023 upgrade, reopen, restore, the homepage, notices and all 51 JS assets passed twice. Both downloads matched 1,281 source files at `dec5aadb1`. The hosted installation passed. The [distribution-specific review](#r141--installed-package-and-source) remains with the maintainer.

| Artifact | SHA-256 |
|---|---|
| aureus-0.0.1-py3-none-any.whl | `5617a15bd48bd1b5b3f57db61f2b8171ff15e8ff2a48aaa049649619638b3bac` |
| Console source | `754bb5458d982e7e6bfbcfced2b80f3b18dad1601e6a088e9b2fbecfc4e816d1` |
| Console notices | `d76a3b6aecd0bbfa29455100f44b8122903412b39150d4ba141886d8808ea167` |

### R141 · Fourth QQ replay

The same `-m qq_integration` command at `dec5aadb1` passed all 333 cases with zero skips, 8,957 deselections and 446 warnings in 452.11 s. The process exited 0 in 454.18 s (`qq14.log` and `qq14.json`). The checkout was clean after both installations and the QQ replay. The local `--all --release` check started after these processes exited.

### R141 · Fourth Windows results

Both unfiltered `uv run --no-sync python scripts/check.py --all --release` checks passed on clean `dec5aadb1b3598c689f9b7803bb48fc8ef09fb24`. Both used Python 3.13.17, Node 26.13.1 and npm 11.20.0. All 11 import contracts held. Each rebuilt 158 console assets and verified the wheel and 1,281-file source against the [fourth package](#r141--fourth-package) digests. Both migrated a fresh database to `0032_memos` and passed the browser benchmark. Deployed worker health was unobserved.

| Evidence | Windows 11 build 26200 | [Windows Server 2025 build 26100](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/51489554332/job/159121741751) |
|---|---:|---:|
| Complete check | Exit 0 in 4,157.06 s | Success, 02:16:05–03:25:19 UTC on 2026-12-24 |
| Pytest passed / skipped / warnings / seconds | 9,287 / 3 / 1,618 / 3,910.63 | 9,288 / 2 / 1,618 / 3,915.15 |
| Concurrent / writers off / serial requests | 5,049 / 4,964 / 1,200 | 13,586 / 13,712 / 1,200 |
| HTTP failures / failed writes | 0 / 0 | 0 / 0 |
| Highest concurrent / serial P95 (ms) | 532.33 / 26.89 | 190.97 / 19.63 |
| Longest hold (ms) | 113.02 (`inbox.add`) | 42.00 (`memory.emoji.review_catalog`) |
| Refresh max / tab P95 / click P95 (ms) | 258.60 / 42.00 / 59.57 | 88.10 / 66.43 / 32.98 |

Local `.release-gate/pytest-1dnrm3xm/junit.xml` matched all 9,290 collected cases in order. All 235 browser cases passed, including the four plugin snapshots. Two synthetic symlink checks required unavailable Windows privileges and one check required Unix mode bits. The two hosted skip positions in the 9,290 progress markers map to the Unix permission check and fixed-source bundle interop. The latter requires `AUREUS_FIXED_BUNDLE_SOURCE` and passed locally against the pinned source. The hosted workflow supplies no such path.

Local `.release-gate/release-gate.json` SHA-256 `5d25778c06506f47b6844970c252eccf1a6895ce1501249cec54c566012a0181`. The downloaded artifact `release-gate-dec5aadb1b3598c689f9b7803bb48fc8ef09fb24` is in `D:/p3-results-dec5aadb1/github/release-gate.json`, SHA-256 `3b3af6ef10fc90d3a8671f7a35e68351245b8078d10c0cab58023a76d2f025f7`. Both reports identify the same clean commit and have empty failure lists.

### R142 · Windowed trial

Run in the fourth detached checkout. Use `D:/p3-results-dec5aadb1` for `<out>`. Use `trial` and 120 for `<name>` and `<seconds>`, then `day` and 86400 with fresh paths. Preserve the load and review exit codes in `<name>.json` and `<name>-strict.json`. The strict summary is `<name>-strict.log`.

```text
uv run --no-sync python -m scripts.bench_web_load --workdir <out>/<name>-work --expressions 5000 --jargons 1000 --emojis 2000 --vectors 5000 --seed 20261129 --inbox 20000 --duration <seconds> --window-seconds 60 --jsonl-report <out>/<name>.jsonl
uv run --no-sync python -m scripts.check_soak <out>/<name>.jsonl --duration <seconds> --window-seconds 60 --strict
```

The trial on 2026-12-24 exited 0 in 126.91 s and strict review exited 0 in 2.38 s. Both windows covered all 18 endpoints over 120.14 s. All 9,909 requests and 1,085 writes succeeded. No operation exceeded 250 ms. Peak hold was `inbox.add` in window 2 at 118.25 ms, including 63.12 ms opening the connection. The worst window P95, P99 and maximum request were 810.84, 942.58 and 962.23 ms on `jargon_list_96`. Event loop delay peaked at 27.45 ms. Task count fell from 26 to 1 at shutdown. Python heap grew from 6,305,271 to 10,363,053 bytes and resident memory fell from 176,824,320 to 167,911,424 bytes. Combined database, WAL and SHM grew from 25,273,784 to 37,982,688 bytes. SHA-256 of `trial.jsonl` is `76fc37d09939fca6efcddfd0b01e6c5feea84541ec6495fc951fcce41acd58c7`.

The 86,400-second run started at 03:53 UTC on 2026-12-24. The fresh `day-work/bench-state.json` confirms the same scale and seed. The full review requires 1,440 complete windows and the original process exit.

### R142 · First over-limit window

Window 4 of `day.jsonl` recorded a 259.946 ms hold for `inbox.add` at 190.414–190.674 s from the sampling origin. The write committed. The gate wait was 0.004 ms, followed by 20.265 ms connecting, 3.879 ms beginning the transaction, 25.566 ms in the body, 209.443 ms exiting the transaction and 0.793 ms closing. The window's largest event-loop delay (81.966 ms) occurred at 226.852 s, after this write. A Windows System log query for 03:56:30–03:57:30 UTC returned no events. The sample identifies the slow phase. Storage latency and checkpoint activity remain unconfirmed.

This breach rules out strict write acceptance for the run. The first 79 windows covered all 18 endpoints, 372,777 successful requests and 41,900 successful writes. Seven windows exceeded the limit. Each peak below was a committed `inbox.add`. Each window retains only the longest hold per operation. Other writes in that window may also have exceeded the limit.

An external observer began after window 19 at 04:13:02 UTC. `day-volume.csv` records the D: logical disk mean read and write times and rates every two seconds, sample status, UTC, the performance counter and the length of `day.jsonl`. Align changes in length with accumulated sample durations. The averages include other processes and coverage starts after the first breach.

| Window | Hold (ms) | Longest phase (ms) | D: mean ms per write in overlapping intervals |
|---|---:|---|---:|
| 4 | 259.946 | Transaction exit 209.443 | Before observation |
| 43 | 255.124 | Transaction exit 186.371 | 0.0662 |
| 59 | 258.605 | Body 177.131 | 0.0511 |
| 74 | 303.879 | Connection 235.761 | 0.0481 |
| 76 | 256.600 | Body 174.351 | 0.1572 |
| 78 | 288.343 | Body 215.010 | 0.0386 |
| 79 | 390.767 | Body 289.947 | 0.4275 and 0.0528 |

The first 61 observed report length transitions placed the estimated start within a 109 ms range. Include intervals spanning either bound with 100 ms of additional margin. [Write timing](../../aureus/common/sqlite.py) measures elapsed time after gate acquisition. Transaction exit includes SQLite commit and thread scheduling. Connection close is timed separately. The overlapping disk averages cannot identify an individual flush or attribute these peaks to storage.

At 04:42:51 and 04:42:53 UTC, the synthetic WAL and both shared-memory header copies agreed. Sequence 1 advanced from 19,683 to 19,785 active frames with 19,613 copied back. The 474,916,552-byte file could hold 115,271 frames. SQLite reused space during these samples. The file length alone cannot date a checkpoint to a particular write. D405 remains experimental.

### R142 · Cross-module comparison

The first 144 complete lines of `day.jsonl` cover 10% of the planned windows. Their SHA-256, including the original line endings, is `41923e67b0df13465195bebab93d4f2e06b84ff9aa38a48365c38702b6aa30dd`. All 18 endpoints were present in each window. All 650,742 requests and 74,315 writes succeeded. Three of eight operations exceeded 250 ms. Window 97 included both Inbox and emoji review, giving 24 over-limit operation peaks across 23 distinct windows.

| Operation | Writes | Windows over 250 ms | Peak window | Hold (ms) | Connection (ms) | Body (ms) | Gate wait before hold (ms) | Overlap with peak loop delay (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `inbox.add` | 49,050 | 18 | 116 | 437.177 | 283.361 | 73.480 | 0.006 | 57.819 |
| `memory.emoji.review_catalog` | 18,412 | 5 | 131 | 404.996 | 187.422 | 193.762 | 0.006 | 0 |
| `timeline.write` | 1,704 | 1 | 123 | 335.467 | 299.936 | 2.489 | 66.123 | 131.237 |

Each row describes one committed peak. The connection phase alone exceeded the limit for Inbox and Timeline. Emoji review spent comparable time opening the connection and running the transaction body. The [loop probe](../../scripts/bench_web_load.py) retains the largest delay per window. A zero indicates that this particular delay fell outside the write interval. These samples leave the cause of the elapsed time open.

### R142 · First four hours

The first 240 lines of `day.jsonl` (SHA-256 `d2b9e1de601b6b89440fbb21a2a4bcef2fba205d839f368ee9f79e14ed920bfd`) covered all 18 endpoints. All 1,122,551 requests and 126,456 writes succeeded. The 47 operation peaks above 250 ms occurred in 46 distinct windows. Inbox accounted for 40 peaks, emoji review for five and Timeline for one. The fourth operation, `memory.language.observe_samples`, held the gate for 302.782 ms in window 185, including 204.449 ms opening the connection. Gate wait was a separate 8.037 ms.

| Hour | Requests | Writes | Windows above 250 ms | Median resident / Python heap (MB) | Peak combined database, WAL and SHM (MB) |
|---|---:|---:|---:|---:|---:|
| 1 | 285,797 | 32,017 | 3 | 216.08 / 10.61 | 499.16 |
| 2 | 264,795 | 30,568 | 12 | 233.38 / 10.89 | 568.92 |
| 3 | 274,615 | 31,130 | 20 | 244.26 / 10.98 | 805.05 |
| 4 | 297,344 | 32,741 | 11 | 253.37 / 11.18 | 842.66 |

For each retained over-limit sample, intersect its hold interval with each endpoint's longest request and the window's largest loop delay. Count a positive intersection once per sample in each category. Recalculation matched the recorded intervals. Of the 47 peaks, 42 overlapped a request maximum, 33 overlapped the loop delay and 31 overlapped both. The longest phase was the transaction body in 23 samples, connection in 16, transaction exit in four and close in four.

Ten of the 46 windows ended with a larger WAL than the previous sample. All eleven fourth-hour overruns occurred without observed file growth. At 08:08:30 and 08:09:25 UTC on 2026-12-24 the active frame count advanced from 23,956 to 26,749 within the same 201,914-frame capacity. File size alone cannot identify checkpoint timing or explain a slow write.

### R142 · Interrupted run

The last complete line in `day.jsonl` was window 321 at 09:14:42 UTC on 2026-12-24. The load, launcher, observer and follow-up processes had all exited by inspection. The host had stayed up. The original process exit code and the cause of the interruption are unknown. The [strict review](#r142--windowed-trial) exited 1 in 6.12 s for 321 of 1,440 windows. See `day-strict.json` and `day-strict-stderr.log`. Retain the original report separately, SHA-256 `3edd932e83b03db1fd30442a08612a052c38887f3e6d55072a4bd21c7a5d0517`.

All 18 endpoints appeared in each of the 321 consecutive windows. All 1,531,170 requests and 170,414 writes succeeded over 19,260.001 s. The report retains 51 operation peaks above 250 ms across 49 distinct windows, including 43 for Inbox, six for emoji review, one for Timeline and one for language samples. Window 321 still had 25 tasks and a combined database, WAL and SHM size of 1,002,913,784 bytes. The sample ends before shutdown.

Window 309 contained the highest endpoint P95 (1,464.40 ms for `jargon_list_96`) and P99 (2,201.08 ms for `expression_list_96`). All 18 endpoint maxima overlapped a committed `inbox.add` hold of 1,109.052 ms. Gate wait was 0.113 ms. Opening the connection took 673.959 ms and the body took 401.058 ms. The writer used 62.5 ms of CPU time. The 213.504 ms peak loop delay ended before acquisition.

The estimated hold fell within the AC power interruption recorded by Windows Kernel-Power event 105 from 09:02:10.004 to 09:02:12.095 UTC. The overlapping two-second D: intervals averaged 0.32972 and 0.07040 ms per write. Windows 299–308 and 310–319 averaged 60.25 and 108.86 requests/s respectively. The median of the highest endpoint P95 per window fell from 1,120.93 to 545.96 ms. These are timing associations. Earlier violations occurred before the power event.

### R142 · Million-message comparison

The two modes ran sequentially between the interrupted and replacement day runs on `dec5aadb1`. Use the [trial scale and seed](#r142--windowed-trial) with `--inbox 1000000`. Start with a new `<out>/million-work`. Run `scripts.bench_web_load` with `--duration 60 --json-report <out>/million-concurrent-report.json` and writers enabled. Reuse that database for `--serial --serial-requests 100 --json-report <out>/million-serial-report.json`. The process receipts are `million-concurrent.json` and `million-serial.json`. Both exited 0, taking 203.36 s including setup and 51.15 s respectively. The candidate package and scale matched in both reports.

The [release checks](../../scripts/release_gate.py) evaluated the concurrent report with `_evaluate_backend(report, mode="default")` and the serial report with `_evaluate_serial(report)`. All 5,212 concurrent requests, 468 writes and 1,200 serial requests succeeded. Each of the 12 serial lists had 100 samples.

| Failed check | Observed (ms) | Limit (ms) | Evidence |
|---|---:|---:|---|
| Concurrent `inbox_conversations` P95 | 542.400 | 500 | Highest P95 subject to the concurrent request limit |
| Concurrent `inbox.add` hold | 282.984 | 250 | Committed, including 219.935 ms at transaction exit and 15.464 ms closing. Gate wait was 0.004 ms. |
| Serial `expression_list_24` P95 | 160.441 | 150 | The 48 and 96 variants measured 121.767 and 120.144 ms respectively. |

The highest concurrent expression P95 was 748.47 ms on the 48 variant. The [earlier million-message runs](https://github.com/cookies524288/AureusBot-digital-life-project/blob/3669c6877b1ff3687279c97ba4161eefb7fbe6f4/docs/tasks/3.246-governance.md#L206) on `f6db5809` served 10,548 and 9,591 concurrent requests with expression P95 peaks of 374.28 and 388.43 ms, serial peaks of 82.27 and 66.23 ms and write holds of 177.82 and 265.69 ms. Concurrent list timing is descriptive. A controlled comparison is needed to attribute the differences to code.

Report SHA-256 values are `acaa7d7d141ba8997632c24f405519385025a75dc1c1256ab4bdd686ed3a9f8d` for concurrent and `61beb953972fe07d4b043f955befb2689f7ea3fd8522568a1a9e7e480f5b222e` for serial.

### R142 · Second day run

An independent Windows process started the [same 86,400-second workload](#r142--windowed-trial) at 09:34:05 UTC on 2026-12-24 using `day2` as the name. The launch record `day2-start.json` and fresh marker `day2-work/bench-state.json` match the candidate, scale and seed. The first minute covered all 18 endpoints, 4,957 successful requests and 513 successful writes with a maximum hold of 188.787 ms. The [final review](#r142--final-review) covers both process receipts and the strict summary.

The first 15 complete lines of `day2.jsonl` covered 73,878 successful requests and 7,789 successful writes. Their SHA-256 is `4883b5a4cb526e04d42ef6fb8c64b1f6753c35b8e71facff9a5bae4ecf00c353`. Two committed writes already exceeded the 250 ms limit. The longest phase in each was transaction exit. Both peak loop delays occurred after the respective write. The timings leave the relative contributions of the SQLite commit and thread scheduling unresolved.

| Window | Operation | Wait before acquisition (ms) | Hold (ms) | Transaction exit (ms) |
|---|---|---:|---:|---:|
| 6 | `memory.emoji.review_catalog` | 0.004 | 424.047 | 376.957 |
| 13 | `inbox.add` | 0.006 | 290.523 | 218.652 |

The first 180 windows of each run used the same candidate, scale and seed. All 18 endpoints appeared in every window. All requests and writes succeeded. Each operation contributes at most one peak per window. Multiple slow operations in a single window count as one affected window.

| Report | Minutes | Requests | Writes | Windows above 250 ms | Operation peaks above 250 ms | Longest hold (ms) | Window |
|---|---:|---:|---:|---:|---:|---:|---:|
| `day.jsonl` | 1–120 | 550,592 | 62,585 | 15 | 16 | 437.177 | 116 |
| `day2.jsonl` | 1–120 | 601,827 | 62,143 | 29 | 29 | 622.960 | 117 |
| `day.jsonl` | 1–180 | 825,207 | 93,715 | 35 | 36 | 437.177 | 116 |
| `day2.jsonl` | 1–180 | 898,169 | 93,103 | 57 | 58 | 622.960 | 117 |

Inbox and emoji review exceeded the limit in both runs. Each run's longest hold in the first 180 minutes was a committed `inbox.add` write. Opening the connection took 283.361 ms in the first run's window 116. In the second run's window 117, the writer waited 0.005 ms for the gate and spent 574.776 ms exiting the transaction. The hold overlapped 15 endpoint maxima. The largest loop delay ended before acquisition.

Of the 29 peaks above 250 ms in the first 120 minutes of the second run, the longest phase was the transaction body in 12 cases, opening the connection in ten, transaction exit in four and closing the connection in three.

SHA-256 of the first 120 lines including line endings is `9542356a99bf7c46a539d40539ef711eea790787a34a89fc09e0a0293edc310d` for `day.jsonl` and `36e883e4edba34d42a62f43c0a7b905cf920831ab7c899c0324e12b1b1da8478` for `day2.jsonl`.

In window 153 of the second run, `inbox.add` held the gate for 563.552 ms. Transaction exit took 12.252 ms. The other phases took 551.300 ms, including 250.510 ms opening the connection and 220.193 ms in the body.

For each retained peak above 250 ms in minutes 1–180, sum the [measured phases](../../aureus/common/sqlite.py) for connection, begin, body and close within that same write. This sum exceeded 250 ms for 29 of 36 peaks in the first run and 47 of 58 in the second. Inbox accounted for 24 and 34 of those peaks respectively. Investigate connection setup and transaction work alongside commit and scheduling. The strict check uses the full hold for each operation.

SHA-256 of the first 180 lines including line endings is `17c4435f32e11b645bc4e4983e13e571abebf3bfeb8264f0510ca1258e14cde2` for `day.jsonl` and `01355021b5ffd2f82800b79f723c86c130c71e6e4537d376eea5d668f92018f0` for `day2.jsonl`.

### R142 · Inbox write timing

In minutes 1–300, all requests and writes succeeded. Across all operations, 47 windows in the first run and 65 in the second had a hold above 250 ms. The table uses the longest `inbox.add` hold in each minute. Each retained write committed and used `gate_acquired_to_release` timing. A minute can contain several slow writes.

| Report | Inbox writes | Minutes with Inbox over 250 ms | Median hold (ms) | Median wait before acquisition (ms) | Median writer CPU (ms) | Still over 250 ms excluding transaction exit |
|---|---:|---:|---:|---:|---:|---:|
| `day.jsonl` | 105,428 | 41 | 298.107 | 0.0057 | 15.625 | 32 |
| `day2.jsonl` | 102,119 | 49 | 307.787 | 0.0059 | 15.625 | 39 |

Each median uses only the over-limit peaks for that run. The [writer](../../aureus/common/sqlite.py) measures gate wait before starting the hold timer and reads the calling thread's CPU clock during the hold. Subtracting that thread's CPU time from each elapsed hold gives a median difference of 288.254 ms in the first run and 292.314 ms in the second. Distinguishing time blocked on I/O from time waiting to run requires a trace of those events during the same write.

Opening the connection or executing the body was the longest phase in 32 of 41 peaks in the first run and 40 of 49 in the second. The last column independently sums connection, begin, body and close for each peak. The strict check uses the full hold.

SHA-256 of the first 300 lines including line endings is `6b5ef018274003094003be396c896b2c94570c0ddca468ad12e4a4fbc8abba3d` for `day.jsonl` and `f0107d4c4781500505a4966a4e75240847f96d0418eb0628f6ed4e4c0574c4d3` for `day2.jsonl`.

### R142 · Overlapping writes and requests

For comparison with the [interrupted run](#r142--interrupted-run), the first 321 minutes of `day2.jsonl` covered all 18 endpoints. All 1,587,094 requests and 165,682 writes succeeded. The replacement run had 69 minutes above 250 ms, compared with 49 in the first run. Its 71 retained peaks above the limit comprised 53 Inbox writes, 15 emoji reviews and three language sample writes. SHA-256 of the first 321 lines including line endings is `aeb12d1da8470314c9bbf11f2abe3677aa8ef54d43af8bd72ea725428189a819`.

In minute 311 the longest `emoji_review` request took 1,534.889 ms. It overlapped the last 573.030 ms of an `inbox.add` hold and the entire subsequent `memory.emoji.review_catalog` hold. Both writes committed.

| Operation | Wait before acquisition (ms) | Hold (ms) | Transaction exit within hold (ms) |
|---|---:|---:|---:|
| `inbox.add` | 0.007 | 690.494 | 641.834 |
| `memory.emoji.review_catalog` | 443.056 | 880.606 | 850.251 |

The recorded holds were 0.955 ms apart. Subtracting the review’s wait from its hold start places about 442.101 ms of that wait inside the Inbox hold. The [writer](../../aureus/common/sqlite.py) performs bookkeeping between recording the wait and starting the hold timer, so this overlap is an estimate. The causes of the two transaction exit delays remain open.

### R142 · Inbox conversation latency

In the first eight hours of `day2.jsonl`, all 2,375,819 requests and 248,317 writes succeeded. At least one operation held the write gate for more than 250 ms in 82 of 480 minutes. The table groups minutes by their longest `inbox.add` hold. Each latency column reports the median of the corresponding per-minute statistic for `inbox_conversations`.

| Longest Inbox hold | Minutes | Minutes with overlapping peaks | P95 (ms) | P99 (ms) | Maximum (ms) |
|---|---:|---:|---:|---:|---:|
| Above 250 ms | 63 | 46 | 314.493 | 378.205 | 524.989 |
| At most 250 ms | 417 | 50 | 315.723 | 367.792 | 423.024 |

For each minute, intersect the longest Inbox write interval with the slowest conversation list request. The results match the [benchmark’s recorded overlaps](../../scripts/bench_web_load.py) in all 480 windows. The longest overlap was 561.940 ms in minute 411. The two groups had similar median P95 values. The difference was largest for the per-minute maximum. Longer holds leave more time for an overlap, so establishing a cause requires tracing the request and writer together.

SHA-256 of the first 480 lines including line endings is `9d9f41855ff0d392ad99e4e73161c580635218f6edb74af57b2751f2d38ba3ef`.

### R142 · Request latency across endpoints

Across all 18 endpoints and 1,440 minutes of `day2.jsonl`, the highest per-minute P95, P99 and individual request time occurred in three different minutes. Each count covers the named endpoint in that minute. The last two columns cover the whole minute.

| Peak | Minute | Endpoint | Requests | Latency (ms) | Longest write hold (ms) | Maximum event-loop delay (ms) |
|---|---:|---|---:|---:|---:|---:|
| P95 | 310 | `jargon_list_96` | 101 | 864.039 | 275.364 | 42.311 |
| P99 | 302 | `jargon_list_96` | 102 | 1,002.046 | 138.512 | 47.945 |
| Maximum | 311 | `emoji_review` | 125 | 1,534.889 | 880.606 | 84.026 |

Every recorded write in minute 302 met the 250 ms budget. Include this case when tracing query execution and scheduling alongside the [overlapping writes in minute 311](#r142--overlapping-writes-and-requests). Filtering solely for over-limit writes would miss the highest observed P99.

### R142 · Six-hour resource comparison

The 1,440 complete lines of `day2.jsonl` cover 7,208,200 successful requests and 754,765 successful writes across 18 endpoints. SHA-256 including line endings is `8de2c0b32b77507989e2e11ea77ebfeaf39f4d38772af32f56191fd2113b71f5`. All three file sizes in a row come from the [same sample](../../scripts/bench_web_load.py) at the combined peak. Sizes are in bytes. Each minute counts once if any operation held the write gate for more than 250 ms.

| Minutes | Peak minute | Database | Write-ahead log (WAL) | Shared memory (SHM) | Combined peak | Minutes above 250 ms |
|---|---:|---:|---:|---:|---:|---:|
| 1–360 | 360 | 67,846,144 | 1,138,088,232 | 2,228,224 | 1,208,162,600 | 73 |
| 361–720 | 720 | 119,476,224 | 1,687,885,752 | 3,309,568 | 1,810,671,544 | 21 |
| 721–1,080 | 1,080 | 171,462,656 | 1,813,006,032 | 3,538,944 | 1,988,007,632 | 12 |
| 1,081–1,440 | 1,440 | 223,850,496 | 2,394,317,432 | 4,653,056 | 2,622,820,984 | 5 |

| Minutes | Requests | Writes | Median tasks | Median Python heap (MB) | Median resident memory (MB) |
|---|---:|---:|---:|---:|---:|
| 1–360 | 1,775,865 | 185,750 | 25 | 11.07 | 242.47 |
| 361–720 | 1,803,946 | 188,541 | 25 | 11.05 | 252.86 |
| 721–1,080 | 1,805,821 | 189,593 | 25 | 11.23 | 260.09 |
| 1,081–1,440 | 1,822,568 | 190,881 | 25 | 11.34 | 255.25 |

Memory figures use decimal MB. The first hour and the last 60 pre-shutdown samples (minutes 1,380–1,439) both had a median of 25 tasks. Median Python heap rose from 10.85 to 11.91 MB and median resident memory from 213.86 to 262.67 MB. The median of each minute's maximum event-loop delay fell from 59.388 to 42.415 ms. The largest single delay was 287.546 ms in minute 845.

The [benchmark](../../scripts/bench_web_load.py) drains requests and exits its task group before writing minute 1,440. That sample had one task, 8.56 MB of Python heap and 221.89 MB of resident memory. Disk use peaked in that sample. After process exit, only `day2-work/data/aureus.db` remained among the three files, at 223,850,496 bytes.

Comparing consecutive samples from minute 2 onward, writes exceeded 250 ms in 20 of 207 minutes with WAL growth and 91 of 1,232 minutes with equal WAL sizes. Minute 1 met the limit. SQLite can reuse existing WAL space. D405 checkpoint scheduling remains experimental.

The highest per-minute `inbox_conversations` P95 was 382.536 ms in minute 1,410. Median P95 was 318.868 ms across the 111 minutes with any over-limit write and 328.185 ms across the other 1,329 minutes. The [million-message comparison](#r142--million-message-comparison) used a larger starting Inbox and recorded 542.400 ms. Trace query execution and scheduling as well as write timing when reproducing that result.

### R142 · Final review

**Complete sample, failed write performance, missing original exit codes.** Sampling ended at 09:34:13 UTC on 2026-12-25 after 86,400.327 s. Each 60-second window appeared once in order, with all 18 endpoints, writers enabled, the same package and the [trial scale and seed](#r142--windowed-trial). All HTTP responses were successful. Every operation supplied a failure count of zero.

Both launch records match the final receipts for clean candidate `dec5aadb1`. The wrapper recorded elapsed times of 86,409.04 s and 8.97 s in `day2.json` and `day2-strict.json` but wrote `null` for both exits. The original process handles had expired and the available Windows records yielded no exit codes. The original strict summary in `day2-strict.log` has SHA-256 `a079c99b4465a09fde98393d7e340865e508171018ef7ef84e43ba8cb10fda67`.

At 10:08 UTC, two read-only invocations of [check_soak](../../scripts/check_soak.py) on the same JSONL used the planned 86,400 seconds and 60-second windows. The default check exited 0 and `--strict` exited 1. Both reproduced the original summary. See `day2-readonly-review.json` for their commands and exits. Independent aggregation matched the trial and full summaries for every endpoint peak and window, write count, failure count, slowest sample and all six resource series. D505 ends the full-day runs with this evidence gap.

| Write operation | Count | Minutes above 250 ms | Maximum hold (ms) | Minute | Longest phase at maximum |
|---|---:|---:|---:|---:|---|
| `inbox.add` | 500,137 | 86 | 690.494 | 311 | Transaction exit |
| `memory.emoji.review_catalog` | 190,237 | 22 | 880.606 | 311 | Transaction exit |
| `memory.language.observe_samples` | 41,159 | 5 | 362.332 | 162 | Connection |
| `timeline.write` | 17,061 | 0 | 203.769 | 61 | Begin |
| `session.touch` | 2,879 | 0 | 139.491 | 35 | Connection |
| `memory.expression_index_begin` | 1,396 | 0 | 196.044 | 101 | Connection |
| `memory.expression_index_cancel` | 1,146 | 0 | 144.458 | 397 | Begin |
| `memory.expression_index_stage` | 500 | 0 | 162.024 | 8 | Body |
| `memory.expression_index_commit` | 250 | 0 | 127.281 | 97 | Begin |

Minutes 162 and 311 each contained two over-limit operations. The 111 distinct minutes yielded 113 committed peaks because the report retains one maximum per operation per minute. The total number of individual slow writes is unknown. The longest phase was transaction exit in 45 peaks, connection in 29, body in 29 and close in 10. Median wait before acquisition for those peaks was 0.006 ms. The longest wait across all writes was 1,321.621 ms for language samples in [minute 311](#r142--overlapping-writes-and-requests). That write held the gate for 70.5 ms and committed.

Short follow-ups should measure connection, transaction work and commit alongside I/O and thread scheduling. Include the [high-latency read in minute 302](#r142--request-latency-across-endpoints) where writes met the limit. The current timings leave the cause unresolved.

### R143 · Acceptance and decisions

**Engineering recommendation — defer commercial distribution.** Address the two memo data-loss cases first. J06 reproduced both with synthetic data. The proposed protections await the [maintainer's choices](#product-choices-for-the-maintainer).

1. **Editing from an old tab (Q2).** Open the same memo in two tabs. Save a change in the second tab. The first tab can now overwrite or delete that change and receive a success response. Compare the version on each edit or delete. On a conflict, keep the draft, show the latest text and ask the user to confirm a new action.
2. **Reducing capacity (Q3).** Lower the limit from three to two and open Overview. One memo disappears permanently, even after raising the limit again. Preview the affected entries and ask for confirmation before applying the lower limit.

The [final 24-hour sample](#r142--final-review) had no request or write failures. In 111 minutes, at least one write held the gate longer than 250 ms. The million-message workload missed three limits. D505 limits follow-up to short, targeted tests.

The reviewed code is `dec5aadb1b3598c689f9b7803bb48fc8ef09fb24`. Local evidence is under `D:/p3-results-dec5aadb1` and `D:/aur-p3-dec5aadb1/.release-gate`. The maintainer has authorized publication to main. Distribution approval and Phase 3 closure are pending.

| Result | Evidence and remaining action | Owner |
|---|---|---|
| Passed offline | [Candidate preparation](#r138r140--fourth-candidate), [both Windows runs](#r141--fourth-windows-results), [two installations](#r141--fourth-package) and [QQ replay](#r141--fourth-qq-replay). All 263 joint test executions matched their assertions, including the reproduction below. | Engineering review |
| Failed · J06 conflict protection | After a second tab or tool edits a memo, an [older tab](round9.md#r117--conflicting-edits) can overwrite the newer text (PATCH 200) or remove it (DELETE 204). After [Q2](round9.md#open-design-questions), repeat both races and verify that the newer value and the editor's draft survive a conflict. | Maintainer, then Agenda, Web and Console |
| Failed · R142 | The [interrupted run](#r142--interrupted-run) and [full sample](#r142--final-review) exceeded the write limit. Both original full-run receipts lack an exit code. Preserve the failed result and check exit capture on the next short test. Investigate connection, body and transaction exit timing. | Storage and benchmark maintainers |
| Failed | The [million-message comparison](#r142--million-message-comparison) missed the Inbox conversation P95, Inbox write and serial expression P95 limits. Reproduce with matched host conditions and separate query time from scheduling and transaction time. | Inbox, Learning and storage maintainers |
| Pending policy · J05 | The host correctly reports a disabled scheduler. The strict deployment check requires an active scheduler. Repeat the disabled and enabled probes after [Q1](round9.md#open-design-questions). | Maintainer, then Runtime |
| Pending policy · J06 retention | After lowering the cap from three to two, the [first permitted list](round9.md#r118--capacity-reduction) permanently removed one memo without a change event. Repeat the read, write and reopen checks after [Q3](round9.md#open-design-questions). | Maintainer, then Agenda and Console |
| Pending policy | [Q4](round11.md#open-design-questions) covers a persistent outage at cold start. [D3](round13.md#open-design-questions) covers which QQ deployments to support. | Maintainer, then Console and Channels |
| Unobserved | Select an isolated deployment for a redacted [worker health check](../11-dev-guide.md). Check the actual schema, host, worker, scheduler and restart count. | Maintainer |
| Unobserved | On the next restart of the root `Aureus.exe`, check one wake notice with the downtime, correct People identity across platforms, source summaries when present, Settings first paint, Overview card spacing and Inbox conversation switching. | Maintainer |
| Awaiting approval | Choose the distribution set and verify [corresponding source and component notices](#r141--installed-package-and-source) for that set. Record the release decision and any explicitly accepted exceptions. | Maintainer |
| Awaiting closure | Close Phase 3 in the [roadmap](../08-roadmap.md#phase-3--memory-and-relationships-final-review) after review, then decide the [D89 schedule](../08-roadmap.md#finalization--core-validation) for E1–E7. | Maintainer |

#### Product choices for the maintainer

| Decision | Options and consequences |
|---|---|
| [Q1 · Scheduler](round9.md#open-design-questions) | Requiring `ready` proves the scheduler is active and excludes deployments with background work disabled. Accepting explicit `disabled` lets those deployments qualify and requires a separate enabled run to demonstrate background work. |
| [Q2 · Memo edits and deletes](round9.md#open-design-questions) | An integer revision gives the console and tools one shared field. HTTP `If-Match` uses standard conditional requests and still needs an item version in lists and tools. Both require an atomic comparison on every edit and delete. Immediate enforcement requires old tabs to reload. A compatibility period exposes newer edits to stale clients until it ends. |
| [Q3 · Lower memo capacity](round9.md#open-design-questions) | The first enabled list currently prunes permanently, even when opening Overview. Applying the limit when settings take effect allows a preview and requires synchronizing saved and active limits. Waiting for the next write leaves excess rows temporarily and allows recovery by raising the cap first. |
| [Q4 · Overview at startup](round11.md#open-design-questions) | Resetting the counter when a retry starts reduces startup warnings and can hide a persistent outage. Counting completed requests across retries reveals the third consecutive failure and increases startup alerts. |
| [D3 · QQ support](round13.md#open-design-questions) | Restricting OneBot to the original deployment requires an official adapter for wider use. Supporting selected OneBot bridges expands coverage and requires specifying compatible versions, account checks and platform constraints. |
