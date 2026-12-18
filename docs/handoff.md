# Phase 3 handoff

## Current baseline and pending acceptance

[3.257](tasks/3.257.md) is in progress from `8bd9c849`. The audit found 24 groups, seven structural violations and a stale D417 prompt expectation. Review each runnable increment, then verify the integrated console and Python changes before the authorized push of main. Do not start an installed instance or alter user data.

[3.256](tasks/3.256.md) passed offline review through `5e9180fc`. D417 prefers the QQ nickname in model inputs. Group cards appear as local aliases. The inbox keeps the usual console display. Migration 0025 adds one optional nickname column and retains old rows. Historical displays without a source nickname and existing summaries stay as recorded. No new provider call, console rebuild or manual migration.

After the maintainer restarts the root `Aureus.exe`, compare a new group message with its quote, selected original and next rolling summary. Check one account with two cards and two accounts with the same nickname. The title and selected source should identify the group. Offline tests used synthetic data only.

[3.255](tasks/3.255.md) is implemented through `1b3df0e7`. D416 supersedes the current-page person restriction. Keep the original speakers and the material recalled this turn when scrolling. Topic retrieval can find people outside the window. Direct name questions in QQ and local chat can use a unique, current profile without a vector provider. Keep first-person questions tied to the asker and preserve evidence checks and existing budgets.

D415 fixes social attribution, learning admission and selected-expression checks. D338 recovery compares local and QQ contacts by source time and settles pending responses once. A legacy owner-only response can settle an outcome without granting a contact route. Final offline integration passed 662 cases. The optional interoperability fixture needs a pinned public source checkout. No private data, live model calls, application restart, migration or frontend rebuild.

After the maintainer restarts the root `Aureus.exe`, ask about a known person absent from the current group page. Check continuity after scrolling during the same turn, then try a private conversation. Verify that a delayed message does not replace a newer contact and that reopening learning leaves skipped samples out of the queue. The People API exposes group relationship edges. They have no separate view and do not select reply targets directly.

[3.254](tasks/3.254.md) passed offline review through `921f7e8e`. The combined regression run passed 576 cases and the separate browser and API run passed 80. D414 includes the verified user in both private and group sender profiles. Existing personal facts are checked in bounded pages during eligible idle refreshes. Manual edits still require review. No schema migration or console rebuild.

After the maintainer restarts the root `Aureus.exe`, check person details after consolidation, then ask about a recent activity in private chat or a group where the user is speaking. Compare the Timeline and Monitor rolling summary after an idle interval. Recovery needs surviving original material. An unextracted conversation cannot be recovered by profile catch-up. No live calls, private inspection or agent restart.

The maintainer accepted [3.253](tasks/3.253.md) on 2026-12-18. All QQ Zone operations default on, with saved restrictions, budgets and own-post deletion checks retained. The offline baseline is recorded in the task document.

[3.252](tasks/3.252.md) passed offline acceptance through `e7ef9b84`. The five material findings from [3.251](tasks/3.251.md) are resolved. TypeScript, guardrails, 374 frontend tests and 17 focused regression cases passed. An independent rebuild reproduced 148 files. Model search tests load the tracked release, so rebuild before running them on future UI changes.

After the maintainer restarts the root `Aureus.exe`, check Timeline details, long messages, the rounded range picker, the two model search panels and memory badges. Confirm instant or reduced motion suppresses expansion. Inspect the round memory and model switches without changing live settings. Both 3.251 and 3.252 await in-product acceptance. Browsers without customizable select retain native menus. Agents must not launch the app or inspect private data.

The maintainer accepted [3.250](tasks/3.250.md) on 2026-12-18. The console build at `9b9aab48` reproduced 148 release files. All 371 frontend tests and 24 targeted browser cases passed. D410 separates global browsing from permission for future session learning.

The maintainer accepted [3.249](tasks/3.249.md) on 2026-12-18. The console build at `330e1e80` reproduced 148 release files. All 371 frontend tests and 52 targeted checks passed across runs. Two cold development-server fixtures needed a repeat with unchanged limits.

[3.248](tasks/3.248.md) passed offline acceptance on local main through `b2b60618`. The console build reproduces 148 files. The 371 frontend tests, 25 browser cases and 33 additional layout, asset and browser checks passed. A picture-memory and a vault first-paint sample exceeded the 1 s target in earlier runs and passed on repeat. Keep the existing budgets. This does not close the earlier Phase G observation.

After the maintainer restarts the root `Aureus.exe`, check that the emoji grid and pager fit together, resize on a later page, open a long summary and review an item under a filter. Check person details, standard scrolling and the R, edit and delete icons in the vault without submitting changes. In QQ, switch threads, inspect the cleanup proposal if present, and check draft separation in session settings. In private chat, check the composer and connection indicator. No agent restart or private data access.

[3.247](tasks/3.247.md) passed offline review on local main through `dd639ef3`. The QQ title shows a 0–100 score derived from recent two-way exchanges. The authorized inbox and the Planner each use their existing visibility rules. Higher scores influence optional destination selection after priority and eligibility checks. No new database migration is required.

After the maintainer restarts the root `Aureus.exe`, switch between QQ chats and check the right-hand value after a delivered reply. During an idle lobby visit, inspect the directory order and verify that priority messages still come first. The Planner can stay silent. Disabling `heartbeat.conversation_affinity_enabled` and restarting removes the preference while leaving the console score visible. Live acceptance remains open.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. This decision supersedes earlier instructions to continue acceptance now. Release approval remains open.

### Verified & Closed

A–E and the deterministic Phase F repairs are closed for this round. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2`. The independent console check, offline installation of 91 packages, fresh schema, 0023 → 0024 upgrade, reopen, snapshot restore and strict release report passed. The two wheel builds and corresponding 1,089-file source archives agreed. The downloaded report matched the commit, with zero HTTP errors and a peak write hold of 70.57 ms.

| Evidence for run 50216258769 | SHA-256 |
|---|---|
| Release wheel | `7e083c0252a2e555697758244c64b7c04c1c456240d4e0af661a480306306897` |
| Installed companion source | `b3b502f6285bde045fa2d82ff0684271f4ef7285b70786ffed16d83c2a9311d6` |
| Downloaded `release-gate.json` | `7fd214267bdfca3e8a844b792ffa0876a07ec51e026c866f0658d86b73cf7a60` |
| GitHub artifact archive, as reported by GitHub | `488a03d086521663b3c29efe9c6ddf40a9d230a1501873ea51e8f464d580077a` |

### Explicitly Deferred / Maintainer-Owned

- **Phase G remains unverified on this candidate.** The full run failed with 6,643 passed, one failed and two skipped. The 1280 px Graph first paint took 1,311 ms against 1,000 ms in `test_console_graph_text_handoff_routes_auth_and_navigation`. Keep this as an open timing observation. No deterministic local defect was established. No waiver, repair or rerun. The [previous full pass on 48be1434](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50106684911) applies only to `48be1434c6a3d525bae2ff64cc94c256eba6519d`.
- **Phase F on `f6db5809563337b3e42fd5e2cf228ac69d322e05`** — “sampling tracked; strict 250ms write-hold tail unresolved and deferred”. At 13:23 JST, the first 118 of 1,440 minutes had 860,884 requests, zero HTTP or write failures, seven over-budget minutes and a 2,877.30 ms peak hold. The original run was active at the snapshot. No final `check_soak --strict` result was available. Production SQLite settings and both budgets remain unchanged.
- After the remaining Phase 3 features are complete, revisit formal 24-hour, 72-hour and seven-day acceptance and any policy review of foreground versus background write holds. The maintainer owns the live worker health URL, clean-machine installation and upgrade, real-device acceptance, final legal license sign-off and release authorization.

## Next work and evidence

Keep the earlier evidence separate from 3.247. The [governance record](tasks/3.246-governance.md#round-closure-summary) lists the closed revisions and the partial sample digest. Preserve the existing evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`. The existing observer records the benchmark and strict review exits separately. Do not start further 3.246 trials this round.

- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 still governs automatic checks. Use the local GitHub proxy on port 7897.
- On maintainer restart of the root `Aureus.exe`, check migration, inbox counts, previews, recalls, avatars and both learning lists. Preserve backups. Agents must not launch the installed instance or inspect private data.
- D402 shared natural recall count was accepted. D401 memory and learning reliability awaits maintainer acceptance. Earlier task files were removed in `818b56a8`. The [D401 record](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/memory-learning-reliability.md) and [supplemental history](https://github.com/cookies524288/AureusBot-digital-life-project/blob/1b49d0ec00c0e6c8d7427b98f519649a42d54f53/docs/tasks/supplemental.md) are pinned to the last revision containing them.
