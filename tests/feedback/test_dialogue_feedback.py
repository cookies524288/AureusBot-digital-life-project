"""三个对话反馈类别只按真实、同会话的参与者互动结算。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common import FeedbackConfig, ManualClock
from aureus.feedback import FeedbackStore, Outcome
from aureus.feedback.store import DIALOGUE_CATEGORIES, SELF_TALK_CONTINUATION
from aureus.heartbeat.dialogue_feedback import DialogueFeedback
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope


@pytest.mark.asyncio
@pytest.mark.parametrize("category", DIALOGUE_CATEGORIES)
async def test_three_dialogue_feedback_categories_auto_settle_success_and_timeout_failure(
    tmp_path: Path,
    category: str,
) -> None:
    clock = ManualClock(datetime(2026, 12, 4, tzinfo=UTC))
    path = tmp_path / "isolated.db"
    timeline = TimelineDatabase(path, clock)
    store = FeedbackStore(path, FeedbackConfig(dialogue_feedback_window_seconds=60), clock)
    timeline.open()
    store.open()
    try:
        feedback = DialogueFeedback(store, timeline, clock)
        for account in ("friend", "no-answer"):
            await feedback.delivered(
                category,
                channel="qq",
                account_id="bot",
                recipient="group",
                conversation_kind="group",
                person_account=account,
                visibility=VisibilityScope.GROUP,
            )
        clock.advance(timedelta(seconds=10))
        route = {
            "channel": "qq",
            "account_id": "bot",
            "recipient_id": "group",
            "message_type": "group",
            "trust": TrustLevel.VERIFIED_CONTACT.value,
        }
        await timeline.async_append(
            "message",
            "来自旁路",
            ActorType.PERSON,
            "no-answer",
            VisibilityScope.GROUP,
            {**route, "recipient_id": "elsewhere"},
        )
        await timeline.async_append(
            "message", "确实接话", ActorType.PERSON, "friend", VisibilityScope.GROUP, route
        )
        await feedback.settle()
        assert store.confidence(category).samples == 1
        [pending] = store.pending_dialogue()
        clock.advance(timedelta(seconds=60))
        await feedback.settle()
        assert store.confidence(category).samples == 2
        settled = store.get(pending.id)
        assert settled is not None and settled.outcome is Outcome.FAILURE
    finally:
        store.close()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("delay", [0, 60, 61])
async def test_inbox_feedback_after_restart_uses_arrival_and_complete_route(
    tmp_path: Path, delay: int
) -> None:
    clock = ManualClock(datetime(2026, 12, 4, tzinfo=UTC))
    path = tmp_path / "isolated.db"
    timeline = TimelineDatabase(path, clock)
    store = FeedbackStore(path, FeedbackConfig(dialogue_feedback_window_seconds=60), clock)
    inbox = InboxStore(path, clock)
    timeline.open()
    store.open()
    try:
        feedback = DialogueFeedback(store, timeline, clock, inbox=inbox)
        route = MessageRoute("bot", "private", "friend", "before", "group")
        message = Perception(
            "qq", "friend", "接话", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_CONTACT, route
        )
        assert inbox.add(message)
        await feedback.delivered(
            SELF_TALK_CONTINUATION,
            channel="qq",
            account_id="bot",
            recipient="friend",
            conversation_kind="private",
            temporary_group_id="group",
            person_account="friend",
            visibility=VisibilityScope.USER_ONLY,
        )
        [pending] = store.pending_dialogue()
        for other in (
            replace(route, temporary_group_id="other"),
            replace(route, temporary_group_id=None),
            replace(route, account_id="other"),
            replace(route, recipient_id="other"),
            replace(route, kind="group"),
        ):
            assert inbox.add(replace(message, route=other))

        def incoming(identifier: str) -> Perception:
            return replace(message, route=replace(route, message_id=identifier))

        assert inbox.add(replace(incoming("wrong"), sender_id="other"))
        assert inbox.add(replace(incoming("hidden"), visibility=VisibilityScope.PRIVATE))
        assert inbox.add(replace(incoming("untrusted"), trust=TrustLevel.UNVERIFIED))
        assert inbox.add_delivered(incoming("outgoing"), sender_name="")
        for notice in (False, True):
            assert inbox.archive(
                incoming(str(notice)), sender_name="", conversation_name="", notice=notice
            )
        assert inbox.add(incoming("recalled"))
        inbox.mark_recalled(ConversationKey.from_perception(message), "recalled")
        await feedback.settle()
        assert store.pending_dialogue() == [pending]
        clock.advance(timedelta(seconds=delay))
        assert inbox.add(replace(incoming("answer"), source_timestamp=1))
        timeline.close()
        store.close()
        timeline.open()
        store.open()
        restarted = DialogueFeedback(store, timeline, clock, inbox=InboxStore(path, clock))
        await restarted.settle()
        result = store.get(pending.id)
        assert result is not None
        assert result.outcome is (Outcome.SUCCESS if delay <= 60 else Outcome.FAILURE)
    finally:
        store.close()
        timeline.close()


@pytest.mark.asyncio
async def test_legacy_qq_anchor_uses_arrival_time_without_watermark(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 12, 4, tzinfo=UTC))
    path = tmp_path / "isolated.db"
    timeline = TimelineDatabase(path, clock)
    store = FeedbackStore(path, FeedbackConfig(dialogue_feedback_window_seconds=60), clock)
    inbox = InboxStore(path, clock)
    timeline.open()
    store.open()
    try:
        route = MessageRoute("bot", "private", "friend", "earlier", "group")
        perception = Perception(
            "qq", "friend", "旧来信", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_CONTACT, route
        )
        assert inbox.add(perception)
        anchor = await timeline.async_append(
            "dialogue_feedback_delivered",
            "旧版反馈锚点",
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={
                "route": {
                    "channel": "qq",
                    "account_id": "bot",
                    "recipient_id": "friend",
                    "message_type": "private",
                    "temporary_group_id": "group",
                },
                "recipient": "friend",
                "visibility": VisibilityScope.USER_ONLY.value,
            },
        )
        store.record_expectation(SELF_TALK_CONTINUATION, 0.5, anchor.id)
        feedback = DialogueFeedback(store, timeline, clock, inbox=inbox)
        await feedback.settle()
        assert len(store.pending_dialogue()) == 1
        clock.advance(timedelta(seconds=60))
        await feedback.settle()
        result = store.find_by_source(SELF_TALK_CONTINUATION, anchor.id)
        assert result is not None and result.outcome is Outcome.FAILURE
    finally:
        store.close()
        timeline.close()
