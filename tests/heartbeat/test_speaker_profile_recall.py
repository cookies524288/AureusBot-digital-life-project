"""D414 person clues through the maintained profile, console and conversation."""

import json
from collections.abc import Sequence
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
from aureus.heartbeat.social_observer import verified_social_speaker
from aureus.memory import HistoricalMemory, MemorySource, parse_delta
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from aureus.web.people_api import PeopleServices, register_people_routes
from aureus.web.profile_sources import ProfileSources
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import dialogue_text


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["text", "graph", "revoked", "self"])
async def test_group_recalls_absent_contacts_supported_fact(env: MemoryEnv, mode: str) -> None:
    env.people.meet("qq", "bob", "小林")
    env.organs.keywords = None
    inbox = InboxStore(env.database, env.clock)
    rig = env.build(
        MemoryConfig(graph_recall_enabled=mode != "text", knowledge_vector_enabled=False),
        HeartbeatConfig(message_debounce_mode="off"),
        inbox_store=inbox,
    )
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda route: route.recipient_id in {"old", "current"})
    source = rig._platform_summary_source
    assert source is not None
    for identifier, content in (("one", "我住在海桐路。"), ("two", "离车站很近。")):
        row = inbox.add(
            Perception(
                "qq",
                "bob",
                content,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "old", identifier),
            ),
            sender_name="小林",
        )
        assert row is not None
        inbox.mark_read([row.id])
    window = source.next_window(2)
    assert window is not None
    fact = "小林的住所位于海桐路。"
    paragraph = "小林目前住在海桐路。"
    delta = parse_delta(
        json.dumps(
            {
                "summary": paragraph,
                "entities": ["小林", "海桐路"],
                "relations": [{"subject": "小林", "predicate": "住所", "object": "海桐路"}],
                "facts": [
                    {
                        "fact_id": "f1",
                        "text": fact,
                        "predicate": "住所",
                        "value": "海桐路",
                        "source": {"message_id": "one", "sender_id": "bob", "excerpt": "海桐路"},
                        "image_evidence": [],
                    }
                ],
            }
        ),
        window,
    )
    assert await env.index.async_commit_summary(window, delta, source.check_window)
    if mode == "revoked":
        inbox.mark_recalled(ConversationKey("qq", "bot", "group", "old"), "one")
    prompt = {"graph": "还记得小林住在哪里吗？", "self": "还记得我的住所吗？"}.get(
        mode, "小林最近怎么样？"
    )
    question = inbox.add(
        Perception(
            "qq",
            "alice",
            prompt,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "current", "question"),
            mentioned=True,
        )
    )
    assert question is not None
    rig.on_inbox_message(question)
    await rig.beat()
    await rig.wait_for_thought()
    planner, reply = map(dialogue_text, env.organs.requests)
    assert (fact in planner) is (mode in ("text", "graph"))
    assert fact not in reply
    for text in (planner, reply):
        assert (paragraph in text) is (mode == "text")
        assert "离车站很近" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("conversation", ["group", "private", "terminal"])
@pytest.mark.parametrize(
    "mode",
    [
        "unique",
        "recognition",
        "statement",
        "explicit",
        "duplicate",
        "later_duplicate",
        "self",
        "disabled",
        "withdrawn",
        "partial",
    ],
)
async def test_auto_recall_uses_only_exact_unambiguous_named_profile(
    env: MemoryEnv, mode: str, conversation: str
) -> None:
    env.organs.keywords = ["小林"] if mode == "explicit" else None
    other = env.people.meet("qq", "bob", "小林")
    if mode == "duplicate":
        env.people.meet("qq", "different", "小林")
    profile = "最近在学手风琴，周末练习。"
    env.people.publish_history(
        [
            HistoricalRecord(
                instance="sample",
                kind=HistoricalKind.PROFILE,
                source_key="bob",
                subject_key="bob",
                account=("qq", "bob"),
            ),
            HistoricalRecord(
                instance="sample",
                kind=HistoricalKind.PROFILE_SNAPSHOT,
                source_key="bob",
                subject_key="bob",
                summary=profile,
                occurred_at=env.clock.now().timestamp(),
            ),
        ]
    )
    looked_up: list[Sequence[int] | None] = []
    visible = True

    def summaries(ids: Sequence[int] | None) -> list[tuple[int, str, str]]:
        looked_up.append(ids)
        return env.people.profile_recall.recall_profile_summaries(ids) if visible else []

    env.index._profile_summaries = summaries
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        nonlocal visible
        if mode == "withdrawn" and request.context.get("task") == "plan":
            visible = False
        if mode == "later_duplicate" and request.context.get("task") == "plan":
            env.people.meet("qq", "different", "小林")
        return await answer(request)

    env.organs.call = call
    rig = env.build(
        MemoryConfig(
            heuristic_profile_max_results=0 if mode == "disabled" else 2,
            knowledge_vector_enabled=False,
        )
    )
    content = {
        "self": "还记得我的朋友，小林吗？",
        "partial": "小林子最近怎么样？",
        "recognition": "你认识小林吗？",
        "statement": "刚认识了小林。",
        "explicit": "查一下小林的资料吧。",
    }.get(mode, "小林最近怎么样？")
    if conversation == "terminal":
        await env.exchange(rig, content=content)
    else:
        group = conversation == "group"
        rig.attach_channel("qq", env.sent.append)
        rig.submit(
            Perception(
                "qq",
                "alice",
                content,
                VisibilityScope.GROUP if group else VisibilityScope.PRIVATE,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", conversation, "room" if group else "alice", "question"),
                mentioned=group,
            )
        )
        await rig.beat()
        await rig.wait_for_thought()
    plan, *rest = env.organs.requests
    assert (profile in dialogue_text(plan)) is (
        mode in {"unique", "recognition", "withdrawn", "later_duplicate"}
    )
    assert "人物画像（简略）" not in dialogue_text(plan)
    assert any(profile in dialogue_text(request) for request in rest) is (
        mode in {"unique", "recognition"}
    )
    assert all(ids is not None and list(ids) == [other.id] for ids in looked_up)
    if mode in {"duplicate", "disabled", "self", "partial", "statement", "explicit"}:
        assert not looked_up
    if mode == "statement":
        assert env.index.searches and all("小林" in words for words, _, _ in env.index.searches)
    if mode == "explicit":
        # Ordinary local association can run in addition to the explicit tool.
        assert env.index.searches[-1][0] == ("小林",)
        assert all("小林" in words for words, _, _ in env.index.searches)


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
    env.index._profile_summaries = env.people.profile_recall.recall_profile_summaries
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
    assert env.people.profile_recall.recall_profile_summaries() == [
        (owner.id, owner.name, generated)
    ]
    assert env.people.profile_recall.recall_profile_summaries(use_local_content=False) == [
        (owner.id, owner.name, generated)
    ]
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
        ProfileSources(
            people=env.people,
            can_show_summary=lambda scope: permitted and source.allows_scope(scope),
        ),
        services=PeopleServices(memory=env.index),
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
async def test_speaker_identity_matrix_preserves_authority(env: MemoryEnv) -> None:
    owner = env.people.ensure_user("Owner", [("qq", "owner"), ("web", "local")])
    env.people.publish_history(
        [
            HistoricalRecord(
                instance="test",
                kind=HistoricalKind.PROFILE,
                source_key="owner",
                subject_key="owner",
                account=("qq", "owner"),
                impression="Owner profile",
            )
        ]
    )
    flow = env.build()._conversation
    direct = ConversationKey("qq", "bot", "private", "owner")
    group = ConversationKey("qq", "bot", "group", "room")
    temporary = ConversationKey("qq", "bot", "private", "owner", "room")
    web = ConversationKey("web", "", "local", "local")

    async def check(
        route: ConversationKey, record: TimelineRecord, *, speaker: bool, profile: bool
    ) -> None:
        assert verified_social_speaker(record, route, owner) is speaker
        summaries = flow.recall._profile_summaries([record], (route, record.visibility))
        assert [item.person_id for item in summaries] == ([owner.id] if profile else [])
        history = await flow.context.reply_people_history(record, owner.id, route, 500)
        assert ("Owner profile" in history) is profile

    private = TimelineRecord(
        id=1,
        timestamp=env.clock.now(),
        actor_type=ActorType.USER,
        actor_id="owner",
        event_type="message",
        visibility=VisibilityScope.USER_ONLY,
        metadata={
            "channel": "qq",
            "account_id": "bot",
            "message_type": "private",
            "recipient_id": "owner",
            "person_id": owner.id,
            "trust": TrustLevel.VERIFIED_USER,
        },
    )
    await check(direct, private, speaker=True, profile=True)
    for route, changes in (
        (temporary, {"temporary_group_id": "room"}),
        (direct, {"person_id": True}),
        (direct, {"qq_social_notice": "poke"}),
    ):
        invalid = private.model_copy(update={"metadata": {**private.metadata, **changes}})
        await check(route, invalid, speaker=False, profile=False)

    group_record = private.model_copy(
        update={
            "visibility": VisibilityScope.GROUP,
            "metadata": {**private.metadata, "message_type": "group", "recipient_id": "room"},
        }
    )
    await check(group, group_record, speaker=False, profile=False)
    contact = group_record.model_copy(
        update={
            "actor_type": ActorType.PERSON,
            "metadata": {**group_record.metadata, "trust": TrustLevel.VERIFIED_CONTACT},
        }
    )
    await check(group, contact, speaker=True, profile=True)

    local = private.model_copy(
        update={
            "actor_id": "local",
            "metadata": {
                "channel": "web",
                "person_id": owner.id,
                "trust": TrustLevel.VERIFIED_USER,
            },
        }
    )
    await check(web, local, speaker=True, profile=True)
    for route, original, event in (
        (direct, private, "conversation_opened"),
        (web, local, "conversation_recheck"),
    ):
        marker = original.model_copy(
            update={
                "id": 0,
                "actor_id": "",
                "actor_type": ActorType.SYSTEM,
                "event_type": event,
                "metadata": {**original.metadata, "destination_account_id": original.actor_id},
            }
        )
        await check(route, marker, speaker=False, profile=True)
        for patch in (
            {"id": 1},
            {"visibility": VisibilityScope.GROUP},
            {"metadata": {**marker.metadata, "destination_account_id": "another"}},
        ):
            await check(route, marker.model_copy(update=patch), speaker=False, profile=False)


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
@pytest.mark.parametrize("legacy_limit", [1, 20])
@pytest.mark.parametrize("search", [True, False])
async def test_local_user_brief_respects_profile_switch(
    env: MemoryEnv, enabled: bool, legacy_limit: int, search: bool
) -> None:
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
    rig = env.build(
        MemoryConfig.model_validate(
            {
                "heuristic_profile_max_results": int(enabled),
                "max_results": legacy_limit,
                "recall_enabled": search,
            }
        )
    )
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


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["before", "during", "adoption", "other", "after"])
async def test_reply_only_profile_until_adoption(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    env.organs.keywords = None
    env.people.meet("qq", "elsewhere")

    def publish(key: str, *, other: bool = False) -> None:
        account = ("qq", "elsewhere") if other else ("terminal", "local")
        env.people.publish_history(
            [
                HistoricalRecord(
                    instance="profile",
                    kind=HistoricalKind.PROFILE,
                    source_key=key,
                    subject_key=account[1],
                    account=account,
                    impression=key,
                )
            ]
        )

    publish("仅回复可见")
    rig = env.build(MemoryConfig(heuristic_profile_max_results=0, knowledge_vector_enabled=False))
    old_call = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        response = await old_call(request)
        if request.context.get("task") == "reply" and when == "during":
            publish("新画像")
        return response

    monkeypatch.setattr(env.organs, "call", call)
    context = rig._conversation.recall._context
    read = context.reply_people_history

    async def load(
        record: TimelineRecord, person_id: int, route: ConversationKey | None, limit: int
    ) -> str:
        text = await read(record, person_id, route, limit)
        if when == "before" and "仅回复可见" in text:
            publish("新画像")
        return text

    monkeypatch.setattr(context, "reply_people_history", load)
    assert rig.submit(
        Perception("terminal", "local", "早啊", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER)
    )
    await rig.beat()
    await rig.wait_for_thought()
    assert "仅回复可见" not in dialogue_text(env.organs.requests[0])
    if when == "before":
        assert len(env.organs.requests) == 1
    else:
        assert "仅回复可见" in dialogue_text(env.organs.requests[-1])
    if when in {"adoption", "other"}:
        publish("新画像", other=when == "other")
    await rig.beat()
    if when == "after":
        publish("新画像")
    assert bool(env.sent) is (when in {"after", "other"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "recall", "automatic", "personal", "mixed", "expected"),
    [
        (True, True, True, False, False, "completed"),
        (True, True, False, False, False, "skipped"),
        (True, True, False, True, False, "completed"),
        (True, True, False, True, True, "skipped"),
        (True, False, False, True, False, "skipped"),
        (False, True, True, True, False, "skipped"),
    ],
)
async def test_reply_search_mode_respects_personal_cues_and_mixed_speakers(
    env: MemoryEnv,
    enabled: bool,
    recall: bool,
    automatic: bool,
    personal: bool,
    mixed: bool,
    expected: str,
) -> None:
    rig = env.build(
        MemoryConfig(enabled=enabled, recall_enabled=recall, heuristic_recall_enabled=automatic)
    )
    key = ConversationKey("terminal", "", "local", "local"), VisibilityScope.USER_ONLY
    owner = env.people.find("terminal", "local")
    assert owner is not None
    current = TimelineRecord(
        id=2,
        metadata={"person_id": owner.id},
        timestamp=env.clock.now(),
        actor_type=ActorType.USER,
        actor_id="local",
        event_type="message",
        content="记得我喜欢什么吗？" if personal else "说说月球。",
        visibility=VisibilityScope.USER_ONLY,
    )
    previous = current.model_copy(update={"id": 1, "actor_id": "other" if mixed else "local"})
    result = await rig._conversation.recall._load_heuristic(
        ("月球",), (previous, current), key, (1, 2), None, False
    )
    assert result.lookup == expected
    assert bool(env.index.searches) is (expected == "completed")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "forward",
        "reverse",
        "quiet",
        "cap",
        "withdraw",
        "owner",
        "rebind",
        "shared",
        "correct",
        "disabled",
        "tight",
        "personal_only",
    ],
)
async def test_mixed_speaker_facts(env: MemoryEnv, mode: str) -> None:
    facts = {"alice": "喜欢蓝莓冰糕", "bob": "喜欢芒果冰糕", "other": "喜欢香草冰糕"}
    if mode in {"owner", "rebind"}:
        env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "alice")])
    people = {name: env.people.meet("qq", name) for name in facts}
    shared = "远航计划在下周"
    env.index.publish(
        [HistoricalMemory(MemorySource("test", "memory", "paragraphs", (1,)), shared)]
    )
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("test", "memory", "fact_claims", (person.id,)),
                facts[name],
                person_key=f"aureus:{person.id}",
            )
            for name, person in people.items()
        ]
    )
    inbox = InboxStore(env.database, env.clock)
    rig = env.build(
        MemoryConfig(
            heuristic_max_results=1 if mode == "cap" else 5,
            max_recall_chars=100 if mode == "tight" else 4000,
            recall_enabled=mode != "disabled",
            heuristic_recall_enabled=mode != "personal_only",
            knowledge_vector_enabled=False,
            heuristic_profile_max_results=0,
        ),
        HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        inbox_store=inbox,
    )
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda _: True)
    speakers = ("bob", "alice") if mode == "reverse" else ("alice", "bob")
    ids: dict[str, int] = {}
    for name in speakers:
        content = "还记得我喜欢什么吗？"
        if mode == "quiet" and name == "bob":
            content = "大家好"
        if mode == "shared" and name == "alice":
            content = "还记得远航计划吗？"
        message = inbox.add(
            Perception(
                "qq",
                name,
                content,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", name),
                mentioned=True,
            )
        )
        assert message is not None
        ids[name] = message.id
        rig.on_inbox_message(message)

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] == "plan":
            if mode == "correct":
                assert env.index.update_resource("history", 2, "喜欢冰咖啡", None)
            if mode == "rebind":
                env.people.ensure_user("阿明", [("terminal", "local")])
            if mode == "withdraw":
                inbox.mark_recalled(ConversationKey("qq", "bot", "group", "room"), speakers[0])
            return plan_response(
                request,
                {
                    "reply": True,
                    "intent": "回答",
                    "target_record_id": ids[speakers[0]],
                },
            )
        return OrganResponse(request.organ_id, "收到。")

    env.organs.call = call
    await rig.beat()
    await rig.wait_for_thought()
    planner = env.organs.requests[0]
    assert "query_memory" not in {tool.name for tool in planner.tools}
    text = dialogue_text(planner)
    assert (shared in text) is (mode == "shared")
    for name, fact in facts.items():
        visible = name in ids and (name != "bob" or mode not in {"quiet", "cap"})
        if (mode == "shared" and name == "alice") or mode in {"disabled", "tight"}:
            visible = False
        assert (fact in text) is visible, text
        if visible:
            (line,) = (line for line in text.splitlines() if fact in line)
            assert f"候选记录 {ids[name]} " in line
    if mode in {"withdraw", "rebind", "correct"}:
        await rig.beat()
        assert not env.sent
    else:
        _, reply = env.organs.requests
        for name, fact in facts.items():
            eligible = name == speakers[0] and mode not in {"disabled", "tight", "shared"}
            assert (fact in dialogue_text(reply)) is eligible


@pytest.mark.asyncio
@pytest.mark.parametrize("repeats", [1, 16])
async def test_mixed_speaker_facts_busy_group(env: MemoryEnv, repeats: int) -> None:
    owner = env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "owner")])
    bob = env.people.meet("qq", "bob")
    facts = ["喜欢蓝莓冰糕", "喜欢芒果冰糕", "喜欢香草冰糕"]
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("test", "memory", "fact_claims", (i,)),
                text,
                person_key=f"aureus:{person.id}",
            )
            for i, (text, person) in enumerate(zip(facts, (owner, bob, bob), strict=True))
        ]
    )
    rig = env.build(MemoryConfig(heuristic_max_results=2, heuristic_profile_max_results=0))
    key = ConversationKey("qq", "bot", "group", "room"), VisibilityScope.GROUP
    batch = []
    for _ in range(repeats):
        for account, person_id, trust in (
            ("owner", owner.id, TrustLevel.VERIFIED_USER),
            ("bob", bob.id, TrustLevel.VERIFIED_CONTACT),
            ("unregistered", None, TrustLevel.VERIFIED_CONTACT),
            ("unregistered", owner.id, TrustLevel.VERIFIED_CONTACT),
            ("bob", owner.id, TrustLevel.VERIFIED_CONTACT),
            ("bob", bob.id, TrustLevel.UNVERIFIED),
        ):
            batch.append(
                TimelineRecord(
                    id=len(batch) + 1,
                    timestamp=env.clock.now(),
                    actor_type=ActorType.USER
                    if trust == TrustLevel.VERIFIED_USER
                    else ActorType.PERSON,
                    actor_id=account,
                    event_type="message",
                    content="还记得我喜欢什么吗？",
                    visibility=VisibilityScope.GROUP,
                    metadata={
                        "channel": "qq",
                        "trust": trust,
                        "person_id": person_id,
                        "account_id": "bot",
                        "message_type": "group",
                        "recipient_id": "room",
                    },
                )
            )
    result = await rig._conversation.recall._load_heuristic(
        ("我喜欢什么",),
        tuple(batch),
        key,
        (),
        None,
        False,
    )
    assert len(result.facts) == 2
    first, second = result.facts
    assert first.text == facts[0] and second.text in facts[1:]
    assert first.candidate_speaker == ("owner", tuple(range(1, len(batch), 6)))
    assert second.candidate_speaker == ("bob", tuple(range(2, len(batch), 6)))
    assert env.index.searches == [(("喜欢",), (), 6)] * 2
    assert not env.organs.requests
