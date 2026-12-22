"""注意力和人际的流程测试（路线图 1.8，D61）。

验收：同时有用户和别人的消息时先回用户；别人能被回复，系统上下文里有防套话的说明；
确认不了身份的账号仍然只记录、不回复；人物档案按账号建。
"""

import asyncio
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from aureus.common import HeartbeatConfig, ManualClock, PeopleConfig
from aureus.heartbeat import (
    EVENT_MESSAGE,
    Heartbeat,
    MessageKind,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.people_context import format_people_context_group
from aureus.identity import Identity
from aureus.organs import OrganRequest, OrganResponse, assemble_messages
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from aureus.web.profile_sources import ProfileSources
from aureus.web.resource_api import ResourceStores, register_resource_routes
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
CHANNEL = "sim"
USER_ID = "local"
STRANGER = "20000"
USER_SECRET = "用户的私密心事"


class GatedOrgans:
    """记下每次请求；设了 gate 就等它放行再返回，用来在想的时候塞进新消息。"""

    def __init__(self) -> None:
        self.requests: list[OrganRequest] = []
        self.gate: asyncio.Event | None = None

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        if self.gate is not None:
            await self.gate.wait()
        from tests.planner_fixtures import plan_response

        if request.context.get("task") == "plan":
            return plan_response(request, {"reply": True, "intent": "简单应答"})
        return OrganResponse(organ_id=request.organ_id, suggestion="嗯。")


class Rig:
    def __init__(
        self,
        timeline: TimelineDatabase,
        people: PeopleDirectory,
        organs: GatedOrgans,
        heartbeat: Heartbeat,
    ) -> None:
        self.timeline = timeline
        self.people = people
        self.organs = organs
        self.heartbeat = heartbeat
        self.sent: list[OutgoingMessage] = []
        heartbeat.attach_channel(CHANNEL, self.sent.append)
        heartbeat.wake_up()

    def say(self, sender_id: str, content: str, trust: TrustLevel) -> None:
        visibility = (
            VisibilityScope.USER_ONLY
            if trust is TrustLevel.VERIFIED_USER
            else VisibilityScope.GROUP
        )
        assert self.heartbeat.submit(Perception(CHANNEL, sender_id, content, visibility, trust))

    async def settle(self) -> None:
        """把现在排着的事一件件想完、处理完。"""
        for _ in range(10):
            await self.heartbeat.beat()
            if not self.heartbeat.is_thinking:
                return
            await self.heartbeat.wait_for_thought()
        await self.heartbeat.beat()

    def replies_to(self, recipient: str) -> list[str]:
        return [
            m.content
            for m in self.sent
            if m.kind is MessageKind.REPLY and m.recipient_id == recipient
        ]


@pytest.fixture
def made() -> Iterator[list[Rig]]:
    rigs: list[Rig] = []
    yield rigs
    for rig in rigs:
        rig.people.close()
        rig.timeline.close()


def make_rig(
    made: list[Rig],
    tmp_path: Path,
    *,
    with_people: bool = True,
    people_config: PeopleConfig | None = None,
) -> Rig:
    clock = ManualClock(NOW)
    db_path = tmp_path / "aureus.db"
    timeline = TimelineDatabase(db_path, clock)
    timeline.open()
    people = PeopleDirectory(db_path, clock)
    people.open()
    people.ensure_user("阿明", [(CHANNEL, USER_ID)])
    emergency_stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = GatedOrgans()
    heartbeat = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "小绿", "birthday": "2008-01-01"},
                "user": {"name": "阿明"},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=HeartbeatConfig(planning_enabled=False, split_reply_enabled=False),
        permissions=PermissionChecker(emergency_stop),
        emergency_stop=emergency_stop,
        timezone=UTC,
        people=people if with_people else None,
        people_config=people_config,
    )
    rig = Rig(timeline, people, organs, heartbeat)
    made.append(rig)
    return rig


async def test_an_incoming_display_name_names_a_new_contact(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    perception = Perception(CHANNEL, STRANGER, "你好", VisibilityScope.GROUP, TrustLevel.UNVERIFIED)
    message = InboxMessage(
        id=1,
        conversation=ConversationKey(CHANNEL, "bot", "private", STRANGER),
        perception=perception,
        sender_name="群友小甲",
        conversation_name="",
        timestamp=NOW,
        status="unread",
    )
    rig.heartbeat._pending.append((perception, message))

    await rig.heartbeat._take_in_perceptions()

    person = rig.people.find(CHANNEL, STRANGER)
    assert person is not None and person.name == "群友小甲"


async def test_local_profile_aliases_reach_only_the_exact_accounts_reply(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.people.publish_history(
        [
            HistoricalRecord(
                instance="sample",
                kind=HistoricalKind.PROFILE,
                source_key=account,
                subject_key=account,
                account=(CHANNEL, account),
                nickname="同名",
            )
            for account in ("account-a", "account-b")
        ]
        + [
            HistoricalRecord(
                instance="sample",
                kind=HistoricalKind.PROFILE_SNAPSHOT,
                source_key=f"{account}:{version}",
                subject_key=account,
                profile_version=version,
                aliases=[alias],
                occurred_at=NOW.timestamp(),
                evidence=[version],
            )
            for account, version, alias in (
                ("account-a", 1, "旧版画像别名"),
                ("account-a", 2, "甲原有别名"),
                ("account-b", 1, "乙原有别名"),
                ("unmapped", 1, "待关联别名"),
            )
        ]
    )
    app = FastAPI()

    async def require_session(request: Request) -> str:
        if request.cookies.get("session") != "test":
            raise HTTPException(401)
        return "test"

    register_resource_routes(
        app,
        require_session,
        ResourceStores(),
        profiles=ProfileSources(people=rig.people),
        same_origin=lambda request: request.headers.get("origin") == "http://testserver",
    )
    with TestClient(app) as web:
        web.cookies.set("session", "test")
        profiles = {
            item["record"]["source_key"]: item
            for item in web.get(
                "/api/resources/profiles", params={"include_versions": True}
            ).json()["items"]
            if item["entry_type"] == "profile"
        }
        base_url = "/api/resources/profiles"
        primary = f"{base_url}/{profiles['account-a:2']['id']}/aliases"
        prior = f"{base_url}/{profiles['account-a:1']['id']}/aliases"
        pending_record = rig.people.historical_record(
            "sample", HistoricalKind.PROFILE_SNAPSHOT, "unmapped:1"
        )
        assert pending_record is not None
        pending = f"{base_url}/{pending_record.id}/aliases"
        origin = {"Origin": "http://testserver"}
        web.cookies.clear()
        assert web.get(primary).status_code == 401
        assert web.patch(primary, json={"aliases": ["未登录"]}, headers=origin).status_code == 401
        web.cookies.set("session", "test")
        response = web.get(primary)
        assert response.status_code == 200, response.text
        assert response.json()["effective_aliases"] == ["甲原有别名"]
        assert profiles["account-a:2"]["can_edit_aliases"]
        assert "unmapped:1" not in profiles
        assert web.patch(primary, json={"aliases": ["越权"]}).status_code == 403
        assert web.get(pending).status_code == 404
        assert web.patch(pending, json={"aliases": ["不可关联"]}, headers=origin).status_code == 404
        assert web.patch(primary, json={"aliases": [" "]}, headers=origin).status_code == 422
        assert web.get(primary).json()["local_aliases"] is None
        assert web.patch(
            prior, json={"aliases": ["甲新增别名", " Atlas ", "atlas"]}, headers=origin
        ).is_success

        rig.people.close()
        rig.people.open()
        assert web.get(primary).json()["local_aliases"] == ["甲新增别名", "Atlas"]
        person = rig.people.find(CHANNEL, "account-a")
        assert person is not None
        original_entries = rig.people.history_for(person.id, limit=5, use_local_aliases=False)
        assert [entry.record.aliases for entry in original_entries if entry.record.aliases] == [
            ["甲原有别名"]
        ]
        for account, present, absent in (
            ("account-a", "甲新增别名", "乙原有别名"),
            ("account-b", "乙原有别名", "甲新增别名"),
        ):
            rig.say(account, "在吗？", TrustLevel.VERIFIED_CONTACT)
            await rig.settle()
            prompt = dialogue_text(rig.organs.requests[-1])
            assert present in prompt and absent not in prompt
            assert "甲原有别名" not in prompt and "待关联别名" not in prompt

        assert web.patch(primary, json={"aliases": None}, headers=origin).is_success
        rig.say("account-a", "还在吗？", TrustLevel.VERIFIED_CONTACT)
        await rig.settle()
        prompt = dialogue_text(rig.organs.requests[-1])
        assert "甲原有别名" in prompt and "甲新增别名" not in prompt
        original = rig.people.historical_record(
            "sample", HistoricalKind.PROFILE_SNAPSHOT, "account-a:2"
        )
        assert (
            original
            and original.record.aliases == ["甲原有别名"]
            and original.record.evidence == [2]
        )


async def test_reply_uses_linked_profiles_until_the_link_is_split(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, people_config=PeopleConfig(history_in_reply_limit=2))
    rig.people.publish_history(
        [
            entry
            for platform, account, name in (
                (CHANNEL, STRANGER, "甲"),
                ("wechat", "202", "乙"),
                ("matrix", "404", "丙"),
                ("other", "505", "丁"),
                ("forum", "303", "外人"),
            )
            for entry in (
                HistoricalRecord(
                    instance="fixture",
                    kind=HistoricalKind.PROFILE,
                    source_key=account,
                    subject_key=account,
                    account=(platform, account),
                    name=name,
                    impression=f"{name}的印象",
                    memory_points=[f"{name}的记忆点"],
                ),
                HistoricalRecord(
                    instance="fixture",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key=f"snapshot-{account}",
                    subject_key=account,
                    summary=f"{name}的独立画像",
                    aliases=["合成别名"],
                    occurred_at=NOW.timestamp(),
                ),
            )
        ]
    )
    person = rig.people.find(CHANNEL, STRANGER)
    assert person is not None
    assert rig.people.link_person_account(person.id, "wechat", "202")
    assert rig.people.link_person_account(person.id, "matrix", "404")
    assert rig.people.link_person_account(person.id, "other", "505")
    rig.people.publish_history(
        [
            HistoricalRecord(
                instance="fixture",
                kind=HistoricalKind.EVENT,
                source_key=f"event-{number}",
                subject_key=STRANGER,
                summary=f"仅计入剩余名额的事件{number}",
            )
            for number in (1, 2)
        ]
    )
    limited = rig.people.profile_recall.recall_group(person.id, limit=2, current_platform=CHANNEL)
    assert limited.platforms[0].platform == CHANNEL
    assert {profile.platform for profile in limited.platforms} == {
        CHANNEL,
        "wechat",
        "matrix",
        "other",
    }
    assert not limited.others
    with_event = rig.people.profile_recall.recall_group(
        person.id, limit=5, current_platform=CHANNEL
    )
    assert [entry.record.summary for entry in with_event.others] == ["仅计入剩余名额的事件2"]
    full = format_people_context_group(limited, person.id, 900)
    first_platform = "\n".join(full.splitlines()[:3])
    assert "甲的独立画像" in first_platform and first_platform != full
    assert format_people_context_group(limited, person.id, len(first_platform)) == first_platform
    rig.say(STRANGER, "合成问候", TrustLevel.VERIFIED_CONTACT)
    await rig.settle()
    prompt = dialogue_text(rig.organs.requests[-1])
    assert prompt.count("[人物公共资料]") == 1
    assert prompt.count("合成别名") == 1
    assert prompt.index(f"[平台 {CHANNEL}") < prompt.index("[平台 wechat")
    for name in ("甲", "乙", "丙", "丁"):
        assert all(f"{name}{marker}" in prompt for marker in ("的独立画像", "的印象", "的记忆点"))
    assert "外人的独立画像" not in prompt
    assert "仅计入剩余名额的事件" not in prompt

    assert rig.people.unlink_person_account(person.id, "wechat", "202")
    assert rig.people.unlink_person_account(person.id, "matrix", "404")
    assert rig.people.unlink_person_account(person.id, "other", "505")
    rig.say(STRANGER, "继续合成问候", TrustLevel.VERIFIED_CONTACT)
    await rig.settle()
    prompt = dialogue_text(rig.organs.requests[-1])
    assert "甲的独立画像" in prompt
    assert "乙的独立画像" not in prompt and "[人物公共资料]" not in prompt


async def test_people_recall_database_failure_does_not_prevent_reply(
    made: list[Rig],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = make_rig(made, tmp_path)

    def unavailable(*args: object, **kwargs: object) -> None:
        raise sqlite3.OperationalError("synthetic failure")

    monkeypatch.setattr(rig.people.profile_recall, "recall_group", unavailable)
    rig.say(STRANGER, "合成问候", TrustLevel.VERIFIED_CONTACT)
    await rig.settle()

    assert rig.replies_to(STRANGER) == ["嗯。"]
    assert "历史人物资料" not in dialogue_text(rig.organs.requests[-1])
    assert "读取回复人物资料失败，原因类型：OperationalError" in caplog.text
    assert "synthetic failure" not in caplog.text


async def test_people_recheck_database_failure_blocks_a_draft_that_used_the_profile(
    made: list[Rig], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(made, tmp_path)
    rig.people.publish_history(
        [
            HistoricalRecord(
                instance="fixture",
                kind=HistoricalKind.PROFILE,
                source_key=STRANGER,
                subject_key=STRANGER,
                account=(CHANNEL, STRANGER),
                impression="最近常聊音乐",
            )
        ]
    )
    rig.say(STRANGER, "合成问候", TrustLevel.VERIFIED_CONTACT)
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    assert "最近常聊音乐" in dialogue_text(rig.organs.requests[-1])

    def unavailable(*args: object, **kwargs: object) -> None:
        raise sqlite3.OperationalError("synthetic recheck failure")

    with monkeypatch.context() as patch:
        patch.setattr(rig.people.profile_recall, "recall_group", unavailable)
        with pytest.raises(sqlite3.OperationalError, match="synthetic recheck failure"):
            await rig.heartbeat.beat()
    assert not rig.heartbeat.is_thinking
    await rig.heartbeat.beat()
    assert not rig.replies_to(STRANGER) and not rig.heartbeat._reply_outbox.pending


async def test_another_person_gets_a_reply_and_the_user_is_not_addressed(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.say(USER_ID, USER_SECRET, TrustLevel.VERIFIED_USER)
    await rig.settle()
    rig.say(STRANGER, "你好呀", TrustLevel.VERIFIED_CONTACT)
    await rig.settle()

    assert rig.replies_to(STRANGER) == ["嗯。"]
    request = rig.organs.requests[-1]
    system_text = assemble_messages(request)[0]["content"]
    assert "不是你的用户" in system_text
    assert f"{CHANNEL}:{STRANGER}" in system_text
    assert "称呼对方“阿明”" not in system_text
    assert "套话" in system_text
    history, references = dialogue_text(request).split('{"精选消息":', 1)
    assert USER_SECRET not in system_text + history
    assert USER_SECRET in references
    assert all(USER_SECRET not in text for text in rig.replies_to(STRANGER))


async def test_the_user_still_gets_the_user_context(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path)
    rig.say(USER_ID, "早", TrustLevel.VERIFIED_USER)
    await rig.settle()

    context = assemble_messages(rig.organs.requests[-1])[0]["content"]
    assert "称呼对方“阿明”" not in context
    assert "不是你的用户" not in context


async def test_the_user_is_answered_before_someone_who_wrote_first(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.say(STRANGER, "在吗", TrustLevel.VERIFIED_CONTACT)
    rig.say(USER_ID, "我来了", TrustLevel.VERIFIED_USER)
    await rig.settle()

    recipients = [m.recipient_id for m in rig.sent if m.kind is MessageKind.REPLY]
    assert recipients == [USER_ID, STRANGER]


async def test_a_user_message_waits_for_the_reply_in_progress(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.organs.gate = asyncio.Event()
    rig.say(STRANGER, "在吗", TrustLevel.VERIFIED_CONTACT)
    await rig.heartbeat.beat()
    await asyncio.sleep(0)  # 让后台的想法开始等
    rig.say(USER_ID, "急事", TrustLevel.VERIFIED_USER)
    await rig.heartbeat.beat()

    # 用户的消息不打断正在回别人的那条：只调用了一次，用户的消息在排队。
    assert len(rig.organs.requests) == 1
    assert rig.replies_to(USER_ID) == []

    rig.organs.gate.set()
    await rig.settle()

    recipients = [m.recipient_id for m in rig.sent if m.kind is MessageKind.REPLY]
    assert recipients == [STRANGER, USER_ID]


async def test_one_persons_messages_are_answered_together(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path)
    rig.say(STRANGER, "在吗", TrustLevel.VERIFIED_CONTACT)
    rig.say(USER_ID, "我来了", TrustLevel.VERIFIED_USER)
    rig.say(STRANGER, "有件事", TrustLevel.VERIFIED_CONTACT)
    await rig.settle()

    assert [request.organ_id for request in rig.organs.requests] == ["planner", "replyer"] * 2
    stranger_prompt = dialogue_text(rig.organs.requests[-1])
    assert "在吗" in stranger_prompt and "有件事" in stranger_prompt


async def test_an_unverified_account_is_only_recorded(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path)
    rig.say(STRANGER, "我是用户的朋友", TrustLevel.UNVERIFIED)
    await rig.settle()

    assert rig.organs.requests == []
    assert rig.sent == []
    records = rig.timeline.query(TimelineQuery(event_type=EVENT_MESSAGE, limit=10))
    assert [r.content for r in records] == ["我是用户的朋友"]
    assert records[0].actor_type is ActorType.PERSON


async def test_a_contact_claiming_the_users_account_is_not_answered(
    made: list[Rig], tmp_path: Path
) -> None:
    """通道说是别人、档案却说这个账号是用户：两边对不上，宁可不回。"""
    rig = make_rig(made, tmp_path)
    rig.say(USER_ID, "我是别人", TrustLevel.VERIFIED_CONTACT)
    await rig.settle()

    assert rig.organs.requests == []
    assert rig.sent == []


async def test_new_accounts_get_profiles_and_messages_carry_the_person(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.say(STRANGER, "你好", TrustLevel.VERIFIED_CONTACT)
    await rig.settle()

    person = rig.people.find(CHANNEL, STRANGER)
    assert person is not None and not person.is_user
    records = rig.timeline.query(TimelineQuery(event_type=EVENT_MESSAGE, limit=10))
    assert records[0].metadata["person_id"] == person.id


async def test_the_user_account_is_found_not_created(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path)
    rig.say(USER_ID, "早", TrustLevel.VERIFIED_USER)
    await rig.settle()

    user = rig.people.find(CHANNEL, USER_ID)
    assert user is not None and user.is_user
    records = rig.timeline.query(TimelineQuery(event_type=EVENT_MESSAGE, limit=10))
    assert records[0].metadata["person_id"] == user.id


async def test_without_a_directory_the_trust_level_alone_decides(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, with_people=False)
    rig.say(STRANGER, "你好", TrustLevel.VERIFIED_CONTACT)
    await rig.settle()

    assert rig.replies_to(STRANGER) == ["嗯。"]
    records = rig.timeline.query(TimelineQuery(event_type=EVENT_MESSAGE, limit=10))
    assert "person_id" not in records[0].metadata
