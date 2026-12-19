# Round 1 repair tracker

[Audit report](core-audit.md) · [Project handoff](handoff.md) · [Task workflow](tasks/README.md) · [Decision index](10-decisions.md)

Audit baseline `54e423ab42b6a5c8cdfb1b02b20df445eab29bff`. The linked report is the historical snapshot. This file tracks dispatch, review, integration and acceptance. The main review session maintains it so parallel implementers can edit their own packets independently.

## Dispatch

The maintainer assigns packets. R1 and R2 return to their original branches for revision. R4–R6 can start from current local main in separate worktrees and return together. Suggested waves indicate coordination order. P0/P1 are packet priorities, independent of the H/M/L severity of individual findings.

| Packet | Priority | Wave | Scope | IDs | Session / branch | Status |
|---|---|---:|---|---|---|---|
| [R1](tasks/R1.md) | P0 | 1 | Empathy sources and affinity defaults | H01, L01 | `codex/r1-empathy` | Changes Requested · `9f1966cc` |
| [R2](tasks/R2.md) | P0 | 1 | Identity and accounting on proactive entry | H02 | `fix/r2-proactive-identity` | Changes Requested · `e367b38b` |
| [R3](tasks/R3.md) | P0 | 1 | Fatigue, priority and autonomous inbox reading | H03, H04, M01 | `codex/r3-inbox` | Approved · local main `d9234e20` · observation pending |
| [R4](tasks/R4.md) | P0 | 2 | Feedback reliability and delivery evidence | H07, M03, M04, M06 | Unassigned | Ready for Implementation |
| [R5](tasks/R5.md) | P1 | 2 | Hormone switches, energy reserve and sleep context | H06, M02, L02 | Unassigned | Ready for Implementation |
| [R6](tasks/R6.md) | P1 | 2 | Lobby release and accurate self-observation | H05, H08 | Unassigned | Ready for Implementation |

- R1 and R5 share the judgment and working-context paths. Keep source eligibility and the hormone switch independently testable.
- R2 owns the person on entry, R3 owns entry eligibility, R4 owns receipt timing, and R6 owns window release. Coordinate edits to navigation_enter.py, heartbeat_inbox.py and heartbeat_outcomes.py. Validate the combined result on the merged revision.
- R4 and R5 both affect the feedback-to-mood chain. Do not suppress independent outcomes while filtering disabled hormone inputs.
- M05 is reserved for the DQ01 design decision. Assign a follow-up only after the intended legacy behavior is recorded. R4 can verify private delivery without changing group policy.

## Per-finding ledger

Each link opens the original evidence and acceptance criteria. A dash means no evidence recorded. Keep separate fields for a code verdict, local integration and maintainer acceptance. A completed checklist alone does not establish any of the three.

| ID | Packet | Acceptance IDs | Implementation commit / evidence | Main review | Local main revision | Maintainer acceptance |
|---|---|---|---|---|---|---|
| [H01](core-audit.md#h01) | [R1](tasks/R1.md) | H01.1–5 | `acd072f6`, `ed03eb3b` | Revise H01.1 · H01.2–5 passed | — | — |
| [H02](core-audit.md#h02) | [R2](tasks/R2.md) | H02.1–4 | `efe810c8` | Revise H02.2–3 · H02.1 and H02.4 passed | — | — |
| [H03](core-audit.md#h03) | [R3](tasks/R3.md) | H03.1–3 | `c72f109c` | Approved | `d9234e20` | Pending |
| [H04](core-audit.md#h04) | [R3](tasks/R3.md) | H04.1–3 | `6578c714` | Approved | `d9234e20` | Pending |
| [H05](core-audit.md#h05) | [R6](tasks/R6.md) | H05.1–3 | — | Pending | — | — |
| [H06](core-audit.md#h06) | [R5](tasks/R5.md) | H06.1–3 | — | Pending | — | — |
| [H07](core-audit.md#h07) | [R4](tasks/R4.md) | H07.1–3 | — | Pending | — | — |
| [H08](core-audit.md#h08) | [R6](tasks/R6.md) | H08.1–3 | — | Pending | — | — |
| [L01](core-audit.md#l01) | [R1](tasks/R1.md) | L01.1–2 | `7f386ef4` | Passed · held with R1 | — | — |
| [L02](core-audit.md#l02) | [R5](tasks/R5.md) | L02.1–2 | — | Pending | — | — |
| [M01](core-audit.md#m01) | [R3](tasks/R3.md) | M01.1–3 | `8f36844b` | Approved | `d9234e20` | Pending |
| [M02](core-audit.md#m02) | [R5](tasks/R5.md) | M02.1–2 | — | Pending | — | — |
| [M03](core-audit.md#m03) | [R4](tasks/R4.md) | M03.1–3 | — | Pending | — | — |
| [M04](core-audit.md#m04) | [R4](tasks/R4.md) | M04.1–3 | — | Pending | — | — |
| [M05](core-audit.md#m05) | [Design](#decisions) | M05.1–2 | — | Held for DQ01 | — | — |
| [M06](core-audit.md#m06) | [R4](tasks/R4.md) | M06.1–3 | — | Pending | — | — |

## Decisions

The R1 branch records the maintainer’s source eligibility decision D436 at `ed03eb3b`. It is separate from DQ01–DQ05 and awaits R1 integration. When resolved, link the maintainer decision and its rationale in the decision record, then identify any authorized follow-up. A pending question blocks only the dependent policy choice.

| ID | Decision needed | Related work | Status | Decision / owner / next action |
|---|---|---|---|---|
| [DQ01](core-audit.md#dq01) | Which limits apply to autonomous speech from the unified lobby? | M05, R3, R4 | Awaiting maintainer | — |
| [DQ02](core-audit.md#dq02) | Should a completed diary guarantee an opportunity for reflection that night? | Nightly scheduling | Awaiting maintainer | — |
| [DQ03](core-audit.md#dq03) | Can diary material alone support a persona change? | Persona evidence | Awaiting maintainer | — |
| [DQ04](core-audit.md#dq04) | What should happen to old mood contributions after a switch change or restart? | R5, historical recovery | Awaiting maintainer | — |
| [DQ05](core-audit.md#dq05) | Should confidence directly change action selection? | R4, calibration | Awaiting maintainer | — |

## Cross-session procedure

1. **Dispatch.** Provide the packet path and audit baseline. Record the session or branch and actual starting revision. If a later change already addresses a finding, supply current evidence for review.
2. **Implementation.** The assignee updates their packet from Ready for Implementation to In Progress. Record changed files, commits, numbered checks, commands, outcomes, unresolved questions and untested limits in the packet. No live models, private data, remote pushes or application restarts are authorized by this tracker.
3. **Return.** Mark Ready for Review only when all applicable checks have evidence. Return the packet ID, branch, base and head revisions, named check results, remaining risk and shared-file conflicts. The reviewer updates the ledger serially.
4. **D77 review.** Check the actual diff and production callers, fake-clock and transport boundaries, success and failure behavior, controls, source validity, state ownership and unnecessary changes. Record the reviewed revision and verdict in Acceptance Review. For Changes Requested, list failed IDs and required corrections. Recheck the replacement revision.
5. **Integration.** After approval, integrate serially into local main under project rules. Record the merge revision and the checks run on that revision. Track maintainer takeover, live observations and explicit acceptance independently. Mark Complete only against the accepted scope.

## Combined acceptance

| Cross-packet scenario | Required evidence on integrated revision | Revision / verdict |
|---|---|---|
| R1 + R5 | Same-number QQ and timeline originals, high and low affinity, disabled kind, later mood and prompt, removal and restart | Pending |
| R2 + R3 | Known private entry, correct authority, disabled browsing and directed high-fatigue controls | Candidate only · friend unread off/on 1/0. Recheck after R2 revision |
| R2 + R4 + R6 | Confirmed, rejected and partial sends update relationship and conflict state once where eligible, with no stranded window | Pending |
| R3 + R6 | High-fatigue recheck and later recovery without a new incoming message, including a newer active session | Pending |
| R4 + R5 | Immediate peer response, failure injection and subsequent confidence, hormone and mood changes under individual switches | Pending |
| R6 + diary | Actual task, focus sample, broadcast and resulting synthetic diary material agree | Pending |

## Review history

| Packet / finding | Reviewed revision | Reviewer | Evidence / outcome | Next owner |
|---|---|---|---|---|
| Round 1 baseline | `54e423ab42b6` | Main audit | Static review only. 15 findings in six packets, M05 on hold, five questions open. | Maintainer for dispatch |
| R1 | `7fdd99e5` | D77 | H01.1 depends on Replyer timing. [Rework details](#revision-instructions) on branch at `9f1966cc`. | R1 implementer |
| R2 | `12c6f224` | D77 | Stale owner effects after in-flight rebind or revocation. [Rework details](#revision-instructions) on branch at `e367b38b`. | R2 implementer |
| R3 | `d9234e20` | D77 | All nine checks approved. 202 passes in isolation. Integrated by fast-forward. | Maintainer observation |

## Revision instructions

The R1 and R2 packets on main are the original briefs until integration. Use the review commits below in the respective worktrees. Preserve the original self-checks and append new evidence. Return the replacement head and the named checks. The main reviewer will recheck each revision and their combined behavior.

- **R1** — `git show 9f1966cc:docs/tasks/R1.md`. One ordinary bound QQ DM yielded one private empathy event with immediate Replyer completion and zero with an intervening heartbeat. Both retained the original after reply. Cover both orders through real intake and require the same single later contribution for the selected, eligible original. Preserve D400 and D436, including removal and never-retained controls.
- **R2** — `git show e367b38b:docs/tasks/R2.md`. Change the binding or revoke permission after the last channel check but before a successful receipt. The old owner still gained an outbound count, commitment and interest. Preserve transport evidence and prevent unauthorized person-specific effects. Include deferred settlement and stable split-message controls. Coordinate with R4.
- **R4–R6** — Return together or separately. Use separate worktrees and report shared edits. R4 and R6 both touch receipt and window handling. Recheck R5 with revised R1. A design conflict can be escalated independently.

## Review evidence

The isolated combination of `7fdd99e5`, `12c6f224` and `d9234e20` passed 323 focused cases. The only import conflict required keeping R3's `Priority` while removing R1's obsolete `PeopleConfig` import. The two additional timing probes above failed both in combination and on each affected branch. The combination was excluded from main.

The adjacent selection returned 152 passes and the same seven failures on both the combination and clean `0f1e29f2`. These remain open baseline failures. In `tests/heartbeat/test_hormones_flow.py` they were the four cases of `test_judgment_affects_only_the_next_round`, `test_judge_does_not_reuse_private_or_other_group_evidence` and `test_roleplay_disallows_state_guidance_for_judgment`. The seventh was `tests/test_timeline_slimming_and_focus_memory.py::test_focus_rejects_recall_during_compaction_and_rechecks_after_reopen`. No live model, platform or maintainer acceptance is implied.
