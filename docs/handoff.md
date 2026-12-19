# Phase 3 handoff

## Current baseline

[3.270](tasks/3.270.md) (D435) is in progress on top of `408e6aaf`. The existing WinForms launcher will host the same React/Vite console served to browsers. Keep Windows-specific code in the native host and the frontend transport adapter. Preserve URL access and ordinary web authentication.

[3.269](tasks/3.269.md) (D434) passed maintainer-authorized automated acceptance on 2026-12-19 at `e6ab6c70`. The final selection had 1,142 passes and 13 failures reproduced on `2c66bf44`. Preserve the per-speaker suffix, static judgment template and original activity snapshot. The maintainer accepted 3.257 and 3.259–3.268. 3.258 passed authorized automated acceptance. Preserve shared memory and the non-disclosure reminder (D432) and the two clear commands (D433).

## Pending acceptance

- Finish the shared title bar, native host, source packaging and synthetic tests. Build the root executable only while the installed launcher is stopped. Do not start it or touch private data.
- After the next maintainer restart, observe one desktop window, root-folder and license access, resize and maximize, close to tray, activation without reload, shutdown and direct browser access.
- 3.269 still has optional live observations of `prefix_tag`, `tools_tag` and `cached_tokens` across speakers, proactive replies, veto rewrites and the non-owner notice. No live hit rate was measured. Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251 and 3.252.

## Deferred work and pitfalls

- 3.246 passed [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) on `b774ee16`. Phase G browser timing and the Phase F 24-hour 250 ms write-hold tail remain deferred until the remaining Phase 3 features are complete. Preserve existing evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 authorizes manual Windows quality runs. D387 governs automatic checks. Use the local GitHub proxy on port 7897. Ask before pushing.
