"""事务安装与可逆卸载记忆包，归属状态独立于人工停用和移除。"""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import asdict, replace
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from aureus.common.sqlite import open_connection
from aureus.memory.bundle_format import (
    BundleMode,
    MemoryBundle,
    MemoryBundleConflictError,
    MemoryBundleError,
    bundle_digest,
    load_bundle,
    write_bundle,
)
from aureus.memory.bundle_image_vectors import (
    ImageCompatibility,
    PreparedVectors,
    prepare_image_vectors,
    release_vectors,
)
from aureus.memory.bundle_images import open_bundle_images, store_images
from aureus.memory.bundle_projection import BundleProjection, project_bundle
from aureus.memory.bundle_vectors import prepare_vectors
from aureus.memory.graph import put_graph_sources
from aureus.memory.history import MemorySource, put_history_record
from aureus.memory.image_observations import drop_observation_tokens, refresh_observation
from aureus.memory.image_occurrences import get_occurrence
from aureus.memory.resource_changes import resource_transaction
from aureus.memory.token_index import refresh_tokens


class BundlePeople(Protocol):
    """人际子系统在同一数据库事务中处理归属，不由记忆写人物表。"""

    def prepare_bundle_profiles(self, rows: dict[str, list[dict[str, Any]]], digest: str, /) -> Any:
        """校验并整理画像原件。"""
        ...

    def bundle_profiles_occupied(self, connection: sqlite3.Connection) -> bool:
        """目标是否已有画像原件。"""
        ...

    def publish_bundle_profiles(
        self, connection: sqlite3.Connection, installation_id: str, profiles: Any, /
    ) -> None:
        """发布画像并记录安装归属。"""

    def set_bundle_profiles_installed(
        self, connection: sqlite3.Connection, installation_id: str, installed: bool
    ) -> None:
        """变更此安装的画像可用性。"""

    def bundle_person_key(self, connection: sqlite3.Connection, person_key: str, /) -> str | None:
        """查询可明确归属的人物来源键。"""
        ...


def open_bundles(connection: sqlite3.Connection) -> None:
    """建立安装账与归属；原件仍只存入现有记忆表。"""
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS memory_bundles (
                installation_id TEXT PRIMARY KEY, package_id TEXT NOT NULL, version TEXT NOT NULL,
                name TEXT NOT NULL, content_level TEXT NOT NULL, digest TEXT NOT NULL,
                installed_at TEXT NOT NULL, changed_at TEXT NOT NULL, installed INTEGER NOT NULL,
                manifest TEXT NOT NULL, knowledge TEXT NOT NULL, state TEXT
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS memory_bundle_members (
                installation_id TEXT NOT NULL, entry_id INTEGER NOT NULL,
                PRIMARY KEY (installation_id, entry_id)
            ) WITHOUT ROWID
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS memory_bundle_members_entry
            ON memory_bundle_members (entry_id, installation_id)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS memory_bundle_owned (entry_id INTEGER PRIMARY KEY)
        """)
        open_bundle_images(connection)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS memory_bundle_originals (
                installation_id TEXT PRIMARY KEY, archive BLOB NOT NULL
            )
        """)


def _installation(connection: sqlite3.Connection, installation_id: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM memory_bundles WHERE installation_id = ?", (installation_id,)
    ).fetchone()


def _restore_reason(
    connection: sqlite3.Connection, bundle: MemoryBundle, people: BundlePeople | None
) -> str:
    if bundle.content_level != "full":
        return "只有完整包能使用空库恢复。"
    if connection.execute("""
        SELECT EXISTS(SELECT 1 FROM memory_history) OR EXISTS(SELECT 1 FROM memory_index)
    """).fetchone()[0] or (people is not None and people.bundle_profiles_occupied(connection)):
        return "空库恢复要求目标记忆库没有原件（包括已移除、已卸载的原件）。"
    return ""


def _inspect(
    connection: sqlite3.Connection,
    bundle: MemoryBundle,
    projection: BundleProjection,
    people: BundlePeople | None,
) -> dict[str, Any]:
    installed = _installation(connection, bundle.installation_id)
    if installed is not None and installed["digest"] != bundle.digest:
        raise MemoryBundleConflictError("同 ID、同版本已经登记了不同内容，请使用新的包版本。")
    return {
        "installation_id": bundle.installation_id,
        "package_id": bundle.package_id,
        "name": bundle.name,
        "version": bundle.version,
        "format_version": bundle.manifest["format_version"],
        "content_level": bundle.content_level,
        "counts": dict(Counter(source.table for source in projection.records))
        | {table: len(rows) for table, rows in (projection.profiles or {}).items()},
        "status": "new"
        if installed is None
        else ("installed" if installed["installed"] else "uninstalled"),
        "restore_blocked": _restore_reason(connection, bundle, people),
        "components": [
            {"name": "knowledge.json", "status": "install"},
            *([{"name": "state.json", "status": "install"}] if bundle.state is not None else []),
            *(
                [
                    {
                        "name": "images.json",
                        "status": "install",
                        "reason": "保留图片说明版本与关联，已替代说明不参与检索，不恢复聊天定位。",
                    }
                ]
                if bundle.images is not None
                else []
            ),
        ],
    }


def _prepare_profiles(
    bundle: MemoryBundle, projection: BundleProjection, people: BundlePeople | None
) -> Any:
    if not projection.profiles:
        return None
    if people is None:
        raise MemoryBundleError("人际子系统未启用，不能安装此包中的人物画像。")
    try:
        return people.prepare_bundle_profiles(projection.profiles, bundle.digest)
    except ValueError as error:
        raise MemoryBundleError(str(error)) from error


def preview_bundle(
    connection: sqlite3.Connection,
    file: BinaryIO,
    people: BundlePeople | None,
    compatible: ImageCompatibility | None = None,
) -> dict[str, Any]:
    """核验读包、可投影内容及安装模式，不写数据库。"""
    bundle = load_bundle(file)
    projection = project_bundle(bundle)
    _prepare_profiles(bundle, projection, people)
    vector_report = prepare_vectors(bundle)
    image_vectors = prepare_image_vectors(bundle, compatible)
    with connection:
        connection.execute("BEGIN")
        report = _inspect(connection, bundle, projection, people)
        report["components"].extend(vector_report)
        if image_vectors:
            report["components"].append(image_vectors.report(connection))
        return report


def _entry_id_with_ownership(
    connection: sqlite3.Connection, source: MemorySource
) -> tuple[int, bool] | None:
    row = connection.execute(
        """
        SELECT original.id, owned.entry_id IS NOT NULL
        FROM memory_history original
        LEFT JOIN memory_bundle_owned owned ON owned.entry_id = original.id
        WHERE original.source_key = ?
    """,
        (source.encode(),),
    ).fetchone()
    return (row[0], bool(row[1])) if row else None


def _apply_projection(
    connection: sqlite3.Connection,
    installation_id: str,
    projection: BundleProjection,
    people: BundlePeople | None,
) -> int:
    new_count = 0
    for source, record in projection.records.items():
        existing = _entry_id_with_ownership(connection, source)
        if existing is None:
            if source.table == "fact_claims" and people is not None:
                scope = {link.kind: link.reference for link in record.evidence}
                if scope.get("maibot_scope_type") == "person" and scope.get("maibot_scope_id"):
                    record = replace(
                        record,
                        person_key=people.bundle_person_key(
                            connection,
                            scope["maibot_scope_id"],
                        ),
                    )
            if not put_history_record(connection, record):
                continue
            entry_id = connection.execute(
                "SELECT id FROM memory_history WHERE source_key = ?", (source.encode(),)
            ).fetchone()[0]
            connection.execute("INSERT INTO memory_bundle_owned VALUES (?)", (entry_id,))
            new_count += 1
        else:
            entry_id = existing[0]
        connection.execute(
            "INSERT INTO memory_bundle_members VALUES (?, ?)", (installation_id, entry_id)
        )
        graph_item = projection.graph.get(source)
        if graph_item is not None and (existing is None or existing[1]):
            if existing is not None:
                row = connection.execute(
                    "SELECT evidence FROM memory_graph_sources WHERE source_key = ?",
                    (source.encode(),),
                ).fetchone()
                if row is not None:
                    saved = json.loads(row["evidence"])
                    known = {bundle_digest(link) for link in saved}
                    links = (asdict(link) for link in graph_item.evidence)
                    saved.extend(link for link in links if bundle_digest(link) not in known)
                    connection.execute(
                        "UPDATE memory_graph_sources SET evidence = ? WHERE source_key = ?",
                        (json.dumps(saved, ensure_ascii=False), source.encode()),
                    )
                    continue
            put_graph_sources(connection, (graph_item,))
    _refresh_removed(connection, installation_id)
    return new_count


def _refresh_removed(connection: sqlite3.Connection, installation_id: str) -> None:
    revisions = connection.execute(
        """
        INSERT INTO memory_edits(kind, entry_id, is_bundle_removed)
        SELECT 'history', member.entry_id, NOT EXISTS (
            SELECT 1 FROM memory_bundle_members other
            JOIN memory_bundles owner USING (installation_id)
            WHERE other.entry_id = member.entry_id AND owner.installed
        )
        FROM memory_bundle_members member JOIN memory_bundle_owned owned USING (entry_id)
        WHERE member.installation_id = ?
        ON CONFLICT(kind, entry_id) DO UPDATE SET is_bundle_removed = excluded.is_bundle_removed
        RETURNING entry_id
    """,
        (installation_id,),
    )
    for (identifier,) in revisions:
        refresh_tokens(connection, "history", identifier)


def install_bundle(
    db_path: Path,
    file: BinaryIO,
    mode: BundleMode,
    now: datetime,
    people: BundlePeople | None,
    compatible: ImageCompatibility | None = None,
) -> dict[str, Any]:
    """预检相同资料，再在同一写事务检查目标、登记归属并接入原件。

    Only validated image vectors are eligible for reuse (D528).
    """
    bundle = load_bundle(file)
    projection = project_bundle(bundle)
    profiles = _prepare_profiles(bundle, projection, people)
    vector_report = prepare_vectors(bundle)
    image_vectors = prepare_image_vectors(bundle, compatible)
    with resource_transaction(db_path, operation="memory.install_bundle") as connection:
        report = _inspect(connection, bundle, projection, people)
        report["components"].extend(vector_report)
        if image_vectors:
            report["components"].append(image_vectors.report(connection))
        if mode == "restore" and report["restore_blocked"]:
            raise MemoryBundleConflictError(report["restore_blocked"])
        if report["status"] == "installed":
            return report | {"added": 0, "already_installed": True}
        if report["status"] == "uninstalled":
            raise MemoryBundleConflictError("该包已卸载，请从安装记录恢复。")
        timestamp = now.isoformat()
        connection.execute(
            "INSERT INTO memory_bundles VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (
                bundle.installation_id,
                bundle.package_id,
                bundle.version,
                bundle.name,
                bundle.content_level,
                bundle.digest,
                timestamp,
                timestamp,
                json.dumps(bundle.manifest, ensure_ascii=False),
                json.dumps(bundle.knowledge, ensure_ascii=False),
                json.dumps(bundle.state, ensure_ascii=False) if bundle.state is not None else None,
            ),
        )
        added = _apply_projection(connection, bundle.installation_id, projection, people)
        if bundle.images is not None:
            try:
                store_images(
                    connection, bundle.installation_id, bundle.images, bundle.binary_members
                )
            except ValueError as error:
                raise MemoryBundleConflictError(str(error)) from error
        if projection.images:
            refs = projection.images.publish(connection, now)
            report["image_unresolved"] = projection.images.unresolved
            report["image_excluded"] = projection.images.skipped
            if image_vectors:
                report["image_vectors_installed"] = image_vectors.publish(connection, refs, now)
        if bundle.binary_members or bundle.images is not None:
            original = BytesIO()
            write_bundle(bundle, original)
            connection.execute(
                "INSERT INTO memory_bundle_originals VALUES (?,?)",
                (bundle.installation_id, original.getvalue()),
            )
        if people is not None and profiles:
            people.publish_bundle_profiles(connection, bundle.installation_id, profiles)
        return report | {"status": "installed", "added": added, "already_installed": False}


def list_bundles(connection: sqlite3.Connection, offset: int, limit: int) -> list[dict[str, Any]]:
    """按安装时间倒序读安装记录，包括已经卸载的包。"""
    return [
        dict(row)
        for row in connection.execute(
            """
        SELECT installation_id, package_id, version, name, content_level,
               installed_at, changed_at, installed
        FROM memory_bundles ORDER BY installed_at DESC, installation_id LIMIT ? OFFSET ?
    """,
            (limit, offset),
        )
    ]


def set_bundle_installed(
    db_path: Path,
    installation_id: str,
    installed: bool,
    now: datetime,
    people: BundlePeople | None,
    compatible: ImageCompatibility | None = None,
) -> bool:
    """只更改包的可用状态；独占原件不删除，共享原件不失效。"""
    vectors = None
    if installed and compatible:
        # Original archives are immutable. Decompress outside the shared writer.
        with closing(open_connection(db_path, read_only=True)) as reader:
            row = reader.execute(
                """SELECT archive,b.digest FROM memory_bundle_originals
                JOIN memory_bundles b USING(installation_id)
                WHERE installation_id=? AND NOT installed""",
                (installation_id,),
            ).fetchone()
        if row:
            bundle = load_bundle(BytesIO(row[0]))
            if bundle.installation_id != installation_id or bundle.digest != row[1]:
                raise MemoryBundleConflictError("原始图片包不属于该安装记录。")
            vectors = prepare_image_vectors(bundle, compatible)
    with resource_transaction(db_path, operation="memory.set_bundle_installed") as connection:
        result = connection.execute(
            """
            UPDATE memory_bundles SET installed = ?, changed_at = ?
            WHERE installation_id = ? AND installed != ?
        """,
            (installed, now.isoformat(), installation_id, installed),
        )
        if result.rowcount == 0:
            return _installation(connection, installation_id) is not None
        _refresh_removed(connection, installation_id)
        _change_images(connection, installation_id, installed, now, vectors)
        if people is not None:
            people.set_bundle_profiles_installed(connection, installation_id, installed)
        return True


def _change_images(
    connection: sqlite3.Connection,
    installation_id: str,
    installed: bool,
    now: datetime,
    vectors: PreparedVectors | None,
) -> None:
    """Revoke the installation grant separately from user-owned maintenance states."""
    owner = "package:" + installation_id
    ids = [
        row[0]
        for row in connection.execute(
            """UPDATE memory_image_occurrences
        SET revision=revision+1,grant_revision=CAST(revision+1 AS TEXT)
        WHERE family='package' AND owner_key=? RETURNING id""",
            (owner,),
        )
    ]
    if not ids:
        return
    for (identifier,) in connection.execute(
        """SELECT v.id FROM memory_image_observations v
            JOIN memory_image_occurrences o ON v.occurrence_id=o.id WHERE o.owner_key=?""",
        (owner,),
    ):
        (refresh_observation if installed else drop_observation_tokens)(connection, identifier)
    if not installed:
        release_vectors(connection, ids)
        connection.execute(
            """UPDATE memory_image_work SET state='stale',reason='uninstalled',
            lease_token=NULL,lease_until=NULL,revision=revision+1,updated_at=?
            WHERE state NOT IN ('done','stale') AND location_key IN (
                SELECT location_key FROM memory_image_occurrences WHERE owner_key=?)""",
            (now.timestamp(), owner),
        )
        connection.execute(
            """UPDATE memory_image_history_positions SET state='stale',reason='uninstalled'
            WHERE state NOT IN ('done','stale','excluded','cancelled') AND location_key IN (
                SELECT location_key FROM memory_image_occurrences WHERE owner_key=?)""",
            (owner,),
        )
    elif vectors:
        refs = {
            ref.witness.location.row_id: ref for i in ids if (ref := get_occurrence(connection, i))
        }
        vectors.publish(connection, refs, now)


def export_bundle(connection: sqlite3.Connection, installation_id: str, output: BinaryIO) -> bool:
    """下载此安装保存的包原件，不导出本机自学材料。"""
    row = _installation(connection, installation_id)
    if row is None:
        return False
    original = connection.execute(
        "SELECT archive FROM memory_bundle_originals WHERE installation_id=?", (installation_id,)
    ).fetchone()
    if original is not None:
        output.write(original[0])
        return True
    bundle = MemoryBundle(
        row["package_id"],
        row["version"],
        row["name"],
        row["content_level"],
        row["digest"],
        json.loads(row["manifest"]),
        json.loads(row["knowledge"]),
        json.loads(row["state"]) if row["state"] is not None else None,
    )
    write_bundle(bundle, output)
    return True
