# Round 3 · Conversation lifecycle repair tracker

[Audit report](conversation-lifecycle-audit.md) · [Policy questions](conversation-lifecycle-questions.md) · [Roadmap](08-roadmap.md#L350) · [Handoff](handoff.md)

Baseline `b5ae91c3` · 2026-12-20 · Integrated on main. **10/10 tasks integrated, 27/27 findings accepted, 12/12 joint scenarios run, 0 open questions.** D452 defines the revised CL02 requirement. Offline evidence below. Live observation pending.

## Task register

| Task | Scope | P1 / P2 / P3 | Wave | Owner | Status | Implementation / integration | D77 | Live |
|---|---|---|---|---|---|---|---|---|
| [R32](tasks/R32.md) | QQ intake order and folded merged forwards | 1 / 0 / 1 | 1 | QQ | Complete | ba1e4414 + 2a3bf99d / 13fbfe91 | Passed | Pending |
| [R33](tasks/R33.md) | Priority handoff and batch admission | 2 / 0 / 0 | 2 | Attention | Complete | 31c05834 / 58cb57a5 | Passed | Pending |
| [R34](tasks/R34.md) | Candidate identity, order and visible targets | 1 / 1 / 0 | 1 | Attention | Complete | e1fd4855 / d6b5628a | Passed | Pending |
| [R35](tasks/R35.md) | Snapshot validity across pages and continuations | 1 / 1 / 0 | 2 | Evidence | Complete | 29a3872e / 42178774 | Passed | Pending |
| [R36](tasks/R36.md) | Delegated evidence, purpose and result accounting | 1 / 1 / 1 | 3 | Evidence | Complete | 5e750ffc + 76983a0d / ccaf6ccc | Passed | Pending |
| [R37](tasks/R37.md) | Clear boundaries through final delivery | 1 / 2 / 0 | 3 | Delivery | Complete | f66ae05d / 93974423 | Passed | Pending |
| [R38](tasks/R38.md) | QQ mentions, queue rejection and receipt settlement | 1 / 1 / 0 | 1 | Delivery | Complete | 8c4bb94c / 783adc57 | Passed | Pending |
| [R39](tasks/R39.md) | Review decisions, window ownership and prompt continuity | 0 / 5 / 0 | 4 | Review | Complete | 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef | Passed | Pending |
| [R40](tasks/R40.md) | Reminder commits, recheck windows and wake scheduling | 0 / 3 / 0 | 2 | Delivery | Complete | 0dd6bc4a + 8588067f / 5defc3da | Passed | Pending |
| [R41](tasks/R41.md) | Tool budgets, capability switches and execution evidence | 0 / 2 / 1 | 3 | Planning | Complete | 76594257 + a1f75b9d / 404c7fd4 | Passed | Pending |

The wave column records the initial plan. Parallel worktrees separated QQ, attention, delivery, planning, evidence and review. R32, R34 and R38 started together. The main session integrated reviewed increments serially. The integration column identifies the implementation and the corresponding merge or final merge of a series. Baseline line references in the audit and packets refer to b5ae91c3.

[**DQ16**](conversation-lifecycle-questions.md#dq16) affects only overflow policy in R33. [**DQ17**](conversation-lifecycle-questions.md#dq17) affects only complete-request sizing in R41. Both approved as C on 2026-12-20 under D453 and D454. The compact forward requirement applies independently of DQ17.

## Finding ledger

| Finding | Priority | Observed gap | Owner packet | Status | Evidence / revision |
|---|---|---|---|---|---|
| [CL01](conversation-lifecycle-audit.md#cl01) | P1 | Web owner input can wait behind renewable QQ residence | [R33](tasks/R33.md#self-check) | Accepted | [D77](tasks/R33.md#acceptance-review) · 31c05834 / 58cb57a5 |
| [CL02](conversation-lifecycle-audit.md#cl02) | P1 | Merged forwards can arrive late, disappear or cross a clear | [R32](tasks/R32.md#self-check) | Accepted | [D77](tasks/R32.md#acceptance-review) · ba1e4414 + 2a3bf99d / 13fbfe91 |
| [CL03](conversation-lifecycle-audit.md#cl03) | P1 | Inbox and timeline IDs can select the wrong speaker | [R34](tasks/R34.md#self-check) | Accepted | [D77](tasks/R34.md#acceptance-review) · e1fd4855 / d6b5628a |
| [CL04](conversation-lifecycle-audit.md#cl04) | P1 | One withdrawn candidate can discard valid siblings | [R33](tasks/R33.md#self-check) | Accepted | [D77](tasks/R33.md#acceptance-review) · 31c05834 / 58cb57a5 |
| [CL05](conversation-lifecycle-audit.md#cl05) | P1 | A stale page can be paired with a newer revision | [R35](tasks/R35.md#self-check) | Accepted | [D77](tasks/R35.md#acceptance-review) · 29a3872e / 42178774 |
| [CL06](conversation-lifecycle-audit.md#cl06) | P1 | Delegated results can restore cleared input | [R36](tasks/R36.md#self-check) | Accepted | [D77](tasks/R36.md#acceptance-review) · 5e750ffc + 76983a0d / ccaf6ccc |
| [CL07](conversation-lifecycle-audit.md#cl07) | P1 | A Web reply handed to the socket queue can outlive a clear | [R37](tasks/R37.md#self-check) | Accepted | [D77](tasks/R37.md#acceptance-review) · f66ae05d / 93974423 |
| [CL08](conversation-lifecycle-audit.md#cl08) | P1 | Empty cleaned text with an @ can strand the global contact slot | [R38](tasks/R38.md#self-check) | Accepted | [D77](tasks/R38.md#acceptance-review) · 8c4bb94c / 783adc57 |
| [CL09](conversation-lifecycle-audit.md#cl09) | P2 | Page history can return through a saved lobby continuation | [R35](tasks/R35.md#self-check) | Accepted | [D77](tasks/R35.md#acceptance-review) · 29a3872e / 42178774 |
| [CL10](conversation-lifecycle-audit.md#cl10) | P2 | Legacy outreach can finish with pre-clear material | [R37](tasks/R37.md#self-check) | Accepted | [D77](tasks/R37.md#acceptance-review) · f66ae05d / 93974423 |
| [CL11](conversation-lifecycle-audit.md#cl11) | P2 | Delayed typo corrections can survive clear or withdrawal | [R37](tasks/R37.md#self-check) | Accepted | [D77](tasks/R37.md#acceptance-review) · f66ae05d / 93974423 |
| [CL12](conversation-lifecycle-audit.md#cl12) | P2 | Independent proactive mentions can collide in QQ deduplication | [R38](tasks/R38.md#self-check) | Accepted | [D77](tasks/R38.md#acceptance-review) · 8c4bb94c / 783adc57 |
| [CL13](conversation-lifecycle-audit.md#cl13) | P2 | A veto can swallow a revised wait or leave decision | [R39](tasks/R39.md#self-check) | Accepted | [D77](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| [CL14](conversation-lifecycle-audit.md#cl14) | P2 | Review can reset the displayed page while retaining an older cursor | [R39](tasks/R39.md#self-check) | Accepted | [D77](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| [CL15](conversation-lifecycle-audit.md#cl15) | P2 | Reply candidate guidance depends on emotional judgment | [R34](tasks/R34.md#self-check) | Accepted | [D77](tasks/R34.md#acceptance-review) · e1fd4855 / d6b5628a |
| [CL16](conversation-lifecycle-audit.md#cl16) | P2 | Mixed-sender target rebuilding loses pending intentions | [R39](tasks/R39.md#self-check) | Accepted | [D77](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| [CL17](conversation-lifecycle-audit.md#cl17) | P2 | Autonomous task callbacks can use the user-reply energy exemption | [R36](tasks/R36.md#self-check) | Accepted | [D77](tasks/R36.md#acceptance-review) · 5e750ffc + 76983a0d / ccaf6ccc |
| [CL18](conversation-lifecycle-audit.md#cl18) | P2 | A committed reminder can be absent from the wake schedule | [R40](tasks/R40.md#self-check) | Accepted | [D77](tasks/R40.md#acceptance-review) · 0dd6bc4a + 8588067f / 5defc3da |
| [CL19](conversation-lifecycle-audit.md#cl19) | P2 | An invalidated recheck can retain an idle window | [R40](tasks/R40.md#self-check) | Accepted | [D77](tasks/R40.md#acceptance-review) · 0dd6bc4a + 8588067f / 5defc3da |
| [CL20](conversation-lifecycle-audit.md#cl20) | P2 | A due recheck can cause repeated zero-delay beats | [R40](tasks/R40.md#self-check) | Accepted | [D77](tasks/R40.md#acceptance-review) · 0dd6bc4a + 8588067f / 5defc3da |
| [CL21](conversation-lifecycle-audit.md#cl21) | P2 | A continuation can override an explicit lobby exit | [R39](tasks/R39.md#self-check) | Accepted | [D77](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| [CL22](conversation-lifecycle-audit.md#cl22) | P2 | Tool time resets when a plan changes windows | [R41](tasks/R41.md#self-check) | Accepted | [D77](tasks/R41.md#acceptance-review) · 76594257 + a1f75b9d / 404c7fd4 |
| [CL23](conversation-lifecycle-audit.md#cl23) | P2 | Disabling delegation removes independent lobby exploration | [R41](tasks/R41.md#self-check) | Accepted | [D77](tasks/R41.md#acceptance-review) · 76594257 + a1f75b9d / 404c7fd4 |
| [CL24](conversation-lifecycle-audit.md#cl24) | P2 | Legacy proactive private speech omits configured instructions | [R39](tasks/R39.md#self-check) | Accepted | [D77](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| [CL25](conversation-lifecycle-audit.md#cl25) | P3 | A rejected background dispatch is recorded as completed | [R36](tasks/R36.md#self-check) | Accepted | [D77](tasks/R36.md#acceptance-review) · 5e750ffc + 76983a0d / ccaf6ccc |
| [CL26](conversation-lifecycle-audit.md#cl26) | P3 | Mid-tool timeout omits unexecuted sibling actions | [R41](tasks/R41.md#self-check) | Accepted | [D77](tasks/R41.md#acceptance-review) · 76594257 + a1f75b9d / 404c7fd4 |
| [CL27](conversation-lifecycle-audit.md#cl27) | P3 | Archive-only QQ input can preempt background work | [R32](tasks/R32.md#self-check) | Accepted | [D77](tasks/R32.md#acceptance-review) · ba1e4414 + 2a3bf99d / 13fbfe91 |

Use one row per finding and keep the original ID through rework. Update the packet self-check and this ledger together. For each transition record the owner, actual revision, offline evidence, remaining limitations and D77 outcome. Track Planned → In Progress → Ready for Review → Changes Requested or Complete. Complete requires recorded review and integration. Keep runtime observations separate.

## Latency criteria

Respect the maintainer's request to minimize additional delay. No numerical service target has been set. Do not count a missing check as zero overhead.

- Compare the same fabricated conversations before and after on the same machine and settings, with identical fake organ and transport delays. Include one Web message, a QQ private message, a busy group batch and the task-specific edge case. Record repetitions and distinguish cold and warm paths.
- Measure intake to first Planner request, context assembly, adoption to first send and receipt to next eligible work where applicable. Report median and p95 (the 95th percentile), absolute deltas and call, query and transport counts. Separate deliberate debounce, typing, simulated model time and explicitly requested expansion from added local work. Use existing [round timing](../aureus/heartbeat/round_timing.py) and controlled barriers for races.
- Avoid extra mandatory model calls, remote fetch waits, fixed sleeps, per-message database loops or polling on ordinary turns. Reuse eligible snapshots and batch evidence reads. Keep original validation and authorization effective. Reject a change that hides latency by skipping required checks.
- For CL02 grow inner node count and length at fixed card count. Record prompt size, media work and remote reads before and after deliberate opening. An unresolved card must not stall following input. For CL20 measure idle beats and queries while waiting for a receipt.
- Explain any repeatable regression before acceptance. Separate unavoidable correctness costs from removable waiting and remeasure after changes.

| Packet | Baseline / candidate | Timing and counts | Review |
|---|---|---|---|
| R32.L | b5ae91c3 / ba1e4414 + 2a3bf99d / 13fbfe91 | Six inline cards with 1 / 12 / 120 nodes each yielded 83 / 83 / 83 prompt characters instead of 1,409 / 14,144 / 14,144. Decode medians for 100 runs were 0.077 / 0.529 / 7.387 ms versus 0.071 / 0.443 / 0.433. At 120 nodes p95 rose from 0.484 to 9.335 ms because originals beyond node 12 are now retained. Decoding uses a worker and ordered admission still pays local parsing time. Later messages do not wait for a resource lookup. | Reviewed |
| R33.L | b5ae91c3 / 31c05834 / 58cb57a5 | test_admission_reads_are_batched counted one original lookup for a single input and two batched lookups for 20 candidates. One read-mark batch in both paths. No second debounce. | Reviewed |
| R34.L | b5ae91c3 / e1fd4855 / d6b5628a | The handle map and arrival ordinal are in memory. Current target guidance is dynamic, with no extra organ call, read or delay. | Reviewed |
| R35.L | b5ae91c3 / 29a3872e / 42178774 | The ordinary route revision read moved to a worker before assembly. Two retained pages with 11 distinct originals needed one batch before and one after dispatch. A failing precheck prevented dispatch. | Reviewed |
| R36.L | 8ac871e0 / 5e750ffc | One cold plus 100 warm samples in microseconds. Median / p95 setup with 20 sources was 5.780 / 6.775 versus 1.605 / 1.789 without proof, with no database read. Validation for five tasks sharing that evidence fell from 506.45 / 744.50 to 88.85 / 207.30 and from five reads to one. | Reviewed |
| R37.L | b5ae91c3 / f66ae05d / 93974423 | 31 batches of 10,000 operations gave median / p95 of 0.216 / 0.234 microseconds to capture a Web generation and 0.052 / 0.056 to test it. No per-subscriber query. R38 two-part validation cost 0.053 / 0.057 microseconds. | Reviewed |
| R38.L | b5ae91c3 / 8c4bb94c / 783adc57 | E09 used zero sends for a rejected mention, one for a valid follow-up and two for two independent drafts. The in-memory checks add no remote calls or receipt waits. | Reviewed |
| R39.L | b5ae91c3 / 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef | A first-pass stop issued one Planner request. A veto followed by silence issued two Planner and one Replyer request. Review reused the last rendered page without another fetch. | Reviewed |
| R40.L | b5ae91c3 / 0dd6bc4a + 8588067f / 5defc3da | One forced beat made zero due reads while delivery was pending. An independent 10 ms deadline remained eligible. Either receipt outcome woke the scheduler for one due read. No polling or extra synchronous writes. | Reviewed |
| R41.L | b5ae91c3 / 76594257 + a1f75b9d / 404c7fd4 | Five-tool estimator, 500-character identity and 1,000-character prompt, one cold plus 100 warm samples. Old schema reconstruction and estimation cost 1.265 / 1.127 / 1.512 ms (cold / median / p95), complete input estimation 0.214 / 0.159 / 0.182 ms, cached median / p95 0.0024 / 0.0026 ms. These are isolated measurements. | Reviewed |

### Local comparison protocol

Run the same synthetic heartbeat from each worktree using the shared Python environment. Use the ManualClock, Identity and PeopleDirectory setup in test_busy_group_debounce and ScriptedOrgans from test_main_loop. Give each sample a fresh temporary database. Use no debounce, typing, network, model delay or split. Submit a Web owner question, a bound QQ private question or a 15-message QQ group batch (owner first, mentions, final target 15). Complete each via beat, wait_for_thought, beat, local confirmation and one more beat. Include inbox insertion in the first measure. Use the first Planner entry, RoundTiming context interval, post-thought collection through first channel submission and confirmation through the following beat. The last interval includes receipt processing. Count SELECT/WITH statements via SQLite tracing, organ calls and channel submissions. This is a warm-process comparison with a new conversation each time. Local file I/O and concurrent workloads affect the absolute times. No remote latency is represented.

The first baseline-only run below was taken during parallel development. Its disk load differed substantially from the later runs. Each row shows one cold admission and median / p95 in ms for 20 warm samples. Context is included in admission. Counts are medians. Use the paired comparison below for deltas.

| Revision | Input | Cold to Planner | To Planner | Context | Collection to send | Receipt to next beat | Reads / organs / sends |
|---|---|---:|---:|---:|---:|---:|---:|
| b5ae91c3 | Web | 68.21 | 66.65 / 72.60 | 42.53 / 47.01 | 20.14 / 22.12 | 65.29 / 71.10 | 51 / 2 / 1 |
| b5ae91c3 | QQ private | 164.48 | 159.24 / 175.89 | 88.09 / 97.29 | 57.65 / 65.46 | 118.47 / 143.53 | 139 / 2 / 1 |
| b5ae91c3 | QQ group | 1078.34 | 1132.07 / 1235.94 | 856.32 / 921.74 | 58.75 / 63.93 | 662.91 / 709.68 | 1858 / 2 / 1 |

#### Paired comparison

Repeated the same fixture in separate processes. The first comparison alternated baseline A and pre-R36 build B (8ac871e0) in order ABBA BAAB. Intake median deltas in Web, QQ private and group were -0.97, +6.00 and +3.11 ms. The second comparison used 3defe734 in reverse order BAAB ABBA. The subsequent R36 audit classification correction only affects delegated tasks, absent from these three workloads. The table uses medians of four cold samples and median / nearest-rank p95 across 20 warm samples (five per block). Deltas below use unrounded values. Half a statement in a median means the two middle samples differ by one.

| Revision | Input | Cold to Planner | To Planner | Context | Collection to send | Receipt to next beat | Reads / organs / sends |
|---|---|---:|---:|---:|---:|---:|---:|
| b5ae91c3 | Web | 32.47 | 32.76 / 54.88 | 20.51 / 23.70 | 9.48 / 11.43 | 31.40 / 36.29 | 51 / 2 / 1 |
| 3defe734 | Web | 31.01 | 30.75 / 34.28 | 20.30 / 22.59 | 8.96 / 9.92 | 29.61 / 33.50 | 51.5 / 2 / 1 |
| Delta | Web | -1.47 | -2.01 / -20.60 | -0.21 / -1.10 | -0.52 / -1.51 | -1.79 / -2.79 | 0.5 / 0 / 0 |
| b5ae91c3 | QQ private | 71.67 | 69.45 / 81.63 | 37.53 / 44.65 | 24.07 / 27.62 | 52.32 / 58.48 | 139 / 2 / 1 |
| 3defe734 | QQ private | 70.86 | 71.91 / 75.63 | 40.81 / 43.49 | 24.65 / 26.66 | 53.49 / 58.82 | 138 / 2 / 1 |
| Delta | QQ private | -0.81 | +2.46 / -6.00 | +3.28 / -1.16 | +0.58 / -0.96 | +1.17 / +0.33 | -1 / 0 / 0 |
| b5ae91c3 | QQ group | 553.04 | 501.28 / 551.96 | 361.95 / 408.77 | 23.99 / 26.13 | 273.61 / 297.50 | 1858 / 2 / 1 |
| 3defe734 | QQ group | 508.22 | 501.25 / 530.63 | 364.24 / 377.01 | 24.35 / 26.21 | 282.56 / 303.29 | 1803 / 2 / 1 |
| Delta | QQ group | -44.82 | -0.04 / -21.34 | +2.29 / -31.76 | +0.37 / +0.08 | +8.95 / +5.79 | -55 / 0 / 0 |

The private intake increase was concentrated in assembly. Final admission includes a pre-read snapshot and complete-input preparation. The whole-turn median read count fell by one in private and by 55 in the group. There was no new model round, remote wait, polling or fixed delay for these cases. Small differences in local processing cannot be attributed to a single change with this sample size.

The group receipt interval rose about 9 ms in both comparisons. A separate profile of that interval found the same 192 read statements, four inbox page renders, 60 reference resolutions and 140 database connections in both builds. Most time was spent opening and reading the local history for page references. The repeated page cost already existed on the baseline. Consider measuring it separately before any future optimization. This interval starts after the simulated recipient confirms delivery.

## Joint acceptance

Use synthetic inputs and controlled async scheduling. No live accounts, private data or real models. Record the integrated revision and evidence for each scenario. Verify what was actually shown, dispatched, delivered or released.

| Case | Lead | End-to-end check | Result / evidence |
|---|---|---|---|
| E01 | [R33](tasks/R33.md) | Sustain QQ traffic, submit an owner Web message, finish the split reply and resume only a valid original residence. | [Passed](tasks/R33.md#acceptance-review) · 31c05834 / 58cb57a5 |
| E02 | [R32](tasks/R32.md) | Hold forward A while question B arrives. Verify ordered admission, compact previews under a burst and one bounded manual read. Repeat with disconnect and clear. | [Passed](tasks/R32.md#acceptance-review) · ba1e4414 + 2a3bf99d / 13fbfe91 |
| E03 | [R33](tasks/R33.md) | Withdraw one debounced input. Verify one planning opportunity for each surviving batch and no stale content. | [Passed](tasks/R33.md#acceptance-review) · 31c05834 / 58cb57a5 |
| E04 | [R34](tasks/R34.md) | Mix ordinary group text with pokes and reactions using colliding IDs. Check order, actual target, quote and judgment ownership. | [Passed](tasks/R34.md#acceptance-review) · e1fd4855 / d6b5628a |
| E05 | [R35](tasks/R35.md) | Read a page, withdraw a row before planning and inspect requests with and without working memory. Repeat through a saved lobby action. | [Passed](tasks/R35.md#acceptance-review) · 29a3872e / 42178774 |
| E06 | [R36](tasks/R36.md) | Delegate, clear, finish, inspect status and resume. Keep unrelated tasks valid and preserve the purpose of autonomous callbacks. | [Passed](tasks/R36.md#acceptance-review) · 5e750ffc + 76983a0d / ccaf6ccc |
| E07 | [R39](tasks/R39.md) | Scroll, veto and replan with a different selected speaker. Check page, legal IDs, relevant intentions and final action. | [Passed](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| E08 | [R39](tasks/R39.md) | Veto, decide to wait and reach the deadline. Check one real recheck and correct window release. Repeat with explicit exit. | [Passed](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| E09 | [R38](tasks/R38.md) | Generate a proactive @ with no cleaned text. Check failed settlement and the next eligible contact. Compare legitimate repeated mentions. | [Passed](tasks/R38.md#acceptance-review) · 8c4bb94c / 783adc57 |
| E10 | [R37](tasks/R37.md) | Hold Web handoff across clear and release it. Repeat at legacy outreach and QQ correction boundaries. Confirm only valid deliveries settle. | [Passed](tasks/R37.md#acceptance-review) · f66ae05d / 93974423 |
| E11 | [R40](tasks/R40.md) | Cancel during reminder creation. Advance the clock through a held receipt. Verify durable schedule consistency, no busy loop and prompt wake-up. | [Passed](tasks/R40.md#acceptance-review) · 0dd6bc4a + 8588067f / 5defc3da |
| E12 | [R41](tasks/R41.md) | Exhaust a continuous tool budget across screens. Verify skipped actions, final decision and independent capability switches. | [Passed](tasks/R41.md#acceptance-review) · 76594257 + a1f75b9d / 404c7fd4 |

## Integrated review

Runtime and test revision `ccaf6ccc`. The main session reviewed the source paths and offline results before merging each increment. D452, D453 and D454 are indexed in [decisions](10-decisions.md). See the [handbook](handbook/README.md) for the resulting interfaces, [example config](../config/aureus.example.toml) for input sizing and each task for evidence and limitations.

- The baseline selection (31 files) had 649 passes and five existing failures. R40 reconciled those replay fixtures with D437 and D440. Merged channel/heartbeat checks then passed 275 cases and the second selection passed 407. Counts from overlapping selections are never added together.
- The wider run at 42178774 had 1,587 passes and nine failures, all reproduced on b5ae91c3. The legacy QQ receipt assertion now verifies the first real delivery time and inbox position even with reversed delivery order (a1cb9f56). The inline segmentation test inspects the actual D434 system message on both attempts (64373588). Neither correction changed runtime behavior.
- At 3defe734 the expanded selection had 1,686 passes and six failures. [R36 re-review](tasks/R36.md#acceptance-review) separated audit classification from chat-source validity. Two additional pre-rework runs of 47 race and boundary cases passed each time.
- At ccaf6ccc the final 88-file selection passed all 1,692 tests in 331.20 seconds, with 624 warnings, no skips and no exclusions. Two further runs of 55 selected race and boundary cases passed each time, including cancellation, delayed forward resolution, handoff, Web clear, source validity, delegation purpose and terminal fragments. This was targeted verification only.
- All 83 changed Python files passed Ruff lint, format and Pyright. All 11 import contracts were kept. The rebuilt console passed the 147-file comparison and all 399 Vitest cases across 80 files. The two public asset URLs are resolved by the running host.
- No live account, real model, user database or application restart was used. Input sizing is an estimate. No model-specific hard window is guessed when the net input allowance is unset. The timings above concern synthetic work only.

### Maintainer observation

After restarting the root launcher, verify a burst of QQ forwards followed by a question, deliberate single-card expansion, owner Web handoff after a split QQ reply, and a clear during pending delivery or an active delegation. Verify long-screen previews and a fresh reply after clear. Keep live acceptance distinct from the offline review.

### Final selection

Use `uv run --offline --no-sync python -m pytest -q --tb=short --disable-warnings` with the following 88 files. All paths are relative to the project root.

- `tests/channels/` — `test_chat_plugin_replay.py`, `test_chat_rich_parity.py`, `test_native_chat_actions.py`, `test_qq_action_retry.py`, `test_qq_behavior_replay.py`, `test_qq_components.py`, `test_qq_inbox.py`, `test_qq_people_history.py`
- `tests/heartbeat/` — `test_async_subagent.py`, `test_attention_drift.py`, `test_autonomous_inbox.py`, `test_busy_group_debounce.py`, `test_chat_capabilities.py`, `test_chat_window_clear.py`, `test_conflict_receipts.py`, `test_context.py`, `test_coordinators_isolation.py`, `test_debounce.py`, `test_delegated_history_clear.py`, `test_delegated_recall.py`, `test_dialogue_receipts.py`, `test_draft_recall.py`, `test_empathy_inbox.py`, `test_expression_upgrades.py`, `test_fatigue_priority.py`, `test_image_note_context.py`, `test_impulse_arbiter.py`, `test_inbox_attention.py`, `test_inbox_media_archive.py`, `test_inbox_media.py`, `test_inbox_reply_review.py`, `test_inbox_schema_script.py`, `test_inbox_store.py`, `test_initiative_flow.py`, `test_initiative_inbox_recovery.py`, `test_initiative_lobby.py`, `test_initiative_parse.py`, `test_initiative_recovery.py`, `test_initiative_rules.py`, `test_initiative_unhanded.py`, `test_legacy_qq_receipts.py`, `test_lobby_release_h05.py`, `test_main_loop.py`, `test_maintainer_commands.py`, `test_memory_clear.py`, `test_navigation_activity.py`, `test_navigation_continuation.py`, `test_people_context_group.py`, `test_planner_arguments.py`, `test_planner_budget.py`, `test_planner_navigation.py`, `test_planner_session_notes.py`, `test_planner_slimming.py`, `test_planner_tool_loop.py`, `test_planner_tools.py`, `test_planning_flow.py`, `test_planning.py`, `test_platform_history_tools.py`, `test_proactive_entry_identity.py`, `test_proactive_multitarget.py`, `test_prompt_cache_ordering.py`, `test_prompt_cache_stability.py`, `test_pseudo_cli_viewport.py`, `test_qq_authorship.py`, `test_recall_continuation.py`, `test_recall_status.py`, `test_reply_outbox.py`, `test_reply_reconciliation.py`, `test_reply_review_sentinel.py`, `test_reply_robustness.py`, `test_reply_segment_model.py`, `test_reply_splitting.py`, `test_reply_strategy.py`, `test_residence.py`, `test_round_timing_details.py`, `test_round_trace.py`, `test_speech.py`, `test_subagent_manager.py`, `test_subagent.py`, `test_tool_history_projection.py`, `test_typo_generator.py`, `test_unified_lobby_wakeup.py`, `test_vision_and_emoji_context.py`
- `tests/safety/` — `test_gateway.py`
- `tests/` — `test_inbox_native_viewport.py`, `test_stale_message_handling.py`
- `tests/web/` — `test_chat_receipts.py`, `test_overview_subagents.py`
