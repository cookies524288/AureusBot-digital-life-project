"""D414 recovery uses only the last compacted batch, even across restarts."""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.attention import summarize
from aureus.attention.focus_memory import FocusMemory
from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.conversation_round import _Heard, _reply_job
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.navigation_context import lobby_context
from aureus.heartbeat.planning import Plan
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore
from tests.heartbeat.test_working_memory import NOW, _append, _heartbeat, _Organs, cleanup_history
from tests.prompt_assertions import dialogue_text


@pytest.mark.asyncio
async def test_old_global_summary_survives_withdrawals_until_cleanup(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "memory.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    observer = InboxStore(path, clock)
    store = FocusMemoryStore(path)
    store.open()
    try:
        original = inbox.add(
            Perception(
                "qq",
                "sender",
                "old",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "first"),
            )
        )
        assert original
        inbox.mark_recalled(original.conversation, "first")
        prior = inbox.global_history_revision()
        assert prior > observer.working_memory_revision() == 0
        timeline.append(
            "working_memory_summary",
            "legacy",
            ActorType.ME,
            metadata={"source": "focus", "activity_projection": "tool_v1", "revision": prior},
        )
        timeline.append(
            "working_memory_checkpoint",
            "old",
            ActorType.ME,
            metadata={"through": 0, "summaries": {"all": "legacy"}, "revision": prior},
        )
        inbox.mark_recalled(original.conversation, "second")
        timeline.close()
        timeline.open()
        inbox = InboxStore(path, clock)
        heart = _heartbeat(tmp_path, clock, timeline, HeartbeatConfig(), _Organs(), inbox)
        memory = heart._working_memory
        assert memory
        memory.restore()
        assert await memory.summaries() == {"all": "legacy"}
        assert await heart._focus_memory.summary() == "legacy"
        assert await heart._focus_memory.summary(public=True) == ""
        cleanup_history(inbox, clock)
        cleanup = inbox.working_memory_revision()
        assert cleanup > prior
        assert not inbox.exclusions.working_current(prior)
        inbox.mark_recalled(original.conversation, "third")
        assert observer.working_memory_revision() == cleanup < inbox.global_history_revision()
        assert not observer.exclusions.working_current(prior)
        assert observer.exclusions.working_current(cleanup)
        assert await memory.summaries() == {}
        reopened = InboxStore(path, clock)
        assert reopened.working_memory_revision() == cleanup
        assert not reopened.exclusions.working_current(prior)
        assert await FocusMemory(store, timeline, reopened).summary() == ""
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("withdraw", ["before", "during", "after", "unrelated"])
async def test_public_drafts_exclude_withdrawn_selections_across_compaction(
    tmp_path: Path, withdraw: str
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline, inbox)
    try:
        original = inbox.add(
            Perception(
                "qq",
                "sender",
                "selected",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "message"),
            )
        )
        assert original
        records = [
            inbox_message_to_record(original),
            timeline.append("message", "keep", ActorType.ME),
        ]
        await focus.record_rule_items(records, reason="test", scope_label="room", now=NOW)
        if withdraw in {"before", "unrelated"}:
            inbox.mark_recalled(
                original.conversation, "other" if withdraw == "unrelated" else "message"
            )
        assert "selected" in (await focus.context())[1]
        assert ("selected" in (await focus.context(public=True))[1]) == (withdraw != "before")
        calls = []

        async def compress(request: OrganRequest) -> OrganResponse:
            calls.append(json.loads(request.prompt))
            if withdraw == "during" and len(calls) == 1:
                inbox.mark_recalled(original.conversation, "message")
            return OrganResponse("utils", f"summary-{len(calls)}")

        await focus.compact(2, 1, NOW, compress, ModelPreference.PREFERRED)
        assert calls[0]["经历"][0]["content"] == "selected"
        if withdraw == "after":
            assert await focus.summary(public=True) == "summary-1"
            inbox.mark_recalled(original.conversation, "message")
        for index in (1, 2):
            timeline.close()
            timeline.open()
            focus = FocusMemory(store, timeline, InboxStore(path, clock))
            assert await focus.summary() == f"summary-{index}"
            assert await focus.summary(public=True) == (
                f"summary-{index}" if withdraw == "unrelated" else ""
            )
            if index == 1:
                await focus.record_rule_items(
                    [timeline.append("message", "next", ActorType.ME)],
                    reason="test",
                    scope_label="room",
                    now=NOW + timedelta(seconds=1),
                )
                await focus.compact(2, 1, NOW, compress, ModelPreference.PREFERRED)
                assert calls[1]["旧摘要"] == "summary-1"
        assert len(calls) == 2
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("withdraw", ["read", "lobby", "never"])
@pytest.mark.parametrize("cleanup", [True, False])
async def test_lobby_rechecks_originals_before_first_and_next_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, withdraw: str, cleanup: bool
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "memory.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    original = inbox.add(
        Perception(
            "qq",
            "other",
            "earlier-message",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "original"),
        )
    )
    assert original

    def remove() -> None:
        if cleanup:
            cleanup_history(inbox, clock, original)
        else:
            inbox.mark_recalled(original.conversation, "original")

    class Lobby(_Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "lobby"
            self.requests.append(request)
            if withdraw == "lobby":
                remove()
            action = "stop" if request.tool_history else "web_list_conversations"
            return OrganResponse("planner", "", tool_calls=(ToolCall(action, action, {}),))

    organs = Lobby()
    heart = _heartbeat(tmp_path, clock, timeline, HeartbeatConfig(), organs, inbox)
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    heart.wake_up()
    try:
        await heart._focus_memory.record_rule_items(
            [inbox_message_to_record(original)], reason="quote", scope_label="room", now=NOW
        )
        read = heart._focus_memory.context

        async def during_read(
            activity_limit: int = 10, *, reflection_text: str | None = None, public: bool = False
        ) -> tuple[str, str]:
            assert reflection_text == "" and not public
            result = await read(activity_limit, reflection_text=reflection_text)
            remove()
            return result

        if withdraw == "read":
            monkeypatch.setattr(heart._focus_memory, "context", during_read)
        heart._navigation.open_lobby("test")
        await heart.beat()
        await heart.wait_for_thought()
        assert len(organs.requests) == (
            {"read": 0, "lobby": 1, "never": 2}[withdraw] if cleanup else 2
        )
        for request in organs.requests:
            assert "earlier-message" in request.prompt
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("curated", [True, False])
@pytest.mark.parametrize("withdraw", ["planner", "replyer", "delivery", "never"])
@pytest.mark.parametrize("cleanup", [True, False])
async def test_web_turn_rechecks_cross_chat_working_material(
    tmp_path: Path, curated: bool, withdraw: str, cleanup: bool
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "memory.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    original = inbox.add(
        Perception(
            "qq",
            "other",
            "earlier-message",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "original"),
        )
    )
    assert original
    timeline.append(
        "working_memory_checkpoint",
        "ordinary",
        ActorType.ME,
        metadata={"through": 0, "summaries": {"all": "earlier-summary"}, "revision": 0},
    )
    timeline.append(
        "working_memory_summary",
        "earlier-summary",
        ActorType.ME,
        metadata={"source": "focus", "activity_projection": "tool_v1", "revision": 0},
    )

    def remove() -> None:
        if cleanup:
            cleanup_history(inbox, clock, original)
        else:
            inbox.mark_recalled(original.conversation, "original")

    class WithdrawDuringCall(_Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            result = await super().call(request)
            if request.organ_id == withdraw:
                remove()
            return result

    organs = WithdrawDuringCall()
    config = HeartbeatConfig(planning_enabled=True, split_reply_enabled=False)
    heart = _heartbeat(tmp_path, clock, timeline, config, organs, inbox)
    sent = []
    heart._sinks["web"] = sent.append
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    heart.wake_up()
    try:
        if curated:
            await heart._focus_memory.record_rule_items(
                [inbox_message_to_record(original)], reason="quote", scope_label="room", now=NOW
            )
        assert heart.submit(
            Perception(
                "web", "user", "question", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await heart.beat()
        await heart.wait_for_thought()
        if withdraw == "delivery":
            remove()
        await heart.beat()
        requests = [r for r in organs.requests if r.organ_id in ("planner", "replyer")]
        assert [r.organ_id for r in requests] == (
            ["planner"] if cleanup and withdraw == "planner" else ["planner", "replyer"]
        )
        for request in requests:
            assert "earlier-summary" in dialogue_text(request)
            assert ("earlier-message" in dialogue_text(request)) is curated
        assert len(sent) == int(not cleanup or withdraw == "never")
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("curated", [True, False])
async def test_rebuild_rechecks_one_batch_without_consuming_pending_messages(
    tmp_path: Path, curated: bool
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "memory.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    preference = ModelPreference.PREFERRED
    _append(timeline, "Before working memory was enabled")
    config = HeartbeatConfig(working_memory_capacity=4, working_memory_retain=1)
    heart = _heartbeat(tmp_path, clock, timeline, config, _Organs(), inbox)
    working = heart._working_memory
    assert working is not None
    working.restore()
    originals = []
    messages = {}
    try:
        for text in ("first", "second", "third", "pending"):
            message = inbox.add(
                Perception(
                    "qq",
                    "peer",
                    text,
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", text, text),
                )
            )
            assert message is not None
            messages[text] = message
            originals.append(inbox_message_to_record(message))
            timeline.append(
                "message",
                text,
                ActorType.PERSON,
                visibility=VisibilityScope.GROUP,
                metadata={
                    **originals[-1].metadata,
                    "source_kind": "timeline",
                    "inbox_message_id": message.id,
                },
            )
        through = timeline.get_latest_id() - 1
        if curated:
            await heart._focus_memory.record_rule_items(
                originals, reason="test", scope_label="room", now=clock.now()
            )

            async def initial(request: OrganRequest) -> OrganResponse:
                return OrganResponse(request.organ_id, "stale summary")

            assert len(await heart._focus_memory.compact(4, 1, NOW, initial, preference)) == 3
        else:
            # Existing installations have checkpoints without a lower bound.
            timeline.append(
                "working_memory_checkpoint",
                "old format",
                ActorType.ME,
                metadata={"through": through, "revision": 0, "summaries": {"all": "stale summary"}},
            )
            working.restore()

        async def summaries() -> dict[str, str]:
            assert working is not None
            return await heart.working_memory_summaries() if curated else await working.summaries()

        assert await summaries() == {"all": "stale summary"}
        cleanup_history(inbox, clock, messages["third"])

        prompts = []

        async def rebuild(request: OrganRequest) -> OrganResponse:
            material = json.loads(request.prompt)
            assert material["旧摘要"] == ""
            prompts.append([row["content"] for row in material["经历"]])
            if len(prompts) == 1:
                cleanup_history(inbox, clock, messages["second"])
            return OrganResponse(request.organ_id, f"recovered {len(prompts)}")

        async def compact() -> None:
            if curated:
                assert (
                    await heart._focus_memory.compact(6, 1, clock.now(), rebuild, preference) == ()
                )
                assert [row["record_id"] for row in heart.focus_memory_store.items()] == [
                    originals[-1].id
                ]
                return
            assert working is not None
            batch = await working.prepare(clock.now(), preference)
            if batch:
                assert batch.trimmed == () and batch.through == through
                assert await working.finish(await summarize(batch, rebuild), clock.now()) == ()
            assert [row.content for row in await working.dialogue_window(exclude=())] == ["pending"]

        for iteration in (2, 3):
            timeline.close()
            timeline.open()
            config = config.model_copy(update={"working_memory_capacity": 6})
            heart = _heartbeat(tmp_path, clock, timeline, config, _Organs(), inbox)
            working = heart._working_memory
            assert working is not None
            working.restore()
            assert await summaries() == {}
            if iteration == 2:
                await compact()
                assert prompts == [["first", "second"]]
                assert await summaries() == {}
                # An active stream of recalls must not trigger a new model call every beat.
                await compact()
                assert len(prompts) == 1
                clock.advance(timedelta(minutes=5))
            await compact()
            await compact()
            assert len(prompts) == iteration and prompts[-1] == ["first"]
            expected = f"recovered {iteration}"
            assert await summaries() == {"all": expected}
            assert (await heart.pseudo_cli_memory_snapshot())["summary"] == (
                expected if curated else ""
            )
            context = (
                (await heart._focus_memory.context())[0]
                if curated
                else await working.context(exclude=())
            )
            assert expected in context and "stale summary" not in context
            cleanup_history(inbox, clock, None if iteration == 2 else messages["first"])
        await compact()
        assert len(prompts) == 3 and await summaries() == {}
        rows = timeline.query(
            TimelineQuery(
                event_type="working_memory_summary" if curated else "working_memory_checkpoint"
            )
        )
        assert len(rows) == (3 if curated else 4)
        assert all(
            row.metadata["through"] == (originals[2].id if curated else through)
            for row in rows[-2:]
        )
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("curated", "enabled"),
    [(False, True), (True, True), (True, False), (False, False)],
)
async def test_mixed_speaker_snapshot_and_lobby_share_only_the_active_summary(
    tmp_path: Path, curated: bool, enabled: bool
) -> None:
    expected = "curated"
    clock = ManualClock(NOW)
    path = tmp_path / "memory.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    config = HeartbeatConfig.model_validate(
        {"focus_working_memory_enabled": curated, "working_memory_enabled": enabled}
    )
    heart = _heartbeat(tmp_path, clock, timeline, config, _Organs(), inbox)
    try:
        timeline.append(
            "working_memory_checkpoint",
            "ordinary",
            ActorType.ME,
            metadata={"through": 0, "revision": 0, "summaries": {"all": "checkpoint"}},
        )
        timeline.append(
            "working_memory_summary",
            "curated",
            ActorType.ME,
            metadata={"source": "focus", "activity_projection": "tool_v1", "revision": 0},
        )
        assert heart._working_memory is not None
        heart._working_memory.restore()
        heard = []
        for sender in ("first", "second"):
            message = inbox.add(
                Perception(
                    "qq",
                    sender,
                    "hello",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", sender),
                )
            )
            assert message is not None
            heard.append(_Heard(message.perception, inbox_message_to_record(message), False))
        job = await _reply_job(heard, heart._conversation_job)
        assert job.target_builder is not None
        targeted = await heart._conversation.context._targeted_job(
            job, Plan(True, "answer", None, "", target_record_id=heard[0].record.id)
        )
        assert targeted is not None and targeted.working_context == job.working_context
        _, lobby, revision = await lobby_context(heart, NOW)
        assert revision == job.working_revision == targeted.working_revision == 0
        for material in (lobby, job.working_context):
            for text in ("checkpoint", "curated"):
                assert material.count(text) == int(text == expected)
        assert (await heart.pseudo_cli_memory_snapshot())["summary"] == expected
        assert await heart.working_memory_summaries() == {"all": expected}
        inbox.mark_recalled(message.conversation, "unrelated")
        assert "curated" in (await _reply_job(heard, heart._conversation_job)).working_context
        cleanup_history(inbox, clock)
        later = await _reply_job(heard, heart._conversation_job)
        assert "curated" not in later.working_context and "checkpoint" not in later.working_context
    finally:
        timeline.close()
