"""R70: resident and external foreground work share the same priority boundary."""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.heartbeat import TrustLevel
from aureus.heartbeat.inbox_attention import InboxSelection
from tests.heartbeat.test_residence import (
    Organs,
    _open_residence,
    active_inbox,
    finish_round,
    immediate_config,
    running_heart,
    save,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["current", "withdrawn", "expired", "unverified", "revoked"])
async def test_resident_owner_vs_mention(tmp_path: Path, state: str) -> None:
    organs = Organs()
    organs.response = "第一段。///第二段。"
    config = immediate_config(
        typing_delay_enabled=True,
        typing_jitter_min_seconds=10,
        typing_jitter_max_seconds=10,
        inbox_stale_message_seconds=30,
    )
    async with running_heart(
        tmp_path, config, organs, confirms_delivery=True, special_contact=True
    ) as (heart, store, clock, sent):
        await _open_residence(heart, "A")
        heart.on_inbox_message(save(store, "A", "开始", mentioned=True))
        await finish_round(heart)
        assert len(sent) == 1
        organs.reply = False
        trust = TrustLevel.UNVERIFIED if state == "unverified" else TrustLevel.VERIFIED_CONTACT
        owner = save(store, "A", "维护员提问", sender="owner", trust=trust)
        heart.on_inbox_message(owner)
        if state == "expired":
            clock.advance(timedelta(microseconds=1))
        other = save(store, "B", "邻群点名", mentioned=True)
        heart.on_inbox_message(other)
        await heart.beat()
        assert not heart.is_thinking
        assert sent[0].confirm_delivery
        sent[0].confirm_delivery()
        clock.advance(timedelta(seconds=30))
        await heart.beat()
        assert not heart.is_thinking
        assert [message.content for message in sent] == ["第一段。", "第二段。"]
        if state == "withdrawn":
            store.mark_recalled(owner.conversation, "维护员提问")
        elif state == "revoked":
            assert heart._people
            heart._people.ensure_user("维护员", [])
        assert sent[1].confirm_delivery
        sent[1].confirm_delivery()
        await heart.beat()
        await heart.wait_for_thought()
        assert len(organs.plans) == 2
        expected = owner if state == "current" else other
        assert organs.plans[-1].context["in_reply_to_inbox_ids"] == [expected.id]
        if state == "current":
            await heart.beat()
            await heart.wait_for_thought()
            assert organs.plans[-1].context["in_reply_to_inbox_ids"] == [other.id]
        assert len(sent) == 2


@pytest.mark.asyncio
async def test_owner_during_repeated_mentions(tmp_path: Path) -> None:
    organs = Organs()
    organs.reply = False
    config = immediate_config(
        message_debounce_mode="fast", working_memory_capacity=7, working_memory_retain=2
    )
    async with running_heart(tmp_path, config, organs) as (heart, store, clock, sent):
        inbox = active_inbox(heart)
        start = save(store, "A", "开始")
        await inbox.read_selection(InboxSelection(start.conversation, 1), now=clock.now())
        owners = [save(store, "A", f"维护员来信{n}", sender="owner") for n in range(18)]
        heart.on_inbox_message(owners[-1])
        mentions = []
        for n in range(3):
            for room in ("B", "C"):
                row = save(store, room, f"点名{room}-{n}", mentioned=True)
                mentions.append(row)
                heart.on_inbox_message(row)
            await heart.beat()
            assert not heart.is_thinking
        assert not store.list_unread(start.conversation)
        clock.advance(timedelta(seconds=10))
        for _ in range(5):
            await heart.beat()
            await heart.wait_for_thought()
        batches = [plan.context["in_reply_to_inbox_ids"] for plan in organs.plans]
        assert all(0 < len(batch) <= 7 for batch in batches)
        assert [i for batch in batches[:3] for i in batch] == [row.id for row in owners]
        assert batches[3:] == [[item.id for item in mentions[offset::2]] for offset in (0, 1)]
        assert not sent
