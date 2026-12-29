"""3.278 T3. Exercise live transactions and the restartable local worker."""

import asyncio
from dataclasses import replace
from pathlib import Path
from sqlite3 import Connection
from threading import Event

import pytest

from aureus.channels.qq_inbound import apply_forward_data
from aureus.common import ManualClock, MemoryConfig
from aureus.common.image_memory_schema import open_image_memory
from aureus.heartbeat.heartbeat_indexing import start_image_work
from aureus.heartbeat.image_description_worker import ImageDescriptionWorker
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.heartbeat.inbox_captions import OriginalDigest
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import (
    ConversationKey,
    InboxImageNote,
    InboxMessage,
    InboxStore,
    SentMedia,
)
from aureus.heartbeat.perception import (
    FORWARD_UNAVAILABLE,
    MediaReference,
    MessageComponent,
    Perception,
)
from aureus.heartbeat.session_notes import SessionSettings
from aureus.memory import EmojiStore, image_work
from aureus.memory.image_acquisition import revoke_acquisition, start_acquisition
from aureus.memory.image_occurrences import grant_revision, occurrence_at
from tests.channels.test_qq_behavior_replay import open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP
from tests.heartbeat.image_memory_cases import ASKED
from tests.heartbeat.test_image_description_worker import _record
from tests.heartbeat.test_image_memory_source import (
    _DATA,
    _DIGEST,
    _GROUP,
    _PHOTO,
    _PRIVATE,
    _STICKER,
    message,
    save,
)

pytestmark = pytest.mark.asyncio
_A = InboxImageNote("vlm_direct", "赤红方块")
_B = InboxImageNote("vlm_direct", "碧蓝三角")


def worker_for(home: Path, clock: ManualClock, *, local: bool = True) -> ImageMemoryWork:
    store = InboxStore(home / "inbox.db", clock)
    with store.write_tx("test.install") as conn:
        open_image_memory(conn)
    source = ImageMemorySource(
        store,
        lambda _: True,
        lambda _: True,
        grant_revision=lambda conn, key: str(grant_revision(conn, key.language_scope_key())),
    )
    config = MemoryConfig(consolidation_enabled=False, image_local_compensation_enabled=local)
    worker = ImageMemoryWork(source, config, clock)
    worker.attach()
    return worker


def archive_for(worker: ImageMemoryWork) -> InboxMediaArchive:
    path = worker.source.store.db_path
    archive = InboxMediaArchive(
        path,
        path.parent / "archive",
        worker.clock,
        max_bytes=4096,
        total_bytes=8192,
        retention_days=30,
    )
    worker.attach(archive)
    return archive


def visible_text(store: InboxStore) -> list[str]:
    with store.read_connection() as conn:
        return [
            row[0]
            for row in conn.execute(
                """SELECT text FROM memory_image_observations o
                   JOIN memory_image_fts f ON f.rowid=o.id ORDER BY o.id"""
            )
        ]


async def test_late_description_and_recovery(tmp_path: Path) -> None:
    clock = ManualClock(ASKED)
    worker = worker_for(tmp_path, clock)
    store = worker.source.store
    archive = archive_for(worker)
    row = save(store, message(_PHOTO, _PHOTO))
    assert store.add(row.perception) is None
    archive.save(row, _PHOTO, _DATA, "image/png")
    assert store.save_image_note(row.id, row.perception, 0, _A)
    with store.write_tx("test.crash") as conn:
        assert conn.execute("SELECT count(*) FROM memory_image_work").fetchone()[0] == 3
        [old] = image_work.claim(conn, clock.now(), 1)
        assert old.witness.location.path == "0"
    restarted = worker_for(tmp_path, clock)
    assert await restarted.run_slice() == 1 and not restarted.due()
    assert not visible_text(store)
    clock.advance(image_work.LEASE)
    assert restarted.due() and await restarted.run_slice() == 1
    assert visible_text(store) == [_A.value]
    with store.write_tx("test.replay") as conn:
        assert not image_work.current(conn, old, clock.now())
        assert (
            image_work.settle(conn, old, image_work.Outcome("done"), clock.now()).reason
            == "lease_changed"
        )
    current = restarted.source.store
    assert current.save_image_note(row.id, row.perception, 1, _B)
    assert current.save_image_note(row.id, row.perception, 1, _B, expected_note=_B)
    assert await restarted.run_slice() == 1
    assert visible_text(store) == [_A.value, _B.value]
    assert current.save_image_note(row.id, row.perception, 0, _B, expected_note=_A)
    assert visible_text(store) == [_B.value]
    assert await restarted.run_slice() == 1
    assert visible_text(store) == [_B.value, _B.value]
    # A replay cannot resurrect the superseded A or leave the obsolete B searchable.
    assert current.save_image_note(row.id, row.perception, 0, _A, expected_note=_B)
    await restarted.run_slice()
    assert visible_text(store) == [_B.value]
    with store.read_connection() as conn:
        assert not conn.execute(
            "SELECT 1 FROM memory_image_work WHERE stage='compensate'"
        ).fetchone()
        assert conn.execute("SELECT count(*) FROM memory_image_occurrences").fetchone()[0] == 2


async def test_unarchived_proof_and_revocation(tmp_path: Path) -> None:
    worker = worker_for(tmp_path, ManualClock(ASKED))
    store = worker.source.store
    row = save(store, message(_PHOTO, _PHOTO))
    witnesses = worker.source.capture_many([row])
    assert store.save_image_note(row.id, row.perception, 0, _A, digest=_DIGEST)
    assert store.save_image_note(row.id, row.perception, 1, _B, digest=OriginalDigest(_DATA))
    assert await worker.run_slice() == 3
    assert visible_text(store) == [_B.value]
    with store.read_connection() as conn:
        pending, active = (occurrence_at(conn, w.location) for w in witnesses)
        assert pending and pending.state == "pending"
        assert active and active.witness.digest == _DIGEST
        assert worker.source.current(active.witness, "learning", connection=conn)
        assert not worker.source.current(
            replace(pending.witness, digest=_DIGEST), "recall", connection=conn
        )
    assert not worker.source.current(active.witness, "original")
    with store.write_tx("test.revoke") as conn:
        revoke_acquisition(conn, row.conversation.language_scope_key())
    assert worker.source.current(active.witness, "recall")
    assert not worker.source.current(active.witness, "learning")
    assert store.save_image_note(row.id, row.perception, 1, _A, expected_note=_B)
    assert await worker.run_slice() == 0
    store.mark_recalled(row.conversation, "original")
    assert not worker.source.current(active.witness, "recall")


async def test_b1_verifies_unarchived_bytes_and_exact_catalogue(tmp_path: Path) -> None:
    clock = ManualClock(ASKED)
    worker = worker_for(tmp_path, clock)
    store = worker.source.store
    catalogue = EmojiStore(store.db_path, tmp_path / "emoji", clock)
    catalogue.open()
    worker.source.emoji_store = catalogue
    digest, _ = catalogue.upload(_DATA, registration_description="小猫鼓掌")
    row = save(store, message(_PHOTO))
    sticker = save(store, message(_STICKER, route=_PRIVATE))
    assert store.save_image_note(
        sticker.id, sticker.perception, 0, InboxImageNote("emoji_catalog", digest)
    )
    assert await worker.run_slice() == 2
    with store.read_connection() as conn:
        assert not conn.execute("SELECT 1 FROM memory_image_observations").fetchone()
    calls = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return _DATA, "image/png"

    async def describe(
        source: Perception, attachment: MediaReference, data: bytes, mime: str
    ) -> str:
        calls.append(data)
        return _A.value

    b1 = ImageDescriptionWorker(store, read, describe=describe)
    b1.start(
        row.conversation, row.perception.visibility, 1, [], [_record(row.id)], [row.perception]
    )
    await b1.wait()
    assert calls == [_DATA]
    assert store.save_image_note(
        sticker.id, sticker.perception, 0, InboxImageNote("emoji_catalog", digest, exact_emoji=True)
    )
    assert await worker.run_slice() == 2
    assert visible_text(store) == [_A.value]
    with store.read_connection() as conn:
        assert [
            tuple(r)
            for r in conn.execute("SELECT kind,text FROM memory_image_observations ORDER BY id")
        ] == [("model_description", _A.value), ("catalogue", None)]


async def test_independent_producer_policy_fences(tmp_path: Path) -> None:
    clock = ManualClock(ASKED)
    store = worker_for(tmp_path, clock).source.store
    policy: dict[str, str] = dict.fromkeys(
        ("global", "sent", "sticker", "forward", "local", "paid"), "1"
    )

    def start(settings: dict[str, str]) -> ImageMemoryWork:
        with store.write_tx("test.start") as conn:
            revisions = start_acquisition(conn, settings)
        source = ImageMemorySource(
            store,
            lambda _: True,
            lambda _: True,
            grant_revision=lambda *_: str(revisions["global"]),
            producer_revisions=revisions,
        )
        worker = ImageMemoryWork(source, MemoryConfig(consolidation_enabled=False), clock)
        worker.attach()
        return worker

    first = start(policy)
    archive = archive_for(first)
    row = save(store, message(_PHOTO, _STICKER))
    archive.save(row, _PHOTO, _DATA, "image/png")
    assert store.save_image_note(row.id, row.perception, 0, _A)
    [photo, sticker] = first.source.capture_many([row])
    start(dict(policy, sticker="0", local="0", paid="0"))
    resumed = start(policy)
    assert resumed.source.current(photo, "learning")
    assert not resumed.source.current(sticker, "learning")
    assert await resumed.run_slice() == 2
    assert not visible_text(store)
    with store.read_connection() as conn:
        assert occurrence_at(conn, photo.location) and not occurrence_at(conn, sticker.location)
    assert store.save_image_note(row.id, row.perception, 0, _B, expected_note=_A)
    assert await resumed.run_slice() == 1 and visible_text(store) == [_B.value]
    start({**policy, "global": "off"})
    assert not start(policy).source.current(photo, "learning")


async def test_producer_gates_bind_before_note_or_archiving(tmp_path: Path) -> None:
    worker = worker_for(tmp_path, ManualClock(ASKED), local=False)
    store = worker.source.store
    archive = archive_for(worker)
    worker.source.learns = lambda _: False
    absent = save(store, message(_PHOTO, route=_PRIVATE))
    worker.source.learns = lambda _: True
    row = save(store, message(_PHOTO))
    assert await worker.run_slice() == 1
    for item in (absent, row):
        archive.save(item, _PHOTO, _DATA, "image/png")
        assert store.save_image_note(item.id, item.perception, 0, _A)
        archive.save(item, _PHOTO, _DATA, "image/png")
    assert await worker.run_slice() == 1
    assert not visible_text(store)
    with store.read_connection() as conn:
        assert [
            tuple(r) for r in conn.execute("SELECT row_id,state FROM memory_image_occurrences")
        ] == [(str(row.id), "active")]
        assert not conn.execute("SELECT 1 FROM memory_image_work WHERE stage='caption'").fetchone()


async def test_forward_enrollment_and_receipt(tmp_path: Path) -> None:
    worker = worker_for(tmp_path, ManualClock(ASKED))
    store = worker.source.store
    card = MessageComponent("forward", 0, text=FORWARD_UNAVAILABLE, forward_id="outer")
    incoming = replace(message(), content=FORWARD_UNAVAILABLE, components=(card,))
    first = save(store, incoming)
    revoked = save(
        store, replace(incoming, route=_PRIVATE, visibility=message(route=_PRIVATE).visibility)
    )
    with store.write_tx("test.revoke") as conn:
        assert conn.execute("SELECT count(*) FROM memory_image_forward_sources").fetchone()[0] == 2
        revoke_acquisition(conn, revoked.conversation.language_scope_key())
    outer = [{"name": "甲", "content": [{"type": "image", "data": {"file": _PHOTO.file_id}}]}]
    for row in (first, revoked):
        apply_forward_data(store, row, {"outer": outer}, lambda: True)
    sent = replace(
        message(),
        sender_id="100",
        route=replace(_GROUP, message_id="receipt"),
        components=(MessageComponent("image", 0),),
    )
    media = (SentMedia(0, "asset", _DIGEST, asset_name="a.png"),)
    assert store.add_delivered(sent, sender_name="助手", sent_media=media)
    assert store.add_delivered(sent, sender_name="助手", sent_media=media) is None
    assert await worker.run_slice() == 2
    with store.read_connection() as conn:
        assert not conn.execute("SELECT 1 FROM memory_image_forward_sources").fetchone()
        assert [
            r[0] for r in conn.execute("SELECT origin FROM memory_image_occurrences ORDER BY id")
        ] == ["forward", "sent"]
        assert [
            tuple(r)
            for r in conn.execute("SELECT kind,confirmation FROM memory_image_observations")
        ] == [("self_action", "confirmed")]


async def test_rollback_cancellation_and_bounded_wakeup(tmp_path: Path) -> None:
    worker = worker_for(tmp_path, ManualClock(ASKED))
    store = worker.source.store

    def reject(conn: Connection, row: InboxMessage, first: int | None) -> None:
        worker.on_message(conn, row, first)
        raise ValueError("test rollback")

    store.on_image_message = reject
    with pytest.raises(ValueError, match="test rollback"):
        save(store, message(_PHOTO))
    assert await worker.run_slice() == 0
    worker.attach()
    save(store, message(*([_PHOTO] * 7)))
    started, release = Event(), Event()
    original = worker.process

    def block(conn: Connection) -> int:
        count = original(conn)
        started.set()
        assert release.wait(5)
        return count

    worker.process = block
    task = asyncio.create_task(worker.run_slice())
    assert await asyncio.to_thread(started.wait, 5)
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert worker.due()
    with store.read_connection() as conn:
        assert conn.execute("SELECT count(*) FROM memory_image_occurrences").fetchone()[0] == 4
    assert await worker.run_slice() == 3
    assert await worker.run_slice() == 0


async def test_core_session_reversal_and_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(ASKED)) as replay:
        host = replay.core.heartbeat
        settings, worker = host.session_settings, host.image_memory
        assert settings and worker
        store = worker.source.store
        route = replace(_GROUP, account_id=str(ACCOUNT), recipient_id=str(GROUP))
        source = message(_PHOTO, route=route)
        scope = ConversationKey.from_perception(source).language_scope_key()
        await settings.set_learning_enabled(scope, True)
        save(store, source)
        await settings.set_learning_enabled(scope, False)
        await settings.set_learning_enabled(scope, True)
        save(store, replace(source, route=replace(route, message_id="second")))
        await settings.set_settings(scope, SessionSettings(enabled=False, learning_enabled=True))
        await settings.set_settings(scope, SessionSettings(learning_enabled=True))
        save(store, replace(source, route=replace(route, message_id="third")))
        host.set_inbox_route_filter(lambda _: False)
        host.set_inbox_route_filter(lambda _: True)
        save(store, replace(source, route=replace(route, message_id="fourth")))
        start_image_work(host)
        task = host._image_lifecycle.current
        assert task
        await task
        with store.read_connection() as conn:
            assert [
                r[0]
                for r in conn.execute(
                    "SELECT state FROM memory_image_work WHERE stage='acquire' ORDER BY id"
                )
            ] == ["stale", "stale", "stale", "done"]
        assert not replay.learning_requests
    assert host._image_lifecycle.current is None
