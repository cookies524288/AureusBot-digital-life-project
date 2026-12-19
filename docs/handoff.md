# Phase 3 handoff

## Current baseline

The maintainer accepted [3.257](tasks/3.257.md) on 2026-12-18 after the offline review at b6bcd928. [3.258](tasks/3.258.md) passed maintainer-authorized automated acceptance on 2026-12-18 under D422 and D423.

On 2026-12-19, the maintainer accepted [3.259](tasks/3.259.md) (`bd341295`, D424), [3.260](tasks/3.260.md) (`dd7c6576`, D425), [3.261](tasks/3.261.md) (`47f48355`, D426), and [3.262](tasks/3.262.md) (D427); `main` through `3c3d44ce` is pushed to `origin`.

[3.263](tasks/3.263.md) (D428) is implemented on the working tree and awaiting maintainer acceptance:
- Live chat/viewport projections omit `没有已取得的说明` via `InboxMessage.live_media_notes()`; `read_platform_history` keeps `media_notes`.
- Emojis are tagged `【表情包】` at intake, projection, and recall (including registered emoji tags without `vlm`); ordinary images use `[图片]` / `[图片：<caption]`.
- `vision_selection` compares immutable source fields, appends ` · 来信 m<id>` to `source_label`, runs concurrently with `enrich()`, and `navigation_enter` populates `image_history`.
- Earlier ordinary images beyond `vision.max_images_per_request` recall saved VLM captions via `InboxImageIndex.recall_similar_caption()` (exact digest then single-space vector similarity, visibility-isolated) before falling back to parallel background `ImageDescriptionWorker`.

[3.264](tasks/3.264.md) (D429) is implemented on the working tree and awaiting maintainer acceptance:
- Raised default rolling-summary budget from 500 target / 800 max characters to 1000 target / 1600 max characters, and added `heartbeat.working_memory_summary_max_chars` (range `400–4000`, target scales as `round(max_chars * 5 / 8)`).
- Updated `Heartbeat._stop_focus_tasks()` to wait up to `min(shutdown_grace_seconds, _CANCEL_WAIT_SECONDS)` on shutdown before cancelling in-flight focus tasks.
- Added the Chinese Timeline label `工作记忆滚动摘要` for `working_memory_summary`.

## Pending observations

- [3.264](tasks/3.264.md) (D429): restart root `Aureus.exe` and verify the Timeline page displays `工作记忆滚动摘要`, richer rolling summaries up to 1600 characters (configurable via `heartbeat.working_memory_summary_max_chars`), and preserved summaries after restart.
- [3.263](tasks/3.263.md) (D428): restart root `Aureus.exe` and verify Planner sees ordinary images, sees `【表情包】` tags with recalled semantics for emojis, and recalls similar saved image captions for earlier pictures (with background VLM fallback).
- Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251, and 3.252.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2` and passed. Phase G browser timing and Phase F 24-hour 250 ms write-hold tail remain deferred until remaining Phase 3 features are complete.

## Next work and evidence

- Preserve existing 3.246 evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 governs automatic checks. Use the local GitHub proxy on port 7897.
- Agents must not launch the installed `Aureus.exe` or inspect private data.
