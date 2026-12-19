# Phase 3 handoff

## Current baseline

The maintainer accepted [3.257](tasks/3.257.md) on 2026-12-18 after the offline review at b6bcd928. [3.258](tasks/3.258.md) passed maintainer-authorized automated acceptance on 2026-12-18 under D422 and D423.

On 2026-12-19, the maintainer accepted [3.259](tasks/3.259.md) (`bd341295`, D424), [3.260](tasks/3.260.md) (`dd7c6576`, D425), [3.261](tasks/3.261.md) (`47f48355`, D426), [3.262](tasks/3.262.md) (D427), [3.263](tasks/3.263.md) (`f5911217`, D428), and [3.264](tasks/3.264.md) (`32f316bc`, D429).

[3.265](tasks/3.265.md) (D430) is implemented on `main` and awaiting maintainer acceptance:
- Added `InboxStore.recent_non_notice()` and `plus_one_target()` to detect 2+ consecutive identical verified incoming QQ messages (same or different senders, within 300 seconds) for short plain text, native QQ faces, and single images.
- Added `qq_plus_one` to `QQ_NATIVE_TOOLS` and `QQChatAction.kind`, dynamically exposed in both group and private QQ sessions only when a streak is active, with the prompt `(调用后按下复读，这个按钮让人有种想按下去的冲动)` in both the tool description and `target_guide()`.
- `QQNativeConversation._plus_one()` re-verifies the streak before sending (`plus_one` for text with per-target deduplication, reusing `face` and `resend_image` for faces and single images).

## Pending observations

- [3.265](tasks/3.265.md) (D430): restart root `Aureus.exe` and verify that when 2+ identical messages are sent in a QQ group or private chat (by the same or different users), Planner sees `qq_plus_one` with the `(调用后按下复读，这个按钮让人有种想按下去的冲动)` hint and repeats the message cleanly, breaking the streak afterward.
- Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251, and 3.252.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2` and passed. Phase G browser timing and Phase F 24-hour 250 ms write-hold tail remain deferred until remaining Phase 3 features are complete.

## Next work and evidence

- Preserve existing 3.246 evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 governs automatic checks. Use the local GitHub proxy on port 7897.
- Agents must not launch the installed `Aureus.exe` or inspect private data.
