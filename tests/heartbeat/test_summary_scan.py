"""Choose one current consolidation scope before retrieving any historical evidence."""

from datetime import timedelta
from sqlite3 import Connection

import pytest

from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.memory import SummaryScope, parse_delta
from aureus.memory.summary_protocol import SummaryEvidence
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig

_SECOND = ConversationKey("qq", "100", "group", "301")
_OTHER_SCOPE = (_SECOND.language_scope_key(), VisibilityScope.GROUP)


def _seed(rig: Rig, recipient: str, number: int) -> None:
    place = f"Town{recipient}-{number}"
    message = f"observation-{place}"
    rig.add(message, f"I live in {place}.", recipient=recipient)
    rig.add(f"context-{place}", "Thanks.", recipient=recipient)
    window = rig.window()
    assert window.scope[0] == ConversationKey("qq", "100", "group", recipient).language_scope_key()
    delta = parse_delta(_answer(place, place, message=message), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)


def _observe(rig: Rig) -> list[SummaryScope]:
    checked = []

    def check(
        connection: Connection,
        scope: SummaryScope,
        evidence: SummaryEvidence,
    ) -> bool:
        checked.append(scope)
        return rig.source.check_evidence(connection, scope, evidence)

    rig.index.summary_evidence = check
    return checked


def test_idle_quiet_and_retry_scans_skip_all_previous_evidence(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.source.allows = lambda _: True
    for number in range(4):
        _seed(rig, str(300 + number), 1)
    checked = _observe(rig)
    connections: list[Connection | None] = []
    read_window = rig.inbox.summary_queries.summary_window

    def read(
        conversation: ConversationKey,
        visibility: VisibilityScope,
        after_id: int,
        limit: int,
        *,
        connection: Connection | None = None,
    ) -> tuple[InboxMessage, ...]:
        connections.append(connection)
        return read_window(conversation, visibility, after_id, limit, connection=connection)

    monkeypatch.setattr(rig.inbox.summary_queries, "summary_window", read)
    assert rig.source.scan_windows(2, None) == (None, None)
    assert not checked
    assert len(connections) == 4 and len(set(connections)) == 1 and connections[0] is not None
    rig.add("tail", "A quiet chat.")
    assert rig.source.scan_windows(2, None) == (None, rig.clock.now() + timedelta(hours=1))
    assert not checked
    rig.add("full", "Another message.")
    cooldown = {rig.scope: rig.clock.now() + timedelta(minutes=1)}
    assert rig.source.scan_windows(2, cooldown) == (None, None)
    assert not checked


def test_only_selected_scope_loads_complete_references(rig: Rig) -> None:
    rig.source.allows = lambda _: True
    _seed(rig, "300", 1)
    for number in range(16):
        _seed(rig, "301", number)
    expected = rig.index.summary_reference(_OTHER_SCOPE)
    assert len(expected[1]) == len(expected[2]) == 16
    rig.add("first", "First message.", recipient="301")
    rig.add("second", "Second message.", recipient="301")
    rig.clock.advance(timedelta(seconds=1))
    rig.add("later", "Ready but later.")
    rig.add("last", "Ready too.")
    checked = _observe(rig)
    window = rig.window()
    assert window.scope == _OTHER_SCOPE
    assert (window.start, window.previous_summaries, window.previous_facts) == expected
    assert set(checked) == {_OTHER_SCOPE}
    assert [message.message_id for message in window.messages] == ["first", "second"]


@pytest.mark.parametrize("change", ["cursor", "withdrawal", "permission"])
def test_scan_discards_a_window_that_changed_during_selection(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    _seed(rig, "300", 1)
    rig.add("first", "First message.")
    rig.add("second", "Second message.")
    candidate = rig.window()
    read = rig.inbox.summary_queries.summary_window
    changed = False

    def race(
        conversation: ConversationKey,
        visibility: VisibilityScope,
        after_id: int,
        limit: int,
        *,
        connection: Connection | None = None,
    ) -> tuple[InboxMessage, ...]:
        nonlocal changed
        messages = read(conversation, visibility, after_id, limit, connection=connection)
        if not changed:
            changed = True
            if change == "cursor":
                assert rig.index.commit_summary(
                    candidate,
                    parse_delta(
                        '{"summary":"","entities":[],"relations":[],"facts":[]}', candidate
                    ),
                    rig.source.check_window,
                )
            elif change == "withdrawal":
                rig.inbox.mark_recalled(rig.key, "first")
            else:
                rig.source.allows = lambda _: False
        return messages

    monkeypatch.setattr(rig.inbox.summary_queries, "summary_window", race)
    assert rig.source.next_window(2) is None
    assert changed
