# Phase 3 · Governance and Windows acceptance

## Current baseline

The maintainer accepted all work through `13b80d9de`, including 3.275, D501 and the worker startup repair. [Milestone labels](08-roadmap.md#phase-3--memory-and-relationships-final-review) describe their original review dates. The [task register](tasks/README.md) links to the accepted versions in Git. The archive and planning revisions are `5fc5b6d6e` and `7701c0ad6`. The maintainer authorized publication to main.

[D502–D504](10-decisions.md#active-decisions-d501-onward) govern this work. Proceed with independent checks while the maintainer considers product choices. The next decision is D505.

| Work | Evidence |
|---|---|
| [R114–R118](tasks/round9.md#acceptance-review) | Verified enabled and disabled workers, snapshot media and forced-import recovery. Reproduced stale memo writes and pruning on reads. |
| [R119–R123](tasks/round10.md#acceptance-review) | 173 Heartbeat bindings including 47 public ones, 87-line result collector and 770-line navigation. The combined replay passed 1,225 and the QQ selection passed 333. J07 late withdrawal repaired in `c63aeb06c`. |
| [R124–R128](tasks/round11.md#acceptance-review) | 235 operations, 202 paths, 94 request components and 199 revised responses. People entrance and assets followed at `f415e7e62` and `1ca40e7e9`. |
| [R129–R132](tasks/round12.md#acceptance-review) | D504 supports reviewed public submodules. Eleven contracts, zero D312 findings and empty allowances. Test observations now follow actual D500 dispatch at `df34c8ee7`. |
| [R133–R137](tasks/round13.md) | Reconciled both READMEs, design pages and handbook with real callers. Independent selection passed 622. See `640ab6f97`. |
| [R138–R143](tasks/round14.md) | At `dec5aadb1`, the 263 joint executions reproduced the [J06 conflict protection failure](tasks/round14.md#r143--acceptance-and-decisions) and current pruning behavior. All 333 QQ scenarios, 519 frontend tests, two 91-package installs, [both Windows checks](tasks/round14.md#r141--fourth-windows-results) and the [120-second trial](tasks/round14.md#r142--windowed-trial) passed. |

## Next steps

The candidate is `dec5aadb1b3598c689f9b7803bb48fc8ef09fb24` in `D:/aur-p3-dec5aadb1`. Evidence is under `D:/p3-results-dec5aadb1`. The [Windows job](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/51489554332/job/159121741751) and local JUnit and strict reports were verified. A previous ten-second write stall coincided with a disk 0 controller reset. This checkout and its gate use disk 1.

R142's [first day run](tasks/round14.md#r142--interrupted-run) stopped at 321 of 1,440 windows. The original exit code is unavailable. Strict review exited 1 and 49 windows exceeded 250 ms. The separate [million-message comparison](tasks/round14.md#r142--million-message-comparison) completed with three failures across Inbox reads, writes and serial expression lists. Keep both sets of evidence.

The [replacement day run](tasks/round14.md#r142--second-day-run) started at 09:34:05 UTC on 2026-12-24 in an independent Windows process. Check progress directly in `day2.jsonl`. Directory metadata can lag. Verify `day2-start.json` and the running processes before any retry. The wrapper records `day2.json`, then runs the [strict review](tasks/round14.md#r142--windowed-trial) for 86,400 seconds and 60-second windows. Check both exit codes, `day2-strict.json`, `day2-strict.log` and all 1,440 windows, including shutdown. Compare resource trends and update the [R143 review](tasks/round14.md#r143--acceptance-and-decisions). Keep candidate and evidence commits distinct.

During the [first five hours](tasks/round14.md#r142--inbox-write-timing), Inbox holds exceeded 250 ms in 41 minutes of the first run and 49 of the second. In both sets of slow peaks the median wait before acquisition was below 0.006 ms. Check connection setup and transaction work alongside commit, I/O and thread scheduling. The full sample is still required for resource trends and shutdown evidence.

## Maintainer decisions

- [Q1 · Scheduler](tasks/round9.md#open-design-questions). Requiring `ready` demonstrates an active scheduler. Accepting `disabled` would allow those deployments to qualify and require a separate enabled run.
- [Q2 · Memo conflicts](tasks/round9.md#open-design-questions). A revision or `If-Match` can protect newer edits and retain a stale draft. Immediate enforcement requires old tabs to reload. During a compatibility period an older client can still overwrite or delete the current value.
- [Q3 · Memo capacity](tasks/round9.md#open-design-questions). Under D501 the first enabled list can permanently remove excess rows. Applying the limit when settings take effect allows a preview. Waiting for the next write allows recovery by raising the cap and leaves a temporary excess.
- [Q4 · Overview](tasks/round11.md#open-design-questions). A pending retry can clear the failure count before the first success. Counting completed requests would reveal a persistent outage after three failures and increase startup alerts.
- [D3 · QQ](tasks/round13.md#open-design-questions). Limit OneBot to the original deployment and design an official adapter for wider use, or define the supported bridges, account checks and platform constraints.
- Confirm deployed worker observations, distribution method and release disposition separately. Revisit [E1–E7](08-roadmap.md#finalization--core-validation) after Phase 3 acceptance under D89.

## Pitfalls

- Preserve `findings.open_loop_id` through schema `0032_memos` with foreign keys active. D500 places state in different messages for Planner and Replyer. Keep the tool results and role order when checking sources.
- Use synthetic homes and offline providers. The maintainer owns live restarts. A synthetic host cannot attest to deployment health.
- Keep decision log 10 in CRLF. The roadmap has 419 of 420 lines. Use the [developer guide](11-dev-guide.md) for release prerequisites and candidate isolation.
