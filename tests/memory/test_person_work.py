"""First delivery, coalescing and retry boundaries for the fast person path (D516)."""

import sqlite3
from dataclasses import replace

import pytest

from aureus.memory.person_work import (
    drop_receipts,
    enqueue_receipt,
    ready_receipts,
    reserve_receipts,
)
from aureus.memory.summary_protocol import SummaryWindow
from aureus.memory.summary_work import (
    StaleWorkError,
    WorkOutcome,
    record_dispatch,
    settle_work,
    summary_cursor,
    work_page,
)
from tests.memory.test_summary_protocol import _statement, _window
from tests.memory.test_summary_work_store import LATER, NOW, PART
from tests.memory.test_summary_work_store import db as db


def _messages(first: int, last: int) -> SummaryWindow:
    targets = tuple(range(first, last + 1))
    return replace(
        _window(*(_statement(i, "合成的个人陈述") for i in targets)),
        start=first - 1,
        targets=targets,
    )


def test_first_confirmed_receipt_is_bound_once_and_batch_is_frozen(db: sqlite3.Connection) -> None:
    window = _messages(1, 3)
    for item in window.messages:
        assert enqueue_receipt(db, PART, str(item.sequence), item, 8, NOW)
        assert not enqueue_receipt(db, PART, "again", item, 8, NOW)
    extra = _messages(4, 4)
    assert not enqueue_receipt(db, PART, "1", extra.messages[0], 8, NOW)
    assert enqueue_receipt(db, PART, "4", extra.messages[0], 8, NOW)
    assert ready_receipts(db, NOW, lambda _: False) is None
    batch = ready_receipts(db, NOW, lambda _: True)
    assert batch and batch.reply_ids == ("1", "2", "3")
    changed = replace(
        window, messages=(replace(window.messages[0], content="改动"), *window.messages[1:])
    )
    with pytest.raises(StaleWorkError):
        reserve_receipts(db, batch, changed, NOW)
    bound = reserve_receipts(db, batch, window, NOW)
    with pytest.raises(StaleWorkError):
        reserve_receipts(db, batch, window, NOW)
    assert bound.purpose == "person" and summary_cursor(db, PART.scope) == 0
    call = record_dispatch(db, bound, NOW, 2)
    settle_work(db, call.key, call.revision, WorkOutcome(reason="format"), NOW)
    overflow = ready_receipts(db, NOW, lambda _: True)
    assert overflow and overflow.reply_ids == ("4",)
    item = reserve_receipts(db, overflow, extra, NOW)
    settle_work(db, item.key, item.revision, WorkOutcome(), NOW)
    retry = ready_receipts(db, LATER, lambda _: True)
    assert retry and retry.work and retry.targets == batch.targets
    assert retry.work.attempts == 1
    drop_receipts(db, retry, LATER, "withdrawn", invalid_targets=(1,))
    remaining = ready_receipts(db, LATER, lambda _: True)
    assert remaining and remaining.reply_ids == ("2", "3")
    updated = reserve_receipts(db, remaining, _messages(2, 3), LATER)
    assert updated.attempts == 1
    settle_work(db, updated.key, updated.revision, WorkOutcome(committed_ids=(9,)), LATER)
    assert summary_cursor(db, PART.scope) == 0
    page = work_page(db, offset=0, limit=10, state=None, allows=lambda _: True)
    assert page.total == 1 and page.completed_count == 2 and page.accepted_count == 1
    assert ready_receipts(db, LATER, lambda _: True) is None


def test_missing_recipient_and_unauthorized_neighbor_do_not_block_another_person(
    db: sqlite3.Connection,
) -> None:
    db.execute("UPDATE memory_summary_cutover SET sequence=1 WHERE family='inbox'")
    first, second, third = _messages(1, 3).messages
    assert not enqueue_receipt(db, PART, "1", first, 2, NOW)
    assert not enqueue_receipt(db, PART, "bot", replace(second, is_human=False), 2, NOW)
    assert enqueue_receipt(db, PART, "2", second, 2, NOW)
    assert enqueue_receipt(db, PART, "3", third, 3, NOW)
    batch = ready_receipts(db, NOW, lambda _: True)
    assert batch and batch.person_id == 2 and batch.reply_ids == ("2",)
    drop_receipts(db, batch, NOW, "rebound")
    fresh = ready_receipts(db, NOW, lambda _: True)
    assert fresh and fresh.person_id == 3
