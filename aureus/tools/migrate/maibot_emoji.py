"""从已迁入的 MaiBot 表情归档恢复原始登记和使用统计。"""

import json
import re
import sqlite3
from contextlib import closing, nullcontext
from datetime import datetime, tzinfo
from pathlib import Path

from aureus.common import AureusPaths, Clock
from aureus.memory.emoji import (
    MAX_EMOJI_RECOGNITION_TAGS,
    MAX_EMOJI_TAG,
    EmojiStore,
    EmojiTags,
    ImportedEmoji,
)
from aureus.memory.history import read_history
from aureus.tools.migrate.maibot import open_readonly_database, read_schema_objects
from aureus.tools.migrate.maibot_catalog import MigrationError
from aureus.tools.migrate.maibot_memory_rows import MemoryRows, StagedRow, StagedValue, staged_text
from aureus.tools.migrate.maibot_staging import open_staging

_ARCHIVED = re.compile(r"attachments/([0-9a-f]{64})")


def _number(value: StagedValue) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def _timestamp(value: StagedValue, zone: tzinfo) -> float | None:
    if not isinstance(value, str):
        return _number(value)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=zone)).timestamp()


def _check_index(index: sqlite3.Connection) -> None:
    """Only read the ordinary tag table, never a view or vector data."""
    index.execute("BEGIN")
    if read_schema_objects(index).get("emoji_tags") != "table":
        raise MigrationError("invalid_emoji_index")
    columns = index.execute("PRAGMA main.table_info(emoji_tags)").fetchall()
    if [row[1] for row in columns if row[5]] != ["image_hash"] or not {"image_hash", "tags"} <= {
        row[1] for row in columns if row[2].upper() == "TEXT"
    }:
        raise MigrationError("invalid_emoji_index")


def _index_tags(encoded: object) -> EmojiTags | None:
    if not isinstance(encoded, str):
        return None
    try:
        value = json.loads(encoded)
    except (ValueError, RecursionError):
        return None
    if not isinstance(value, dict) or set(value) != {"emotion_tags", "content_tags"}:
        return None
    groups = []
    for key in ("emotion_tags", "content_tags"):
        items = value[key]
        if not isinstance(items, list) or len(items) > MAX_EMOJI_RECOGNITION_TAGS:
            return None
        if any(
            not isinstance(item, str)
            or not 0 < len(item.strip()) <= MAX_EMOJI_TAG
            or not item.isprintable()
            for item in items
        ):
            return None
        groups.append(tuple(dict.fromkeys(item.strip() for item in items)))
    emotion, content = groups
    return EmojiTags(emotion, content) if content else None


def _published_emoji(target: sqlite3.Connection, row: StagedRow, zone: tzinfo) -> ImportedEmoji:
    """Use the published evidence for this source key, never a path from the stage or index."""
    raw = row.values
    existing = read_history(target, row.source)
    if (
        existing is None
        or existing.text != staged_text(raw, "description")
        or not any(
            item.kind == "media_type" and item.reference == "emoji" for item in existing.evidence
        )
    ):
        raise MigrationError("memory_snapshot_conflict")
    digest = next(
        (
            match[1]
            for item in existing.evidence
            if item.kind == "attachment_archived" and (match := _ARCHIVED.fullmatch(item.reference))
        ),
        None,
    )
    # Older archives also accepted MD5. Only the exact SHA-256 can identify an index row.
    image_hash = staged_text(raw, "image_hash")
    if digest and digest != image_hash.lower() and not re.fullmatch("[a-fA-F0-9]{32}", image_hash):
        raise MigrationError("memory_snapshot_conflict")
    description = raw.get("description")
    return ImportedEmoji(
        row.source,
        digest,
        description if isinstance(description, str) else "",
        raw.get("is_registered") in (1, "1", "True"),
        raw.get("is_banned") in (1, "1", "True"),
        1,
        max(0, int(_number(raw.get("query_count")) or 0)),
        _timestamp(raw.get("record_time"), zone),
        _timestamp(raw.get("last_used_time"), zone),
        json.dumps(raw, ensure_ascii=False),
    )


def publish_maibot_emoji(
    stage_path: Path,
    instance: str,
    paths: AureusPaths,
    clock: Clock,
    zone: tzinfo,
    *,
    emoji_index: Path | None = None,
) -> dict[str, object]:
    """仅从暂存表情和已发布归档追加目录，输出汇总计数。"""
    store = EmojiStore(paths.database_file, paths.memory_dir, clock)
    records: list[ImportedEmoji] = []
    labels: list[tuple[ImportedEmoji, EmojiTags]] = []
    invalid = 0
    verified = 0
    if emoji_index and (
        emoji_index.samefile(paths.database_file) or emoji_index.samefile(stage_path)
    ):
        raise MigrationError("invalid_emoji_index")
    with (
        open_staging(stage_path) as staged,
        closing(open_readonly_database(paths.database_file)) as target,
        closing(open_readonly_database(emoji_index)) if emoji_index else nullcontext() as index,
    ):
        target.execute("BEGIN")
        tables = read_schema_objects(target)
        if any(
            tables.get(name) != "table" for name in ("memory_history", "memory_history_snapshots")
        ):
            raise MigrationError("not_aureus_memory_target")
        rows = MemoryRows(staged, instance)
        if not target.execute(
            "SELECT 1 FROM memory_history_snapshots WHERE instance = ? AND fingerprint = ?",
            (instance, rows.fingerprint(str(zone))),
        ).fetchone():
            raise MigrationError("memory_snapshot_conflict")
        if index is not None:
            _check_index(index)
        target.row_factory = sqlite3.Row
        for row in rows.rows("main", "images"):
            if staged_text(row.values, "image_type").casefold() != "emoji":
                continue
            record = _published_emoji(target, row, zone)
            records.append(record)
            digest = record.digest
            if digest is None or store.read_media(digest) is None:
                continue
            verified += 1
            if index is None or record.is_banned or row.values.get("image_hash") != digest:
                continue
            match = index.execute(
                "SELECT tags FROM emoji_tags WHERE image_hash = ? COLLATE BINARY", (digest,)
            ).fetchone()
            if match is not None:
                tags = _index_tags(match[0])
                if tags is None:
                    invalid += 1
                else:
                    labels.append((record, tags))
    store.open()
    written, assets = store.import_records(records)
    tagged = store.fill_imported_tags(labels) if labels else 0
    return {
        "operation": "publish-emoji",
        "source_rows": len(records),
        "new_sources": written,
        "new_assets": assets,
        "verified_media": verified,
        "unavailable_media": len(records) - verified,
        "tagged_assets": tagged,
        "invalid_tag_rows": invalid,
    }
