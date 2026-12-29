"""D417 keeps the original group display separate from the model's primary name."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.channels.qq import QQChannel, QQHeartbeatCallbacks
from aureus.common import HeartbeatConfig, ManualClock, QQConfig
from aureus.heartbeat import EVENT_MESSAGE, Heartbeat
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery
from aureus.web.inbox_history import inbox_message
from tests.channels.test_qq_runtime import ACCOUNT, EVENT_TIMESTAMP, GROUP, event
from tests.heartbeat.test_main_loop import ScriptedOrgans, make_identity


@pytest.mark.asyncio
@pytest.mark.parametrize("persisted", [False, True])
async def test_primary_name_on_both_qq_intake_paths(tmp_path: Path, persisted: bool) -> None:
    path = tmp_path / "synthetic.db"
    clock = ManualClock(datetime.fromtimestamp(EVENT_TIMESTAMP, UTC))
    people = PeopleDirectory(path, clock)
    people.open()
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock) if persisted else None
    stop = EmergencyStop(tmp_path / "halt", clock)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=ScriptedOrgans(),
        identity=make_identity(),
        config=HeartbeatConfig(shutdown_grace_seconds=0),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        people=people,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.wake_up()
    received: list[InboxMessage] = []
    channel = QQChannel(
        QQConfig(account_id=str(ACCOUNT)),
        None,
        heart,
        lambda _: False,
        inbox_store=store,
        callbacks=QQHeartbeatCallbacks(on_inbox_message=received.append),
        clock=clock,
    )
    try:
        people.meet("qq", "2201", "已有姓名")
        cases = [
            (2200, GROUP, "  昵称\n甲 ", " 甲群卡 ", "甲群卡", "昵称 甲", "甲群卡"),
            (2200, GROUP + 1, "昵称 甲", "乙群卡", "乙群卡", "昵称 甲", "乙群卡"),
            (2201, GROUP, "昵称 甲", "同名", "同名", "昵称 甲", "同名"),
            (2202, GROUP, "一 样", " 一\n样 ", "一 样", "一 样", None),
            (2203, GROUP, " ", "只有名片", "只有名片", "只有名片", None),
            (2204, None, "私聊昵称", "伪名片", "私聊昵称", "私聊昵称", None),
            (2205, GROUP, None, True, "2205", "2205", None),
            (2205, GROUP, "后来补全", None, "后来补全", "后来补全", None),
        ]
        for number, (account, group, nickname, card, display, primary, alias) in enumerate(
            cases, 1
        ):
            payload = event(
                number,
                account,
                f"内容{number}",
                group=group,
                sender={"nickname": nickname, "card": card},
            )
            if group == GROUP:
                payload["group_name"] = "测试群"
            await channel._receive(payload)
            if store is not None:
                [original] = received
                received.clear()
                row = InboxStore(path, clock).get_message_by_id(original.id)
                assert row and row == original
                assert inbox_message(row)["sender_name"] == display
                assert row.bot_sender_name == primary
                assert row.perception.sender_group_card == alias
                heart._submit_inbox([row])
                await heart._take_in_perceptions()
                record = inbox_message_to_record(row, person=people.find("qq", str(account)))
                assert not timeline.query(TimelineQuery(event_type=EVENT_MESSAGE))
                if number in (2, 3, 6):
                    navigation = heart._navigation
                    navigation.observe(row.perception, record)
                    page = await navigation.pages.conversation_page(row.conversation)
                    expected = {2: f"群 {GROUP + 1}", 3: "测试群", 6: "私聊昵称"}
                    assert page.scope_label == expected[number]
                    title = await navigation.title(row.perception)
                    assert f"「{expected[number]}」" in title and "已有姓名" not in title
                    if group is not None:
                        navigation.current = PlatformConversationEntry(
                            row.conversation, "主动选择的群名"
                        )
                        navigation.observe(row.perception, record)
                        assert navigation.current.display_name == "主动选择的群名"
            else:
                await heart._take_in_perceptions()
                [record] = timeline.query(
                    TimelineQuery(event_type=EVENT_MESSAGE, latest=True, limit=1)
                )
            assert record.actor_id == str(account)
            assert record.metadata["sender_name"] == primary
            assert record.metadata.get("sender_group_card") == alias
            person = people.find("qq", str(account))
            assert person is not None
            expected_name = {2201: "已有姓名"}.get(account, primary)
            assert person.name == ("QQ 2205" if number == 7 else expected_name)
    finally:
        await heart.shut_down()
        timeline.close()
        people.close()
