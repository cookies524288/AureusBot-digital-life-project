"""表情向量空间及失败重试的存储。"""

import json
import math
from contextlib import closing
from datetime import datetime, timedelta

from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.emoji_store import (
    _RETRY_BASE_SECONDS,
    _RETRY_MAX_SECONDS,
    _REVIEW,
    _SENDABLE,
    EmojiCatalogStore,
)
from aureus.memory.emoji_types import (
    EmojiRecord,
    EmojiVectorAxis,
    EmojiVectorKind,
)


class EmojiVectorStore(EmojiCatalogStore):
    """保存向量、数据指纹与重试状态。"""

    def record_vector_retry(
        self,
        digest: str,
        kind: EmojiVectorKind,
        axis: EmojiVectorAxis,
        space: str,
        now: datetime,
        reason: str,
    ) -> None:
        """记录一次向量构建失败，按次数延长退避（D151）。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.record_vector_retry"
        ) as connection:
            row = connection.execute(
                """SELECT attempts FROM emoji_vector_retries
                   WHERE digest = ? AND kind = ? AND axis = ? AND space = ?""",
                (digest, kind, axis, space),
            ).fetchone()
            attempts = (int(row["attempts"]) if row is not None else 0) + 1
            delay = min(_RETRY_BASE_SECONDS * 2 ** (attempts - 1), _RETRY_MAX_SECONDS)
            retry_after = (now + timedelta(seconds=delay)).isoformat(timespec="microseconds")
            connection.execute(
                """INSERT INTO emoji_vector_retries VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(digest, kind, axis, space) DO UPDATE SET
                       attempts = excluded.attempts, retry_after = excluded.retry_after,
                       reason = excluded.reason""",
                (digest, kind, axis, space, attempts, retry_after, reason),
            )

    def clear_vector_retry(
        self, digest: str, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str
    ) -> None:
        """向量写入成功后删除对应退避记录。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.clear_vector_retry"
        ) as connection:
            connection.execute(
                """DELETE FROM emoji_vector_retries
                   WHERE digest = ? AND kind = ? AND axis = ? AND space = ?""",
                (digest, kind, axis, space),
            )

    def iter_vector_targets(
        self,
        kind: EmojiVectorKind,
        axis: EmojiVectorAxis,
        space: str,
        limit: int,
        *,
        now: datetime | None = None,
    ) -> list[EmojiRecord]:
        """按维度返回当前可发送且缺少向量的候选；给了时刻就跳过退避期内的条目。"""
        if kind == "tag" and axis not in {"emotion", "content"}:
            raise ValueError("标签向量必须指定 emotion 或 content 维度。")
        if kind == "image" and axis != "":
            raise ValueError("图片向量不使用标签维度。")
        candidates = self.candidates()
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                "SELECT digest FROM emoji_vectors WHERE kind = ? AND axis = ? AND space = ?",
                (kind, axis, space),
            ).fetchall()
            established = {row["digest"] for row in rows}
            retrying: set[str] = set()
            if now is not None:
                retrying = {
                    row["digest"]
                    for row in connection.execute(
                        """SELECT digest FROM emoji_vector_retries
                           WHERE kind = ? AND axis = ? AND space = ? AND retry_after > ?""",
                        (kind, axis, space, now.isoformat(timespec="microseconds")),
                    )
                }
        return [
            item
            for item in candidates
            if item.digest not in established
            and item.digest not in retrying
            and (kind != "tag" or item.vector_text(axis) is not None)
        ][:limit]

    def read_vector(
        self, digest: str, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str
    ) -> tuple[float, ...] | None:
        """读取精确类别和模型空间下的向量。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            row = connection.execute(
                """SELECT vector FROM emoji_vectors
                   WHERE digest = ? AND kind = ? AND axis = ? AND space = ?""",
                (digest, kind, axis, space),
            ).fetchone()
        return tuple(json.loads(row["vector"])) if row else None

    def read_vectors(
        self, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str
    ) -> dict[str, tuple[float, ...]]:
        """批量读取精确向量空间，不返回其他轴或类别。"""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                """SELECT digest, vector FROM emoji_vectors
                   WHERE kind = ? AND axis = ? AND space = ?""",
                (kind, axis, space),
            ).fetchall()
        return {row["digest"]: tuple(json.loads(row["vector"])) for row in rows}

    def write_vector(
        self,
        digest: str,
        kind: EmojiVectorKind,
        axis: EmojiVectorAxis,
        space: str,
        vector: tuple[float, ...],
        model: str = "",
        *,
        expected_text: str | None = None,
    ) -> bool:
        """写入已登记表情的向量；标签写入前再次验证文本版本。"""
        if kind == "tag" and axis not in {"emotion", "content"}:
            raise ValueError("标签向量必须指定 emotion 或 content 维度。")
        if kind == "image" and axis != "":
            raise ValueError("图片向量不使用标签维度。")
        if not vector or not all(math.isfinite(value) for value in vector):
            raise ValueError("向量必须为有限非空数字。")
        with write_transaction(
            self._database_file, operation="memory.emoji.write_vector"
        ) as connection:
            record = connection.execute(
                f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                    WHERE digest = ? AND {_SENDABLE}""",
                (digest,),
            ).fetchone()
            if record is None:
                return False
            emoji = self._record(record)
            if kind == "tag" and expected_text != emoji.vector_text(axis):
                return False
            connection.execute(
                """INSERT INTO emoji_vectors VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(digest, kind, axis, space) DO UPDATE SET
                       vector = excluded.vector, model = excluded.model,
                       updated_at = excluded.updated_at""",
                (
                    digest,
                    kind,
                    axis,
                    space,
                    json.dumps(vector),
                    model,
                    self._clock.now().timestamp(),
                ),
            )
        return True

    def clear_space(self, space: str) -> int:
        """清除已失效的标签或图片向量空间。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.clear_space"
        ) as connection:
            return connection.execute(
                "DELETE FROM emoji_vectors WHERE space = ?", (space,)
            ).rowcount

    def prune_vector_spaces(self, kind: EmojiVectorKind, spaces: tuple[str, ...]) -> int:
        """删除指定类别中不再可用的向量空间。"""
        with write_transaction(
            self._database_file, operation="memory.emoji.prune_spaces"
        ) as connection:
            if spaces:
                placeholders = ",".join("?" for _ in spaces)
                return connection.execute(
                    f"DELETE FROM emoji_vectors WHERE kind = ? AND space NOT IN ({placeholders})",
                    (kind, *spaces),
                ).rowcount
            return connection.execute("DELETE FROM emoji_vectors WHERE kind = ?", (kind,)).rowcount

    def vector_digests(self, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str) -> set[str]:
        """Read persisted membership without decoding vector payloads."""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            return {
                row["digest"]
                for row in connection.execute(
                    "SELECT digest FROM emoji_vectors WHERE kind = ? AND axis = ? AND space = ?",
                    (kind, axis, space),
                )
            }

    def vector_coverage(
        self, kind: EmojiVectorKind, axis: EmojiVectorAxis, space: str
    ) -> tuple[int, int]:
        """返回已建数和有本地原件的当前可发送候选数。"""
        candidates = self.candidates()
        eligible = {
            item.digest
            for item in candidates
            if kind == "image" or item.vector_text(axis) is not None
        }
        return len(eligible & self.vector_digests(kind, axis, space)), len(eligible)
