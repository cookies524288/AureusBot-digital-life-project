# Phase 3 handoff

## Current baseline

The maintainer accepted [3.257](tasks/3.257.md) on 2026-12-18 after the offline review at b6bcd928. [3.258](tasks/3.258.md) passed maintainer-authorized automated acceptance on 2026-12-18 under D422 and D423.

On 2026-12-19, the maintainer accepted [3.259](tasks/3.259.md) (`bd341295`, D424), [3.260](tasks/3.260.md) (`dd7c6576`, D425), [3.261](tasks/3.261.md) (`47f48355`, D426), [3.262](tasks/3.262.md) (D427), [3.263](tasks/3.263.md) (`f5911217`, D428), [3.264](tasks/3.264.md) (`32f316bc`, D429), [3.265](tasks/3.265.md) (`7dea2a10`, D430), and [3.266](tasks/3.266.md) (`e34c6be3`, D431).

The maintainer accepted [3.267](tasks/3.267.md) (`90c5577e`, D432) on 2026-12-19. Keep the self-behavior timeline and working memory shared across sessions with the non-disclosure reminder.

[3.268](tasks/3.268.md) (D433) implements a maintainer-only registry for `/help`, `/clear_soft`, `/clear_hard` and the existing QQ `/梗` command. 427 focused checks passed with a final seven-case command and QQ replay. Preserve the arrival-time group check and full route. Soft clear retains the rolling summary. Both clear commands preserve local history and self-behavior records.

Separate pre-existing regressions on both 90c5577e and the current tree concern D432's 10-entry default (two cases in test_recall_integrity.py) and subagent task arguments visible in self-behavior (six cases in test_delegated_recall.py). See the task review.

## Pending observations

- 3.268 awaits maintainer restart of the root `Aureus.exe`. Check help, quiet non-owner and unattended-group behavior, original-chat acknowledgements with the actual count, local history retention, and the different summary outcomes after a restart. The dictionary requires both plugin switches.
- Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251, and 3.252.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2` and passed. Phase G browser timing and Phase F 24-hour 250 ms write-hold tail remain deferred until remaining Phase 3 features are complete.

## Next work and evidence

- Preserve existing 3.246 evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 governs automatic checks. Use the local GitHub proxy on port 7897.
- Agents must not launch the installed `Aureus.exe` or inspect private data.
