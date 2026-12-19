# Phase 3 handoff

## Current baseline

[3.270](08-roadmap.md#L351) (D435) passed maintainer acceptance on 2026-12-19. The root Windows x64 launcher hosts the shared console with the unified warm-cream parchment palette (`#F5EFE1` shared light frame, Solarized Light slate-gray ink, ochre-brown accent, approved dark theme), borderless custom startup caption, and no OS dark-theme flash on startup or supervisor pages. Keep `scripts/webview2/` with the executable. The desktop profile lives under the selected data root in `cache/webview2/`. Direct browser visits have their own login and local preferences.

[3.269](08-roadmap.md#L352) (D434) passed maintainer-authorized automated acceptance on 2026-12-19 at `e6ab6c70`. The final selection had 1,142 passes and 13 failures reproduced on `2c66bf44`. Preserve the per-speaker suffix, static judgment template and original activity snapshot. The maintainer accepted 3.257 and 3.259–3.268. 3.258 passed authorized automated acceptance. Preserve shared memory and the non-disclosure reminder (D432) and the two clear commands (D433).

## Core audit and next steps

Start with the [repair tracker](core-audit-tracker.md) and [round 1 report](core-audit.md) at `54e423ab42b6`. The audit was static. No repair or runtime verification has been completed. The maintainer assigns R1–R6, covering 15 findings. M05 awaits DQ01. Keep DQ01–DQ05 separate from approved scope.

Each implementation session records its revision and per-check evidence in its own packet. The main review session maintains the tracker, reviews the combined behavior and records integration and maintainer acceptance separately. Check current files before acting on any assignment.

## Pending acceptance

- 3.269 still has optional live observations of `prefix_tag`, `tools_tag` and `cached_tokens` across speakers, proactive replies, veto rewrites and the non-owner notice. No live hit rate was measured. Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251 and 3.252.

## Deferred work and pitfalls

- 3.246 passed [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) on `b774ee16`. Phase G browser timing and the Phase F 24-hour 250 ms write-hold tail remain deferred until the remaining Phase 3 features are complete. Preserve existing evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 authorizes manual Windows quality runs. D387 governs automatic checks. Use the local GitHub proxy on port 7897. Ask before pushing.
