"""Persist sticker recognition results, grouped tags and legacy scene enrichment."""

import json
import re
from collections.abc import Iterable
from contextlib import closing
from dataclasses import replace
from sqlite3 import Connection, Row

from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.emoji_store import (
    _REVIEW,
    _VISIBLE,
    MAX_EMOJI_RECOGNITION_TAGS,
    MAX_EMOJI_TAG,
    MAX_EMOJI_TAGS,
    _clean_description,
    _invalidate_changed_tag_vectors,
)
from aureus.memory.emoji_types import EmojiRecord, EmojiTags, ImportedEmoji
from aureus.memory.emoji_vector_store import EmojiVectorStore

# Resolve provenance in the same query as the catalog page, including on exact receipts.
_RECOGNITION_ROWS = f"""SELECT *, NULL AS source, {_REVIEW} AS review,
    CASE WHEN collection_count > 0 AND trim(description) <> '' AND (
        instr(description, '，') OR trim(description) IN (
            emotion_tags ->> 0, content_tags ->> 0
        )
    ) THEN EXISTS (
        SELECT 1 FROM emoji_sources s WHERE s.digest = emoji_assets.digest
    ) END AS imported,
    CASE WHEN instr(description, ',') THEN EXISTS (
        SELECT 1 FROM emoji_sources s WHERE s.digest = emoji_assets.digest
        AND source_key ->> '$[1]' = 'main' AND source_key ->> '$[2]' = 'images'
        AND lower(original ->> '$.image_type') = 'emoji'
        AND trim(original ->> '$.description') = trim(emoji_assets.description)
        AND lower(coalesce(original ->> '$.vlm_processed', 1)) IN ('1', 'true')
    ) END AS original_match
    FROM emoji_assets WHERE {_VISIBLE}"""


def visible_catalogue_version(conn: Connection, digest: str) -> str | None:
    """Read the current registered or observed meaning on the caller's snapshot."""
    row = conn.execute(
        f"""SELECT coalesce((SELECT version FROM emoji_registration_versions
               WHERE digest=emoji_assets.digest),0) FROM emoji_assets
            WHERE digest=? AND {_VISIBLE}""",
        (digest,),
    ).fetchone()
    return str(row[0]) if row else None


def short_sticker_labels(labels: list[str], *, max_count: int) -> bool:
    """Recognize only the short, distinct Chinese labels used in legacy descriptions."""
    if not 2 <= len(labels) <= max_count or len(set(labels)) != len(labels):
        return False
    # Two longer clauses are hard to distinguish from an authored sentence.
    width = 2 if len(labels) == 2 else 4
    return all(len(label) <= width and re.fullmatch(r"[\u4e00-\u9fff]+", label) for label in labels)


def _placeholder(entry: EmojiRecord, row: Row) -> bool:
    """D483 accepts only exact generated text and verified original import labels."""
    description = entry.description.strip()
    if not description:
        return False
    if description == "，".join((*entry.emotion_tags, *entry.content_tags)):
        return row["imported"] == 0
    if entry.content_tags and entry.emotion_tags:
        content = "、".join(entry.content_tags)
        emotion = "、".join(entry.emotion_tags)
        if description == f"画面：{content}｜情绪：{emotion}｜适用场景：表达{emotion}时":
            return True
    return bool(row["original_match"]) and short_sticker_labels(
        description.split(","), max_count=MAX_EMOJI_RECOGNITION_TAGS
    )


def _incomplete(entry: EmojiRecord, row: Row) -> bool:
    tags = entry.grouped_tags
    return (
        not entry.description.strip()
        or (
            (not tags.emotion or not tags.content)
            and len(tags.emotion) + len(tags.content) < MAX_EMOJI_TAGS
        )
        or _placeholder(entry, row)
    )


def _completed_record(
    before: EmojiRecord, row: Row, tags: EmojiTags, description: str
) -> EmojiRecord:
    """Preserve existing labels and scenes, including labels stored as an import's scene."""
    current = before.grouped_tags
    placeholder = _placeholder(before, row)
    if placeholder:
        if not current.emotion and row["original_match"]:
            imported = tuple(before.description.strip().split(","))
            if len(imported) + len(current.content) > MAX_EMOJI_TAGS:
                return before
            current = EmojiTags(imported, current.content)
        labels = (*current.emotion, *current.content)
        # A new axis would disguise the old label join as an authored scene.
        if not description or description in (
            before.description,
            "，".join(labels),
            ",".join(labels),
        ):
            return before
    room = max(0, MAX_EMOJI_TAGS - len(current.emotion) - len(current.content))
    emotion = current.emotion or tags.emotion[:room]
    content = current.content or tags.content[:room]
    if before.description.strip() and not placeholder:
        description = before.description
    if EmojiTags(emotion, content) == before.grouped_tags:
        return replace(before, description=description or before.description)
    # Keep the console's flat tag list in sync without replacing manual labels.
    added = tuple(tag for tag in dict.fromkeys((*emotion, *content)) if tag not in before.tags)
    return replace(
        before,
        description=description or before.description,
        emotion_tags=emotion,
        content_tags=content,
        tags=before.tags + added[: max(0, MAX_EMOJI_TAGS - len(before.tags))],
    )


class EmojiRecognitionStore(EmojiVectorStore):
    """Maintain scene descriptions and labels independently of permission to send."""

    @staticmethod
    def _clean_grouped_tags(tags: EmojiTags) -> EmojiTags:
        cleaned = EmojiTags(
            tuple(dict.fromkeys(tag.strip() for tag in tags.emotion if tag.strip())),
            tuple(dict.fromkeys(tag.strip() for tag in tags.content if tag.strip())),
        )
        flat = (*cleaned.emotion, *cleaned.content)
        if len(flat) > MAX_EMOJI_TAGS or any(len(tag) > MAX_EMOJI_TAG for tag in flat):
            raise ValueError("最多填写 20 个标签，每个不超过 40 字。")
        return cleaned

    def register_recognition(
        self, digest: str, tags: EmojiTags | tuple[str, ...], *, description: str = ""
    ) -> bool:
        """Save the first scene and tags without granting permission to send (D471)."""
        grouped = tags if isinstance(tags, EmojiTags) else EmojiTags(content=tags)
        grouped = self._clean_grouped_tags(grouped)
        description = _clean_description(description)
        if not grouped.content and not grouped.emotion and not description:
            raise ValueError("表情缺少画面说明和分组识别标签。")
        if len(grouped.content) > MAX_EMOJI_RECOGNITION_TAGS:
            raise ValueError("表情内容标签数量不可用。")
        if len(grouped.emotion) > MAX_EMOJI_RECOGNITION_TAGS:
            raise ValueError("表情情绪标签数量不可用。")
        tags = (*grouped.emotion, *grouped.content)
        description = description or "，".join(tags)
        with write_transaction(
            self._database_file, operation="memory.emoji.register_recognition"
        ) as connection:
            previous_row = connection.execute(
                f"SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets WHERE digest = ?",
                (digest,),
            ).fetchone()
            changed = connection.execute(
                f"""UPDATE emoji_assets SET description = ?, tags = ?,
                        emotion_tags = ?, content_tags = ?
                   WHERE digest = ? AND NOT is_registered AND NOT is_banned
                     AND {_REVIEW} <> 'rejected'
                     AND description = '' AND tags = '[]'
                     AND emotion_tags = '[]' AND content_tags = '[]' AND NOT EXISTS (
                         SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)""",
                (
                    description,
                    json.dumps(tags, ensure_ascii=False),
                    json.dumps(grouped.emotion, ensure_ascii=False),
                    json.dumps(grouped.content, ensure_ascii=False),
                    digest,
                ),
            ).rowcount
            if changed and previous_row is not None:
                updated_row = connection.execute(
                    f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                        WHERE digest = ?""",
                    (digest,),
                ).fetchone()
                _invalidate_changed_tag_vectors(
                    connection, self._record(previous_row), self._record(updated_row)
                )
            return bool(changed)

    def _scene_candidate(self, connection: Connection, digest: str) -> EmojiRecord | None:
        """Recognize only the catalog's old tag-only representations."""
        row = connection.execute(f"{_RECOGNITION_ROWS} AND digest = ?", (digest,)).fetchone()
        if row is None:
            return None
        entry = self._record(row, has_file=False)
        if not entry.description.strip():
            return entry if entry.emotion_tags or entry.content_tags or entry.tags else None
        return entry if _placeholder(entry, row) else None

    def visible_meanings(self, digests: set[str]) -> dict[str, tuple[EmojiRecord, bool]]:
        """Resolve visible catalog rows and the label-only flag in a single read snapshot."""
        if not digests:
            return {}
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                f"{_RECOGNITION_ROWS} AND digest IN (SELECT value FROM json_each(?))",
                (json.dumps(sorted(digests)),),
            )
            result = {}
            for row in rows:
                entry = self._record(row, has_file=False)
                labels = not entry.description.strip() or _placeholder(entry, row)
                result[row["digest"]] = entry, labels
            return result

    def needs_scene(self, digest: str) -> bool:
        """Check one exact incoming sticker without scanning or reading the media library."""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            return self._scene_candidate(connection, digest) is not None

    def allows_sticker_vision(
        self, digest: str | None, *, reference: str | None, exact: bool, unresolved: bool
    ) -> bool:
        """Check exclusions on the original and the current catalog reference in one snapshot."""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            connection.execute("BEGIN")
            if (
                digest
                and digest != reference
                and connection.execute(
                    f"SELECT 1 FROM emoji_assets WHERE digest = ? AND NOT ({_VISIBLE})", (digest,)
                ).fetchone()
            ):
                return False
            if reference is None:
                return True
            if not connection.execute(
                f"""SELECT 1 FROM emoji_assets WHERE digest = ? AND {_VISIBLE}
                    AND (is_registered OR ?)""",
                (reference, exact),
            ).fetchone():
                return False
            return not unresolved or self._scene_candidate(connection, reference) is not None

    def fill_missing_scene(self, digest: str, description: str) -> bool:
        """Recheck catalog edits under the write lock before applying a late scene."""
        description = _clean_description(description)
        if not description:
            return False
        with write_transaction(
            self._database_file, operation="memory.emoji.fill_missing_scene"
        ) as connection:
            entry = self._scene_candidate(connection, digest)
            if entry is None:
                return False
            grouped = entry.grouped_tags
            tags = (*grouped.emotion, *grouped.content)
            updated = replace(entry, description=description)
            imported = None
            if not tags:
                # Old MaiBot imports stored emotion labels only in the description column.
                tags = tuple(entry.description.split(","))
                updated = replace(updated, tags=tags, emotion_tags=tags)
                imported = json.dumps(tags, ensure_ascii=False)
            if description in (entry.description, "，".join(tags), ",".join(tags)):
                return False
            connection.execute(
                """UPDATE emoji_assets SET description = ?, tags = coalesce(?, tags),
                    emotion_tags = coalesce(?, emotion_tags) WHERE digest = ?""",
                (description, imported, imported, digest),
            )
            _invalidate_changed_tag_vectors(connection, entry, updated)
            return True

    def iter_incomplete_recognition(self, limit: int, after: str = "") -> list[EmojiRecord]:
        """Page through stickers with a missing scene or tag group in digest order."""
        entries: list[EmojiRecord] = []
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            rows = connection.execute(
                f"{_RECOGNITION_ROWS} AND digest > ? ORDER BY digest", (after,)
            )
            for row in rows:
                if len(entries) >= limit:
                    break
                if _incomplete(self._record(row, has_file=False), row):
                    entries.append(self._record(row))
        return entries

    def read_label_media(self, digest: str) -> bytes | None:
        """Read a local original for labeling independently of registration."""
        with closing(open_connection(self._database_file, read_only=True)) as connection:
            row = connection.execute(f"{_RECOGNITION_ROWS} AND digest = ?", (digest,)).fetchone()
            if row is None or not _incomplete(self._record(row, has_file=False), row):
                return None
        return self.read_media(digest)

    def fill_missing_tags(self, digest: str, tags: EmojiTags, *, description: str = "") -> bool:
        """Persist useful maintenance fields without changing send eligibility."""
        return (
            self.complete_recognition(digest, tags, description=description, preview=False)
            is not None
        )

    def complete_recognition(
        self, digest: str, tags: EmojiTags, *, description: str, preview: bool
    ) -> EmojiRecord | None:
        """Merge only missing fields against the current row, or preview the same change."""
        cleaned = self._clean_grouped_tags(tags)
        description = _clean_description(description)
        transaction = (
            closing(open_connection(self._database_file, read_only=True))
            if preview
            else write_transaction(self._database_file, operation="memory.emoji.fill_tags")
        )
        with transaction as connection:
            row = connection.execute(f"{_RECOGNITION_ROWS} AND digest = ?", (digest,)).fetchone()
            if row is None:
                return None
            before = self._record(row, has_file=False)
            updated = _completed_record(before, row, cleaned, description)
            if updated == before:
                return None
            if preview:
                return updated
            connection.execute(
                """UPDATE emoji_assets SET description = ?, tags = ?,
                       emotion_tags = ?, content_tags = ? WHERE digest = ?""",
                (
                    updated.description,
                    json.dumps(updated.tags, ensure_ascii=False),
                    json.dumps(updated.emotion_tags, ensure_ascii=False),
                    json.dumps(updated.content_tags, ensure_ascii=False),
                    digest,
                ),
            )
            _invalidate_changed_tag_vectors(connection, before, updated)
            return updated

    def fill_imported_tags(self, records: Iterable[tuple[ImportedEmoji, EmojiTags]]) -> int:
        """Attach verified MaiBot labels once to the exact, unedited published original.

        The publisher verifies the archived bytes before this transaction. A catalog
        revision also protects labels that the maintainer explicitly cleared.
        """
        written = 0
        with write_transaction(
            self._database_file, operation="memory.emoji.fill_imported_tags"
        ) as connection:
            for item, tags in records:
                if (
                    item.digest is None
                    or item.is_banned
                    or (item.source.role, item.source.table) != ("main", "images")
                ):
                    continue
                grouped = self._clean_grouped_tags(tags)
                flat = (*grouped.emotion, *grouped.content)
                if not flat:
                    continue
                row = connection.execute(
                    f"""SELECT *, NULL AS source, {_REVIEW} AS review FROM emoji_assets
                        WHERE digest = ? AND description = ? AND {_VISIBLE}
                        AND tags = '[]' AND emotion_tags = '[]' AND content_tags = '[]'
                        AND NOT EXISTS (SELECT 1 FROM emoji_registration_versions v
                            WHERE v.digest = emoji_assets.digest)
                        AND EXISTS (SELECT 1 FROM emoji_sources s
                            WHERE s.digest = emoji_assets.digest AND s.source_key = ?
                            AND s.original = ?
                            AND lower(s.original ->> '$.image_type') = 'emoji')""",
                    (item.digest, item.description.strip(), item.source.encode(), item.original),
                ).fetchone()
                if row is None:
                    continue
                before = self._record(row, has_file=False)
                updated = replace(
                    before, tags=flat, emotion_tags=grouped.emotion, content_tags=grouped.content
                )
                connection.execute(
                    """UPDATE emoji_assets SET tags = ?, emotion_tags = ?, content_tags = ?
                        WHERE digest = ?""",
                    (
                        json.dumps(flat, ensure_ascii=False),
                        json.dumps(grouped.emotion, ensure_ascii=False),
                        json.dumps(grouped.content, ensure_ascii=False),
                        item.digest,
                    ),
                )
                _invalidate_changed_tag_vectors(connection, before, updated)
                written += 1
        return written
