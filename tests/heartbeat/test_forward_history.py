"""D496 authorization, scoped evidence and argument validation for nested forwards."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from aureus.common import ManualClock
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import (
    FORWARD_UNAVAILABLE,
    ForwardLayer,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.planner_tools import PlannerToolOptions, planner_tools
from aureus.heartbeat.platform_history import (
    ForwardFailure,
    ForwardRead,
    HistoryQuery,
    PlatformHistory,
)
from aureus.timeline import TimelineDatabase, VisibilityScope
from tests.heartbeat.test_platform_history_tools import NOW

_KEY = ConversationKey("qq", "bot", "private", "peer")
_PRIVATE = VisibilityScope.PRIVATE


def test_nested_forward_arguments() -> None:
    options = PlannerToolOptions(merged_forward=True)
    [tool] = [t for t in planner_tools(options) if t.name == "read_merged_forward"]
    for path in (None, "1", [False], [0], [-1], ["1"], [2.0], [1] * 6):
        with pytest.raises(ValidationError):
            tool.arguments.model_validate({"inbox_id": 1, "path": path})
    for extra in ("url", "forward_id", "user_id"):
        with pytest.raises(ValidationError):
            tool.arguments.model_validate({"inbox_id": 1, extra: "untrusted"})
    for data, expected in (({}, ()), ({"path": [1] * 5}, (1,) * 5)):
        query = tool.handle(tool.arguments.model_validate({"inbox_id": 1, **data}))
        assert isinstance(query, HistoryQuery)
        assert query.forward == ForwardRead(1, 1, 0, expected)


@pytest.fixture
def private_history(tmp_path: Path) -> Iterator[tuple[PlatformHistory, int]]:
    path, clock = tmp_path / "source.db", ManualClock(NOW)
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    try:
        history = PlatformHistory(store, timeline.platform_history, clock)
        history.allows = lambda _: True
        component = MessageComponent(
            "forward",
            0,
            text="甲：引用",
            forward_preview="[合并转发] 引用…",
            forward_id="parent",
            forward_children=(
                ForwardLayer("乙：无法读取合并转发"),
                ForwardLayer(FORWARD_UNAVAILABLE, "child"),
                ForwardLayer(FORWARD_UNAVAILABLE, "parent"),
            ),
        )
        row = store.add(
            Perception(
                "qq",
                "peer",
                "[合并转发] 引用…",
                _PRIVATE,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "private", "peer", "message"),
                components=(component,),
            )
        )
        assert row
        store.mark_read([row.id])
        yield history, row.id
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_private_read_and_evidence(private_history: tuple[PlatformHistory, int]) -> None:
    history, identifier = private_history
    evidence: set[int] = set()
    current = frozenset({identifier})
    valid = ForwardRead(identifier, 1, 0, (1,))

    async def read(query: ForwardRead, ids: frozenset[int] = current) -> str:
        return await history.read_forward(_KEY, _PRIVATE, query, evidence, ids, 300)

    denied = await read(valid, frozenset())
    assert isinstance(denied, ForwardFailure)
    assert denied == await read(replace(valid, inbox_id=identifier + 1))
    for invalid in (
        replace(valid, card=2),
        replace(valid, offset=999),
        replace(valid, path=(2, 1)),
        replace(valid, path=(3,)),
        replace(valid, path=(1,) * 6),
    ):
        assert isinstance(await read(invalid), ForwardFailure)
    assert not evidence
    page = await read(valid)
    assert "乙：无法读取合并转发" in page and not isinstance(page, ForwardFailure)
    assert evidence == {identifier}
    history.store.mark_recalled(_KEY, "message")
    evidence.clear()
    assert await read(valid) == denied and not evidence


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["permission", "source", "ticket", "unchanged"])
async def test_revalidate_after_lookup(
    private_history: tuple[PlatformHistory, int], case: str
) -> None:
    history, identifier = private_history
    calls = []

    async def resolve(row: InboxMessage, position: int, path: tuple[int, ...] = ()) -> None:
        calls.append((position, path))
        if case == "unchanged":
            return
        [card] = row.perception.components
        assert card.forward_children
        first, pending, last = card.forward_children
        child = replace(
            pending, text="丙：不可采用", forward_id="changed" if case == "ticket" else "child"
        )
        if case == "source":
            card = replace(card, text="改写")
        updated = replace(
            row.perception, components=(replace(card, forward_children=(first, child, last)),)
        )
        assert history.store.enrich_forwards(row, updated, current=lambda: True)
        if case == "permission":
            history.allows = lambda _: False

    history.resolve_forward = resolve
    evidence: set[int] = set()
    result = await history.read_forward(
        _KEY, _PRIVATE, ForwardRead(identifier, 1, 0, (2,)), evidence, frozenset({identifier}), 300
    )
    assert isinstance(result, ForwardFailure) and "不可采用" not in result
    assert calls == [(0, (2,))] and not evidence
