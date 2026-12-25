# Phase 3 · Governance review and release decisions

## Current baseline

The maintainer accepted all work through `13b80d9de`, including 3.275, D501 and the worker startup repair. [Milestone labels](08-roadmap.md#phase-3--memory-and-relationships-final-review) describe their original review dates. The [task register](tasks/README.md) links to the accepted versions in Git. The archive and planning revisions are `5fc5b6d6e` and `7701c0ad6`. The maintainer authorized publication to main.

[D502–D505](10-decisions.md#active-decisions-d501-onward) govern this work. The offline review concluded with [two reproducible memo data-loss cases, performance failures and missing exit evidence](tasks/round14.md#r143--acceptance-and-decisions). Defer commercial distribution. The maintainer owns release approval and Phase 3 closure. The next decision is D506.

| Work | Evidence |
|---|---|
| [R114–R118](tasks/round9.md#acceptance-review) | Verified enabled and disabled workers, snapshot media and forced-import recovery. Reproduced stale memo writes and pruning on reads. |
| [R119–R123](tasks/round10.md#acceptance-review) | The candidate retains 173 Heartbeat bindings including 47 public ones. [Result collection](../aureus/heartbeat/heartbeat_outcomes.py) spans 89 lines and navigation spans 770. The combined replay passed 1,225 and the QQ selection passed 333. J07 late withdrawal repaired in `c63aeb06c`. |
| [R124–R128](tasks/round11.md#acceptance-review) | 235 operations, 202 paths, 94 request components and 199 revised responses. People entrance and assets followed at `f415e7e62` and `1ca40e7e9`. |
| [R129–R132](tasks/round12.md#acceptance-review) | D504 supports reviewed public submodules. Eleven contracts, zero D312 findings and empty allowances. Test observations now follow actual D500 dispatch at `df34c8ee7`. |
| [R133–R137](tasks/round13.md) | Reconciled both READMEs, design pages and handbook with real callers. Independent selection passed 622. See `640ab6f97`. |
| [R138–R143](tasks/round14.md) | At `dec5aadb1`, the 263 joint executions reproduced the [J06 conflict protection failure](tasks/round14.md#r143--acceptance-and-decisions) and current pruning behavior. All 333 QQ scenarios, 519 frontend tests, two 91-package installs, [both Windows checks](tasks/round14.md#r141--fourth-windows-results) and the [120-second trial](tasks/round14.md#r142--windowed-trial) passed. |

## Final performance evidence

The candidate is `dec5aadb1b3598c689f9b7803bb48fc8ef09fb24` in `D:/aur-p3-dec5aadb1`. Evidence is under `D:/p3-results-dec5aadb1`. The [Windows job](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/51489554332/job/159121741751) and local JUnit and strict reports were verified. A previous ten-second write stall coincided with a disk 0 controller reset. This checkout and its gate use disk 1.

R142's [first day run](tasks/round14.md#r142--interrupted-run) stopped at 321 of 1,440 windows. The original exit code is unavailable. Strict review exited 1 and 49 windows exceeded 250 ms. The separate [million-message comparison](tasks/round14.md#r142--million-message-comparison) completed with three failures across Inbox reads, writes and serial expression lists. Keep both sets of evidence.

The [final 24-hour sample](tasks/round14.md#r142--final-review) ended on 2026-12-25. All 7,208,200 requests and 754,765 writes succeeded. In 111 of 1,440 minutes at least one hold exceeded 250 ms. Emoji review peaked at 880.606 ms. [Combined database, WAL and SHM](tasks/round14.md#r142--six-hour-resource-comparison) peaked at 2,622,820,984 bytes. The database occupied 223,850,496 bytes after exit.

Both `day2.json` and `day2-strict.json` have null exit codes. Keep these receipts and the missing evidence finding. Read-only default and strict checks on `day2.jsonl` exited 0 and 1 respectively. Both matched `day2-strict.log`. See `day2-readonly-review.json` for their commands.

Under [D505](10-decisions.md#d505--limit-phase-3-to-the-current-day-run-2026-12-25), use short, targeted checks only. Preserve the failed performance result. For follow-up, capture each child process return code directly. Trace connection setup, transaction work, commit, disk and thread scheduling. Include [minute 302](tasks/round14.md#r142--request-latency-across-endpoints), where read latency peaked at P99 while write holds met the limit. The causes remain open.

## Maintainer decisions

- [Q2 · Memo conflicts](tasks/round9.md#r117--conflicting-edits). An old browser tab can replace or delete a newer edit made in another tab or by a tool. Proposed protection pending approval: compare versions on each edit or delete, keep the draft on conflict and show the latest text before asking for a new confirmation.
- [Q3 · Memo capacity](tasks/round9.md#r118--capacity-reduction). Lowering the limit from three to two and opening Overview permanently removed one memo. Raising the limit again left two. A proposed alternative would preview the affected entries and ask for confirmation before applying the lower limit. The maintainer will choose the trigger.
- The [five open product choices](tasks/round14.md#product-choices-for-the-maintainer) also cover scheduler readiness, Overview warnings and QQ support. After Q2 and Q3, repeat the Web, tool and console checks in [Round 9](tasks/round9.md#self-check) and J06.
- Confirm deployed worker observations, distribution method and release disposition separately. Revisit [E1–E7](08-roadmap.md#finalization--core-validation) after Phase 3 acceptance under D89.

## Pitfalls

- Preserve `findings.open_loop_id` through schema `0032_memos` with foreign keys active. D500 places state in different messages for Planner and Replyer. Keep the tool results and role order when checking sources.
- Use synthetic homes and offline providers. The maintainer owns live restarts. A synthetic host cannot attest to deployment health.
- Keep decision log 10 in CRLF. The roadmap has 419 of 420 lines. Use the [developer guide](11-dev-guide.md) for release prerequisites and candidate isolation.
