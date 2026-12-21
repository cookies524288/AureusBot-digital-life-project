"""D478 · Only the first confirmed text can consume an adopted lobby motive."""

from datetime import timedelta
from pathlib import Path
from typing import cast

import pytest

from aureus.agenda.findings import FindingStore
from aureus.agenda.open_loops import OpenLoopDraft, OpenLoopStore
from aureus.common import HeartbeatConfig, InitiativeConfig
from aureus.feedback import PROACTIVE_CONTACT, FeedbackStore
from aureus.feedback.store import PROACTIVE_THREAD_FOLLOWUP, STICKER_FOLLOWUP
from aureus.heartbeat import OutgoingMessage, TrustLevel, navigation_enter
from aureus.heartbeat.conversation_round import _ThoughtOutcome
from aureus.heartbeat.dialogue_feedback import DialogueFeedback
from aureus.heartbeat.events import (
    EVENT_INITIATIVE_CONSIDERED,
    EVENT_NIGHTLY_REFLECTION,
    EVENT_PROACTIVE_SHARED,
)
from aureus.heartbeat.heartbeat_idle_tasks import _reflection_to_share
from aureus.heartbeat.lobby_motives import LobbyMotive, eligible_motive
from aureus.heartbeat.open_loop_runtime import OpenLoopRuntime
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.organs import OrganResponse
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord, VisibilityScope
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_proactive_entry_identity import (
    OWNER_KEY,
    ProactiveOrgans,
    _append_inbox,
    _enter_entry,
    _make_env,
    _reply_and_stop,
)

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    "case",
    [
        "accepted",
        "rejected",
        "partial",
        "second_only",
        "emoji",
        "emoji_first",
        "emoji_only_success",
        "reflection",
        "topic",
        "closed_after_adoption",
        "revoked_before_adoption",
        "cancelled_after_sticker",
        "ordinary_contact",
    ],
)
async def test_lobby_motive_first_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    organs = ProactiveOrgans(on_plan=_reply_and_stop(), reply_text="分享第一段///分享第二段")
    env = _make_env(
        tmp_path,
        organs=organs,
        config=HeartbeatConfig(
            unified_lobby_wakeup_enabled=True,
            lobby_idle_wakeup_minutes=15,
            typing_delay_enabled=False,
            split_reply_enabled=True,
            stop_segments_on_failure=case != "second_only",
            message_debounce_mode="off",
            associative_thoughts_enabled=False,
            impulse_arbiter_enabled=False,
        ),
        initiative=InitiativeConfig(
            enabled=True, share_findings_independently=True, share_reflection_independently=True
        ),
    )
    heart = env.heartbeat
    findings = FindingStore(env.db_path, env.clock)
    feedback = FeedbackStore(env.db_path, clock=env.clock)
    findings.open()
    feedback.open()
    try:
        heart._navigation.register_qq(OWNER_KEY.account_id, _no_names, _no_names)
        row = _append_inbox(
            env,
            OWNER_KEY,
            "旧来信",
            message_id="source",
            timestamp=env.clock.now() - timedelta(hours=2),
            trust=TrustLevel.VERIFIED_USER,
            visibility=VisibilityScope.USER_ONLY,
        )
        env.inbox.mark_read([row.id])
        heart._last_user_contact = row.perception
        heart._exploration.findings = heart._findings = findings
        heart._initiative._feedback = feedback
        heart._dialogue_feedback = DialogueFeedback(
            feedback, env.timeline, env.clock, inbox=env.inbox
        )
        loops = OpenLoopStore(env.db_path, env.clock)
        heart._open_loop_runtime = OpenLoopRuntime(loops)
        await heart.beat()
        assert not env.sent and not organs.requests
        finding = findings.add(1, "独立观测结果", "天文资料", "https://example.org/sky")
        unrelated = findings.add(1, "无关收获", "观察随笔", "https://example.org/other")
        todo = loops.add(
            OpenLoopDraft("分享观测结果", "share", "exploration", detail=f"finding:{finding.id}")
        )
        assert todo
        reflection = env.timeline.append(
            EVENT_NIGHTLY_REFLECTION,
            "昨夜反思",
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"day": env.clock.now().date().isoformat()},
        )
        thread_id = await env.social.add_thread(
            env.owner_id, "继续观测", "synth:topic", OWNER_KEY.language_scope_key(), ttl_days=1
        )
        threads = env.social.open_threads(env.owner_id)
        assert len(threads) == 1
        assert await _reflection_to_share(heart, env.clock.now()) == reflection

        motive = await eligible_motive(heart, row.perception, env.owner_id)
        assert motive is not None
        assert motive == LobbyMotive(OWNER_KEY, finding.id, reflection.id, threads)
        sticker = case.startswith("emoji") or case == "cancelled_after_sticker"
        if sticker:

            async def think(*_args: object) -> _ThoughtOutcome:
                if case == "emoji":
                    return _ThoughtOutcome(emoji=EmojiReplyPart("synthetic"))
                return _ThoughtOutcome(
                    response=OrganResponse("replyer", "合成文本"),
                    reply_segments=("合成文本",),
                    emoji=EmojiReplyPart("synthetic", before_text=True),
                )

            monkeypatch.setattr(heart._conversation, "_think", think)
        await navigation_enter.enter(heart._navigation, _enter_entry(OWNER_KEY))
        thought = heart._thought
        assert thought and thought.round_trace
        trace = thought.round_trace
        adopted = None
        if case in ("topic", "closed_after_adoption"):
            adopted = LobbyMotive(OWNER_KEY, followup_threads=motive.followup_threads)
        elif case == "reflection":
            adopted = LobbyMotive(OWNER_KEY, reflection_id=motive.reflection_id)
        elif case != "ordinary_contact":
            adopted = LobbyMotive(OWNER_KEY, finding_id=motive.finding_id)
        record = heart._initiative.record_message

        async def record_adopted(
            content: str, visibility: VisibilityScope, metadata: dict[str, object]
        ) -> TimelineRecord:
            # Inject the single selected source at adoption, independently of Planner parsing.
            trace.lobby_motive = adopted
            return await record(content, visibility, metadata)

        monkeypatch.setattr(heart._initiative, "record_message", record_adopted)
        await heart.wait_for_thought()
        if case == "revoked_before_adoption":
            heart.set_inbox_route_filter(lambda _: False)
        await heart.beat()
        if case == "revoked_before_adoption":
            assert not env.sent and not feedback.pending_dialogue()
            assert not env.timeline.query(TimelineQuery(event_type=EVENT_PROACTIVE_SHARED))
            assert heart._initiative.state.contacts_today == 0
            assert findings.get(finding.id) == finding
            assert await _reflection_to_share(heart, env.clock.now()) == reflection
            return
        if case == "closed_after_adoption":
            assert await env.social.close_thread(env.owner_id, thread_id, fulfilled=False)
        sent = cast(list[OutgoingMessage], env.sent)
        first = sent[0]
        assert first.confirm_delivery and first.report_delivery_failure
        shares = TimelineQuery(event_type=EVENT_PROACTIVE_SHARED)
        assert not env.timeline.query(shares) and not feedback.pending_dialogue()
        assert heart._initiative.state.contacts_today == 0
        assert findings.get(finding.id) == finding
        env.clock.advance(timedelta(seconds=5))
        first_at = env.clock.now()
        if case in ("rejected", "second_only"):
            first.report_delivery_failure("合成失败")
        else:
            first.confirm_delivery()
            first.confirm_delivery()
        env.clock.advance(timedelta(seconds=2))
        await heart.flush_channel_records()
        if case == "cancelled_after_sticker":
            # The channel holds the first text already, and must recheck it on handoff.
            pending_text = sent[1]
            assert pending_text.can_deliver and pending_text.can_deliver()
            heart._reply_outbox.clear_conversation(row.perception)
            assert not pending_text.can_deliver()
        first_shared = case in ("accepted", "partial", "reflection")
        assert len(env.timeline.query(shares)) == int(first_shared)
        env.clock.advance(timedelta(seconds=5))
        await heart.beat()
        assert len(sent) == (1 if case in ("rejected", "emoji") else 2)
        if len(sent) == 2:
            second = sent[1]
            assert second.confirm_delivery and second.report_delivery_failure
            if case in ("partial", "emoji_only_success", "cancelled_after_sticker"):
                second.report_delivery_failure("合成失败")
            else:
                second.confirm_delivery()
                second.confirm_delivery()
            await heart.flush_channel_records()
        contact = case != "rejected"
        text_confirmed = case not in (
            "rejected",
            "emoji",
            "emoji_only_success",
            "cancelled_after_sticker",
        )
        finding_shared = case in ("accepted", "partial", "second_only", "emoji_first")
        reflection_shared = case == "reflection"
        shared = finding_shared or reflection_shared
        assert heart._initiative.state.contacts_today == int(contact)
        [considered] = env.timeline.query(TimelineQuery(event_type=EVENT_INITIATIVE_CONSIDERED))
        assert considered.metadata["sent"] is contact
        assert first.timeline_id is not None
        assert (
            feedback.find_by_source(PROACTIVE_CONTACT, first.timeline_id) is not None
        ) is contact
        assert findings.get(unrelated.id) == unrelated
        assert await _reflection_to_share(heart, env.clock.now()) == (
            None if reflection_shared else reflection
        )
        assert len(env.timeline.query(shares)) == int(shared)
        pending = [item.category for item in feedback.pending_dialogue()]
        assert pending.count(PROACTIVE_THREAD_FOLLOWUP) == int(
            case in ("topic", "closed_after_adoption")
        )
        assert pending.count(STICKER_FOLLOWUP) == int(sticker)
        assert env.social.interaction(env.owner_id).unanswered_outbound_streak == int(
            text_confirmed
        )
        if case == "closed_after_adoption":
            assert not env.social.open_threads(env.owner_id)
        else:
            assert env.social.open_threads(env.owner_id) == threads
        assert any(item.id == todo.id for item in loops.list_active()) is not finding_shared
        if shared:
            [share] = env.timeline.query(shares)
            assert share.visibility is VisibilityScope.PRIVATE
            assert share.metadata == {
                "message_id": first.timeline_id,
                "finding_id": finding.id if finding_shared else None,
                "reflection_id": reflection.id if reflection_shared else None,
            }
        if finding_shared:
            stored = findings.get(finding.id)
            assert stored and stored.shared_record_id == first.timeline_id
            assert stored.shared_at == (first_at if first_shared else env.clock.now())
        else:
            assert findings.get(finding.id) == finding
    finally:
        await heart.shut_down()
        feedback.close()
        findings.close()
        env.close_sync()
