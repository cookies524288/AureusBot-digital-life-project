# Phase 3 handoff

## Current baseline

The maintainer accepted [3.257](tasks/3.257.md) on 2026-12-18 after the offline review at b6bcd928. [3.258](tasks/3.258.md) passed maintainer-authorized automated acceptance on 2026-12-18 under D422 and D423.

On 2026-12-19, [3.259](tasks/3.259.md) (`bd341295`, D424), [3.260](tasks/3.260.md) (`dd7c6576`, D425), and [3.261](tasks/3.261.md) (`47f48355`, D426) landed and passed offline verification:
- `SessionStore.touch()` coalesces 30-second renewals into a background flush worker (`close()` drains) instead of blocking HTTP reads on `aureus.db`; `TimelineDatabase._READ_WORKERS = 6`.
- `open_connection()` configures `PRAGMA cache_size = -32000` and `PRAGMA temp_store = MEMORY`; `open_core()` registers a shared `ReadOnlyConnectionPool(max_connections=8)` used by `SqliteStoreBase` and hot inbox/people stores; `DatabaseWriteQueue` reuses a single persistent worker-thread connection.
- `PeopleAttention.special_ids()` serves an atomically swapped `frozenset` snapshot without `CoreBridge`; `ConsoleShell` bounds `revealReadyRoute` wait to `450 ms` (`148`-file console bundle rebuilt; Vitest passed `382`).

## Pending observations

3.259–3.261 passed offline checks and await maintainer restart acceptance. Restart the root `Aureus.exe` and observe:
- Switching pages rapidly across Overview, Timeline, Inbox, People, Learning, and Memory (especially across 30-second intervals while heartbeat/background tasks are active) without triggering "后端忙，仍在加载" or frozen `inert` pages.
- People special-contact toggling and immediate reload, plus session logout/revocation taking effect immediately.

Keep separate pending observations for 3.254–3.256, 3.247, 3.248, 3.251, and 3.252. The maintainer accepted 3.249, 3.250, 3.253, and 3.257.

## Previous 3.246 round closure

2026-12-18 · The maintainer closed this round of 3.246 for a return to Phase 3 feature work. [Windows run 50216258769](https://github.com/cookies524288/AureusBot-digital-life-project/actions/runs/50216258769) tested clean `main` at `b774ee169e7f94ab47435fa44ec24176b27638b2` and passed. Phase G browser timing and Phase F 24-hour 250 ms write-hold tail remain deferred until remaining Phase 3 features are complete.

## Next work and evidence

- Preserve existing 3.246 evidence under `E:/Temp/aureus-3246-3c07e7f1/soak-f6db5809`.
- D403 gives standing approval to dispatch manual Windows quality runs without asking. D387 governs automatic checks. Use the local GitHub proxy on port 7897.
- Agents must not launch the installed `Aureus.exe` or inspect private data.
