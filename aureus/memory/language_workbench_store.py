"""习得语言的人工整理、审核及素材包写入。"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from contextlib import closing, nullcontext
from datetime import datetime, timedelta
from hashlib import sha256
from sqlite3 import Connection
from typing import Any

from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.language_matching import (
    ExpressionReviewStatus,
    JargonStatus,
    LanguageEntry,
    normalize,
)
from aureus.memory.language_store import (
    MAX_REVIEW_REASON,
    ExpressionReview,
    LanguageContent,
    LanguageKind,
    LanguagePackageRow,
    LanguageSqlStore,
    _DeduplicateCandidate,
    _local_key,
)
from aureus.memory.learning_workbench_ids import identify as identify_workbench_ids


class LanguageWorkbenchStore(LanguageSqlStore):
    """保存人工修改及维护台的素材包。"""

    def curate_expression(
        self,
        source: LanguageEntry,
        keep: LanguageEntry | None,
        *,
        current: Callable[[list[LanguageEntry]], bool] | None = None,
        kind: LanguageKind = LanguageKind.EXPRESSION,
    ) -> bool:
        """复核原条目后停用重复表达，原件及各自证据继续保留。"""
        with write_transaction(self._path, operation="memory.language.curate_expression") as conn:
            entries = {entry.entry_key: entry for entry in self._catalog_entries(conn, kind)}
            if entries.get(source.entry_key) != source or (
                keep is not None and entries.get(keep.entry_key) != keep
            ):
                return False
            affected = [source] if keep is None else [source, keep]
            for entry in affected:
                if (
                    not entry.entry_key.startswith(('["observed",', "online:"))
                    or entry.original is not None
                    or entry.review_status not in (None, "pending")
                    or conn.execute(
                        f"SELECT 1 FROM language_{kind.value}_reviews WHERE entry_key=? "
                        "UNION SELECT 1 FROM language_usage WHERE entry_key=? "
                        "AND julianday(restored_at) > julianday(?)",
                        (
                            entry.entry_key,
                            entry.entry_key,
                            (self._clock.now() - timedelta(days=1)).isoformat(),
                        ),
                    ).fetchone()
                ):
                    return False
            if current is not None and not current(affected):
                return False
            if keep is not None:
                _merge_observed_evidence(conn, source.entry_key, keep.entry_key)
            conn.execute(
                "INSERT INTO language_edits(entry_key, is_enabled) VALUES (?, 0) "
                "ON CONFLICT(entry_key) DO UPDATE SET is_enabled=0",
                (source.entry_key,),
            )
        return True

    def deduplicate(self, kind: LanguageKind, limit: int | None = None) -> int:
        """合并本地重复语言条目并停用非保留项，不删除任何原件。"""
        if limit is not None and limit <= 0:
            return 0
        with write_transaction(self._path, operation="memory.language.deduplicate") as connection:
            removed = {
                row["entry_key"]
                for row in connection.execute("SELECT entry_key FROM language_removed")
            }
            review_table = (
                "language_expression_reviews"
                if kind == LanguageKind.EXPRESSION
                else "language_jargon_reviews"
            )
            protected = {
                row["entry_key"]
                for row in connection.execute(f"SELECT DISTINCT entry_key FROM {review_table}")
            }
            protected.update(
                row["entry_key"]
                for row in connection.execute(
                    "SELECT entry_key FROM language_usage "
                    "WHERE julianday(restored_at) > julianday(?)",
                    ((self._clock.now() - timedelta(days=1)).isoformat(),),
                )
            )
            candidates: list[_DeduplicateCandidate] = []
            for row in connection.execute(
                """SELECT entry.id, coalesce(edit.text, entry.text) AS text,
                          coalesce(edit.detail, entry.detail) AS detail, edit.is_enabled,
                          (SELECT count(*) FROM language_evidence WHERE entry_id = entry.id)
                              AS evidence_count
                   FROM language_entries AS entry LEFT JOIN language_edits AS edit
                       ON edit.entry_key = json_array('observed', entry.id)
                   WHERE entry.kind = ? ORDER BY entry.id""",
                (kind,),
            ):
                entry_key = _local_key("observed", row["id"])
                candidates.append(
                    _DeduplicateCandidate(
                        (normalize(row["text"]), normalize(row["detail"])),
                        entry_key,
                        row["id"],
                        False,
                        row["evidence_count"],
                        row["is_enabled"] != 0,
                        entry_key in removed,
                        entry_key in protected,
                    )
                )
            for row in connection.execute(
                """SELECT manual.id, coalesce(edit.text, manual.text) AS text,
                          coalesce(edit.detail, manual.detail) AS detail, edit.is_enabled
                   FROM language_manual AS manual LEFT JOIN language_edits AS edit
                       ON edit.entry_key = json_array('manual', manual.id)
                   WHERE manual.kind = ? ORDER BY manual.id""",
                (kind,),
            ):
                entry_key = _local_key("manual", row["id"])
                candidates.append(
                    _DeduplicateCandidate(
                        (normalize(row["text"]), normalize(row["detail"])),
                        entry_key,
                        None,
                        True,
                        0,
                        row["is_enabled"] != 0,
                        entry_key in removed,
                        entry_key in protected,
                    )
                )

            for entry in self._catalog_entries(connection, kind, include_disabled=True):
                if (
                    entry.entry_key.startswith("online:")
                    and entry.is_enabled
                    and not entry.is_removed
                    # Unsupported meanings can qualify independently in their original sessions.
                    and (kind != LanguageKind.JARGON or entry.detail.strip())
                ):
                    candidates.append(
                        _DeduplicateCandidate(
                            (normalize(entry.text), normalize(entry.detail)),
                            entry.entry_key,
                            int(entry.entry_key.removeprefix("online:")),
                            False,
                            entry.count,
                            True,
                            False,
                            entry.entry_key in protected,
                        )
                    )

            groups: dict[tuple[str, str], list[_DeduplicateCandidate]] = {}
            for candidate in candidates:
                groups.setdefault(candidate.group, []).append(candidate)
            disabled = 0
            for group in groups.values():
                if limit is not None and disabled >= limit:
                    break
                eligible = [
                    candidate
                    for candidate in group
                    if candidate.enabled and not candidate.removed and not candidate.protected
                ]
                if len(eligible) < 2:
                    continue
                winner = min(
                    eligible,
                    key=lambda candidate: (
                        not candidate.manual,
                        0 if candidate.manual else -candidate.evidence_count,
                        candidate.entry_id if candidate.entry_id is not None else 0,
                    ),
                )
                losers = [candidate for candidate in eligible if candidate != winner]
                if limit is not None:
                    losers = losers[: limit - disabled]
                for candidate in losers:
                    _merge_observed_evidence(connection, candidate.entry_key, winner.entry_key)
                    connection.execute(
                        """INSERT INTO language_edits
                           (entry_key, text, detail, example, is_enabled)
                           VALUES (?, NULL, NULL, NULL, 0)
                           ON CONFLICT(entry_key) DO UPDATE SET is_enabled = 0""",
                        (candidate.entry_key,),
                    )
                    disabled += 1
            return disabled

    def unused_candidates(self, kind: LanguageKind, limit: int, now: datetime) -> list[str]:
        """Preview the same candidates without touching language edits."""
        with closing(open_connection(self._path, read_only=True)) as conn:
            return self._unused_keys(conn, kind, limit, now)

    @staticmethod
    def _unused_keys(
        connection: Connection, kind: LanguageKind, limit: int, now: datetime
    ) -> list[str]:
        """停用尚无释义、从未被召回且未受人工关注的学习条目。"""
        if limit <= 0:
            return []
        review_table = (
            "language_expression_reviews"
            if kind == LanguageKind.EXPRESSION
            else "language_jargon_reviews"
        )
        restored_before = (now - timedelta(days=1)).isoformat()
        rows = connection.execute(
            f"""WITH candidates AS (
                       SELECT id, json_array('observed', id) AS entry_key, detail
                       FROM language_entries WHERE kind = :kind
                       UNION ALL
                       SELECT term.id, 'online:' || term.id,
                              CASE WHEN term.kind = 'expression' THEN term.detail ELSE coalesce((
                                  SELECT meaning FROM language_jargon_decisions
                                  WHERE term_id = term.id AND outcome IN ('accepted', 'similar')
                                  ORDER BY evidence_count DESC LIMIT 1
                              ), '') END
                       FROM language_online_terms AS term WHERE term.kind = :kind
                       AND NOT EXISTS (SELECT 1 FROM language_expression_quality_actions
                                       WHERE term_id = term.id AND action = 'withdrawn')
                    ) SELECT entry.entry_key FROM candidates AS entry
                    LEFT JOIN language_edits AS edit
                        ON edit.entry_key = entry.entry_key
                    LEFT JOIN language_usage AS usage
                        ON usage.entry_key = entry.entry_key
                    WHERE coalesce(edit.is_enabled, 1) = 1
                      AND trim(coalesce(edit.detail, entry.detail)) = ''
                      AND NOT EXISTS (
                          SELECT 1 FROM language_removed AS removed
                          WHERE removed.entry_key = entry.entry_key
                      )
                      AND coalesce(usage.use_count, 0) = 0
                      AND (usage.restored_at IS NULL OR usage.restored_at < :restored_before)
                      AND NOT EXISTS (
                          SELECT 1 FROM {review_table} AS review
                          WHERE review.entry_key = entry.entry_key
                      )
                    ORDER BY entry.id, entry.entry_key LIMIT :limit""",
            {"kind": kind, "restored_before": restored_before, "limit": limit},
        ).fetchall()
        return [row["entry_key"] for row in rows]

    def disable_unused(self, kind: LanguageKind, limit: int, now: datetime) -> int:
        """Apply legacy explicit cleanup to the preview candidate set."""
        with write_transaction(
            self._path, operation="memory.language.disable_unused"
        ) as connection:
            keys = self._unused_keys(connection, kind, limit, now)
            connection.executemany(
                """INSERT INTO language_edits
                   (entry_key, text, detail, example, is_enabled)
                   VALUES (?, NULL, NULL, NULL, 0)
                   ON CONFLICT(entry_key) DO UPDATE SET is_enabled = 0""",
                ((key,) for key in keys),
            )
            return len(keys)

    def workbench_metadata(self, kind: LanguageKind) -> dict[str, dict[str, object]]:
        """读取工作台实际记载的来源及时间，存量缺失值保持缺失。"""
        with closing(open_connection(self._path)) as connection:
            return {
                row["entry_key"]: dict(row)
                for row in connection.execute(
                    "SELECT * FROM learning_workbench_metadata WHERE kind = ?", (kind,)
                )
            }

    def workbench_exports(
        self, kind: LanguageKind, keys: Sequence[str], allowed: Callable[[], bool]
    ) -> list[dict[str, Any]]:
        """校验全组目标和授权后，导出本项目的 JSON 记录。"""
        with closing(open_connection(self._path)) as connection:
            connection.execute("BEGIN")
            if not allowed():
                raise PermissionError("来源已撤权。")
            entries = {
                entry.entry_key: entry
                for entry in self._catalog_entries(connection, kind, include_disabled=True)
            }
            if not set(keys) <= entries.keys():
                raise LookupError("所选内容已经变更。")
            result: list[dict[str, Any]] = []
            for key in dict.fromkeys(keys):
                entry = entries[key]
                if entry.is_removed:
                    raise LookupError("已移除条目不能导出。")
                if kind == LanguageKind.EXPRESSION:
                    result.append(
                        {
                            "situation": entry.detail,
                            "style": entry.text,
                            "content_list": json.dumps([entry.example] if entry.example else []),
                            "count": entry.count,
                            "last_active_time": None,
                            "create_time": None,
                            "checked": False,
                            "modified_by": None,
                        }
                    )
                else:
                    result.append(
                        {
                            "content": entry.text,
                            "meaning": entry.detail,
                            "count": entry.count,
                            "is_jargon": entry.jargon_status == JargonStatus.CONFIRMED,
                            "is_complete": bool(entry.detail),
                            "is_global": False,
                            "created_by": "MANUAL",
                        }
                    )
            return result

    def save_package(self, kind: LanguageKind, rows: Sequence[LanguagePackageRow]) -> int:
        """一次追加整包原件，不覆盖任何现有条目。"""
        with write_transaction(self._path, operation="memory.language.save_package") as connection:
            added = connection.executemany(
                """INSERT INTO language_package_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(digest) DO NOTHING""",
                (
                    (
                        row.digest,
                        kind,
                        row.content.text,
                        row.content.detail,
                        row.content.example,
                        row.count,
                        row.source_chat_name,
                        row.original,
                    )
                    for row in rows
                ),
            ).rowcount
            identify_workbench_ids(connection, kind, (f"package:{row.digest}" for row in rows))
            return added

    def package_recall_count(self, kind: LanguageKind, rows: Sequence[LanguagePackageRow]) -> int:
        """统计包中不同条目的复用资格，不修改原件；已有条目以当前状态为准。"""
        keys = {f"package:{row.digest}": row for row in rows}
        existing = {
            entry.entry_key: (
                entry.can_reference_jargon()
                if kind == LanguageKind.JARGON
                else entry.can_reference_expression()
            )
            for entry in self.entries(kind, include_disabled=True)
            if entry.entry_key in keys
        }
        return sum(
            existing[key] if key in existing else _approved_new_package(kind, row)
            for key, row in keys.items()
        )

    def import_workbench_entries(
        self,
        kind: LanguageKind,
        rows: Sequence[LanguagePackageRow],
        scopes: tuple[str, ...],
        recorded_at: datetime,
        allowed: Callable[[], bool],
        *,
        overwrite: bool = False,
        groups: Sequence[tuple[Sequence[LanguagePackageRow], tuple[str, ...]]] | None = None,
    ) -> int | None:
        """按明确选择原子导入；覆盖只写现有条目的内容层。"""
        with write_transaction(
            self._path, operation="memory.language.import_entries"
        ) as connection:
            if not allowed():
                return None
            return sum(
                self._apply_workbench_group(
                    connection, kind, items, targets, recorded_at, overwrite
                )
                for items, targets in (((rows, scopes),) if groups is None else groups)
            )

    def _apply_workbench_group(
        self,
        connection: Connection,
        kind: LanguageKind,
        rows: Sequence[LanguagePackageRow],
        scopes: tuple[str, ...],
        recorded_at: datetime,
        overwrite: bool,
    ) -> int:
        if rows:
            manual_keys = {
                _local_key("manual", row[0])
                for row in connection.execute(
                    "SELECT id FROM language_manual WHERE kind = ?", (kind,)
                )
            }
            existing = {
                (normalize(entry.text), normalize(entry.detail)): entry
                for entry in self._catalog_entries(connection, kind, include_disabled=True)
                if (
                    not scopes
                    and entry.package_source is None
                    and entry.learning_source is None
                    and entry.restricted_scope is None
                )
                or (
                    scopes
                    and set(scopes) == set(entry.scope_keys)
                    and entry.learning_source is None
                )
                or (entry.entry_key in manual_keys and scopes == (entry.learning_source,))
            }
            added = 0
            seen = set()
            for row in rows:
                content = row.content.validated(allow_empty_detail=kind == LanguageKind.JARGON)
                pair = (normalize(content.text), normalize(content.detail))
                if pair in seen:
                    continue
                seen.add(pair)
                if (entry := existing.get(pair)) is not None:
                    if overwrite and not entry.is_removed:
                        connection.execute(
                            """INSERT INTO language_edits VALUES (?, ?, ?, ?, NULL)
                               ON CONFLICT(entry_key) DO UPDATE SET text = excluded.text,
                               detail = excluded.detail, example = excluded.example""",
                            (entry.entry_key, content.text, content.detail, content.example),
                        )
                        identify_workbench_ids(connection, kind, (entry.entry_key,))
                        added += 1
                    continue
                identifier = (
                    connection.execute(
                        "INSERT INTO language_manual (kind, text, detail, example) "
                        "VALUES (?, ?, ?, ?) RETURNING id",
                        (kind, content.text, content.detail, content.example),
                    ).fetchone()[0]
                    if not scopes
                    else None
                )
                if scopes:
                    digest = sha256(json.dumps((row.digest, sorted(scopes))).encode()).hexdigest()
                    connection.execute(
                        "INSERT INTO language_package_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            digest,
                            kind,
                            content.text,
                            content.detail,
                            content.example,
                            row.count,
                            row.source_chat_name,
                            row.original,
                        ),
                    )
                    connection.executemany(
                        "INSERT INTO language_package_scopes VALUES (?, ?)",
                        ((digest, scope) for scope in scopes),
                    )
                    key = f"package:{digest}"
                else:
                    assert identifier is not None
                    key = _local_key("manual", identifier)
                    connection.execute(
                        "INSERT INTO learning_workbench_metadata VALUES (?, ?, NULL, ?)",
                        (kind, key, recorded_at.timestamp()),
                    )
                identify_workbench_ids(connection, kind, (key,))
                added += 1
            return added
        return 0

    def package_originals(self, kind: LanguageKind) -> dict[str, tuple[str, str]]:
        """供导出查找待映射条目的原始作用域标签和资源包字段。"""
        with closing(open_connection(self._path)) as connection:
            rows = connection.execute(
                "SELECT digest, source_chat_name, original FROM language_package_rows "
                "WHERE kind = ?",
                (kind,),
            )
            return {
                f"package:{row['digest']}": (row["source_chat_name"], row["original"])
                for row in rows
            }

    def package_scope(
        self,
        kind: LanguageKind,
        entry_key: str,
        conversation_keys: Sequence[str],
        *,
        confirm: bool,
    ) -> tuple[str, ...] | None:
        """返回原来的会话标记；确认只改维护元数据，不启停语料。"""
        prefix = "package:"
        if not entry_key.startswith(prefix):
            return None
        digest = entry_key.removeprefix(prefix)
        transaction = (
            write_transaction(self._path, operation="memory.language.package_scope")
            if confirm
            else closing(open_connection(self._path))
        )
        with transaction as connection, nullcontext() if confirm else connection:
            if not confirm:
                connection.execute("BEGIN")
            if (
                connection.execute(
                    "SELECT 1 FROM language_package_rows WHERE kind = ? AND digest = ?",
                    (kind, digest),
                ).fetchone()
                is None
            ):
                return None
            previous = tuple(
                row["conversation_key"]
                for row in connection.execute(
                    "SELECT conversation_key FROM language_package_scopes "
                    "WHERE digest = ? ORDER BY conversation_key",
                    (digest,),
                )
            )
            if confirm:
                connection.execute(
                    "DELETE FROM language_package_scopes WHERE digest = ?", (digest,)
                )
                connection.executemany(
                    "INSERT INTO language_package_scopes VALUES (?, ?)",
                    ((digest, key) for key in sorted(set(conversation_keys))),
                )
        return previous

    def set_removed(
        self,
        kind: LanguageKind,
        keys: Sequence[str],
        removed: bool,
        *,
        allowed: Callable[[], bool] | None = None,
    ) -> bool:
        """标记整批条目移除或恢复，不触碰原件及原有召回设置。"""
        with write_transaction(self._path, operation="memory.language.set_removed") as connection:
            if allowed is not None and not allowed():
                return False
            if not set(keys) <= {
                entry.entry_key
                for entry in self._read_entries(connection, kind, include_disabled=True)
            }:
                return False
            statement = (
                "INSERT OR IGNORE INTO language_removed VALUES (?)"
                if removed
                else "DELETE FROM language_removed WHERE entry_key = ?"
            )
            connection.executemany(statement, ((key,) for key in keys))
        return True

    def classify_jargons(
        self,
        keys: Sequence[str],
        status: JargonStatus,
        now: datetime,
        *,
        allowed: Callable[[], bool] = lambda: True,
    ) -> int | None:
        """锁定后复验整批条目，只记载真正变化的定性。"""
        with write_transaction(
            self._path, operation="memory.language.classify_jargons"
        ) as connection:
            entries = {
                entry.entry_key: entry
                for entry in self._catalog_entries(
                    connection, LanguageKind.JARGON, include_disabled=True
                )
                if not entry.is_removed
            }
            if not set(keys) <= entries.keys() or not allowed():
                return None
            return connection.executemany(
                """INSERT INTO language_jargon_reviews (entry_key, status, recorded_at)
                   VALUES (?, ?, ?)""",
                (
                    (key, status, now.isoformat())
                    for key in dict.fromkeys(keys)
                    if entries[key].jargon_status != status
                ),
            ).rowcount

    def review_expressions(
        self,
        keys: Sequence[str],
        status: ExpressionReviewStatus,
        reason: str,
        recorded_at: datetime,
    ) -> int:
        """为整批表达追加人工审核；任何目标不存在时不写入。"""
        reason = reason.strip()
        if status == ExpressionReviewStatus.REJECTED and not reason:
            raise ValueError("请填写拒绝理由。")
        if len(reason) > MAX_REVIEW_REASON:
            raise ValueError(f"审核理由最多 {MAX_REVIEW_REASON} 字。")
        targets = set(keys)
        with write_transaction(
            self._path, operation="memory.language.review_expressions"
        ) as connection:
            entries = self._read_entries(connection, LanguageKind.EXPRESSION, include_disabled=True)
            if not targets <= {entry.entry_key for entry in entries}:
                return 0
            timestamp = recorded_at.isoformat()
            connection.executemany(
                """INSERT INTO language_expression_reviews (entry_key, status, reason, recorded_at)
                   VALUES (?, ?, ?, ?)""",
                ((key, status, reason, timestamp) for key in targets),
            )
        return len(targets)

    def expression_reviews(self, entry_key: str) -> list[ExpressionReview]:
        """从新到旧读取单条表达的人工审核历史。"""
        with closing(open_connection(self._path)) as connection:
            rows = connection.execute(
                """SELECT status, reason, recorded_at FROM language_expression_reviews
                   WHERE entry_key = ? ORDER BY id DESC""",
                (entry_key,),
            )
            return [
                ExpressionReview(
                    ExpressionReviewStatus(row["status"]), row["reason"], row["recorded_at"]
                )
                for row in rows
            ]

    def update_entry(
        self,
        kind: LanguageKind,
        entry_key: str,
        content: LanguageContent | None,
        is_enabled: bool | None,
    ) -> bool:
        """保存指定条目的内容或启停覆盖，返回条目是否存在。"""
        if content is not None:
            content = content.validated(allow_empty_detail=kind == LanguageKind.JARGON)
        with write_transaction(self._path, operation="memory.language.update_entry") as connection:
            entry = next(
                (
                    entry
                    for entry in self._catalog_entries(connection, kind, include_disabled=True)
                    if entry.entry_key == entry_key
                ),
                None,
            )
            if entry is None:
                return False
            if entry.pending_scope and is_enabled:
                raise ValueError("包记录未达到复用条件，不能参与召回。")
            connection.execute(
                """INSERT INTO language_edits (entry_key, text, detail, example, is_enabled)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(entry_key) DO UPDATE SET
                       text = coalesce(excluded.text, text),
                       detail = coalesce(excluded.detail, detail),
                       example = coalesce(excluded.example, example),
                       is_enabled = coalesce(excluded.is_enabled, is_enabled)""",
                (
                    entry_key,
                    content.text if content else None,
                    content.detail if content else None,
                    content.example if content else None,
                    is_enabled,
                ),
            )
            if is_enabled and not entry.is_enabled:
                timestamp = self._clock.now().isoformat()
                connection.execute(
                    """INSERT INTO language_usage
                       (entry_key, first_used_at, last_used_at, use_count, restored_at)
                       VALUES (?, ?, ?, 0, ?)
                       ON CONFLICT(entry_key) DO UPDATE SET restored_at = excluded.restored_at""",
                    (entry_key, timestamp, timestamp, timestamp),
                )
        return True

    def disable_scope_language(
        self,
        scope: str,
        *,
        allowed: Callable[[], bool] | None = None,
    ) -> tuple[int, int] | None:
        """在同一写事务内停用指定会话下全部已启用的表达方式与黑话，保留原件与既有编辑。"""
        with write_transaction(
            self._path, operation="memory.language.disable_scope_language"
        ) as connection:
            if allowed is not None and not allowed():
                return None
            expression_keys: list[str] = []
            for entry in self._catalog_entries(
                connection, LanguageKind.EXPRESSION, include_disabled=True
            ):
                if entry.is_removed or not entry.is_enabled:
                    continue
                primary = (
                    entry.learning_source
                    or entry.restricted_scope
                    or next(iter(entry.scope_keys), "")
                )
                if primary == scope or (len(entry.scope_keys) == 1 and scope in entry.scope_keys):
                    expression_keys.append(entry.entry_key)
            jargon_keys: list[str] = []
            for entry in self._catalog_entries(
                connection, LanguageKind.JARGON, include_disabled=True
            ):
                if entry.is_removed or not entry.is_enabled:
                    continue
                scopes = {
                    key
                    for key in (entry.learning_source, entry.restricted_scope, *entry.scope_keys)
                    if key
                }
                if scope in scopes:
                    jargon_keys.append(entry.entry_key)
            all_keys = (*expression_keys, *jargon_keys)
            if all_keys:
                connection.executemany(
                    """INSERT INTO language_edits (entry_key, is_enabled)
                       VALUES (?, 0)
                       ON CONFLICT(entry_key) DO UPDATE SET is_enabled = 0""",
                    ((key,) for key in all_keys),
                )
        return len(expression_keys), len(jargon_keys)


def _merge_observed_evidence(connection: Connection, source: str, keep: str) -> None:
    """保留旧观察表的合并行为，在线来源证据留在原件。"""
    if source.startswith('["observed",') and keep.startswith('["observed",'):
        connection.execute(
            "INSERT OR IGNORE INTO language_evidence(entry_id, source_key) "
            "SELECT ?, source_key FROM language_evidence WHERE entry_id=?",
            (json.loads(keep)[1], json.loads(source)[1]),
        )


def _approved_new_package(kind: LanguageKind, package: LanguagePackageRow) -> bool:
    fields = json.loads(package.original)
    if kind == LanguageKind.EXPRESSION:
        return fields.get("checked") is True
    return (
        bool(package.content.detail.strip())
        and fields.get("is_jargon") is True
        and fields.get("aureus_jargon_status") != JargonStatus.CANDIDATE
    )
