"""D414 person clues through the maintained profile, console and conversation."""

import json
from datetime import timedelta

import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.common import HeartbeatConfig, MemoryConfig
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.memory import HistoricalMemory, MemorySource, parse_delta
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.timeline import ActorType, VisibilityScope
from aureus.web.people_api import register_people_routes
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["group", "private"])
async def test_owner_profile_from_a_previous_conversation(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0009_profile_refresh")
    owner = env.people.ensure_user("阿明", [("qq", "200")])
    other = env.people.meet("qq", "201", "阿明")
    env.index._profile_summaries = env.people.recall_profile_summaries
    env.organs.keywords = None
    inbox = InboxStore(env.database, env.clock)
    rig = env.build(MemoryConfig(), HeartbeatConfig(message_debounce_mode="off"), inbox_store=inbox)
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda route: route.account_id == "bot")
    source = rig._platform_summary_source
    assert source is not None
    statement = "我这周每天都在练习双拼。"
    fact = "阿明这周持续练习双拼。"
    for message_id, text in (("one", statement), ("two", "已经习惯了。")):
        row = inbox.add(
            Perception(
                "qq",
                "200",
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "old-room", message_id),
            ),
            sender_name="阿明",
        )
        assert row is not None
        inbox.mark_read([row.id])
    window = source.next_window(2)
    assert window is not None
    delta = parse_delta(
        json.dumps(
            {
                "summary": fact,
                "entities": [],
                "relations": [],
                "facts": [
                    {
                        "fact_id": "f1",
                        "text": fact,
                        "predicate": "练习",
                        "value": "双拼",
                        "source": {"message_id": "one", "sender_id": "200", "excerpt": statement},
                        "image_evidence": [],
                    }
                ],
            }
        ),
        window,
    )
    assert await env.index.async_commit_summary(window, delta, source.check_window)
    generated = "近期正在学双拼输入。" + "合成背景" * 240

    async def summarize(request: OrganRequest) -> OrganResponse:
        assert json.loads(request.prompt.split("\n", 1)[1]) == [fact]
        return OrganResponse(request.organ_id, json.dumps({"summary": generated}))

    refresh = ProfileRefresh(env.index, env.clock)
    assert await refresh.run(summarize, ModelPreference.CHEAPEST, lambda: True)
    env.clock.advance(timedelta(days=3))
    assert env.people.recall_profile_summaries() == [(owner.id, owner.name, generated)]
    profiles = [item for item in env.index.knowledge_missing("test") if item.kind == "profile"]
    assert len(profiles) == 1
    await env.index.publish_knowledge_vectors("test", profiles, [(1.0,)])
    hits = env.index.search_knowledge_vectors(
        "test", (1.0,), 1, person_keys=(f"aureus:{owner.id}",)
    )
    assert len(hits) == 1 and hits[0].text.startswith("近期正在学双拼输入。")
    assert not env.index.search_knowledge_vectors(
        "test", (1.0,), 1, person_keys=(f"aureus:{other.id}",)
    )

    group = kind == "group"
    question = inbox.add(
        Perception(
            "qq",
            "200",
            "还记得我前几天在练什么吗？",
            VisibilityScope.GROUP if group else VisibilityScope.USER_ONLY,
            TrustLevel.VERIFIED_CONTACT if group else TrustLevel.VERIFIED_USER,
            route=MessageRoute("bot", kind, "new-room" if group else "200", "question"),
            mentioned=group,
        )
    )
    assert question is not None
    rig.on_inbox_message(question)
    await rig.beat()
    await rig.wait_for_thought()
    plan, reply = map(dialogue_text, env.organs.requests)
    assert "人物画像（简略）" in plan
    assert "画像 #" in reply
    for prompt in (plan, reply):
        assert "近期正在学双拼输入。" in prompt and "…" in prompt
        assert statement not in prompt and generated not in prompt

    async def authorized() -> str:
        return "fixture"

    app = FastAPI()
    permitted = True
    register_people_routes(
        app,
        authorized,
        lambda _: True,
        lambda _: True,
        env.people,
        None,
        None,
        memory=env.index,
        allows_profile_source=lambda scope: permitted and source.allows_scope(scope),
    )
    with TestClient(app) as client:
        path = f"/api/people/{owner.id}"
        assert client.get(path).json()["clues"] == [fact]
        assert client.get(f"/api/people/{other.id}").json()["clues"] == []
        permitted = False
        assert client.get(path).json()["clues"] == []
        permitted = True
        env.people.publish_history(
            [
                HistoricalRecord(
                    instance="prior",
                    kind=HistoricalKind.PROFILE,
                    source_key="owner",
                    subject_key="self",
                    account=("qq", "200"),
                )
            ]
        )
        migrated = [f"迁入线索 {i}" for i in range(10)]
        env.index.publish(
            [
                HistoricalMemory(
                    MemorySource("prior", "memory", "fact_claims", (i,)),
                    value,
                    person_key="maibot:prior:self",
                    recorded_at=env.clock.now() - timedelta(days=i),
                )
                for i, value in enumerate([migrated[0], fact, *migrated[1:]])
            ],
            snapshot=("prior", "initial"),
        )
        assert client.get(path).json()["clues"] == [fact, *migrated[:9]]
        inbox.mark_recalled(ConversationKey.from_scope_key(window.scope[0]), "one")
        assert client.get(path).json()["clues"] == [migrated[0], fact, *migrated[1:9]]
    assert not env.index.recheck_profile_hits(hits)


@pytest.mark.asyncio
async def test_owner_brief_requires_account_role_and_correct_route(env: MemoryEnv) -> None:
    owner = env.people.ensure_user("阿明", [("qq", "owner")])
    friend = env.people.meet("qq", "friend", "阿明")
    env.people.publish_history(
        [
            HistoricalRecord(
                instance="test",
                kind=HistoricalKind.PROFILE,
                source_key=account,
                subject_key=account,
                account=("qq", account),
                impression=text,
            )
            for account, text in (("owner", "本人的近况"), ("friend", "同名联系人的近况"))
        ]
    )
    inbox = InboxStore(env.database, env.clock)
    rig = env.build(MemoryConfig(heuristic_profile_max_results=1), inbox_store=inbox)
    recall = rig._conversation.recall
    records = []
    route = ConversationKey("qq", "bot", "group", "room")
    key = route, VisibilityScope.GROUP
    for account, person in (("friend", friend), ("owner", owner)):
        message = inbox.add(
            Perception(
                "qq",
                account,
                "在吗",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", account),
            )
        )
        assert message
        records.append(inbox_message_to_record(message, person=person))
    assert [item.text for item in recall._profile_summaries(records, key)] == ["本人的近况"]
    assert [item.text for item in recall._profile_summaries(records[:1], key)] == [
        "同名联系人的近况"
    ]
    original = records[-1]
    for patch in (
        {"actor_id": "friend"},
        {"actor_type": ActorType.USER},
        {"metadata": {**original.metadata, "person_id": friend.id}},
        {"metadata": {**original.metadata, "trust": TrustLevel.UNVERIFIED}},
        {"metadata": {**original.metadata, "recipient_id": "another-room"}},
        {"metadata": {**original.metadata, "qq_social_notice": "reaction"}},
    ):
        assert not recall._profile_summaries([original.model_copy(update=patch)], key)
    private = original.model_copy(
        update={
            "metadata": {**original.metadata, "message_type": "private", "recipient_id": "owner"}
        }
    )
    assert not recall._profile_summaries(
        [private], (ConversationKey("qq", "bot", "private", "owner"), VisibilityScope.GROUP)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("temporary", [False, True])
async def test_unconfirmed_owner_private_message_gets_no_profile(
    env: MemoryEnv, temporary: bool
) -> None:
    env.people.ensure_user("阿明", [("qq", "owner")])
    env.people.publish_history(
        [
            HistoricalRecord(
                instance="test",
                kind=HistoricalKind.PROFILE,
                source_key="owner",
                subject_key="owner",
                account=("qq", "owner"),
                impression="本人专属近况",
            )
        ]
    )
    env.organs.keywords = None
    inbox = InboxStore(env.database, env.clock)
    rig = env.build(MemoryConfig(), HeartbeatConfig(message_debounce_mode="off"), inbox_store=inbox)
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda _: True)
    incoming = inbox.add(
        Perception(
            "qq",
            "owner",
            "你好",
            VisibilityScope.PUBLIC,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute(
                "bot", "private", "owner", "question", "room" if temporary else None
            ),
        )
    )
    assert incoming is not None
    rig.on_inbox_message(incoming)
    await rig.beat()
    await rig.wait_for_thought()
    plan, reply = map(dialogue_text, env.organs.requests)
    assert "本人专属近况" not in plan and "本人专属近况" not in reply


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [True, False])
async def test_local_user_brief_respects_profile_switch(env: MemoryEnv, enabled: bool) -> None:
    env.people.publish_history(
        [
            HistoricalRecord(
                instance="test",
                kind=HistoricalKind.PROFILE,
                source_key="owner",
                subject_key="owner",
                account=("terminal", "local"),
                impression="本机专属近况",
            )
        ]
    )
    env.organs.keywords = None
    rig = env.build(MemoryConfig(heuristic_profile_max_results=int(enabled)))
    await env.exchange(rig, content="早啊")
    plan, reply = map(dialogue_text, env.organs.requests)
    assert ("本机专属近况" in plan) is enabled
    assert "本机专属近况" in reply


@pytest.mark.asyncio
async def test_recent_personal_query_is_limited_to_the_asker(env: MemoryEnv) -> None:
    owner = env.people.find("terminal", "local")
    assert owner is not None
    other = env.people.meet("qq", "other")
    env.organs.keywords = ["钢琴"]
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("test", "memory", "paragraphs", (person.id,)),
                text,
                person_key=f"aureus:{person.id}",
            )
            for person, text in ((owner, "钢琴练习曲"), (other, "钢琴协奏曲"))
        ]
    )
    await env.exchange(env.build(), content="还记得我最近在学什么吗？")
    _, continued, reply = env.organs.requests
    for text in (continued.tool_history[0].results[0].content, dialogue_text(reply)):
        assert "钢琴练习曲" in text and "钢琴协奏曲" not in text
