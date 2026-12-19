# Phase 3 handoff

## Current baseline

The maintainer accepted [3.257](tasks/3.257.md) on 2026-12-18 after the offline review at b6bcd928. [3.258](tasks/3.258.md) passed maintainer-authorized automated acceptance on 2026-12-18 under D422 and D423.

On 2026-12-19, the maintainer accepted [3.259](tasks/3.259.md) (`bd341295`, D424), [3.260](tasks/3.260.md) (`dd7c6576`, D425), [3.261](tasks/3.261.md) (`47f48355`, D426), [3.262](tasks/3.262.md) (D427), [3.263](tasks/3.263.md) (`f5911217`, D428), [3.264](tasks/3.264.md) (`32f316bc`, D429), [3.265](tasks/3.265.md) (`7dea2a10`, D430), and [3.266](tasks/3.266.md) (`e34c6be3`, D431).

The maintainer accepted [3.267](tasks/3.267.md) (`90c5577e`, D432) on 2026-12-19. Keep the self-behavior timeline and working memory shared across sessions with the non-disclosure reminder.

The maintainer accepted [3.268](tasks/3.268.md) (`3c42e118`, D433) on 2026-12-19. Preserve the arrival-time group check, full route, soft-clear rolling summary, and local history and self-behavior records across both clear commands.

[3.269](tasks/3.269.md) (D434) passed maintainer-authorized automated acceptance on 2026-12-19 at `e6ab6c70`. Keep per-speaker notices in `system_suffix` for both regular and proactive turns. Keep viewport record IDs out of the static judgment template and preserve the original activity snapshot when choosing a reply target.

The final selection had 1,142 passes and 13 failures reproduced on `2c66bf44`. See the task review for the existing cancellation, recall, self-behavior and expression cases.

## Pending observations

- After the next maintainer restart of the root `Aureus.exe`, compare `prefix_tag`, `tools_tag` and `cached_tokens` for consecutive QQ speakers with unchanged capabilities in one process. Check normal and proactive replies, veto rewrites and the non-owner notice in Prompt Preview. No live hit rate was measured during acceptance.
- Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251, and 3.252.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2` and passed. Phase G browser timing and Phase F 24-hour 250 ms write-hold tail remain deferred until remaining Phase 3 features are complete.

## Next work and evidence

- Preserve existing 3.246 evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 governs automatic checks. Use the local GitHub proxy on port 7897.
- Agents must not launch the installed `Aureus.exe` or inspect private data.
