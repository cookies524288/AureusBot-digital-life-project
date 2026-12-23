# Separate Short-Term Autonomous Thoughts from Long-Term Manual Memos (D501)

Status: Complete
Design: D501 (docs/10-decisions.md)

## Read First

- [D501](../10-decisions.md#d501--separate-short-term-autonomous-thoughts-from-long-term-manual-memos-2026-12-23)
- [D343, D344, D375, D395](../decisions-archive-d301-d400.md)
- [D432](../decisions-archive-d401-d500.md) (shared memory / no cross-session isolation; non-disclosure reminder)
- [D442](../decisions-archive-d401-d500.md) (autonomous reflection source liveness)
- Existing code:
  - `aureus/agenda/open_loops.py` (to be replaced by `aureus/agenda/thoughts.py`)
  - `aureus/heartbeat/open_loop_runtime.py` (to be replaced by `aureus/heartbeat/thought_runtime.py`)
  - `aureus/heartbeat/associative_thoughts.py`
  - `aureus/heartbeat/planner_tool_catalog.py`, `planner_tool_queries.py`, `planner_slimming.py`, `subagent.py`
  - `aureus/core/open_loops_schema.py`, `post_baseline_schema.py`
  - `aureus/common/config_heartbeat_planning.py`, `aureus/common/config.py`, `aureus/web/config_reset.py`
  - `frontend/aureus-console/src/routes/impulse-panel.tsx`, `routes/monitor/monitor-view.tsx`, `routes/monitor/monitor.css`

## Goal and Acceptance

Separate the two overlapping concepts previously sharing `open_loops` into:
1. **Thoughts (`念头`)**: short-term, auto-generated only (exploration findings, nightly reflection, and idle associative thoughts), decaying by enthusiasm half-life, competing in idle impulse arbitration.
2. **Memos (`备忘录`)**: long-term, manually maintained notebook of ongoing work, never written by idle associative thoughts, no 3-day expiration, LRU-evicted by `updated_at` when over capacity, directly visible to the Planner (lobby and conversations), managed via core `manage_memos` tool (main Planner and subagents) and via a redesigned Monitor card with secondary create/edit modal and delete confirmation.

Acceptance criteria:
- Idle associative thoughts record `Thought` rows with passion `0.55` (skipped when `internal_only=True`, monologue still written) and never write memos (`test_associative_thoughts.py`).
- No manual thought tool exists (`manage_open_loops` removed from Planner and subagents); thoughts originate solely from automatic mechanisms (`test_subagent.py`, `test_memo_tool.py`, `test_impulse_arbiter.py`).
- `MemoStore` persists memos in SQLite table `memos`, does not expire by age, refreshes `updated_at` on edit, and evicts the least recently updated rows when exceeding `max_items` (`tests/agenda/test_memos.py`).
- `manage_memos` (`list`, `add`, `update`, `delete`) is a core tool on main Planner (lobby and conversation, including when `subagent=True`) and on subagents; bot writes reject prompt-injection phrases (`tests/heartbeat/test_memo_tool.py`, `tests/heartbeat/test_subagent.py`).
- Migration `0032_memos` creates `memos` + `idx_memos_updated` and deletes legacy `open_loops` rows where `intent IS NOT NULL`, preserving ordinary thoughts and `findings.open_loop_id` references (`tests/core/test_migrations.py`).
- Legacy config keys `heartbeat.open_loops_enabled`, `heartbeat.open_loops_max_active`, and `heartbeat.open_loops_decay_hours` map cleanly to `thoughts_*`; retired `thought_todo_retention_days` and `thought_todo_max_pending` are ignored on load (`tests/common/test_config.py`, `tests/web/test_config_api.py`).
- Web API exposes `GET /api/memos`, `POST /api/memos`, `PATCH /api/memos/{memo_id}`, `DELETE /api/memos/{memo_id}` with auth, CSRF same-origin check, disabled-state 409, missing 404, blank 422, and overview returns `thoughts`, `memos`, `memos_enabled` (`tests/web/test_memo_api.py`, `tests/web/test_overview_idle_choices.py`).
- Monitor card `备忘录 · N` has a single compact `新增` button (reusing `edit` icon) in the card header, cleanly aligned right-edge `edit` and `trash` ghost icon buttons per row, a secondary `<Dialog>` modal for create/edit, and `<ConfirmDialog>` for delete (`frontend/aureus-console/src/routes/monitor/memo-card.test.tsx`, `monitor.test.tsx`).

## Change Summary

- Docs: `docs/tasks/thoughts-and-memos.md`, `docs/10-decisions.md` (D501), `docs/handbook/{README,backend,behavior,frontend,config}.md`, `docs/handoff.md`.
- Schema & migration: `aureus/core/memos_schema.py`, `aureus/core/post_baseline_schema.py`, `migrations/versions/0032_memos.py`.
- Config & reset: `aureus/common/config_heartbeat_planning.py`, `aureus/common/config.py`, `aureus/web/config_reset.py`, `config/aureus.example.toml`, `scripts/handbook_config_translations_body_social.py`.
- Agenda: `aureus/agenda/thoughts.py` (replaces `open_loops.py`), `aureus/agenda/memos.py`, `aureus/agenda/findings.py`.
- Heartbeat: `aureus/heartbeat/thought_runtime.py` (replaces `open_loop_runtime.py`), `aureus/heartbeat/memo_runtime.py`, `aureus/heartbeat/associative_thoughts.py`, `impulse_arbiter.py`, `boredom_stimulation.py`, `impulse_runtime.py`, `exploration_runner.py`, `heartbeat_idle_tasks.py`, `idle_coordinator.py`, `heartbeat_outcomes.py`, `initiative_receipts.py`, `reflection_runtime.py`, `planner_slimming.py`, `planner_arguments.py`, `planner_tool_arguments.py`, `planner_navigation.py`, `planning.py`, `planner_reply.py`, `planner_tool_catalog.py`, `planner_tool_queries.py`, `subagent.py`, `conversation_round.py`, `planning_permissions.py`, `planning_request.py`, `proactive_coordinator.py`, `conversation_planning.py`, `heartbeat_navigation.py`, `heartbeat_rounds.py`, `deps.py`, `main_loop.py`, `aureus/core/runtime.py`.
- Web & API: `aureus/web/api_contracts.py`, `aureus/web/memo_api.py`, `aureus/web/app_context.py`, `aureus/web/app_compat.py`, `aureus/web/assemble.py`, `aureus/web/schema_app.py`, `aureus/web/server.py`, `aureus/web/timeline_api.py`, generated OpenAPI/TS types.
- Frontend: `frontend/aureus-console/src/lib/live-query.ts`, `routes/impulse-panel.tsx`, `routes/overview.tsx`, `routes/monitor/monitor-data.ts`, `routes/monitor/memo-card.tsx`, `routes/monitor/monitor-view.tsx`, `routes/monitor/monitor.css`, `routes/config/destinations.ts`, rebuilt `aureus/web/static/console/`.

## Interfaces

- `aureus.agenda.thoughts`: `ThoughtKind`, `ThoughtSource`, `ThoughtStatus`, `ThoughtDraft`, `Thought`, `ThoughtStore` (`list_active`, `completed_curiosity`, `current_curiosity`, `add_thought`, `close_thought`), `ASSOCIATIVE_THOUGHT_PASSION = 0.55`.
- `aureus.agenda.memos`: `MAX_MEMO_CONTENT = 200`, `DEFAULT_MEMO_MAX_ITEMS = 20`, `Memo`, `MemoStore` (`max_items`, `list_memos`, `add_memo`, `update_memo`, `delete_memo`).
- `aureus.heartbeat.thought_runtime`: `ThoughtRuntime` (`scoped_thoughts`, `overview_thoughts`, `select_impulse_candidate`, `start_thought`, `settle_exploration`, `record_delivered`, `record_completed`, `record_shared_finding`), `format_thoughts_prompt`.
- `aureus.heartbeat.memo_runtime`: `MemoOperation`, `MemoRuntime` (`enabled`, `list_memos`, `overview_memos`, `operate`), `format_memos_prompt`.
- Web HTTP routes: `GET /api/memos`, `POST /api/memos`, `PATCH /api/memos/{memo_id}`, `DELETE /api/memos/{memo_id}`.
- `GET /api/overview` fields: `thoughts`, `memos`, `memos_enabled`, `last_impulse`.

## Configuration

Under `[heartbeat]`:
- `thoughts_enabled: bool = true` (replaces `open_loops_enabled`)
- `thoughts_max_active: int = 8` (1..30, replaces `open_loops_max_active`)
- `thoughts_decay_hours: float = 48.0` (1..720, replaces `open_loops_decay_hours`)
- `memos_enabled: bool = true` (new independent switch)
- `memos_max_items: int = 20` (1..100, replaces `thought_todo_max_pending`; `thought_todo_retention_days` retired and silently ignored)

## Behavioral Details and Edge Cases

- Underlying SQLite table `open_loops` and FK column `findings.open_loop_id` (plus timeline metadata key `open_loop_id`) remain unchanged to preserve FK integrity and historical timeline links.
- `ThoughtStore` queries `open_loops` with `status = 'open' AND intent IS NULL AND internal_only = 0`.
- Associative thoughts with `internal_only=True` still append their monologue record but skip creating a `Thought`.
- Associative thoughts use `source="reflection"` and `thought_record_id=None`, preserving D442 reflection liveness checks (`row.thought_record_id if row.source == "reflection" else None`) without hiding associative thoughts.
- `MemoStore` never expires memos by age; `add_memo` and `list_memos` trim overflow beyond `max_items` by deleting the oldest `(updated_at ASC, id ASC)`.
- Bot memo writes check `allowed()` around thread I/O and reject prompt-injection phrases shared with `session_notes.py`.
- `MemoCard` renders cleanly in static SSR unit tests without requiring `QueryClientProvider`.

## Tests

- `tests/agenda/test_thoughts.py`, `tests/agenda/test_memos.py`
- `tests/core/test_migrations.py`
- `tests/core/test_runtime.py`, `tests/common/test_config.py`
- `tests/heartbeat/test_associative_thoughts.py`, `test_autonomous_reflection.py`, `test_exploration_flow.py`, `test_impulse_arbiter.py`, `test_inbox_reply_review.py`, `test_joint_background_motives.py`, `test_lobby_motive_receipts.py`, `test_subagent.py`, `test_unified_lobby_wakeup.py`, `test_memo_tool.py`
- `tests/web/test_memo_api.py`, `test_overview_idle_choices.py`, `test_config_api.py`, `test_timeline_api.py`, `test_no_direct_core_access.py`, `test_console_monitor.py`, `test_console_assets.py`
- `frontend/aureus-console/src/routes/impulse-panel.test.tsx`, `routes/monitor/monitor.test.tsx`, `routes/monitor/memo-card.test.tsx`

## Substeps

1. Write task document and record D501.
2. Add `memos` schema and Alembic migration `0032_memos`.
3. Update config fields, legacy mapping, resets, example config, and handbook translations.
4. Implement `ThoughtStore` and `MemoStore`; update `FindingStore`.
5. Implement `ThoughtRuntime`, `MemoRuntime`, associative thought integration, Planner/subagent wiring, and impulse/boredom/exploration updates.
6. Add `memo_api.py`, update `overview` contract and routes, regenerate OpenAPI/TS types.
7. Update Overview/Monitor UI with redesigned `MemoCard` (`edit`/`trash` icons, secondary modal, confirm dialog) and config destinations.
8. Update tests, handbooks, handoff, and rebuild console bundle.
9. Run full targeted verification, commit on `main`, and push.

## Self-Check

- [x] `uv run python scripts/export_openapi.py --check` (passed)
- [x] `uv run python scripts/export_handbook.py --check` (passed)
- [x] `uv run python scripts/check_docs_hygiene.py` (passed)
- [x] `uv run lint-imports` (11 kept, 0 broken)
- [x] `uv run ruff check` and `uv run ruff format --check` on touched Python files (0 errors)
- [x] `uv run pyright` on touched backend modules (0 errors)
- [x] Targeted `pytest` suites pass (958 passed across 24 test targets including `test_thoughts`, `test_memos`, `test_migrations`, `test_memo_tool`, `test_memo_api`, `test_impulse_arbiter`, `test_inbox_reply_review`, `test_planning_request`, `test_prompt_cache_stability`)
- [x] `npm run check` in `frontend/aureus-console` passes (92 files, 514 tests)
- [x] `uv run python scripts/build_console.py` succeeds (154 release files verified)

## Known Pitfalls

- `docs/10-decisions.md` must keep pure CRLF line endings (`\r\n`).
- `migrations/env.py` enables `PRAGMA foreign_keys=ON`; do not rebuild `open_loops`.
- `tests/web/test_no_direct_core_access.py` forbids touching `heartbeat` outside `bridge.call`; wire `MemoStore` via `WebStoreDeps.memos`.
- `renderToStaticMarkup(<OverviewCards ... />)` runs without `QueryClientProvider`; `MemoCard` must work without requiring React Query context during SSR.
- Push to GitHub via local proxy `http://127.0.0.1:7897`.

## Out of Scope

- Renaming the underlying SQLite table `open_loops`, FK column `findings.open_loop_id`, or timeline metadata key `open_loop_id`.
- Modifying `agenda_items` (promises/schedules) or `session_notes` (per-session rules).
- Making memos scoped/isolated per conversation (D432 keeps shared memory with non-disclosure reminders).

## Open Design Questions

None. All 7 design questions were resolved by the maintainer on 2026-12-23.

## Acceptance Review

Completed and verified on 2026-12-23:
- Short-term thoughts (`念头`) and persistent memos (`备忘录`) are cleanly separated across schema (`0032_memos`), config (with legacy mapping and retired-key drop), agenda stores (`ThoughtStore`, `MemoStore`), runtimes (`ThoughtRuntime`, `MemoRuntime`), Planner/subagent tools (`manage_memos` core tool, no `manage_open_loops`), Web API (`/api/memos`), overview contract, and Monitor UI (`MemoCard` with header `新增` button, aligned `edit`/`trash` icons, secondary `<Dialog>` modal, and `<ConfirmDialog>`).
- Verified `export_openapi.py --check`, `export_handbook.py --check`, `check_docs_hygiene.py`, `lint-imports` (11/11), `ruff`, `pyright` (0 errors), `npm run check` (92 files, 514 tests), `build_console.py` (154 files), and targeted backend pytest suites (958 passed).
- Pending maintainer observation after restarting root `Aureus.exe`.
