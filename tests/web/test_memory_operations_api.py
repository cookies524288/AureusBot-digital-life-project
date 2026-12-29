"""对真实 SQLite 和网页登录边界验证批量维护历史。"""

import sqlite3
from contextlib import closing
from datetime import timedelta
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import MemoryConfig
from aureus.memory import HistoricalMemory, MemoryEntry, MemoryEvidence, MemoryIndex, MemorySource
from aureus.timeline import ActorType, VisibilityScope
from aureus.web.app_context import WebStoreDeps
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.test_server import FakeHeartbeat, Rig, set_password

OPERATIONS = "/api/resources/memory/operations"
BATCH = "/api/resources/memory/batch"
ORIGIN = {"origin": "http://testserver"}


def _client(rig: Rig, memory: MemoryIndex) -> TestClient:
    return TestClient(
        build_web_app(
            config=rig.config,
            auth=rig.auth,
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=rig.sessions,
                timeline_db=rig.timeline,
                resource_memory=memory,
            ),
        )
    )


def _append(rig: Rig, visibility: VisibilityScope) -> int:
    return rig.timeline.append(
        "diary_written", "合成不可泄露正文", ActorType.ME, visibility=visibility
    ).id


def _target(entry_id: int, kind: str = "live") -> dict[str, int | str]:
    return {"kind": kind, "entry_id": entry_id}


def test_memory_operations_show_only_visible_changes_before_paging(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    database = tmp_path / "aureus.db"
    memory = MemoryIndex(database, rig.timeline, rig.clock)
    memory.open()
    try:
        first = _append(rig, VisibilityScope.USER_ONLY)
        second = _append(rig, VisibilityScope.USER_ONLY)
        legacy = _append(rig, VisibilityScope.USER_ONLY)
        group = _append(rig, VisibilityScope.GROUP)
        private = _append(rig, VisibilityScope.PRIVATE)
        message = rig.timeline.append(
            "message", "合成平台原件", ActorType.USER, visibility=VisibilityScope.USER_ONLY
        )
        assert memory.index_more(10, lambda record: MemoryEntry("合成", record.content)) == 6
        memory.publish(
            [HistoricalMemory(MemorySource("合成", "memory", "paragraphs", (1,)), "迁入")]
        )
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute(
                "UPDATE memory_index SET visibility = 'user_only' WHERE rowid = ?", (group,)
            )
            connection.execute(
                "UPDATE memory_index SET visibility = 'group' WHERE rowid = ?", (first,)
            )
            connection.execute(
                "INSERT INTO memory_edits(kind, entry_id, is_removed) VALUES ('live', ?, 1)",
                (legacy,),
            )
        with _client(rig, memory) as client:
            assert client.get(OPERATIONS).status_code == 401
            client.cookies.set(SESSION_COOKIE, rig.sessions.create())
            assert client.get(OPERATIONS).status_code == 403
            set_password(rig)
            assert client.get(OPERATIONS).json() == {
                "enabled": True,
                "items": [],
                "total": 0,
                "next_offset": None,
            }
            mixed = {
                "removed": True,
                "targets": [_target(first), _target(second), _target(group), _target(1, "history")],
            }
            with_message = {**mixed, "targets": [*mixed["targets"], _target(message.id)]}
            assert client.patch(BATCH, json=with_message, headers=ORIGIN).status_code == 409
            assert client.get(OPERATIONS).json()["total"] == 0
            assert rig.timeline.get(message.id) == message
            assert (
                client.patch(
                    BATCH, json=mixed, headers={"origin": "http://foreign.test"}
                ).status_code
                == 403
            )
            assert client.patch(BATCH, json=mixed, headers=ORIGIN).json() == {"changed": 4}
            assert client.patch(BATCH, json=mixed, headers=ORIGIN).status_code == 409
            assert (
                client.patch(
                    BATCH,
                    json={"removed": False, "targets": [_target(first), _target(999)]},
                    headers=ORIGIN,
                ).status_code
                == 409
            )
            assert client.patch(
                BATCH, json={"removed": True, "targets": [_target(private)]}, headers=ORIGIN
            ).json() == {"changed": 1}
            assert client.patch(
                BATCH, json={"removed": False, "targets": [_target(first)]}, headers=ORIGIN
            ).json() == {"changed": 1}
            stamp = rig.clock.now().isoformat()
            with closing(sqlite3.connect(database)) as connection:
                before = list(connection.iterdump())
                first_page = client.get(OPERATIONS, params={"limit": 1, "visibility": "group"})
                assert first_page.headers["cache-control"] == "no-store"
                assert first_page.json() == {
                    "enabled": True,
                    "items": [{"kind": "restore", "occurred_at": stamp, "changed": 1}],
                    "total": 2,
                    "next_offset": 1,
                }
                assert client.get(OPERATIONS, params={"offset": 1, "limit": 1}).json() == {
                    "enabled": True,
                    "items": [{"kind": "remove", "occurred_at": stamp, "changed": 2}],
                    "total": 2,
                    "next_offset": None,
                }
                assert client.get(OPERATIONS, params={"offset": -1}).status_code == 422
                assert client.get(OPERATIONS, params={"limit": 101}).status_code == 422
                rig.clock.advance(timedelta(days=rig.config.session_days))
                assert client.get(OPERATIONS).status_code == 401
                assert list(connection.iterdump()) == before
    finally:
        memory.close()
        rig.close()


def test_memory_operation_failure_rolls_back_and_legacy_flag_cannot_hide_history(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path)
    database = tmp_path / "aureus.db"
    memory = MemoryIndex(database, rig.timeline, rig.clock)
    memory.open()
    try:
        entry_id = _append(rig, VisibilityScope.USER_ONLY)
        memory.index_more(10, lambda record: MemoryEntry("合成", record.content))
        assert memory.update_resource("live", entry_id, "合成修订", False)
        source = MemorySource("合成", "memory", "paragraphs", (1,))
        memory.publish(
            [HistoricalMemory(source, "合成原件", evidence=(MemoryEvidence("合成", "证据"),))]
        )
        remove = {"removed": True, "targets": [_target(entry_id), _target(1, "history")]}
        restore = remove | {"removed": False}
        set_password(rig)
        token = rig.sessions.create()
        with _client(rig, memory) as client, closing(sqlite3.connect(database)) as connection:
            client.cookies.set(SESSION_COOKIE, token)
            with connection:
                connection.execute("""CREATE TRIGGER reject_operation
                    BEFORE INSERT ON memory_removal_operations
                    BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END""")
            before = list(connection.iterdump())
            assert client.patch(BATCH, json=remove, headers=ORIGIN).status_code == 503
            assert client.get(OPERATIONS).json()["total"] == 1
            assert list(connection.iterdump()) == before
            with connection:
                connection.execute("DROP TRIGGER reject_operation")
            originals = [
                line
                for line in connection.iterdump()
                if line.startswith(('INSERT INTO "timeline"', 'INSERT INTO "memory_history"'))
            ]
            assert client.patch(BATCH, json=remove, headers=ORIGIN).json() == {"changed": 2}
            disabled = MemoryIndex(
                database,
                rig.timeline,
                rig.clock,
                config=MemoryConfig.model_validate({"removal_operations_enabled": False}),
            )
            with _client(rig, disabled) as disabled_client:
                disabled_client.cookies.set(SESSION_COOKIE, token)
                operations = disabled_client.get(OPERATIONS).json()
                assert operations["enabled"] and operations["total"] == 2
                assert disabled_client.patch(BATCH, json=restore, headers=ORIGIN).json() == {
                    "changed": 2
                }
            assert client.get(OPERATIONS).json()["total"] == 3
            assert connection.execute(
                "SELECT edited_content, is_enabled, is_removed "
                "FROM memory_edits WHERE kind = 'live'"
            ).fetchone() == ("合成修订", 0, 0)
            assert [
                line
                for line in connection.iterdump()
                if line.startswith(('INSERT INTO "timeline"', 'INSERT INTO "memory_history"'))
            ] == originals
        missing = tmp_path / "missing.db"
        with _client(rig, MemoryIndex(missing, rig.timeline, rig.clock)) as client:
            client.cookies.set(SESSION_COOKIE, token)
            assert client.get(OPERATIONS).status_code == 503
            assert not missing.exists()
    finally:
        memory.close()
        rig.close()


def test_permanent_batch_rechecks_version_intent_and_frozen_records(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    database = tmp_path / "aureus.db"
    memory = MemoryIndex(database, rig.timeline, rig.clock)
    memory.open()
    catalog = "/api/resources/memory"
    remove = catalog + "/permanent-removal"
    try:
        entry = _append(rig, VisibilityScope.USER_ONLY)
        original = rig.timeline.get(entry)
        memory.index_more(10, lambda row: MemoryEntry("local", row.content))
        source = MemorySource("fixture", "memory", "paragraphs", (1,))
        memory.publish([HistoricalMemory(source, "Synthetic original")])
        archive = BytesIO()
        memory.export_archive(archive)
        set_password(rig)
        with _client(rig, memory) as client, closing(sqlite3.connect(database)) as conn:
            client.cookies.set(SESSION_COOKIE, rig.sessions.create())

            def selection() -> dict[str, object]:
                items = client.get(catalog).json()["items"]
                assert len(items) == 2
                return {
                    "action": "permanently_remove",
                    "confirmed_count": 2,
                    "targets": [
                        {k: item[k] for k in ("kind", "entry_id", "removal_version")}
                        for item in items
                    ],
                }

            stale = selection()
            assert client.post(remove, json=stale).status_code == 403
            assert (
                client.post(remove, json=stale | {"confirmed_count": 1}, headers=ORIGIN).status_code
                == 422
            )
            legacy = {"removed": True, "targets": [_target(entry)]}
            assert client.post(remove, json=legacy, headers=ORIGIN).status_code == 422
            assert client.patch(BATCH, json=legacy, headers=ORIGIN).status_code == 200
            assert (
                client.patch(BATCH, json=legacy | {"removed": False}, headers=ORIGIN).status_code
                == 200
            )
            assert client.post(remove, json=stale, headers=ORIGIN).status_code == 409
            assert memory.update_resource("live", entry, "Revised cobalt", False)
            memory.close()
            memory.open()
            assert not memory.search(["cobalt"], (), 2)
            assert memory.update_resource("live", entry, None, True)
            assert memory.search(["cobalt"], (), 2)
            body = selection()
            for flags in [(0, 1), (1, 0)]:
                with conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO memory_lifecycle_relations VALUES (?,?,?)",
                        (source.encode(), *flags),
                    )
                assert client.post(remove, json=body, headers=ORIGIN).status_code == 409
                assert selection() == body
            with conn:
                conn.execute("DELETE FROM memory_lifecycle_relations")
                conn.execute(
                    "CREATE TRIGGER reject_history BEFORE DELETE ON memory_history "
                    "BEGIN SELECT RAISE(ABORT,'synthetic'); END"
                )
            assert client.post(remove, json=body, headers=ORIGIN).status_code == 503
            assert selection() == body
            assert conn.execute("SELECT count(*) FROM memory_exclusions").fetchone() == (0,)
            with conn:
                conn.execute("DROP TRIGGER reject_history")
            assert client.post(remove, json=body, headers=ORIGIN).json() == {"changed": 2}
            assert client.post(remove, json=body, headers=ORIGIN).status_code == 409
            assert (
                client.patch(BATCH, json=legacy | {"removed": False}, headers=ORIGIN).status_code
                == 409
            )
            assert client.get(OPERATIONS).json()["items"][0]["kind"] == "permanent"
            assert client.get(catalog).json()["total"] == 0
            assert rig.timeline.get(entry) == original
            for table, term in [
                ("memory_history_fts", "Synthetic"),
                ("memory_edits_fts", "cobalt"),
            ]:
                assert (
                    conn.execute(
                        f"SELECT rowid FROM {table} WHERE {table} MATCH ?", (term,)
                    ).fetchall()
                    == []
                )
            with conn:
                conn.execute("UPDATE memory_index_state SET indexed_through=0")
            memory.close()
            memory.open()
            memory.index_more(10, lambda row: MemoryEntry("test", row.content))
            assert client.get(catalog).json()["total"] == 0
            archive.seek(0)
            assert memory.import_archive(archive) == (0, 1)
            assert memory.publish([HistoricalMemory(source, "Paraphrased")]) == 0
            other = MemorySource("fixture", "memory", "paragraphs", (2,))
            assert memory.publish([HistoricalMemory(other, "Synthetic original")]) == 1
            [new] = client.get(catalog).json()["items"]
            assert new["entry_id"] > 1 and new["text"] == "Synthetic original"
            assert not memory.update_resource("history", 1, "Delayed", True)
    finally:
        memory.close()
        rig.close()
