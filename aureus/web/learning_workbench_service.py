"""学习工作台宿主服务，适配 MaiBot 062d45c 的列表与维护契约。

来源 https://github.com/Mai-with-u/MaiBot/tree/062d45c/src/webui/routers，GPL-3.0。
资料和修改由 Aureus 权威存储负责；稳定编号与当前来源范围由宿主核定。
"""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Sequence
from datetime import datetime, timedelta
from typing import Any, Literal

from aureus.common import Clock
from aureus.memory import EmojiStore, LanguageContent, LanguageKind, LanguageStore
from aureus.memory.emoji import (
    EmojiFormat,
    EmojiRecord,
    EmojiReview,
    EmojiReviewResult,
    EmojiSort,
    EmojiStatus,
    EmojiVerdict,
)
from aureus.memory.language import LanguagePackageRow
from aureus.memory.language_matching import JargonStatus, LanguageAuthor, LanguageEntry
from aureus.memory.learning_workbench_ids import report_missing

_PAGE_STATUSES: dict[str, EmojiStatus] = {
    "known": "known",
    "unknown": "unknown",
    "adopted": "registered",
    "discarded": "banned",
}
_PAGE_FORMATS: dict[str, EmojiFormat] = {
    "png": "png",
    "jpeg": "jpeg",
    "gif": "gif",
    "webp": "webp",
}
_PAGE_REVIEWS: dict[str, EmojiReview] = {
    "unreviewed": "unreviewed",
    "approved": "approved",
    "rejected": "rejected",
}
JARGON_STATUSES = {
    "confirmed_jargon": "confirmed",
    "manual_jargon": "confirmed",
    "confirmed_not_jargon": "non_jargon",
    "pending": "candidate",
}


class LearningWorkbench:
    """每次操作重读权威资料与当前授权，不缓存另一份活跃资料。"""

    def __init__(
        self,
        language: LanguageStore | None,
        emojis: EmojiStore | None,
        clock: Clock,
        scopes: Callable[[], dict[str, str]],
        chat_targets: Callable[[], dict[str, dict[str, Any]]] | None = None,
        emoji_coverage: Callable[[], Awaitable[dict[str, object] | None]] | None = None,
        jargon_scopes: Callable[[set[str]], dict[str, str]] | None = None,
        *,
        invalidate: Callable[[str], None] | None = None,
    ) -> None:
        self.language, self.emojis, self.clock, self.scopes = language, emojis, clock, scopes
        self.chat_targets = chat_targets
        self.emoji_coverage = emoji_coverage
        self.jargon_scopes = jargon_scopes
        self._invalidate = invalidate

    def _notify_write(self, name: str) -> None:
        """在同步写操作提交后标记统计失效，生产回调可跨线程调用。"""
        if self._invalidate is not None:
            self._invalidate(name)

    def language_rows(self, kind: LanguageKind, *, removed: bool = False) -> list[LanguageEntry]:
        """维护者可浏览全局语料，审批和删除状态仍独立。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        return [
            entry
            for entry in self.language.entries(kind, include_disabled=True)
            if entry.is_removed == removed
        ]

    def language_payloads(
        self, kind: LanguageKind, *, removed: bool = False
    ) -> list[dict[str, Any]]:
        """投影原页面响应；审核字段只展示存量记录。"""
        entries = self.language_rows(kind, removed=removed)
        assert self.language is not None
        identifiers = self.language.workbench_ids(kind, (entry.entry_key for entry in entries))
        report_missing(kind.value, sum(entry.entry_key not in identifiers for entry in entries))
        entries = [entry for entry in entries if entry.entry_key in identifiers]
        metadata = self.language.workbench_metadata(kind)
        scopes = self.scopes()
        result = []
        for entry in entries:
            stamp = metadata.get(entry.entry_key, {}).get("created_at")
            if stamp is None:
                stamp = entry.created_at
            scope = (
                entry.learning_source or entry.restricted_scope or next(iter(entry.scope_keys), "")
            )
            common = {
                "id": identifiers[entry.entry_key],
                "entry_key": entry.entry_key,
                "is_enabled": entry.is_enabled,
                "is_removed": entry.is_removed,
                "chat_name": scopes.get(scope, "共享资料" if not scope else ""),
            }
            if kind == LanguageKind.EXPRESSION:
                result.append(
                    {
                        **common,
                        "situation": entry.detail,
                        "style": entry.text,
                        "chat_id": scope,
                        "last_active_time": stamp or 0,
                        "create_date": stamp,
                        "checked": entry.review_status == "approved",
                        "modified_by": None,
                    }
                )
            else:
                sessions = list(dict.fromkeys(key for key in (scope, *entry.scope_keys) if key))
                result.append(
                    {
                        **common,
                        "content": entry.text,
                        "meaning": entry.detail,
                        "session_id": scope,
                        "session_ids": sessions,
                        "chat_names": [scopes[key] for key in sessions if key in scopes],
                        "count": entry.count,
                        "is_jargon": entry.jargon_status == JargonStatus.CONFIRMED,
                        "jargon_status": entry.jargon_status,
                        "is_complete": bool(entry.detail),
                        "is_legacy_empty_meaning": not bool(entry.detail),
                        "is_global": not entry.pending_scope,
                        "created_by": entry.created_by or "AI",
                        "created_timestamp": stamp,
                        "updated_timestamp": None,
                    }
                )
        return result

    def expression_page(
        self,
        targets: Collection[str],
        search: str,
        offset: int,
        limit: int,
        *,
        ascending: bool,
        removed: bool,
    ) -> tuple[list[dict[str, Any]], int]:
        """交由语言库全局分页；当前授权仅用于显示已知来源的名称。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        rows, total = self.language.workbench_expression_page(
            targets, search, offset, limit, ascending=ascending, removed=removed
        )
        scopes = self.scopes()
        return [
            {
                "id": row.identifier,
                "entry_key": row.entry_key,
                "is_enabled": row.enabled,
                "is_removed": row.removed,
                "chat_id": row.scope,
                "chat_name": scopes.get(row.scope, "共享资料" if not row.scope else ""),
                "situation": row.detail,
                "style": row.text,
                "last_active_time": row.created_at or 0,
                "create_date": row.created_at,
                "checked": row.approved,
                "modified_by": None,
            }
            for row in rows
        ], total

    def jargon_page(
        self,
        targets: Collection[str],
        search: str,
        offset: int,
        limit: int,
        *,
        jargon_status: str | None = None,
        is_jargon: bool | None = None,
        is_global: bool | None = None,
        is_complete: bool | None = None,
        removed: bool = False,
        ascending: bool = False,
        created_by: LanguageAuthor | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """只将权威库当前页转换为工作台黑话响应。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        rows, total = self.language.workbench_jargon_page(
            targets,
            search,
            offset,
            limit,
            jargon_status=jargon_status,
            is_jargon=is_jargon,
            is_global=is_global,
            is_complete=is_complete,
            removed=removed,
            ascending=ascending,
            created_by=created_by,
        )
        scope_keys = {key for row in rows for key in (row.scope, *row.scope_keys) if key}
        scopes = {}
        if scope_keys:
            scopes = self.jargon_scopes(scope_keys) if self.jargon_scopes else self.scopes()
        items = []
        for row in rows:
            sessions = list(dict.fromkeys(key for key in (row.scope, *row.scope_keys) if key))
            items.append(
                {
                    "id": row.identifier,
                    "entry_key": row.entry_key,
                    "is_enabled": row.enabled,
                    "is_removed": row.removed,
                    "chat_name": scopes.get(row.scope, "共享资料" if not row.scope else ""),
                    "content": row.text,
                    "meaning": row.detail,
                    "session_id": row.scope,
                    "session_ids": sessions,
                    "chat_names": [scopes[key] for key in sessions if key in scopes],
                    "count": row.count,
                    "is_jargon": row.jargon_status == JargonStatus.CONFIRMED,
                    "jargon_status": row.jargon_status,
                    "is_complete": bool(row.detail),
                    "is_legacy_empty_meaning": not bool(row.detail),
                    "is_global": not row.pending_scope,
                    "created_by": row.created_by,
                    "created_timestamp": row.created_at,
                    "updated_timestamp": None,
                }
            )
        return items, total

    def language_target(self, kind: LanguageKind, identifier: int) -> LanguageEntry:
        """稳定编号在当前全局目录有效时指向一条可维护语料。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        keys = self.language.resolve_workbench_ids(kind, (identifier,))
        key = keys.get(identifier)
        if key is None:
            raise LookupError("找不到这条学习记录。")
        entry = next(
            (
                entry
                for entry in self.language.entries(kind, include_disabled=True)
                if entry.entry_key == key
            ),
            None,
        )
        if entry is None:
            raise LookupError("找不到这条学习记录。")
        if entry.is_removed:
            raise LookupError("这条学习记录已移除。")
        return entry

    def language_statistics(self, kind: LanguageKind) -> dict[str, Any]:
        """按全局语料统计，不把未知时间当成最近发生。"""
        rows = self.language_payloads(kind)
        conversations: Counter[str] = Counter()
        for row in rows:
            targets = [row["chat_id"]] if kind == LanguageKind.EXPRESSION else row["session_ids"]
            conversations.update(key for key in targets if key)
        common = {
            "total": len(rows),
            "chat_count": len(conversations),
            "top_chats": dict(
                sorted(conversations.items(), key=lambda item: (-item[1], item[0]))[:5]
            ),
            "disabled_count": sum(not row["is_enabled"] for row in rows),
        }
        if kind == LanguageKind.EXPRESSION:
            now = self.clock.now()
            earliest = (now - timedelta(days=7)).timestamp()
            latest = now.timestamp()
            return {
                **common,
                "recent_7days": sum(
                    row["create_date"] is not None and earliest <= row["create_date"] <= latest
                    for row in rows
                ),
            }
        return {
            **common,
            "confirmed_jargon": sum(row["jargon_status"] == JargonStatus.CONFIRMED for row in rows),
            "confirmed_not_jargon": sum(
                row["jargon_status"] == JargonStatus.NON_JARGON for row in rows
            ),
            "pending": sum(row["jargon_status"] == JargonStatus.CANDIDATE for row in rows),
            "manual_jargon": sum(
                row["created_by"] == "MANUAL" and row["is_jargon"] for row in rows
            ),
            "global_count": sum(row["is_global"] for row in rows),
            "complete_count": sum(row["is_complete"] for row in rows),
        }

    def language_chats(self, kind: LanguageKind) -> list[dict[str, Any]]:
        """显示当前可核实的来源标签和角色实际采用的学习、召回状态。"""
        targets = (
            self.chat_targets()
            if self.chat_targets is not None
            else {key: {"chat_name": name} for key, name in self.scopes().items()}
        )
        rows = self.language_payloads(kind)
        if not targets.keys() <= self.scopes().keys():
            raise PermissionError("来源授权已变化，请刷新后重试。")
        return [
            {
                "chat_id": key,
                "session_id": key,
                "platform": None,
                "is_group": False,
                "enable_learning": False,
                "use_expression": False,
                **target,
                "expression_count": sum(row.get("chat_id") == key for row in rows),
                "jargon_count": sum(key in row.get("session_ids", []) for row in rows),
            }
            for key, target in targets.items()
        ]

    def language_targets_for_maintenance(
        self, kind: LanguageKind, identifiers: Sequence[int]
    ) -> list[LanguageEntry]:
        """映射稳定编号并核验全局目录中的当前条目状态。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        mapping = self.language.resolve_workbench_ids(kind, identifiers)
        if any(mapping.get(identifier) is None for identifier in identifiers):
            raise LookupError("所选记录不存在。")
        keys = {mapping[identifier] for identifier in identifiers}
        entries = {
            entry.entry_key: entry for entry in self.language.entries(kind, include_disabled=True)
        }
        if not keys <= entries.keys():
            raise LookupError("所选记录已经移除或不存在。")
        if any(entries[key].is_removed for key in keys):
            raise LookupError("所选记录已经移除。")
        return [entries[key] for key in keys if key is not None]

    def language_keys_allowed(self, kind: LanguageKind, keys: Sequence[str]) -> bool:
        """在存储写事务中重验整批全局条目仍存在且可管理。"""
        if self.language is None:
            return False
        entries = {
            entry.entry_key: entry for entry in self.language.entries(kind, include_disabled=True)
        }
        return set(keys) <= entries.keys()

    def remove_language(self, kind: LanguageKind, identifiers: Sequence[int]) -> int | None:
        """整批复验并移除；返回已处理条数或状态冲突。"""
        if not identifiers:
            raise ValueError("请至少选择一条记录。")
        targets = self.language_targets_for_maintenance(kind, identifiers)
        keys = [entry.entry_key for entry in targets]
        assert self.language is not None
        if not self.language.set_removed(
            kind, keys, True, allowed=lambda: self.language_keys_allowed(kind, keys)
        ):
            return None
        self._notify_write("language_stats")
        return len(targets)

    def create_language(
        self, kind: LanguageKind, text: str, detail: str, scope: str | None, example: str = ""
    ) -> dict[str, Any]:
        """维护者明确创建的资料保存到同一语言库。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        if scope and scope not in self.scopes():
            raise ValueError("所选目标不是当前获准会话。")
        key = self.language.add_entry(
            kind,
            LanguageContent(text, detail, example),
            origin_scope=scope,
            recorded_at=self.clock.now(),
            allowed=lambda: not scope or scope in self.scopes(),
        )
        self._notify_write("language_stats")
        return next(item for item in self.language_payloads(kind) if item["entry_key"] == key)

    def import_language(
        self,
        kind: LanguageKind,
        rows: Sequence[LanguagePackageRow],
        scopes: Sequence[str],
        *,
        overwrite: bool = False,
        active: Callable[[], bool] = lambda: True,
    ) -> int:
        """将已由版本化解析器校验的记录写入当前资料库。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        targets = tuple(dict.fromkeys(scopes))
        if not set(targets) <= self.scopes().keys():
            raise ValueError("导入目标已撤权或不存在。")
        result = self.language.import_workbench_entries(
            kind,
            rows,
            targets,
            self.clock.now(),
            allowed=lambda: active() and set(targets) <= self.scopes().keys(),
            overwrite=overwrite,
        )
        if result is None:
            raise ValueError("导入来源已撤权；没有修改。")
        self._notify_write("language_stats")
        return result

    def import_legacy_expressions(
        self,
        groups: Sequence[tuple[Sequence[LanguagePackageRow], tuple[str, ...]]],
        recorded_at: datetime,
        active: Callable[[], bool],
    ) -> int | None:
        """按源会话分组导入，在写事务内复验登录和会话权限。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        scopes = {key for _, targets in groups for key in targets}
        added = self.language.import_workbench_entries(
            LanguageKind.EXPRESSION,
            (),
            (),
            recorded_at,
            allowed=lambda: active() and scopes <= self.scopes().keys(),
            groups=groups,
        )
        if added is not None:
            self._notify_write("language_stats")
        return added

    def export_language(
        self, kind: LanguageKind, identifiers: Sequence[int]
    ) -> list[dict[str, Any]]:
        """只导出当前存在且未移除的指定语料。"""
        entries = [self.language_target(kind, identifier) for identifier in identifiers]
        assert self.language is not None
        return self.language.workbench_exports(
            kind,
            [entry.entry_key for entry in entries],
            allowed=lambda: True,
        )

    def update_language(
        self,
        kind: LanguageKind,
        identifier: int,
        text: str | None,
        detail: str | None,
        is_enabled: bool | None = None,
    ) -> dict[str, Any]:
        """正文和启用状态可维护；客户端不能改写来源元数据。"""
        entry = self.language_target(kind, identifier)
        assert self.language is not None
        content = None
        if text is not None or detail is not None:
            content = LanguageContent(
                entry.text if text is None else text,
                entry.detail if detail is None else detail,
                entry.example,
            )
        if not self.language.update_entry(kind, entry.entry_key, content, is_enabled):
            raise LookupError("条目已变化。")
        self._notify_write("language_stats")
        return next(item for item in self.language_payloads(kind) if item["id"] == identifier)

    def classify_jargons(
        self, identifiers: Sequence[int], verdict: bool, session_active: Callable[[], bool]
    ) -> int:
        """整批复验后写入黑话定性；义项仍来自已保存正文。"""
        keys = [
            entry.entry_key
            for entry in self.language_targets_for_maintenance(LanguageKind.JARGON, identifiers)
        ]
        assert self.language is not None
        status = JargonStatus.CONFIRMED if verdict else JargonStatus.NON_JARGON
        changed = self.language.classify_jargons(
            keys,
            status,
            self.clock.now(),
            allowed=lambda: (
                session_active() and self.language_keys_allowed(LanguageKind.JARGON, keys)
            ),
        )
        if changed is None:
            raise LookupError("所选黑话已变化。")
        self._notify_write("language_stats")
        return changed

    def disable_session_language(
        self,
        scope: str,
        *,
        active: Callable[[], bool] = lambda: True,
    ) -> tuple[int, int]:
        """停用指定会话下全部已启用的表达方式与黑话，保留原件并刷新统计。"""
        if self.language is None:
            raise ValueError("学习功能当前关闭。")
        normalized = scope.strip()
        if not normalized:
            raise ValueError("请选择要停用的会话。")
        counts = self.language.disable_scope_language(normalized, allowed=active)
        if counts is None:
            raise PermissionError("登录状态已变化，没有修改。")
        self._notify_write("language_stats")
        return counts

    def emoji_page(
        self,
        *,
        search: str,
        page: int,
        page_size: int,
        status: str | None,
        review: str | None,
        format: str | None,
        sort: EmojiSort,
        ascending: bool,
        removed: bool = False,
        is_registered: bool | None = None,
        is_banned: bool | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """按数据库筛选与分页只映射当前页，文件格式来自入库记录。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        status_filter: EmojiStatus = ""
        if status:
            status_filter = _PAGE_STATUSES.get(status, "")
            if not status_filter:
                return [], 0
        review_filter: EmojiReview | Literal[""] = ""
        if review:
            review_filter = _PAGE_REVIEWS.get(review, "")
            if not review_filter:
                return [], 0
        format_filter: EmojiFormat = ""
        if format:
            format_filter = _PAGE_FORMATS.get(format.lower(), "")
            if not format_filter:
                return [], 0
        entries, total = self.emojis.workbench_page(
            search,
            (page - 1) * page_size,
            page_size,
            status_filter,
            removed=removed,
            image_format=format_filter,
            sort=sort,
            ascending=ascending,
            review=review_filter,
            is_registered=is_registered,
            is_banned=is_banned,
        )
        return [self._emoji_payload(entry, identifier) for identifier, entry in entries], total

    def emoji_payload(self, identifier: int) -> dict[str, Any]:
        """按稳定编号读取并映射单条表情。"""
        return self._emoji_payload(self.emoji_target(identifier), identifier)

    @staticmethod
    def _emoji_payload(entry: EmojiRecord, identifier: int) -> dict[str, Any]:
        """路径字段只给同源媒体 URL，避免公开本机实际路径。"""
        return {
            "id": identifier,
            "entry_key": entry.entry_key,
            "full_path": f"/api/webui/emoji/{identifier}/thumbnail?original=true",
            "format": (entry.media_type or "").removeprefix("image/"),
            "emoji_hash": entry.digest or "",
            "description": entry.description,
            "query_count": entry.collection_count,
            "usage_count": entry.use_count,
            "is_registered": entry.is_registered,
            "is_banned": entry.is_banned,
            "review": entry.review,
            "waiting_registration": entry.review == "approved" and not entry.is_registered,
            "registration_block_reason": "missing_description"
            if entry.review == "approved" and not entry.is_registered and not entry.description
            else None,
            "is_removed": entry.is_removed,
            "status": "discarded"
            if entry.is_banned
            else "adopted"
            if entry.is_registered
            else "known"
            if entry.description
            else "unknown",
            "emotion": ",".join(entry.tags) or None,
            "record_time": entry.collected_at or 0,
            "register_time": entry.collected_at if entry.is_registered else None,
            "last_used_time": entry.last_used_at,
        }

    def emoji_target(self, identifier: int) -> EmojiRecord:
        """反查并复验表情；已移除和不存在的目标不进入维护路径。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        keys = self.emojis.resolve_workbench_ids((identifier,))
        entry_key = keys.get(identifier)
        entry = self.emojis.catalog_entry(entry_key) if entry_key is not None else None
        if entry is None:
            removed = self.emojis.catalog_entry(entry_key, removed=True) if entry_key else None
            if removed is not None:
                raise LookupError("这张表情已移除。")
            raise LookupError("找不到这张表情。")
        return entry

    def find_emoji(self, identifier: int) -> EmojiRecord:
        """解析旧式整数编号，仅用于上传可能产生的待审批记录。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        keys = self.emojis.resolve_workbench_ids((identifier,))
        key = keys.get(identifier)
        entry = self.emojis.catalog_entry(key) if key else None
        if entry is None:
            raise LookupError("找不到这张表情。")
        return entry

    def set_emoji_removed(self, identifiers: Sequence[int], removed: bool) -> bool:
        """使用同一 EmojiStore 的可逆移除标记。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        keys = self.emojis.resolve_workbench_ids(identifiers)
        if any(identifier not in keys for identifier in identifiers):
            return False
        entry_keys = [keys[identifier] for identifier in identifiers]
        result = self.emojis.set_removed(entry_keys, removed)
        if result:
            self._notify_write("emoji_stats")
        return result

    def upload_emoji(
        self,
        data: bytes,
        *,
        description: str,
        tags: tuple[str, ...],
        is_registered: bool,
        allowed: Callable[[], bool],
    ) -> tuple[str, bool]:
        """保存上传的单张表情，批量上传同样逐张提交。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        result = self.emojis.upload(
            data,
            registration_description=description,
            tags=tags,
            is_registered=is_registered,
            allowed=allowed,
        )
        self._notify_write("emoji_stats")
        return result

    def update_emoji_catalog(
        self,
        digest: str,
        *,
        description: str | None = None,
        tags: tuple[str, ...] | None = None,
        is_registered: bool | None = None,
        is_banned: bool | None = None,
    ) -> bool:
        """修改表情目录字段，登记和禁用也沿用此写入入口。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        updated = self.emojis.update_catalog(
            digest,
            description=description,
            tags=tags,
            is_registered=is_registered,
            is_banned=is_banned,
        )
        if updated:
            self._notify_write("emoji_stats")
        return updated

    def review_emoji(self, digest: str, verdict: EmojiVerdict) -> EmojiReviewResult | None:
        """保存审批和由它产生的登记状态。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        result = self.emojis.review_catalog(digest, verdict)
        if result is not None:
            self._notify_write("emoji_stats")
        return result

    def emoji_counts(self) -> dict[str, Any]:
        """使用目录存储返回真实计数。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        return self.emojis.catalog_counts()

    def emoji_format_counts(self) -> dict[str, int]:
        """只统计原件仍可读的格式；移除、禁用和审批状态不改变全库口径。"""
        if self.emojis is None:
            raise ValueError("表情库当前关闭。")
        return self.emojis.catalog_format_counts()

    async def emoji_stats(self) -> dict[str, Any]:
        """组合权威目录计数、格式与可发送候选数，不读取原图或向量。"""
        counts = await asyncio.to_thread(self.emoji_counts)
        formats = await asyncio.to_thread(self.emoji_format_counts)
        candidate_count = (
            await asyncio.to_thread(self.emojis.candidate_count) if self.emojis is not None else 0
        )
        return {**counts, "formats": formats, "candidate_count": candidate_count}

    async def emoji_vector_coverage(self) -> dict[str, Any]:
        """按需读取当前运行模型下的向量覆盖及可发送候选数。"""
        coverage = await self.emoji_coverage() if self.emoji_coverage else None
        candidate_count = (
            coverage["candidate_count"]
            if coverage is not None
            else await asyncio.to_thread(self.emojis.candidate_count)
            if self.emojis is not None
            else 0
        )
        return {
            "candidate_count": candidate_count,
            "vector_coverage": coverage,
        }
