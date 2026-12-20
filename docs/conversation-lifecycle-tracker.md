# Round 3 · Conversation lifecycle repair tracker

[Audit report](conversation-lifecycle-audit.md) · [Policy questions](conversation-lifecycle-questions.md) · [Roadmap](08-roadmap.md#L350) · [Handoff](handoff.md)

Baseline `b5ae91c3` · 2026-12-20 · Implementation authorized. **9/10 tasks integrated, 24/27 findings accepted, 11/12 joint scenarios run, 0 open questions.** D452 defines the revised CL02 requirement. Offline evidence below. Live observation pending.

## Task register

| Task | Scope | P1 / P2 / P3 | Wave | Owner | Status | Implementation / integration | D77 | Live |
|---|---|---|---|---|---|---|---|---|
| [R32](tasks/R32.md) | QQ intake order and folded merged forwards | 1 / 0 / 1 | 1 | QQ | Complete | ba1e4414 + 2a3bf99d / 13fbfe91 | Passed | Pending |
| [R33](tasks/R33.md) | Priority handoff and batch admission | 2 / 0 / 0 | 2 | Attention | Complete | 31c05834 / 58cb57a5 | Passed | Pending |
| [R34](tasks/R34.md) | Candidate identity, order and visible targets | 1 / 1 / 0 | 1 | Attention | Complete | e1fd4855 / d6b5628a | Passed | Pending |
| [R35](tasks/R35.md) | Snapshot validity across pages and continuations | 1 / 1 / 0 | 2 | Evidence | Complete | 29a3872e / 42178774 | Passed | Pending |
| [R36](tasks/R36.md) | Delegated evidence, purpose and result accounting | 1 / 1 / 1 | 3 | Evidence | In Progress | — | Pending | Pending |
| [R37](tasks/R37.md) | Clear boundaries through final delivery | 1 / 2 / 0 | 3 | Delivery | Complete | f66ae05d / 93974423 | Passed | Pending |
| [R38](tasks/R38.md) | QQ mentions, queue rejection and receipt settlement | 1 / 1 / 0 | 1 | Delivery | Complete | 8c4bb94c / 783adc57 | Passed | Pending |
| [R39](tasks/R39.md) | Review decisions, window ownership and prompt continuity | 0 / 5 / 0 | 4 | Review | Complete | 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef | Passed | Pending |
| [R40](tasks/R40.md) | Reminder commits, recheck windows and wake scheduling | 0 / 3 / 0 | 2 | Delivery | Complete | 0dd6bc4a + 8588067f / 5defc3da | Passed | Pending |
| [R41](tasks/R41.md) | Tool budgets, capability switches and execution evidence | 0 / 2 / 1 | 3 | Planning | Complete | 76594257 + a1f75b9d / 404c7fd4 | Passed | Pending |

Waves are a suggested sequence. Start R32, R34 and R38 together. Follow with R33, R35 and R40, then R36, R37 and R41. Finish R39 after shared navigation and prompt contracts stabilize. Coordinate common files before parallel edits. The main session reviews and merges runnable increments serially.

[**DQ16**](conversation-lifecycle-questions.md#dq16) affects only overflow policy in R33. [**DQ17**](conversation-lifecycle-questions.md#dq17) affects only complete-request sizing in R41. Both approved as C on 2026-12-20 under D453 and D454. The compact forward requirement applies independently of DQ17.

## Finding ledger

| Finding | Priority | Observed gap | Owner packet | Status | Evidence / revision |
|---|---|---|---|---|---|
| [CL01](conversation-lifecycle-audit.md#cl01) | P1 | Web owner input can wait behind renewable QQ residence | [R33](tasks/R33.md#self-check) | Accepted | [D77](tasks/R33.md#acceptance-review) · 31c05834 / 58cb57a5 |
| [CL02](conversation-lifecycle-audit.md#cl02) | P1 | Merged forwards can arrive late, disappear or cross a clear | [R32](tasks/R32.md#self-check) | Accepted | [D77](tasks/R32.md#acceptance-review) · ba1e4414 + 2a3bf99d / 13fbfe91 |
| [CL03](conversation-lifecycle-audit.md#cl03) | P1 | Inbox and timeline IDs can select the wrong speaker | [R34](tasks/R34.md#self-check) | Accepted | [D77](tasks/R34.md#acceptance-review) · e1fd4855 / d6b5628a |
| [CL04](conversation-lifecycle-audit.md#cl04) | P1 | One withdrawn candidate can discard valid siblings | [R33](tasks/R33.md#self-check) | Accepted | [D77](tasks/R33.md#acceptance-review) · 31c05834 / 58cb57a5 |
| [CL05](conversation-lifecycle-audit.md#cl05) | P1 | A stale page can be paired with a newer revision | [R35](tasks/R35.md#self-check) | Accepted | [D77](tasks/R35.md#acceptance-review) · 29a3872e / 42178774 |
| [CL06](conversation-lifecycle-audit.md#cl06) | P1 | Delegated results can restore cleared input | [R36](tasks/R36.md#self-check) | Open | — |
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
| [CL17](conversation-lifecycle-audit.md#cl17) | P2 | Autonomous task callbacks can use the user-reply energy exemption | [R36](tasks/R36.md#self-check) | Open | — |
| [CL18](conversation-lifecycle-audit.md#cl18) | P2 | A committed reminder can be absent from the wake schedule | [R40](tasks/R40.md#self-check) | Accepted | [D77](tasks/R40.md#acceptance-review) · 0dd6bc4a + 8588067f / 5defc3da |
| [CL19](conversation-lifecycle-audit.md#cl19) | P2 | An invalidated recheck can retain an idle window | [R40](tasks/R40.md#self-check) | Accepted | [D77](tasks/R40.md#acceptance-review) · 0dd6bc4a + 8588067f / 5defc3da |
| [CL20](conversation-lifecycle-audit.md#cl20) | P2 | A due recheck can cause repeated zero-delay beats | [R40](tasks/R40.md#self-check) | Accepted | [D77](tasks/R40.md#acceptance-review) · 0dd6bc4a + 8588067f / 5defc3da |
| [CL21](conversation-lifecycle-audit.md#cl21) | P2 | A continuation can override an explicit lobby exit | [R39](tasks/R39.md#self-check) | Accepted | [D77](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| [CL22](conversation-lifecycle-audit.md#cl22) | P2 | Tool time resets when a plan changes windows | [R41](tasks/R41.md#self-check) | Accepted | [D77](tasks/R41.md#acceptance-review) · 76594257 + a1f75b9d / 404c7fd4 |
| [CL23](conversation-lifecycle-audit.md#cl23) | P2 | Disabling delegation removes independent lobby exploration | [R41](tasks/R41.md#self-check) | Accepted | [D77](tasks/R41.md#acceptance-review) · 76594257 + a1f75b9d / 404c7fd4 |
| [CL24](conversation-lifecycle-audit.md#cl24) | P2 | Legacy proactive private speech omits configured instructions | [R39](tasks/R39.md#self-check) | Accepted | [D77](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| [CL25](conversation-lifecycle-audit.md#cl25) | P3 | A rejected background dispatch is recorded as completed | [R36](tasks/R36.md#self-check) | Open | — |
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
| R36.L | — | Unmeasured | Pending |
| R37.L | b5ae91c3 / f66ae05d / 93974423 | 31 batches of 10,000 operations gave median / p95 of 0.216 / 0.234 microseconds to capture a Web generation and 0.052 / 0.056 to test it. No per-subscriber query. R38 two-part validation cost 0.053 / 0.057 microseconds. | Reviewed |
| R38.L | b5ae91c3 / 8c4bb94c / 783adc57 | E09 used zero sends for a rejected mention, one for a valid follow-up and two for two independent drafts. The in-memory checks add no remote calls or receipt waits. | Reviewed |
| R39.L | b5ae91c3 / 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef | A first-pass stop issued one Planner request. A veto followed by silence issued two Planner and one Replyer request. Review reused the last rendered page without another fetch. | Reviewed |
| R40.L | b5ae91c3 / 0dd6bc4a + 8588067f / 5defc3da | One forced beat made zero due reads while delivery was pending. An independent 10 ms deadline remained eligible. Either receipt outcome woke the scheduler for one due read. No polling or extra synchronous writes. | Reviewed |
| R41.L | b5ae91c3 / 76594257 + a1f75b9d / 404c7fd4 | Five-tool estimator, 500-character identity and 1,000-character prompt, one cold plus 100 warm samples. Old schema reconstruction and estimation cost 1.265 / 1.127 / 1.512 ms (cold / median / p95), complete input estimation 0.214 / 0.159 / 0.182 ms, cached median / p95 0.0024 / 0.0026 ms. These are isolated measurements. | Reviewed |

### Local comparison protocol

Run the same synthetic heartbeat from each worktree using the shared Python environment. Use the ManualClock, Identity and PeopleDirectory setup in test_busy_group_debounce and ScriptedOrgans from test_main_loop. Give each sample a fresh temporary database. Use no debounce, typing, network, model delay or split. Submit a Web owner question, a bound QQ private question or a 15-message QQ group batch (owner first, mentions, final target 15). Complete each via beat, wait_for_thought, beat, local confirmation and one more beat. Include inbox insertion in the first measure. Use the first Planner entry, RoundTiming context interval, post-thought collection through first channel submission and confirmation through the following beat. The last interval includes receipt processing. Count SELECT/WITH statements via SQLite tracing, organ calls and channel submissions. This is a warm-process comparison with a new conversation each time. Local file I/O and concurrent workloads affect the absolute times. No remote latency is represented.

Times in ms. Each row shows one cold admission followed by median / p95 for 20 warm samples. Context is included in admission. Counts are medians.

| Revision | Input | Cold to Planner | To Planner | Context | Collection to send | Receipt to next beat | Reads / organs / sends |
|---|---|---:|---:|---:|---:|---:|---:|
| b5ae91c3 | Web | 68.21 | 66.65 / 72.60 | 42.53 / 47.01 | 20.14 / 22.12 | 65.29 / 71.10 | 51 / 2 / 1 |
| b5ae91c3 | QQ private | 164.48 | 159.24 / 175.89 | 88.09 / 97.29 | 57.65 / 65.46 | 118.47 / 143.53 | 139 / 2 / 1 |
| b5ae91c3 | QQ group | 1078.34 | 1132.07 / 1235.94 | 856.32 / 921.74 | 58.75 / 63.93 | 662.91 / 709.68 | 1858 / 2 / 1 |

## Joint acceptance

Use synthetic inputs and controlled async scheduling. No live accounts, private data or real models. Record the integrated revision and evidence for each scenario. Verify what was actually shown, dispatched, delivered or released.

| Case | Lead | End-to-end check | Result / evidence |
|---|---|---|---|
| E01 | [R33](tasks/R33.md) | Sustain QQ traffic, submit an owner Web message, finish the split reply and resume only a valid original residence. | [Passed](tasks/R33.md#acceptance-review) · 31c05834 / 58cb57a5 |
| E02 | [R32](tasks/R32.md) | Hold forward A while question B arrives. Verify ordered admission, compact previews under a burst and one bounded manual read. Repeat with disconnect and clear. | [Passed](tasks/R32.md#acceptance-review) · ba1e4414 + 2a3bf99d / 13fbfe91 |
| E03 | [R33](tasks/R33.md) | Withdraw one debounced input. Verify one planning opportunity for each surviving batch and no stale content. | [Passed](tasks/R33.md#acceptance-review) · 31c05834 / 58cb57a5 |
| E04 | [R34](tasks/R34.md) | Mix ordinary group text with pokes and reactions using colliding IDs. Check order, actual target, quote and judgment ownership. | [Passed](tasks/R34.md#acceptance-review) · e1fd4855 / d6b5628a |
| E05 | [R35](tasks/R35.md) | Read a page, withdraw a row before planning and inspect requests with and without working memory. Repeat through a saved lobby action. | [Passed](tasks/R35.md#acceptance-review) · 29a3872e / 42178774 |
| E06 | [R36](tasks/R36.md) | Delegate, clear, finish, inspect status and resume. Keep unrelated tasks valid and preserve the purpose of autonomous callbacks. | Pending |
| E07 | [R39](tasks/R39.md) | Scroll, veto and replan with a different selected speaker. Check page, legal IDs, relevant intentions and final action. | [Passed](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| E08 | [R39](tasks/R39.md) | Veto, decide to wait and reach the deadline. Check one real recheck and correct window release. Repeat with explicit exit. | [Passed](tasks/R39.md#acceptance-review) · 1a312700 + 53ec4b7b + 6c669dd9 / 13f2ffef |
| E09 | [R38](tasks/R38.md) | Generate a proactive @ with no cleaned text. Check failed settlement and the next eligible contact. Compare legitimate repeated mentions. | [Passed](tasks/R38.md#acceptance-review) · 8c4bb94c / 783adc57 |
| E10 | [R37](tasks/R37.md) | Hold Web handoff across clear and release it. Repeat at legacy outreach and QQ correction boundaries. Confirm only valid deliveries settle. | [Passed](tasks/R37.md#acceptance-review) · f66ae05d / 93974423 |
| E11 | [R40](tasks/R40.md) | Cancel during reminder creation. Advance the clock through a held receipt. Verify durable schedule consistency, no busy loop and prompt wake-up. | [Passed](tasks/R40.md#acceptance-review) · 0dd6bc4a + 8588067f / 5defc3da |
| E12 | [R41](tasks/R41.md) | Exhaust a continuous tool budget across screens. Verify skipped actions, final decision and independent capability switches. | [Passed](tasks/R41.md#acceptance-review) · 76594257 + a1f75b9d / 404c7fd4 |

## Integrated review

Pending. Record changed contracts and handbook updates, targeted offline results, repeated race outcomes, latency comparison, remaining risks and integrated main revision. Record maintainer takeover and observation separately after implementation. No restart applies to this documentation pass.
