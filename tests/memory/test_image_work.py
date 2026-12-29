"""T3. Durable acquisition and late observation contracts.

Adapted from MaiBot 1.4.8 pytests/A_memorix_test/test_image_writeback_journal.py
(GPL-3.0) and A_Memorix 2.0.0 test_image_memory_runtime.py (AGPL-3.0).
Use Aureus transactions, scoped source revisions, simulated dispatches and fixed time.
"""

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest

from aureus.common.image_memory_schema import open_image_memory
from aureus.common.sqlite import write_transaction
from aureus.memory.image_acquisition import start_acquisition
from aureus.memory.image_observations import (
    add_observation,
    observe_action,
    observe_catalogue,
    refresh_observation,
    supersede_observation,
)
from aureus.memory.image_occurrences import (
    ImageExcludedError,
    ImageLocation,
    ImageWitness,
    OccurrenceRef,
    invalidate_occurrence,
    record_occurrence,
    resolve_asset,
)
from aureus.memory.image_work import (
    Claim,
    Outcome,
    caption_generation,
    charge,
    claim,
    current,
    enqueue,
    load_acquisition,
    load_work,
    observe_caption,
    peek,
    renew,
    settle,
)
from aureus.memory.token_index import bigrams

NOW = datetime(2026, 12, 26, tzinfo=UTC)
EVENT = NOW - timedelta(days=1)
ORIGINAL = ImageWitness(
    ImageLocation("inbox", "scope", "41", "attachment", "0"),
    "source",
    "received",
    "image",
    "cache",
    "group",
    message_id="m1",
    speaker_id="p",
    observed_at=EVENT,
    digest="a" * 64,
    grant_revision="permission1",
    binding_revision="original1",
)
DONE = Outcome("done")


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        open_image_memory(conn)
        yield conn
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def _image(position: int) -> ImageWitness:
    return replace(
        ORIGINAL,
        location=replace(ORIGINAL.location, path=str(position)),
        binding_revision=f"original-{position}",
        attachment_id=f"cache-{position}",
    )


def _caption(
    conn: sqlite3.Connection,
    ref: OccurrenceRef | None,
    witness: ImageWitness,
    text: str = " 透明水杯 ",
    *,
    origin: str = "vlm_direct",
    limit: int | None = 2,
) -> int | None:
    return observe_caption(
        conn,
        ref,
        witness,
        text,
        origin,
        caption_generation(text, origin),
        NOW,
        compensation_limit=limit,
    )


def _acquire(conn: sqlite3.Connection, witness: ImageWitness) -> OccurrenceRef:
    enqueue(conn, "enabled", witness, "acquire", NOW)
    (work,) = claim(conn, NOW)
    assert work.witness == witness
    ref = record_occurrence(conn, work.witness, NOW)
    assert settle(conn, work, DONE, NOW) == DONE
    return ref


def _hits(conn: sqlite3.Connection, term: str) -> list[int]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT rowid FROM memory_image_fts WHERE memory_image_fts MATCH ?", (bigrams(term),)
        )
    ]


def test_paid_switch_fences_committed_and_unjoined_descriptions(db: sqlite3.Connection) -> None:
    enabled: dict[str, str] = dict.fromkeys(
        ("global", "sent", "sticker", "forward", "local", "paid"), "1"
    )
    start_acquisition(db, enabled)
    before, delayed, after = (_image(i) for i in range(3))
    assert _caption(db, _acquire(db, before), before)
    (old,) = peek(db, NOW, stage="compensate")
    holding = _acquire(db, delayed)
    assert _caption(db, None, delayed) is None
    start_acquisition(db, dict(enabled, paid="0"))
    start_acquisition(db, enabled)
    assert _caption(db, holding, delayed)
    assert _caption(db, _acquire(db, after), after)
    # A sibling arriving after re-enablement must not share the old billing group.
    assert not claim(db, NOW, stage="compensate")
    assert (stale := load_work(db, old.key)) and stale.state == "stale" and stale.attempts == 0
    (fresh,) = claim(db, NOW, stage="compensate")
    assert fresh.witness == after and fresh.window_key != old.window_key
    assert db.execute(
        "SELECT attempt_limit,attempts FROM memory_image_work WHERE reason='paid_disabled'"
    ).fetchall() == [(0, 0)]


def test_unfinished_job_survives_reopen_and_completed_job_is_not_replayed(tmp_path: Path) -> None:
    path = tmp_path / "fixture.db"
    with write_transaction(path, operation="test.enqueue") as conn:
        open_image_memory(conn)
        first = enqueue(conn, "enabled", ORIGINAL, "acquire", NOW)
        assert enqueue(conn, "enabled", ORIGINAL, "acquire", NOW) == first
        other = replace(ORIGINAL, location=replace(ORIGINAL.location, owner_key="other"))
        second = enqueue(conn, "enabled", other, "acquire", NOW)
        assert second.key != first.key
        ordered = [first.id, second.id]
        for index in range(12):
            ordered.append(enqueue(conn, "enabled", _image(index + 1), "acquire", NOW).id)
        changes = conn.total_changes
        assert len(peek(conn, NOW, 100)) == 4
        assert not peek(conn, NOW, 0)
        assert changes == conn.total_changes

    barrier = Barrier(2)

    def take_slice() -> tuple[Claim, ...]:
        barrier.wait(timeout=5)
        with write_transaction(path, operation="test.claim") as writer:
            return claim(writer, NOW, 99)

    with ThreadPoolExecutor(max_workers=2) as pool:
        packets = [pool.submit(take_slice) for _ in range(2)]
        held = sorted([item for packet in packets for item in packet.result()], key=lambda i: i.id)
    assert [item.id for item in held] == ordered[:8]
    assert len({item.token for item in held}) == 8
    with write_transaction(path, operation="test.settle") as conn:
        assert settle(conn, held[0], DONE, NOW) == DONE
        assert renew(conn, held[1], NOW + timedelta(seconds=119))
        assert settle(conn, held[2], DONE, NOW + timedelta(seconds=120)).state == "stale"

    resumed = NOW + timedelta(seconds=120)
    with write_transaction(path, operation="test.recover") as conn:
        replay = enqueue(conn, "enabled", ORIGINAL, "acquire", resumed)
        assert replay.key == first.key and replay.state == "done"
        assert load_work(conn, first.key) == load_acquisition(conn, ORIGINAL) == replay
        assert current(conn, held[1], resumed)
        assert not renew(conn, held[2], resumed)
        fresh = claim(conn, resumed)
        assert [item.id for item in fresh] == ordered[2:6]
        assert fresh[0].token != held[2].token
        assert not current(conn, held[2], resumed)
        assert settle(conn, held[2], DONE, resumed).state == "stale"
        assert current(conn, fresh[0], resumed)


@pytest.mark.parametrize("early", [True, False])
def test_description_arriving_before_asset_is_applied_after_ingest(
    db: sqlite3.Connection, early: bool
) -> None:
    unresolved = replace(ORIGINAL, digest=None)
    assert _caption(db, None, ORIGINAL) is None
    assert not db.execute("SELECT 1 FROM memory_image_work").fetchall()
    enqueue(db, "enabled", unresolved, "acquire", NOW)
    if early:
        assert _caption(db, None, ORIGINAL, limit=0) is None
        payload = db.execute("SELECT * FROM memory_image_work WHERE stage='caption'").fetchone()
        assert payload is not None and "透明水杯" not in repr(tuple(payload))
    pending = _acquire(db, unresolved)
    ref = resolve_asset(db, pending, pending.revision, ORIGINAL.digest or "")
    identifier = _caption(db, ref, ORIGINAL, limit=2 if early else 0)
    assert identifier is not None and _hits(db, "水杯") == [identifier]
    assert _caption(db, ref, ORIGINAL, "透明水杯", limit=3) is None
    assert db.execute(
        "SELECT text,confirmation,observed_at,recorded_at FROM memory_image_observations"
    ).fetchall() == [("透明水杯", "unconfirmed", EVENT.timestamp(), NOW.timestamp())]
    assert db.execute(
        "SELECT state,reason,attempts,attempt_limit FROM memory_image_work WHERE stage='compensate'"
    ).fetchall() == [("deferred", "paid_disabled", 0, 0)]
    assert not claim(db, NOW, stage="compensate", cleared=("paid_disabled",))
    assert not claim(db, NOW, stage="caption")
    assert db.execute("SELECT terms FROM memory_image_fts").fetchall() == [(None,)]


def test_description_compensation_is_durable_and_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "fixture.db"
    with write_transaction(path, operation="test.enqueue") as conn:
        open_image_memory(conn)
        for index in (1, 0):
            witness = _image(index)
            assert _caption(conn, _acquire(conn, witness), witness)
        first = claim(conn, NOW, stage="compensate")
        assert len(first) == 2 and first[0].batch_key == first[1].batch_key
        assert not current(conn, first[:1], NOW)
        assert not charge(conn, first[1], NOW)
        assert not charge(conn, first, NOW, limit=0)
        assert charge(conn, first[::-1], NOW)
        assert not claim(conn, NOW, stage="compensate")
        assert _caption(conn, _acquire(conn, _image(2)), _image(2), "蓝色玻璃")
        late = claim(conn, NOW, stage="compensate")
        assert len(late) == 1 and late[0].batch_key != first[0].batch_key
        assert settle(conn, late, DONE, NOW) == DONE
    # A lost dispatch counts. The retry retains its immutable set and does not include late.
    at = NOW + timedelta(seconds=120)
    with write_transaction(path, operation="test.recover") as conn:
        assert not charge(conn, first, at)
        retry = claim(conn, at, stage="compensate")
        assert [row.attempts for row in retry] == [1, 0]
        assert retry[0].batch_key == first[0].batch_key
        assert not charge(conn, first, at)
        assert charge(conn, retry, at)
        assert not charge(conn, retry, at)
        assert settle(conn, retry, Outcome("deferred", "provider"), at) == Outcome(
            "failed", "attempt_limit"
        )
        assert conn.execute("SELECT sum(attempts) FROM memory_image_work").fetchone()[0] == 2
        assert not peek(conn, at, stage="compensate", cleared=("provider",))


def test_expired_last_attempt_does_not_reopen(db: sqlite3.Connection) -> None:
    assert _caption(db, _acquire(db, ORIGINAL), ORIGINAL, limit=1)
    first = claim(db, NOW, stage="compensate")
    assert charge(db, first, NOW)
    assert not claim(db, NOW + timedelta(minutes=2), stage="compensate")
    assert db.execute(
        "SELECT state,attempts,lease_token FROM memory_image_work WHERE stage='compensate'"
    ).fetchall() == [("failed", 1, None)]


def test_group_caps_and_identity_are_independent_of_order(db: sqlite3.Connection) -> None:
    for position, limit in enumerate((3, 1, 2, 3, 2)):
        witness = _image(position)
        assert _caption(db, _acquire(db, witness), witness, limit=limit)
    db.execute(
        "UPDATE memory_image_work SET due_at=due_at-1 WHERE stage='compensate' AND attempt_limit=1"
    )
    batch = claim(db, NOW, stage="compensate")
    assert len(batch) == 4 and all(item.attempt_limit == 1 for item in batch)
    assert batch[0].witness == _image(0)
    assert not charge(db, (*batch[:3], replace(batch[3], generation="old")), NOW)
    assert not charge(db, replace(batch[0], batch_key=None), NOW)
    assert charge(db, batch[::-1], NOW)
    assert not charge(db, batch, NOW)
    assert settle(db, batch, DONE, NOW) == DONE
    (remaining,) = claim(db, NOW, stage="compensate")
    assert remaining.attempts == 0 and remaining.witness == _image(4)


def test_replayed_receipt_cannot_publish_after_source_revision_change(
    db: sqlite3.Connection,
) -> None:
    assert _caption(db, _acquire(db, ORIGINAL), ORIGINAL)
    packet = claim(db, NOW, stage="compensate")
    assert current(db, packet, NOW)
    db.execute("UPDATE memory_image_occurrences SET revision=revision+1")
    assert not current(db, packet, NOW)
    assert not charge(db, packet, NOW)
    assert settle(db, packet, DONE, NOW) == Outcome("stale", "source_changed")


def test_new_description_cannot_undo_a_disabled_observation(db: sqlite3.Connection) -> None:
    ref = _acquire(db, ORIGINAL)
    saved = _caption(db, ref, ORIGINAL)
    assert saved
    db.execute("UPDATE memory_image_observations SET state='disabled',revision=revision+1")
    refresh_observation(db, saved)
    assert not _caption(db, ref, ORIGINAL, "红色茶杯")
    assert not _hits(db, "水杯") and not _hits(db, "茶杯")
    assert not claim(db, NOW, stage="compensate")


def test_blockers_do_not_charge_and_different_windows_do_not_merge(db: sqlite3.Connection) -> None:
    for witness in [
        ORIGINAL,
        replace(_image(1), source_revision="changed"),
        replace(_image(2), observed_at=EVENT + timedelta(seconds=1)),
        replace(_image(3), location=replace(_image(3).location, owner_key="other")),
    ]:
        assert _caption(db, _acquire(db, witness), witness)
    until = NOW + timedelta(minutes=1)
    blocked = Outcome("deferred", "no_route", until)
    for _ in range(4):
        packet = claim(db, NOW, stage="compensate")
        assert len(packet) == 1
        assert settle(db, packet, blocked, NOW) == blocked
    assert not peek(db, NOW, stage="compensate", cleared=("no_route",))
    assert not peek(db, until, stage="compensate", cleared=("budget",))
    ready = claim(db, until, stage="compensate", cleared=("no_route",))
    assert len(ready) == 1 and ready[0].attempts == 0


def test_reject_stale_grants_untrusted_notes_and_withdrawals(db: sqlite3.Connection) -> None:
    ref = _acquire(db, ORIGINAL)
    for wrong in (
        replace(ORIGINAL, grant_revision="re_enabled"),
        replace(ORIGINAL, digest="b" * 64),
        replace(ORIGINAL, binding_revision="replacement"),
        replace(ORIGINAL, speaker_id="other"),
    ):
        assert _caption(db, ref, wrong) is None
    for origin in ("vlm", "emoji_catalog", "visual_similar"):
        assert _caption(db, ref, ORIGINAL, origin=origin) is None
    assert observe_caption(db, ref, ORIGINAL, "水杯", "vlm_exact", "wrong", NOW) is None
    assert not _hits(db, "水杯")
    assert _caption(db, ref, ORIGINAL, origin="vlm_exact")
    batch = claim(db, NOW, stage="compensate")
    assert current(db, batch, NOW)
    invalidate_occurrence(db, ref)
    assert not current(db, batch, NOW)
    assert not charge(db, batch, NOW)
    assert not _hits(db, "水杯")
    assert _caption(db, ref, ORIGINAL, "旧回调") is None


def test_manual_observation_correction_and_link_invalidation(db: sqlite3.Connection) -> None:
    ref = _acquire(db, ORIGINAL)
    previous = _caption(db, ref, ORIGINAL)
    assert previous and _hits(db, "水杯") == [previous]
    batch = claim(db, NOW, stage="compensate")
    revised = _caption(db, ref, ORIGINAL, "白色茶杯")
    assert revised and _hits(db, "茶杯") == [revised]
    assert not current(db, batch, NOW)
    assert not _hits(db, "水杯")
    assert _caption(db, ref, ORIGINAL) is None
    db.execute(
        """INSERT INTO memory_image_links(occurrence_id,observation_id,target_type,target_id,
           support_key,relation,evidence_revision) VALUES(?,?,'fact','f','s','supports','v1')""",
        (ref.id, revised),
    )
    manual = add_observation(
        db, ref, "correction", "confirmed", "operator", "v2", NOW, text="红色花瓶"
    )
    assert manual
    supersede_observation(db, revised, manual)
    assert _caption(db, ref, ORIGINAL, "黄色茶杯") is None
    assert not _hits(db, "茶杯") and _hits(db, "花瓶") == [manual]
    assert db.execute("SELECT state FROM memory_image_links").fetchall() == [("invalid",)]
    assert not claim(db, NOW, stage="compensate")
    assert db.execute("SELECT COUNT(*) FROM memory_image_observations").fetchone() == (3,)


def test_references_never_copy_catalogue_or_original_speech(db: sqlite3.Connection) -> None:
    sent = replace(
        ORIGINAL,
        location=replace(ORIGINAL.location, position_kind="segment"),
        origin="sent",
        kind="sticker",
    )
    ref = _acquire(db, sent)
    assert observe_action(db, ref, NOW)
    assert not observe_action(db, ref, NOW)
    assert not observe_catalogue(db, ref, "b" * 64, "rev", NOW)
    assert observe_catalogue(db, ref, "a" * 64, "rev", NOW)
    assert db.execute("SELECT text FROM memory_image_observations").fetchall() == [(None,), (None,)]
    assert not _caption(db, ref, sent)
    assert not db.execute("SELECT 1 FROM memory_image_fts").fetchall()


def test_exclusion_and_paused_history_prevent_publication(db: sqlite3.Connection) -> None:
    db.execute("""INSERT INTO memory_image_history_jobs(job_key,reference,tier,selection,
        limits,state,created_at,updated_at) VALUES('j','r',3,'{}','{}','running',1,1)""")
    enqueue(db, "1", ORIGINAL, "acquire", NOW, job_key="j", purpose="history")
    assert not claim(db, NOW)
    (item,) = claim(db, NOW, job_key="j")
    assert current(db, item, NOW)
    db.execute("UPDATE memory_image_history_jobs SET state='paused'")
    assert not current(db, item, NOW)
    assert settle(db, item, DONE, NOW).state == "stale"
    assert not claim(db, NOW + timedelta(minutes=10), job_key="j")
    db.execute("UPDATE memory_image_history_jobs SET state='running',revision=revision+1")
    assert not current(db, item, NOW)
    assert not renew(db, item, NOW)
    db.execute("INSERT INTO memory_image_exclusions VALUES(?)", (ORIGINAL.generation_key,))
    with pytest.raises(ImageExcludedError):
        enqueue(db, "1", ORIGINAL, "acquire", NOW)
    with pytest.raises(ValueError, match="状态码"):
        Outcome("failed", "private content")
