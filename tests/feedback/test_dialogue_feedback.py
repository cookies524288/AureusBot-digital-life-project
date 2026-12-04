"""三个对话反馈类别只按真实、同会话的参与者互动结算。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common import FeedbackConfig, ManualClock
from aureus.feedback import FeedbackStore, Outcome
from aureus.feedback.store import DIALOGUE_CATEGORIES
from aureus.heartbeat.dialogue_feedback import DialogueFeedback
from aureus.heartbeat.perception import TrustLevel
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
