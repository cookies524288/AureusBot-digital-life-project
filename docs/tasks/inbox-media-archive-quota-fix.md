# Fix: Inbox Media Archive Quota Exhaustion (`[Errno 28] 会话图片归档总量已达上限`)

Status: Complete
Design: D363 (`docs/10-decisions.md`), D311 (`docs/10-decisions.md`)

## Read First

- `docs/10-decisions.md` (D363: Persist Session Media and QQ Avatars)
- `docs/14-user-data.md` (Platform session media retention and size limits)
- `aureus/heartbeat/inbox_media_archive.py`
- `aureus/channels/qq_attachments.py`
- `aureus/cli/worker.py`

## Goal and Acceptance

Prevent inbox image archival quota exhaustion from crashing the worker process and locking the console into a permanent non-recoverable `[Errno 28] 会话图片归档总量已达上限` error state.

Acceptance criteria:
1. `InboxMediaArchive.save()` automatically runs periodic retention cleanup for expired unlinked assets and evicts old assets (unlinked first, then oldest linked local copies with `available=0` while preserving DB links) when `used + len(data) > total_bytes`.
2. A single image exceeding `total_bytes` is rejected with `OSError(errno.ENOSPC, "会话图片归档总量已达上限")` without evicting existing archived files.
3. `QQAttachments.read()` catches `(OSError, SQLiteError, ValueError)` from `archive.save()`, logs a warning, and still returns the downloaded image `(bytes, mime)` when authorization checks pass.
4. `aureus.cli.worker.main()` classifies `OSError` raised after worker startup (`state.started == True`) as `"runtime"` (`EXIT_UNEXPECTED`) with traceback logging rather than non-recoverable `"config"` (`WORKER_CONFIG_EXIT_CODE`).

## Root Cause Analysis

1. `InboxMediaArchive.save()` (`aureus/heartbeat/inbox_media_archive.py`) raised `OSError(errno.ENOSPC, "会话图片归档总量已达上限")` whenever `used + len(data) > self._total_bytes` (default 1024 MiB). `InboxMediaArchive.cleanup()` was never called in production, and even when called it only removed unlinked assets past `retention_days` without evicting old local copies when active `inbox_messages` kept links.
2. `QQAttachments.read()` (`aureus/channels/qq_attachments.py`) called `await asyncio.to_thread(archive.save, original, attachment, *media)` without catching `(OSError, SQLiteError, ValueError)`, causing any archive write failure to abort reading an already-downloaded image and propagate to callers.
3. The uncaught `OSError(ENOSPC)` from `inbox_media.read()` crashed the `aureus-heartbeat` task in `aureus/cli/worker.py`.
4. `aureus/cli/worker.py` caught `OSError` in the startup `"config"` fatal handler (`WORKER_CONFIG_EXIT_CODE`) without logging a traceback. `HostSupervisor` treated `"config"` as non-recoverable (refusing to restart), set `state = "failed"` and `error = "[Errno 28] 会话图片归档总量已达上限"`, and `aureus/host/proxy.py` returned HTTP 503 with that message for every API request (including `/api/overview` and `/api/timeline`).

## Change Summary

- `aureus/heartbeat/inbox_media_archive.py`: Add periodic retention cleanup (`_next_cleanup` / `_cleanup_expired_unlinked`) and two-pass quota eviction (`_evict_for_space`) inside `save()`; reject single images larger than `total_bytes` before evicting.
- `aureus/channels/qq_attachments.py`: Catch `(OSError, SQLiteError, ValueError)` around `archive.save()` in `QQAttachments.read()`, log a warning, and continue returning the downloaded media if authorized.
- `aureus/cli/worker.py`: Track `started: bool = False` on `_WorkerState`, set `state.started = True` once `state.ready = True` in `_serve_worker`, and split `OSError` handling in `main()` into pre-startup `"config"` vs post-startup `"runtime"` (`EXIT_UNEXPECTED` with traceback).
- `docs/14-user-data.md`: Document retention cleanup and quota eviction behavior for platform session media.
- `tests/heartbeat/test_inbox_media_archive.py`: Add tests for quota eviction order, single-image-over-total rejection, and periodic cleanup during `save()`.
- `tests/channels/test_qq_attachments.py`: Add tests for `QQAttachments.read()` fault isolation on `archive.save()` failures and post-failure authorization checks.
- `tests/cli/test_worker_errors.py`: Add tests for pre-startup vs post-startup `OSError` classification in `aureus.cli.worker.main()`.

## Interfaces

- `InboxMediaArchive._cleanup_expired_unlinked(self, connection: Connection, now: datetime) -> None`
- `InboxMediaArchive._evict_for_space(self, connection: Connection, exclude_digest: str, used: int, target_used: int) -> int`
- `_WorkerState.started: bool = False`
- `_run_worker(args: argparse.Namespace, token: str, *, state: _WorkerState | None = None) -> int`

## Behavioral Details and Edge Cases

- **Periodic cleanup in `save()`**: Run `_cleanup_expired_unlinked` at most once per day (`self._next_cleanup = now + timedelta(days=1)`) using `self._clock.now()`.
- **Single image exceeding `total_bytes`**: If `len(data) > self._total_bytes`, raise `OSError(errno.ENOSPC, "会话图片归档总量已达上限")` immediately without evicting any existing assets.
- **Two-pass eviction when `used + len(data) > self._total_bytes`**:
  - Pass 1: Delete unlinked assets (`NOT EXISTS (SELECT 1 FROM inbox_media_links ...)`) ordered by `saved_at ASC, rowid ASC` (delete file + DB row; subtract `size` from `used` if `available`).
  - Pass 2: If `used > target_used`, evict oldest linked local copies (`available=1`) ordered by `saved_at ASC, rowid ASC` by unlinking the file and setting `available=0` while preserving `inbox_media_assets` and `inbox_media_links` rows so platform `file_id` re-download remains possible.
- **Fault-isolated `QQAttachments.read()`**: If `archive.save()` raises `(OSError, SQLiteError, ValueError)`, log a warning with `original.id`, error type, and message, then still verify `self._allows(perception)` and `lookup()` before returning `media`.
- **Worker `OSError` classification**: Only treat `OSError` as `"config"` (`WORKER_CONFIG_EXIT_CODE`) if `not state.started`; once `state.started` is `True`, log the traceback and emit `"runtime"` (`EXIT_UNEXPECTED`) so `HostSupervisor` can recover via restart.

## Tests

- `tests/heartbeat/test_inbox_media_archive.py`:
  - `test_archive_evicts_unlinked_then_oldest_linked_when_total_limit_reached`
  - `test_archive_rejects_single_image_larger_than_total_limit_without_evicting`
  - `test_archive_runs_periodic_cleanup_during_save`
- `tests/channels/test_qq_attachments.py`:
  - `test_read_returns_media_when_archive_save_fails`
  - `test_read_respects_authorization_when_archive_save_fails`
- `tests/cli/test_worker_errors.py`:
  - `test_main_classifies_pre_startup_oserror_as_config`
  - `test_main_classifies_post_startup_oserror_as_runtime`

## Substeps

1. Write this task document.
2. Implement automatic cleanup and eviction in `aureus/heartbeat/inbox_media_archive.py`.
3. Isolate `archive.save()` failures in `aureus/channels/qq_attachments.py`.
4. Fix post-startup `OSError` classification in `aureus/cli/worker.py`.
5. Update `docs/14-user-data.md`.
6. Add unit tests in `tests/heartbeat/test_inbox_media_archive.py`, `tests/channels/test_qq_attachments.py`, and `tests/cli/test_worker_errors.py`.
7. Run pytest, ruff, pyright, and `scripts/check_docs_hygiene.py`.
8. Commit and push to `origin main`.

## Self-Check

- [x] `uv run pytest tests/heartbeat/test_inbox_media_archive.py tests/channels/test_qq_attachments.py tests/channels/test_qq_media.py tests/cli/test_worker_errors.py tests/web/test_resource_api.py tests/host/test_health.py` passes (`37 passed`).
- [x] `uv run ruff check aureus/heartbeat/inbox_media_archive.py aureus/channels/qq_attachments.py aureus/cli/worker.py tests/heartbeat/test_inbox_media_archive.py tests/channels/test_qq_attachments.py tests/cli/test_worker_errors.py` passes (`All checks passed!`).
- [x] `uv run ruff format --check aureus/heartbeat/inbox_media_archive.py aureus/channels/qq_attachments.py aureus/cli/worker.py tests/heartbeat/test_inbox_media_archive.py tests/channels/test_qq_attachments.py tests/cli/test_worker_errors.py` passes (`6 files already formatted`).
- [x] `uv run pyright aureus/heartbeat/inbox_media_archive.py aureus/channels/qq_attachments.py aureus/cli/worker.py` passes (`0 errors, 0 warnings, 0 informations`).
- [x] `uv run python scripts/check_docs_hygiene.py` passes (`[docs-hygiene] 全部核心文档检查通过。`).

## Known Pitfalls

- New Python files must use LF line endings.
- Do not read or modify `aureus_home/`, `.env`, `secrets.vault`, or `secrets.key`.
- Pushing to GitHub requires local proxy `127.0.0.1:7897`.

## Out of Scope

- Adding new console UI settings for `inbox_media_total_megabytes` (remains a `FILE_ONLY_FIELD`).
- Modifying `HostSupervisor` fatal-category policies.
- Changing `docs/10-decisions.md` (already governed by D363).

## Open Design Questions

None.

## Acceptance Review

All 37 focused tests (`test_inbox_media_archive.py`, `test_qq_attachments.py`, `test_qq_media.py`, `test_worker_errors.py`, `test_resource_api.py`, `test_health.py`), Ruff lint and format checks, Pyright type checks (`0 errors`), and `check_docs_hygiene.py` passed. The fix enforces D363's quota/retention contract by evicting unlinked and oldest linked local copies when full, isolates `QQAttachments.read()` from archive write failures, and prevents post-startup `OSError` from being misclassified as a non-recoverable `"config"` error.
