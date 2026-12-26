"""Use the real Inbox, Memory store and source verifier for independent observations."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta

import pytest

from aureus.common.sqlite import open_connection
from aureus.memory import (
    LifecycleAction,
    LifecycleConflictError,
    MemorySource,
    SummaryDelta,
    SummaryWindow,
    parse_delta,
)
from aureus.memory.fact_dependencies import PendingFact
from aureus.memory.fact_supports import candidate_facts
from aureus.memory.person_work import enqueue_receipt, ready_receipts, reserve_receipts
from aureus.memory.summary_store import knowledge_summaries, profile_refresh_facts
from aureus.memory.summary_work import (
    Partition,
    checkpoint_delta,
    get_work,
    prepare_checkpoint,
    record_dispatch,
    refs_for,
    reserve_window,
    restore_checkpoint,
)
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig

_FACT = MemorySource("aureus", "memory", "summary_facts", (1,))
_TEXT = "我住在晴桂巷。"
_VALUE = "晴桂巷"


@pytest.fixture(autouse=True)
def allow_fixture_scope(rig: Rig) -> None:
    rig.index.summary_scope_allowed = rig.source.allows_scope


def _add(rig: Rig, key: str) -> SummaryWindow:
    rig.add(key, _TEXT)
    rig.add(f"other-{key}", "合成的上下文")
    return rig.window()


def _publish(rig: Rig, key: str) -> int | None:
    window = _add(rig, key)
    delta = parse_delta(_answer(_VALUE, _TEXT, message=key), window)
    with closing(open_connection(rig.path)) as conn, conn:
        return rig.index.commit_summary_in_transaction(conn, window, delta, rig.source.check_window)


def _person(rig: Rig, window: SummaryWindow) -> int | None:
    now = rig.clock.now()
    with closing(open_connection(rig.path)) as conn, conn:
        target = window.messages[0]
        assert enqueue_receipt(conn, Partition("inbox", rig.scope), "adopted", target, 9, now)
        batch = ready_receipts(conn, now, rig.source.allows_scope)
        assert batch
        _, summaries, facts = rig.index.summary_reference(rig.scope, connection=conn)
        fast = replace(
            window,
            targets=(target.sequence,),
            receipts=batch,
            messages=(target,),
            previous_summaries=summaries,
            previous_facts=facts,
        )
        delta = parse_delta(_answer(_VALUE, _TEXT, message=target.message_id), fast)
        work = reserve_receipts(conn, batch, fast, now)
        work = record_dispatch(conn, work, now, 2)
        work = checkpoint_delta(conn, work, prepare_checkpoint(work, fast, delta), now)
        return rig.index.commit_summary_in_transaction(
            conn, replace(fast, work=work), delta, rig.source.check_window
        )


@pytest.mark.parametrize("person_first", [True, False])
def test_observation_ignores_producer_and_extraction_time(rig: Rig, person_first: bool) -> None:
    rig.index.summary_person_for_claim = lambda *_: 9
    window = _add(rig, "first")
    source_time = rig.clock.now()
    rig.clock.advance(timedelta(minutes=3))
    if person_first:
        assert _person(rig, window) == 1
        assert rig.index.summary_reference(rig.scope)[:2] == (0, ())
        window = rig.window()
    delta = parse_delta(_answer(_VALUE, _TEXT, message="first"), window)
    with closing(open_connection(rig.path)) as conn, conn:
        assert rig.index.commit_summary_in_transaction(
            conn, window, delta, rig.source.check_window
        ) == int(not person_first)
    if not person_first:
        assert _person(rig, window) == 0
    assert rig.index.summary_reference(rig.scope)[0] == 2
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and len(detail.supports) == 1 and len(detail.evidence) == 1
    [support] = detail.supports
    assert support.origin == ("person" if person_first else "summary")
    assert support.observed_at == source_time and support.recorded_at == rig.clock.now()
    with closing(open_connection(rig.path)) as conn:
        assert conn.execute("SELECT count(*) FROM memory_summary_facts").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM memory_fact_supports").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM memory_summary_deltas").fetchone()[0] == 1
        if person_first:
            assert [
                kind
                for kind, _ in knowledge_summaries(
                    conn, rig.source.check_evidence, rig.source.allows_scope
                )
            ] == ["fact"]


def test_two_independent_supports(rig: Rig) -> None:
    rig.index.summary_person_for_claim = lambda *_: 9
    assert _publish(rig, "first") == 1
    rig.clock.advance(timedelta(minutes=1))
    assert _publish(rig, "second") == 0
    rig.index.close()
    rig.index.open()
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and len(detail.supports) == 2
    rig.inbox.mark_recalled(rig.key, "second")
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and detail.status == "active"
    assert [(g.status, len(g.evidence)) for g in detail.supports] == [("missing", 0), ("active", 1)]
    assert [e.reference for e in detail.evidence] == ["first"]
    with closing(open_connection(rig.path)) as conn, conn:
        assert (
            len(
                profile_refresh_facts(
                    conn,
                    9,
                    rig.source.allows_scope,
                    rig.source.check_evidence,
                    rig.index.summary_person_for_claim,
                )
            )
            == 1
        )
        [current] = candidate_facts(
            conn,
            rig.scope,
            "200",
            rig.source.check_evidence,
            rig.source.allows_scope,
            rig.index.summary_person_for_claim,
            fact_ids=(1,),
        )
        assert current.identifier == 1 and current.revision
        conn.execute("UPDATE inbox_messages SET content=? WHERE id=1", ("我以前住在晴桂巷。",))
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and detail.status == "missing" and not detail.text and not detail.evidence
    assert not rig.index.search([_VALUE], (), 5, summary_scope=rig.scope)
    assert rig.index.summary_reference(rig.scope) == (4, (), ())
    with closing(open_connection(rig.path)) as conn:
        assert not profile_refresh_facts(
            conn,
            9,
            rig.source.allows_scope,
            rig.source.check_evidence,
            rig.index.summary_person_for_claim,
        )
        assert not list(
            knowledge_summaries(conn, rig.source.check_evidence, rig.source.allows_scope)
        )


def test_same_window_groups_and_permanent_removal(rig: Rig) -> None:
    rig.add("a", _TEXT)
    rig.add("b", _TEXT)
    window = rig.window()
    payload = json.loads(_answer(_VALUE, _TEXT, message="a"))
    second = json.loads(_answer(_VALUE, _TEXT, message="b"))["facts"][0]
    second["fact_id"] = "f2"
    payload["facts"].append(second)
    proposal = parse_delta(json.dumps(payload), window)
    assert rig.index.commit_summary(window, proposal, rig.source.check_window)
    allowed = rig.source.allows_scope
    detail = rig.index.summary_resource(_FACT, allowed)
    assert detail and len(detail.supports) == 2
    items, _, _ = rig.index.browse_text_resources(
        "", "fact_claims", "", "", 0, 10, can_show_summary=allowed
    )
    [item] = items
    assert "supports" not in item
    assert rig.index.permanently_remove([("summary", 1, item["removal_version"])], allowed)
    with closing(open_connection(rig.path)) as conn, conn:
        assert conn.execute("SELECT count(*) FROM memory_support_exclusions").fetchone()[0] == 2
        assert not conn.execute("SELECT * FROM memory_fact_supports").fetchall()
        conn.execute("DELETE FROM memory_summary_cursors")
    assert rig.index.commit_summary(rig.window(), proposal, rig.source.check_window)
    assert not rig.index.search([_VALUE], (), 5, summary_scope=rig.scope)
    assert _publish(rig, "fresh") == 1


@pytest.mark.parametrize("action", ["disable", "correct"])
def test_repeat_does_not_attach_to_manually_maintained_fact(
    rig: Rig, action: LifecycleAction
) -> None:
    assert _publish(rig, "first") == 1
    allows = rig.source.allows_scope
    text = "维护者校正后的内容" if action == "correct" else None
    plan = rig.index.preview_lifecycle(_FACT, action, text, allows, lambda: True)
    assert plan and rig.index.apply_lifecycle(
        str(plan["plan_id"]), allows, lambda: True, undo=False
    )
    assert _publish(rig, "second") == 0
    with closing(sqlite3.connect(rig.path)) as conn:
        assert conn.execute("SELECT count(*) FROM memory_fact_supports").fetchone() == (1,)


def test_rebinding_invalidates_existing_assertion(rig: Rig) -> None:
    rig.index.summary_person_for_claim = lambda *_: 9
    assert _publish(rig, "first") == 1
    rig.index.summary_person_for_claim = lambda *_: 12
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and detail.status == "missing" and not detail.evidence
    assert _publish(rig, "next") == 1
    [hit] = rig.index.search([_VALUE], (), 5, summary_scope=rig.scope, fact_only=True)
    assert hit.source and hit.source.key == (2,)


def test_linked_accounts_authorize_each_group_before_aggregation(rig: Rig) -> None:
    rig.index.summary_person_for_claim = lambda *_: 9
    assert _publish(rig, "first") == 1
    rig.source.allows = lambda _: True
    rig.add("later", _TEXT, sender="400", recipient="500")
    rig.add("another", "上下文", recipient="500")
    window = rig.window()
    assert window.scope != rig.scope
    delta = parse_delta(_answer(_VALUE, _TEXT, message="later", sender="400"), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    assert len(rig.index.search([_VALUE], (), 5, summary_scope=rig.scope, fact_only=True)) == 1
    for scope, message in ((rig.scope, "first"), (window.scope, "later")):
        detail = rig.index.summary_resource(_FACT, {scope}.__contains__)
        assert detail and len(detail.supports) == 1
        assert [e.reference for e in detail.evidence] == [message]
    rig.source.allows = lambda key: key != rig.key
    with closing(open_connection(rig.path)) as conn:
        facts = profile_refresh_facts(
            conn,
            9,
            rig.source.allows_scope,
            rig.source.check_evidence,
            rig.index.summary_person_for_claim,
            accounts=("400",),
        )
        assert len(facts) == 1 and facts[0][0] == 1
        [(_, fact)] = knowledge_summaries(conn, rig.source.check_evidence, rig.source.allows_scope)
        assert fact.source == _FACT and fact.evidence[0].reference == "later"
    assert not rig.index.summary_resource(_FACT, lambda scope: scope == rig.scope)


def test_legacy_group_retains_unknown_observation_time(rig: Rig) -> None:
    assert _publish(rig, "legacy") == 1
    with closing(open_connection(rig.path)) as conn, conn:
        conn.execute("DELETE FROM memory_fact_supports")
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and len(detail.supports) == 1
    assert detail.supports[0].origin == "legacy" and detail.supports[0].observed_at is None
    assert _publish(rig, "later") == 0
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and {support.origin for support in detail.supports} == {"legacy", "summary"}
    rig.inbox.mark_recalled(rig.key, "later")
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and [e.reference for e in detail.evidence] == ["legacy"]


def test_relative_day_uses_each_source_timestamp(rig: Rig) -> None:
    for number in range(2):
        message = f"step-{number}"
        text = "昨天我住在晴桂巷。"
        rig.add(message, text)
        rig.add(f"other-{number}", "上下文")
        window = rig.window()
        payload = json.loads(_answer(_VALUE, text, message=message))
        payload["facts"][0]["time"] = "昨天"
        delta = parse_delta(json.dumps(payload), window)
        rig.clock.advance(timedelta(days=1))
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
    _, _, facts = rig.index.summary_reference(rig.scope)
    assert [fact.time for fact in facts] == ["2026-11-24", "2026-11-23"]


def _validated(rig: Rig, window: SummaryWindow, delta: SummaryDelta) -> SummaryWindow:
    now = rig.clock.now()
    with closing(open_connection(rig.path)) as conn, conn:
        work = window.work or reserve_window(
            conn, Partition("inbox", window.scope), window.start, refs_for(window), now
        )
        call = record_dispatch(conn, work, now, 2)
        saved = checkpoint_delta(conn, call, prepare_checkpoint(call, window, delta), now)
        return replace(window, work=saved)


def test_partial_delta_restart(rig: Rig) -> None:
    facts = []
    for index in range(10):
        message = f"m{index}"
        value = f"日程{index}"
        text = f"我参加了{value}。"
        rig.add(message, text)
        [fact] = json.loads(_answer(value, text, message=message))["facts"]
        fact.update(fact_id=f"F{index}", text=f"阿青参加了{value}。", predicate="活动")
        facts.append(fact)
    initial = rig.source.next_window(10)
    assert initial
    partial = replace(
        initial,
        protocol=2,
        pending=tuple(PendingFact(f"F{i}", "format", "facts", True) for i in (8, 9)),
    )
    delta = SummaryDelta(summary=facts[0]["text"], facts=facts[:8], entities=[], relations=[])
    selected = _validated(rig, partial, delta)
    assert selected.work
    key = selected.work.key
    rig.index.close()
    rig.index.open()
    with closing(open_connection(rig.path)) as conn, conn:
        restored = restore_checkpoint(get_work(conn, key), initial)
        assert restored and restored == (selected, delta)
        replay, proposal = restored
        assert (
            rig.index.commit_summary_in_transaction(conn, replay, proposal, rig.source.check_window)
            == 8
        )
        work = get_work(conn, key)
        assert (work.accepted_count, work.pending_count, work.attempts) == (8, 2, 1)
        assert (work.state, work.stage, work.checkpoint) == ("pending", "pending", None)
    rig.index.close()
    rig.index.open()
    cursor, _, previous = rig.index.summary_reference(rig.scope)
    assert cursor == 0 and len(previous) == 8
    rig.clock.advance(timedelta(minutes=1))
    retry = rig.source.next_window(10)
    assert retry and retry.work == work
    full = SummaryDelta(summary=delta.summary, facts=facts, entities=[], relations=[])
    ready = _validated(rig, replace(retry, protocol=2), full)
    with closing(open_connection(rig.path)) as conn, conn:
        assert (
            rig.index.commit_summary_in_transaction(conn, ready, full, rig.source.check_window) == 2
        )
        done = get_work(conn, key)
        assert (done.accepted_count, done.pending_count, done.attempts) == (10, 0, 2)
        assert conn.execute("SELECT count(*) FROM memory_fact_supports").fetchone()[0] == 10
    assert rig.index.summary_reference(rig.scope)[0] == 10


def test_conflict_suppressed_until_objection_withdrawn(rig: Rig) -> None:
    assert _publish(rig, "first") == 1
    rig.add("change", "更正，我搬到南山路。")
    rig.add("other", "上下文")
    window = rig.window()
    partial = replace(
        window,
        protocol=2,
        pending=(PendingFact("F1", "conflict", "facts", False, (1,), window.messages[0].sequence),),
    )
    empty = SummaryDelta(summary="", facts=[], entities=[], relations=[])
    selected = _validated(rig, partial, empty)
    assert selected.work
    with closing(open_connection(rig.path)) as conn, conn:
        assert (
            rig.index.commit_summary_in_transaction(conn, selected, empty, rig.source.check_window)
            == 0
        )
        assert get_work(conn, selected.work.key).state == "paused"
        assert not list(
            knowledge_summaries(conn, rig.source.check_evidence, rig.source.allows_scope)
        )
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and detail.status == "conflicted" and not detail.is_recallable
    assert not rig.index.search([_VALUE], (), 4, summary_scope=rig.scope)
    assert not rig.index.search_graph_recall(("阿青",), 3, summary_scope=rig.scope)
    rig.inbox.mark_recalled(rig.key, "change")
    detail = rig.index.summary_resource(_FACT, rig.source.allows_scope)
    assert detail and detail.status == "active" and detail.is_recallable


def test_new_support_invalidates_existing_confirmation(rig: Rig) -> None:
    assert _publish(rig, "first") == 1
    allows = rig.source.allows_scope
    [item], _, _ = rig.index.browse_text_resources(
        "", "fact_claims", "", "", 0, 10, can_show_summary=allows
    )
    plan = rig.index.preview_lifecycle(_FACT, "disable", None, allows, lambda: True)
    assert plan
    assert _publish(rig, "second") == 0
    with pytest.raises(LifecycleConflictError):
        rig.index.apply_lifecycle(str(plan["plan_id"]), allows, lambda: True, undo=False)
    assert not rig.index.permanently_remove([("summary", 1, item["removal_version"])], allows)
    detail = rig.index.summary_resource(_FACT, allows)
    assert detail and len(detail.supports) == 2 and detail.is_recallable
