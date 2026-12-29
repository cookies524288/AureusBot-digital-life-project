"""Use synthetic originals to verify nightly source selection and acceptance."""

import asyncio
from dataclasses import replace

import pytest

from aureus.common import PersonaGrowthConfig
from aureus.heartbeat import diary_runner, events, persona_growth
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.nightly_material import NightlySources
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_chat_window_clear import _clear
from tests.heartbeat.test_persona_growth_flow import LAYER, GrowthEnv
from tests.heartbeat.test_persona_growth_flow import env as env


def _incoming(
    store: InboxStore, identifier: str, text: str, *, friend: bool = False, group: bool = False
) -> InboxMessage:
    account = "202" if friend else "201"
    row = store.add(
        Perception(
            "qq",
            account,
            text,
            VisibilityScope.GROUP if group else VisibilityScope.USER_ONLY,
            TrustLevel.VERIFIED_CONTACT if friend else TrustLevel.VERIFIED_USER,
            route=MessageRoute(
                "100", "group" if group else "private", "999" if group else account, identifier
            ),
            source_message_id=identifier,
        )
    )
    assert row is not None
    return row


@pytest.mark.asyncio
async def test_real_intake_survives_restart_and_does_not_confuse_timeline_ids(
    env: GrowthEnv,
) -> None:
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    inbox = InboxStore(env.database, env.clock)
    local = env.user_material()
    heard = _incoming(inbox, "a", "我正在练双拼，打错字请多体谅")
    assert heard.id == local
    before = env.growth(diary=True, inbox_store=inbox)
    before.set_inbox_route_filter(lambda _: True)
    before.attach_channel("qq", env.sent.append)
    before._submit_inbox([heard])
    await before._take_in_perceptions()
    skipped = _incoming(inbox, "b", "静音消息")
    inbox.mark_read([skipped.id])
    _incoming(inbox, "c", "无人阅读")
    await before.shut_down()
    current = env.growth(diary=True, inbox_store=InboxStore(env.database, env.clock))
    current.set_inbox_route_filter(lambda _: True)
    env.hour(17, 22)
    await current.beat()
    await env.finish(current)
    [request] = env.calls()
    assert request.prompt.count("练双拼") == 1
    assert "静音消息" not in request.prompt and "无人阅读" not in request.prompt
    tracker = current._persona_growth
    assert tracker is not None
    lines = tracker._material(
        env.clock.now(), NightlySources(current._conversation.chat_history, lambda _: True)
    )
    [alias] = [row.record_id for row in lines if row.inbox_id is not None]
    assert alias != local
    env.suggest([local, alias])
    await current.beat()
    await env.finish(current)
    [review] = env.growth_calls()
    assert f"[{alias}]" in review.prompt and "练双拼" in review.prompt
    [changed] = env.records(events.EVENT_PERSONA_CHANGED)
    assert changed.metadata["evidence"] == [local]
    assert changed.metadata["evidence_inbox_ids"] == [heard.id]


@pytest.mark.asyncio
async def test_persona_checks_friend_scope_and_original_before_review(env: GrowthEnv) -> None:
    inbox = InboxStore(env.database, env.clock)
    friend = env.people.meet("qq", "202", "阿蓝")
    private = _incoming(inbox, "1", "朋友私聊", friend=True)
    group = _incoming(inbox, "2", "朋友群聊", friend=True, group=True)
    await inbox.async_note_heard([private.id, group.id])
    heart = env.growth(inbox_store=inbox)
    heart.set_inbox_route_filter(lambda _: True)
    tracker = heart._persona_growth
    assert tracker is not None
    tracker.config = PersonaGrowthConfig(
        enabled=True, include_whitelisted_friends=True, whitelisted_friend_person_ids=(friend.id,)
    )
    affinity = 80.0
    tracker._affinity = lambda _: affinity
    sources = NightlySources(heart._conversation.chat_history, lambda _: True)
    [line] = tracker._material(env.clock.now(), sources)
    assert "朋友私聊" in line.text and sources.current()
    affinity = 0
    assert not sources.current()
    affinity = 80
    env.hour(17, 22)
    job = await tracker.prepare(
        env.clock.now(),
        heart.identity,
        diary_attempted_today=False,
        tier=None,
        halted=False,
        busy=False,
        sources=sources,
    )
    assert job is not None and "朋友群聊" not in job.request.prompt
    inbox.mark_recalled(private.conversation, "1")
    outcome = await heart._nightly.review(job)
    assert outcome.failure == "source_changed" and not env.growth_calls()


@pytest.mark.asyncio
@pytest.mark.parametrize("diary", [True, False])
async def test_recalled_input_is_not_accepted_after_generation(env: GrowthEnv, diary: bool) -> None:
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    inbox = InboxStore(env.database, env.clock)
    heard = _incoming(inbox, "1", "刚才的经历，请多体谅")
    await inbox.async_note_heard([heard.id])
    heart = env.growth(diary=diary, inbox_store=inbox)
    heart.set_inbox_route_filter(lambda _: True)
    env.hour(17, 22)
    if not diary:
        tracker = heart._persona_growth
        assert tracker is not None
        [line] = tracker._material(
            env.clock.now(), NightlySources(heart._conversation.chat_history, lambda _: True)
        )
        env.suggest([line.record_id])
    await heart.beat()
    await heart.wait_for_thought()
    assert "刚才的经历" in (env.calls() if diary else env.growth_calls())[0].prompt
    inbox.mark_recalled(heard.conversation, "1")
    await heart.beat()
    assert not env.records(events.EVENT_PERSONA_CHANGED)
    assert not env.records(events.EVENT_DIARY_WRITTEN)
    if diary:
        [event] = env.records(events.EVENT_DIARY_FAILED)
        assert event.metadata["failure"] == "source_changed"
        assert not list((env.path / "diary").glob("*.md"))
    else:
        [event] = env.records(events.EVENT_PERSONA_UNCHANGED)
        assert event.metadata["rejected"] == "bad_evidence"


@pytest.mark.asyncio
async def test_disabled_nightly_tasks_do_not_add_heard_ids(env: GrowthEnv) -> None:
    inbox = InboxStore(env.database, env.clock)
    heard = _incoming(inbox, "1", "关闭夜间记录", friend=True)
    heart = env.growth(enabled=False, diary=False, inbox_store=inbox)
    heart._config = heart._config.model_copy(update={"nightly_reflection_enabled": False})
    heart.attach_channel("qq", env.sent.append)
    heart.set_inbox_route_filter(lambda _: True)
    heart._submit_inbox([heard])
    await heart._take_in_perceptions()
    assert not inbox.heard_messages(env.clock.now(), env.clock.now(), 1000)


@pytest.mark.asyncio
async def test_legacy_links_and_delivery_require_matching_active_originals(env: GrowthEnv) -> None:
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    inbox = InboxStore(env.database, env.clock)
    heard = _incoming(inbox, "1", "旧收件原件")
    view = inbox_message_to_record(heard)
    env.timeline.append(
        "message",
        view.content,
        view.actor_type,
        view.actor_id,
        view.visibility,
        {key: value for key, value in view.metadata.items() if key != "source_kind"},
    )
    traced = _incoming(inbox, "2", "有确证的入站")
    env.timeline.append(
        events.EVENT_REPLY_DECLINED,
        "决定不回",
        ActorType.ME,
        metadata={"in_reply_to_inbox_ids": [heard.id, traced.id]},
    )
    delivered = replace(
        heard.perception,
        sender_id="100",
        content="成功段",
        route=MessageRoute("100", "private", "201", "3"),
    )
    assert inbox.add_delivered(delivered, sender_name="我")
    for identifier, text in (("3", "成功段"), ("4", "无原件段")):
        env.timeline.append(
            events.EVENT_REPLY_DELIVERED,
            text,
            ActorType.ME,
            visibility=view.visibility,
            metadata={**view.metadata, "message_id": identifier, "to_user": True},
        )
    heart = env.growth(inbox_store=inbox)
    sources = NightlySources(heart._conversation.chat_history, lambda _: True)
    tracker = heart._persona_growth
    assert tracker is not None
    material = "\n".join(line.text for line in tracker._material(env.clock.now(), sources))
    assert material.count("旧收件原件") == 1 and "有确证的入站" in material
    assert "成功段" in material and "无原件段" not in material
    assert sources.current()
    inbox.mark_recalled(heard.conversation, "3")
    assert not sources.current()
    assert "成功段" not in str(tracker._material(env.clock.now(), sources))


@pytest.mark.asyncio
async def test_nightly_material_only_includes_each_delivered_segment_once(env: GrowthEnv) -> None:
    metadata = {"channel": "web", "to_user": True}
    draft = env.timeline.append(
        events.EVENT_MESSAGE,
        "抵达甲\n未送出乙",
        ActorType.ME,
        visibility=VisibilityScope.USER_ONLY,
        metadata={**metadata, INTERNAL_REPLY_RECORD: True},
    )
    for kind, number, body in (
        (events.EVENT_REPLY_DELIVERED, 1, "抵达甲"),
        (events.EVENT_REPLY_DELIVERED, 1, "抵达甲"),
        (events.EVENT_REPLY_DELIVERY_FAILED, 2, "未送出乙"),
    ):
        env.timeline.append(
            kind,
            body,
            ActorType.ME,
            visibility=VisibilityScope.USER_ONLY,
            metadata={**metadata, "reply_id": draft.id, "segment": number},
        )
    accepted = env.user_material()
    args = (env.timeline, env.calendar, env.clock.now(), 6000)
    diary = diary_runner.read_material(*args, people=env.people, findings=None)
    persona = persona_growth.read_material(*args)
    assert persona[-1].record_id == accepted
    for text in (diary, "\n".join(row.text for row in persona)):
        assert text.count("抵达甲") == 1
        assert "未送出乙" not in text and "多体谅" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["web", "terminal", "qq"])
async def test_persona_clear_hides_evidence_and_invalidates_pending_change(
    env: GrowthEnv, channel: str
) -> None:
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    inbox = InboxStore(env.database, env.clock)
    original = _incoming(inbox, "a", "QQ 请多体谅")
    await inbox.async_note_heard([original.id])
    local = env.timeline.append(
        "message",
        "本地请多体谅",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "terminal" if channel == "qq" else channel},
    )
    assert local.id == original.id
    rig = env.growth(inbox_store=inbox)
    rig.set_inbox_route_filter(lambda _: True)
    tracker = rig._persona_growth
    assert tracker is not None

    def material() -> list[persona_growth.MaterialLine]:
        return tracker._material(
            env.clock.now(), NightlySources(rig._conversation.chat_history, lambda _: True)
        )

    [cited] = [line for line in material() if (line.inbox_id is not None) == (channel == "qq")]
    env.suggest([cited.record_id])
    env.hour(17, 22)
    await rig.beat()
    await rig.wait_for_thought()
    [check] = env.summary.checks
    assert cited.text in check.prompt
    if channel == "qq":
        source = replace(original.perception, content="/clear_soft")
        assert await _clear(env.timeline, source, 1, original.id + 1) == {original.id}
    else:
        source = Perception(
            channel, "local", "/clear_soft", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
        )
        assert await _clear(env.timeline, source, 1) == {local.id}
    await rig.beat()
    [result] = env.records(events.EVENT_PERSONA_UNCHANGED)
    assert result.metadata["rejected"] == "bad_evidence"
    assert env.history.latest_self_change(LAYER) is None
    assert not env.records(events.EVENT_PERSONA_CHANGED)
    [remaining] = material()
    assert remaining.text != cited.text
    assert (remaining.inbox_id is not None) == (channel != "qq")
    assert env.timeline.get(local.id) == local


@pytest.mark.asyncio
async def test_recalled_during_generation_never_reaches_support_check(env: GrowthEnv) -> None:
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    inbox = InboxStore(env.database, env.clock)
    original = _incoming(inbox, "a", "请多体谅")
    await inbox.async_note_heard([original.id])
    rig = env.growth(inbox_store=inbox)
    rig.set_inbox_route_filter(lambda _: True)
    tracker = rig._persona_growth
    assert tracker is not None
    [line] = tracker._material(
        env.clock.now(), NightlySources(rig._conversation.chat_history, lambda _: True)
    )
    env.suggest([line.record_id])
    release = env.summary.growth_block = asyncio.Event()
    env.hour(17, 22)
    await rig.beat()
    try:
        await asyncio.wait_for(env.summary.growth_entered.wait(), timeout=5)
        inbox.mark_recalled(original.conversation, "a")
    finally:
        release.set()
    await env.finish(rig)
    [record] = env.records(events.EVENT_PERSONA_REVIEW_FAILED)
    assert record.metadata["failure"] == "source_changed"
    assert not env.summary.checks and not env.records(events.EVENT_PERSONA_CHANGED)
    assert env.history.latest_self_change(LAYER) is None


@pytest.mark.asyncio
async def test_heard_experience_without_diary_or_growth_survives_restart_until_recall(
    env: GrowthEnv,
) -> None:
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    inbox = InboxStore(env.database, env.clock)
    heard = _incoming(inbox, "1", "练习双拼")
    _incoming(inbox, "2", "没有读过")
    heart = env.growth(enabled=False, diary=False, inbox_store=inbox)
    heart.attach_channel("qq", env.sent.append)
    heart.set_inbox_route_filter(lambda _: True)
    heart._submit_inbox([heard])
    await heart._take_in_perceptions()
    await heart.shut_down()

    current = env.growth(
        enabled=False, diary=False, inbox_store=InboxStore(env.database, env.clock)
    )
    current.set_inbox_route_filter(lambda _: True)
    material = current._reflection._material()
    assert not material.select(env.clock.now(), 24)
    current.attach_channel("qq", env.sent.append)
    [experience] = material.select(env.clock.now(), 24)
    assert experience.key == f"inbox:{heard.id}" and "练习双拼" in experience.text
    evidence = {experience.key: experience.version}
    assert material.current(evidence)
    current.detach_channel("qq")
    assert not material.current(evidence)
    current.attach_channel("qq", env.sent.append)
    current.set_inbox_route_filter(lambda _: False)
    assert not material.current(evidence)
    current.set_inbox_route_filter(lambda _: True)
    inbox.mark_recalled(heard.conversation, "1")
    assert not material.current(evidence)
    assert not material.select(env.clock.now(), 24)


@pytest.mark.asyncio
async def test_muted_arrival_under_learning_opt_out_is_experience_without_reply(
    env: GrowthEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    inbox = InboxStore(env.database, env.clock)
    heart = env.growth(enabled=False, diary=False, inbox_store=inbox)
    heart.attach_channel("qq", env.sent.append)
    monkeypatch.setattr(heart, "_session_enabled", lambda _: False)
    monkeypatch.setattr(heart, "_session_learning_enabled", lambda _: False)
    heart.set_inbox_route_filter(lambda _: True)
    _incoming(inbox, "1", "旧的未读")
    heard = _incoming(inbox, "2", "真实经历")
    pending = heart.on_inbox_message(heard)
    if pending:
        await pending
    await heart.beat()
    await heart.wait_for_thought()
    assert not env.sent
    assert not [r for r in env.summary.requests if r.context.get("task") == "plan"]
    material = heart._reflection._material()
    [item] = material.select(env.clock.now(), 24)
    assert item.key == f"inbox:{heard.id}"
    links = {item.key: item.version}
    assert material.current(links)
    heart.set_inbox_route_filter(lambda _: False)
    assert not material.current(links)
    blocked = _incoming(inbox, "3", "平台未准入")
    pending = heart.on_inbox_message(blocked)
    if pending:
        await pending
    heart.set_inbox_route_filter(lambda _: True)
    inbox.mark_recalled(heard.conversation, "2")
    assert not material.current(links)
    assert not material.select(env.clock.now(), 24)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    ["alone", "diary", "unsupported", "supported", "disabled", "withdrawn", "optout", "during"],
)
async def test_live_reflections_are_uncitable_persona_background(
    env: GrowthEnv, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    inbox = InboxStore(env.database, env.clock)
    source = _incoming(inbox, "1", "当时的经历")
    inbox.note_heard([source.id])
    rig = env.growth(inbox_store=inbox)
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda _: True)
    tracker = rig._persona_growth
    assert tracker is not None
    tracker.config = PersonaGrowthConfig(
        enabled=True, include_diary=mode == "diary", include_reflection=mode != "disabled"
    )
    [item] = rig._reflection._material().select(env.clock.now(), 24)
    note = env.timeline.append(
        events.EVENT_NIGHTLY_REFLECTION,
        "独有反思内容",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={"evidence": {item.key: item.version}},
    )
    if mode == "diary":
        env.timeline.append("diary_written", "合成日记", ActorType.ME)
    # The muted source can still support the note, but cannot independently enter review.
    monkeypatch.setattr(rig, "_session_enabled", lambda _: False)
    if mode not in ("alone", "diary"):
        independent = env.user_material()
        env.suggest([note.id if mode == "unsupported" else independent])
    gate = asyncio.Event()
    if mode == "during":
        env.summary.growth_block = gate
    env.hour(17, 22)
    await rig.beat()
    if mode == "during":
        await asyncio.wait_for(env.summary.growth_entered.wait(), timeout=5)
        inbox.mark_recalled(source.conversation, "1")
        gate.set()
    await rig.wait_for_thought()
    if mode == "during":
        assert not env.summary.checks
    if mode in ("alone", "diary"):
        assert not env.growth_calls() and not env.records("persona_changed")
        return
    [request] = env.growth_calls()
    assert ("独有反思内容" in request.prompt) == (mode != "disabled")
    assert f"[{note.id}]" not in request.prompt
    assert all("独有反思内容" not in check.prompt for check in env.summary.checks)
    if mode == "withdrawn":
        inbox.mark_recalled(source.conversation, "1")
    if mode == "optout":
        tracker.config = tracker.config.model_copy(update={"include_reflection": False})
    await rig.beat()
    assert bool(env.records("persona_changed")) == (mode in ("supported", "disabled"))
