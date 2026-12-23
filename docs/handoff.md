# Phase 3 · Worker startup and image indexing

## Current baseline

The maintainer accepted all prior tasks at a53e46304, including work through [3.274](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/3.274.md), [rounds 1–8](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/round8.md) and the [5.1 CLI inventory](https://github.com/cookies524288/AureusBot-digital-life-project/blob/a53e46304ee53abc285b810de2c890eb61a21662/docs/tasks/5.1.md). [3.275](tasks/3.275.md) remains under [D500](decisions-archive-d401-d500.md#d500--unify-interaction-context-and-dispatch-inspection-2026-12-22).

The [worker startup repair](tasks/worker-mpo.md) handles multi-picture files reported as MPO by the JPEG decoder. Historical image backfill now defers the unsupported attachment and indexes subsequent valid images. Offline review passed all 286 targeted tests.

[D501](10-decisions.md#d501--separate-short-term-autonomous-thoughts-from-long-term-manual-memos-2026-12-23) ([task doc](tasks/thoughts-and-memos.md)) runs on schema `0032_memos`.
- **Thoughts (`念头`)**: short-term, auto-generated only (exploration, nightly reflection, and idle associations via `record_thought` with passion `0.55`, skipping `internal_only` pairs), decaying by half-life and competing in idle impulses. Manual `manage_open_loops` tool removed from Planner and subagents. Legacy SQLite table `open_loops`, `findings.open_loop_id`, and timeline metadata key `open_loop_id` are preserved.
- **Memos (`备忘录`)**: dedicated `memos` table (`MemoStore`) with no age-based expiration and LRU eviction by `updated_at` beyond `heartbeat.memos_max_items` (default `20`, range `1–100`). Core `manage_memos` tool (`list`, `add`, `update`, `delete`) is available on main Planner (lobby and conversations) and subagents, with shared D432 visibility and non-disclosure reminders.
- **Config & API**: `[heartbeat] open_loops_{enabled,max_active,decay_hours}` renamed to `thoughts_*` (legacy keys mapped on load and reset); `memos_enabled` added; `thought_todo_max_pending` renamed to `memos_max_items`; retired `thought_todo_*` keys ignored on load. New `/api/memos` CRUD routes and redesigned Monitor `备忘录` card with header `新增` button, aligned `edit`/`trash` ghost icons, secondary `<Dialog>` modal, and `<ConfirmDialog>`.

## Pending maintainer observation

- Restart root `Aureus.exe` and verify the console stays responsive as historical image indexing runs. Check that subsequent supported pictures receive indexes.
- Startup reached `0032_memos`. Confirm the D501 migration results (legacy `intent IS NOT NULL` rows cleared, ordinary thoughts and `findings` links preserved).
- On Overview and Monitor, verify the card titled `念头` shows decaying short-term thoughts, and the redesigned `备忘录` card keeps `新增` in the header bar with aligned `edit`/`trash` icon buttons per row, a secondary modal for add/edit, and delete confirmation.
- Check Settings under `主动行为 -> 提醒、承诺、念头与备忘录` for the renamed `thoughts_*` / `memos_*` fields.
- Previous 3.275 observation items remain open ([3.275](tasks/3.275.md#acceptance-review)). The next decision is D502. The roadmap has 419 of 420 lines.

## Release evidence and pitfalls

- `docs/10-decisions.md` must preserve pure CRLF line endings.
- `migrations/env.py` enables `PRAGMA foreign_keys=ON`; do not rebuild `open_loops` without preserving `findings.open_loop_id`.
- Retain the [earlier measurements and deferred work](https://github.com/cookies524288/AureusBot-digital-life-project/blob/54e423ab42b6a5c8cdfb1b02b20df445eab29bff/docs/tasks/3.246-governance.md#explicitly-deferred--maintainer-owned) and [developer guide](11-dev-guide.md). Launcher restarts belong to the maintainer.
