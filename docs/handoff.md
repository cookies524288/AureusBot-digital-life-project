# Phase 3 handoff

## Current baseline

[3.270](tasks/3.270.md) (D435) passed offline review after the first maintainer run. The root Windows x64 launcher at `ac5758aa` hosts the shared console. The shared light frame now uses `#FFF9EE` after the warm cream palette review. Keep `scripts/webview2/` with the executable. The desktop profile lives under the selected data root in `cache/webview2/`. Direct browser visits have their own login and local preferences.

[3.269](tasks/3.269.md) (D434) passed maintainer-authorized automated acceptance on 2026-12-19 at `e6ab6c70`. The final selection had 1,142 passes and 13 failures reproduced on `2c66bf44`. Preserve the per-speaker suffix, static judgment template and original activity snapshot. The maintainer accepted 3.257 and 3.259–3.268. 3.258 passed authorized automated acceptance. Preserve shared memory and the non-disclosure reminder (D432) and the two clear commands (D433).

## Pending acceptance

- The maintainer exited the previous launcher. The root binary matches the tested build. The isolated WebView2 fixture measured no top gap and verified work-area maximization and stable restore sizes at 200% scale. Keep the native caption styles and outer restore dimensions.
- Await observation of the continuous light frame on desktop and web, title dragging, top-edge resizing, double-click, taskbar visibility and restore. Keep the earlier checks for folder and license access, navigation, tray activation, shutdown and direct browser access. Do not start the installed launcher or touch private data.
- 3.269 still has optional live observations of `prefix_tag`, `tools_tag` and `cached_tokens` across speakers, proactive replies, veto rewrites and the non-owner notice. No live hit rate was measured. Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251 and 3.252.

## Deferred work and pitfalls

- 3.246 passed [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) on `b774ee16`. Phase G browser timing and the Phase F 24-hour 250 ms write-hold tail remain deferred until the remaining Phase 3 features are complete. Preserve existing evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 authorizes manual Windows quality runs. D387 governs automatic checks. Use the local GitHub proxy on port 7897. Ask before pushing.
