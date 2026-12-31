"""Bind settings writes and resets to the memo versions reviewed in the console (D508)."""

import asyncio
import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from aureus.agenda.memos import MemoCapacityPreview, MemoCleanupError, MemoStore, MemoUnavailable
from aureus.common import RuntimeConfig
from aureus.common.async_cleanup import wait_for_cleanup

from .api_contracts import (
    MemoCapacityReview,
    MemoSummary,
    RuntimeEditRequest,
    RuntimeResetRequest,
    RuntimeResetScope,
    RuntimeRestoreRequest,
)
from .config_files import ConfigService, RuntimeUpdate, runtime_field_names
from .config_reset import MEMO_LIMIT, RETENTION_WARNINGS, RuntimeConflictError
from .core_bridge import Bridge, BridgeError, CoreTimeout

logger = logging.getLogger(__name__)
type Submission = RuntimeEditRequest | RuntimeRestoreRequest | RuntimeResetRequest
type SaveSettings = Callable[[], tuple[dict[str, Any], RuntimeUpdate | None]]


async def apply_saved_runtime(
    service: ConfigService, bridge: Bridge, update: RuntimeUpdate
) -> None:
    """文件已经写入，不能把过桥异常描述为写入失败或提示重试。"""
    try:
        await service.apply_runtime(bridge, update)
    except BridgeError as error:
        status = 504 if isinstance(error, CoreTimeout) else 503
        raise HTTPException(
            status, "设置已保存，无法确认即时生效结果，请刷新查看运行值。"
        ) from error


def _review_required(message: str = "请重新预览备忘录清单，核对后再确认。") -> HTTPException:
    return HTTPException(409, detail={"code": "memo_capacity_review_required", "message": message})


@contextmanager
def _review_access() -> Iterator[None]:
    try:
        yield
    except MemoUnavailable as error:
        raise _review_required(str(error)) from error
    except sqlite3.Error as error:
        raise HTTPException(503, "暂时无法读取备忘录，请稍后重新预览。") from error


def _snapshot(saved: int, preview: MemoCapacityPreview) -> str:
    contents = (
        saved,
        preview.active_limit,
        preview.target_limit,
        preview.count,
        [(memo.id, memo.revision) for memo in preview.candidates],
    )
    return hashlib.sha256(json.dumps(contents).encode()).hexdigest()


def _reset_target(preview: dict[str, Any]) -> int | None:
    for change in preview["changes"]:
        if change["key"] == MEMO_LIMIT:
            return change["after"]
    return None


@dataclass
class _Receipt:
    response: dict[str, Any]
    update: RuntimeUpdate | None
    capacity_changed: bool = False
    cleanup_error: MemoCleanupError | None = None


@dataclass(frozen=True)
class MemoCapacity:
    """Run under ConfigService.write_lock. Only Agenda can serialize and remove memos."""

    service: ConfigService
    require_access: Callable[[], None]
    notify: Callable[[str], None]
    bridge: Bridge

    def _available_store(self) -> MemoStore | None:
        settings = self.service.runtime.heartbeat
        store = self.service.memos
        if settings.roleplay_mode or not settings.memos_enabled or not store or not store.enabled:
            return None
        return store

    def preview(self, target: int) -> MemoCapacityReview:
        """Bind the review to the active store and the current on-disk limit."""
        self.require_access()
        store = self._available_store()
        if store is None:
            raise _review_required("当前无法查看备忘录，请启用备忘录并重新预览。")
        saved = self.service.read_runtime()[1].heartbeat.memos_max_items
        with _review_access():
            preview = store.preview_capacity(target)
        self.require_access()
        return MemoCapacityReview(
            saved_limit=saved,
            active_limit=preview.active_limit,
            target_limit=preview.target_limit,
            count=preview.count,
            candidates=[MemoSummary.model_validate(memo) for memo in preview.candidates],
            snapshot=_snapshot(saved, preview),
        )

    def preview_reset(self, scope: RuntimeResetScope) -> dict[str, Any]:
        """Derive the target from the selected overrides in the validated reset."""
        preview = self.service.preview_runtime_reset(scope.fields, scope.protected)
        target = _reset_target(preview)
        if target is not None and target < self.service.runtime.heartbeat.memos_max_items:
            preview["memo_capacity"] = self.preview(target)
        return preview

    def prepare_edit(self, body: RuntimeEditRequest) -> dict[str, Any]:
        """Check active reductions even when the saved file already has the target value."""
        if MEMO_LIMIT in body.changes:
            raise HTTPException(422, "请在 heartbeat 分区内提交备忘录上限。")
        target = self._target(body)
        if target is not None and target < self.service.runtime.heartbeat.memos_max_items:
            if not body.memo_capacity_snapshot:
                raise _review_required()
            if not body.confirm_retention or body.expected is None:
                warning = RETENTION_WARNINGS[MEMO_LIMIT]
                raise RuntimeConflictError(warning + "请先确认缩短保留范围。")
        try:
            return self.service.changed_runtime(body.changes, body.expected, body.confirm_retention)
        except RuntimeConflictError as error:
            if body.memo_capacity_snapshot and body.expected is not None:
                saved = self.service.read_runtime()[1].heartbeat.memos_max_items
                if body.expected.get(MEMO_LIMIT) != saved:
                    raise _review_required() from error
            raise

    def _target(self, body: Submission) -> int | None:
        if isinstance(body, RuntimeEditRequest):
            return body.changes.get("heartbeat", {}).get("memos_max_items")
        if isinstance(body, RuntimeRestoreRequest):
            return RuntimeConfig().heartbeat.memos_max_items if body.field == MEMO_LIMIT else None
        if not body.protected or (body.fields is not None and MEMO_LIMIT not in body.fields):
            return None
        preview = self.service.preview_runtime_reset(body.fields, body.protected)
        return _reset_target(preview)

    def _apply(self, body: Submission, save: SaveSettings) -> _Receipt:
        target = self._target(body)
        snapshot = body.memo_capacity_snapshot
        if target is None:
            if snapshot is not None:
                raise _review_required()
            return _Receipt(*save())

        active = self.service.runtime.heartbeat.memos_max_items
        reduction = target < active
        cleanup = (
            snapshot is not None
            and target == active
            and isinstance(body, RuntimeEditRequest)
            and runtime_field_names(body.changes) == [MEMO_LIMIT]
        )
        if reduction or snapshot is not None:
            self.require_access()
            if not snapshot or not (reduction or cleanup):
                raise _review_required()
        if not cleanup and target == active:
            return _Receipt(*save())
        store = self._available_store()
        if store is None:
            if reduction or cleanup:
                raise _review_required("当前无法核对备忘录，请启用备忘录并重新预览。")
            return _Receipt(*save())

        receipt = _Receipt({}, None, capacity_changed=target != active)

        def save_reviewed(preview: MemoCapacityPreview) -> None:
            if active != preview.active_limit or self._available_store() is not store:
                raise _review_required()
            if reduction or cleanup:
                saved = self.service.read_runtime()[1].heartbeat.memos_max_items
                if (cleanup and saved != active) or snapshot != _snapshot(saved, preview):
                    raise _review_required()
                self.require_access()
            receipt.response, receipt.update = save()

        try:
            with _review_access():
                reviewed = store.apply_capacity(
                    target, save=save_reviewed, cleanup=reduction or cleanup
                )
        except MemoCleanupError as error:
            # The file is already committed. Preserve its activation and signal recovery to the UI.
            receipt.cleanup_error = error
        else:
            removed = len(reviewed.candidates) if reduction or cleanup else 0
            receipt.response["memos_removed"] = removed
            receipt.capacity_changed |= removed > 0
        self.service.memo_limit_applied()
        return receipt

    async def commit(self, body: Submission, save: SaveSettings) -> dict[str, Any]:
        """Keep the settings lock until the worker and its notifications finish on cancellation."""

        async def finish() -> dict[str, Any]:
            receipt = await asyncio.to_thread(self._apply, body, save)
            try:
                if receipt.update is not None:
                    await apply_saved_runtime(self.service, self.bridge, receipt.update)
            finally:
                self._notify_saved(receipt)
            if receipt.cleanup_error is not None:
                limit = self.service.runtime.heartbeat.memos_max_items
                raise HTTPException(
                    500,
                    detail={
                        "code": "memo_cleanup_incomplete",
                        "message": f"上限已保存为 {limit} 条，当前生效 {limit} 条。备忘录清理失败，"
                        "已保留全部条目，请重新预览后清理。",
                        "saved_limit": limit,
                        "active_limit": limit,
                    },
                ) from receipt.cleanup_error
            return receipt.response

        return await wait_for_cleanup(asyncio.create_task(finish()))

    def _notify_saved(self, receipt: _Receipt) -> None:
        for section, changed in (
            ("config", receipt.response["changed"]),
            ("memos", receipt.capacity_changed),
        ):
            if changed:
                try:
                    self.notify(section)
                except Exception as error:
                    logger.error(
                        "已提交设置，发送 %s 通知失败（%s）", section, type(error).__name__
                    )
