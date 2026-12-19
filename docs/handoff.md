# Phase 3 handoff

## Current baseline

The maintainer accepted [3.257](tasks/3.257.md) on 2026-12-18 after the offline review at b6bcd928. [3.258](tasks/3.258.md) passed maintainer-authorized automated acceptance on 2026-12-18 under D422 and D423.

On 2026-12-19, the maintainer accepted [3.259](tasks/3.259.md) (`bd341295`, D424), [3.260](tasks/3.260.md) (`dd7c6576`, D425), [3.261](tasks/3.261.md) (`47f48355`, D426), [3.262](tasks/3.262.md) (D427), [3.263](tasks/3.263.md) (`f5911217`, D428), [3.264](tasks/3.264.md) (`32f316bc`, D429), and [3.265](tasks/3.265.md) (`7dea2a10`, D430).

[3.266](tasks/3.266.md) (D431) is implemented on `main` and awaiting maintainer acceptance:
- Added `QQDirectory.is_group_admin()` using OneBot v11 `get_group_member_info(group_id, user_id=self_id, no_cache=True)` with a 60-second cache per `(socket, group_id)` and invalidation on incoming `group_admin` notices for `self_id` or role rejections.
- Added `qq_group_ban` (`duration_seconds` in `0..2592000`, `0` unmutes) and `qq_group_kick` (`reject_add_request: bool = False`) to `QQ_NATIVE_TOOLS`, gated by `group_only=True`, `admin_only=True`, and `PlannerToolOptions.qq_group_admin`.
- `QQChannel._send()` re-verifies both bot and target roles via `QQDesktop.member_role()`, rejects actions against `owner` or peer `admin` (when bot is not `owner`), wraps OneBot rejections with a permission hint, and omits these two actions from `_recent_actions` so sequential mute/unmute/re-mute calls work.

## Pending observations

- [3.266](tasks/3.266.md) (D431): restart root `Aureus.exe` and verify that in a QQ group where the bot is admin/owner, Planner sees `qq_group_ban` (with `duration_seconds`) and `qq_group_kick` (with optional `reject_add_request`), can mute/unmute/kick ordinary members, refuses actions against owners/admins with a permission error, and does not see these tools in non-admin groups or private chats.
- Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251, and 3.252.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2` and passed. Phase G browser timing and Phase F 24-hour 250 ms write-hold tail remain deferred until remaining Phase 3 features are complete.

## Next work and evidence

- Preserve existing 3.246 evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 governs automatic checks. Use the local GitHub proxy on port 7897.
- Agents must not launch the installed `Aureus.exe` or inspect private data.
