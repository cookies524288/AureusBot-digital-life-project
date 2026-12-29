"""心跳的增量语言学习任务，材料只来自本次运行的新入站消息（D89）。

表达过滤改编自 MaiBot 1.3.15（GPL-3.0）的 _filter_expressions 和风格清洗；
沿用本项目的来源键及展示范围。
https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/learners/expression_learner.py#L639
"""

import asyncio
import json
import logging
import sqlite3
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from aureus.common import Clock
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.language_requests import (
    build_comparison,
    build_content_only,
    build_expression_quality,
    build_extraction,
    build_with_context,
)
from aureus.heartbeat.pending_learning_buffer import PendingLearningBuffer
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.memory import (
    MAX_DETAIL,
    ExpressionQualityDecision,
    ExpressionQualityReason,
    ExpressionQualityStatus,
    JargonInference,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
    expression_proposals,
)
from aureus.organs import OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord, VisibilityScope

logger = logging.getLogger(__name__)
TASK_NAME = "aureus-language-learning"
LEARNING_COOLDOWN = timedelta(seconds=30)
MIN_LEARNING_MESSAGES = 10
MAX_EXPRESSION_MESSAGES = 20
_MAX_PROPOSALS = {LanguageKind.EXPRESSION: 10, LanguageKind.JARGON: 30}
_MAX_SAMPLE_CHARS = 400
_MAX_RESPONSE_CHARS = 6000
OrganCall = Callable[[OrganRequest], Awaitable[OrganResponse]]
_QUALITY_REASONS = {
    (True, "matched"): (ExpressionQualityStatus.PASSED, ExpressionQualityReason.MATCHED),
    (False, "mismatch"): (ExpressionQualityStatus.REJECTED, ExpressionQualityReason.MISMATCH),
    (False, "too_specific"): (
        ExpressionQualityStatus.REJECTED,
        ExpressionQualityReason.TOO_SPECIFIC,
    ),
}


@dataclass(frozen=True)
class ExpressionQuality:
    """显式启用的质检及其独立器官；未绑定时只记录错误，不回退。"""

    organ: str | None
    clock: Clock

    async def assess(
        self, call: OrganCall, proposal: LanguageProposal
    ) -> ExpressionQualityDecision:
        """获取一条有界结构化建议，按注入时钟记录，不捕获任务取消。"""
        status, reason = await self._assess(call, proposal)
        return ExpressionQualityDecision(status, reason, self.clock.now().isoformat())

    async def _assess(
        self, call: OrganCall, proposal: LanguageProposal
    ) -> tuple[ExpressionQualityStatus, ExpressionQualityReason]:
        if not self.organ:
            return ExpressionQualityStatus.ERROR, ExpressionQualityReason.NO_ROUTE
        try:
            reply = await call(build_expression_quality(self.organ, proposal.detail, proposal.text))
        except CallRejectedError:
            return ExpressionQualityStatus.ERROR, ExpressionQualityReason.BLOCKED
        except ValueError:
            return ExpressionQualityStatus.ERROR, ExpressionQualityReason.NO_ROUTE
        except Exception as error:
            logger.warning("表达质检器官失败：%s", type(error).__name__)
            return ExpressionQualityStatus.ERROR, ExpressionQualityReason.FAILED
        result = _decode(reply.suggestion)
        if (
            isinstance(result, dict)
            and result.keys() == {"suitable", "reason"}
            and type(result.get("suitable")) is bool
            and isinstance(result.get("reason"), str)
        ):
            return _QUALITY_REASONS.get(
                (result["suitable"], result["reason"]),
                (ExpressionQualityStatus.ERROR, ExpressionQualityReason.INVALID),
            )
        return ExpressionQualityStatus.ERROR, ExpressionQualityReason.INVALID


@dataclass(frozen=True)
class QueuedLanguageSample:
    """一次入站的样本和仅供分批使用的可信路由；未知路由单独处理。"""

    sample: LanguageSample
    conversation: str | None


@dataclass
class TrimmedLearner:
    """一个来源的一类学习器：先收素材，再等待批次门槛与运行名额。"""

    kind: LanguageKind
    scope: str
    pending: PendingLearningBuffer[LanguageSample]
    next_at: datetime | None = None
    running: bool = False
    awaiting_meaning: bool = False

    async def batch(self, store: LanguageStore) -> list[LanguageSample]:
        """Check the full queue before applying either the threshold or expression limit."""
        pending, retired = await asyncio.to_thread(
            store.partition_learning_samples, self.scope, self.pending.snapshot(), self.kind
        )
        self.pending.retire(retired)
        return (
            pending[:MAX_EXPRESSION_MESSAGES] if self.kind == LanguageKind.EXPRESSION else pending
        )


def queue_language_sample(
    record: TimelineRecord, perception: Perception, inbox_message: InboxMessage | None
) -> QueuedLanguageSample:
    """以持久收件箱路由或可信本机用户分开组织学习证据。"""
    conversation = None
    if inbox_message is not None:
        conversation = inbox_message.conversation.language_scope_key()
    else:
        conversation = local_language_scope(perception)
    return QueuedLanguageSample(
        language_sample(record, perception.source_message_id, conversation), conversation
    )


def local_language_scope(perception: Perception) -> str | None:
    """识别不使用平台收件箱的可信本机私聊。"""
    if (
        perception.channel in ("web", "terminal")
        and perception.trust is TrustLevel.VERIFIED_USER
        and perception.route is None
    ):
        return json.dumps((perception.channel, perception.sender_id), separators=(",", ":"))
    return None


def trimmed_learning_sample(
    record: TimelineRecord, robot_sender: Callable[[str, str], bool] | None = None
) -> QueuedLanguageSample | None:
    """只把实际裁切的真实会话原件交给学习器。"""
    if record.event_type != EVENT_MESSAGE:
        return None
    metadata = record.metadata
    if (
        robot_sender
        and record.actor_id
        and isinstance(channel := metadata.get("channel"), str)
        and robot_sender(channel, record.actor_id)
    ):
        return None
    source = metadata.get("source_message_id")
    if metadata.get("channel") in ("web", "terminal") and record.actor_type is ActorType.USER:
        scope = json.dumps((metadata["channel"], record.actor_id), separators=(",", ":"))
    elif isinstance(source, str):
        scope = _record_language_scope(record)
    else:
        return None
    if scope is None:
        return None
    return QueuedLanguageSample(language_sample(record, source, scope), scope)


def allows_learning_scope(scope: str, allows: Callable[[ConversationKey], bool]) -> bool:
    """复核平台完整地址；认证的本机来源不使用平台路由权限。"""
    try:
        parts = json.loads(scope)
        if not isinstance(parts, list) or not all(isinstance(part, str) for part in parts):
            return False
        if len(parts) == 2:
            return parts[0] in ("web", "terminal") and bool(parts[1])
        if len(parts) != 5 or not all(parts[:4]) or parts[2] not in ("group", "private"):
            return False
        return allows(ConversationKey.from_scope_key(scope))
    except ValueError:
        return False


def learning_evidence_available(
    timeline: TimelineDatabase,
    inbox: InboxStore | None,
    scope: str,
    key: str,
    record_id: int,
    connection: sqlite3.Connection | None = None,
) -> bool:
    """复核本机认证身份或平台入站原件，并核对稳定来源键。"""
    try:
        if not allows_learning_scope(scope, lambda route: route.language_scope_key() == scope):
            return False
        if key.startswith("inbox:"):
            if key != f"inbox:{record_id}" or inbox is None or len(json.loads(scope)) != 5:
                return False
            original = inbox.get_learning_original(
                ConversationKey.from_scope_key(scope), record_id, connection
            )
            return original is not None and bool(authored_text(original.perception))
        record = timeline.get(record_id, connection=connection)
        if record is None or record.event_type != EVENT_MESSAGE:
            return False
        parts = json.loads(scope)
        if len(parts) == 2:
            sample = language_sample(record, record.metadata.get("source_message_id"), scope)
            return (
                parts == [record.metadata.get("channel"), record.actor_id]
                and record.actor_type is ActorType.USER
                and record.metadata.get("trust") == TrustLevel.VERIFIED_USER
                and record.visibility is VisibilityScope.USER_ONLY
                and key in (sample.source_key, sample.previous_source_key)
            )
        identifier = record.metadata.get("inbox_message_id")
        if inbox is None or type(identifier) is not int:
            return False
        route = ConversationKey.from_scope_key(scope)
        message = inbox.get_learning_original(route, identifier, connection)
        if message is None:
            return False
        perception = message.perception
        if (
            record.actor_type not in (ActorType.USER, ActorType.PERSON)
            or perception.sender_id != record.actor_id
            or not authored_text(perception)
            or perception.content != record.content
            or perception.visibility != record.visibility
            or record.metadata.get("channel") != route.platform
            or record.metadata.get("account_id") != route.account_id
            or record.metadata.get("message_type") != route.kind
            or record.metadata.get("recipient_id") != route.recipient_id
            or record.metadata.get("temporary_group_id") != route.temporary_group_id
            or record.metadata.get("trust") != perception.trust
            or record.metadata.get("source_message_id") != perception.source_message_id
            or perception.route is None
            or perception.route.message_id != record.metadata.get("message_id")
        ):
            return False
        sample = language_sample(record, perception.source_message_id, scope)
        return key in (sample.source_key, sample.previous_source_key)
    except (ValueError, TypeError, RecursionError):
        return False


def observed_original_current(
    timeline: TimelineDatabase,
    key: str,
    record_id: int,
    connection: sqlite3.Connection,
) -> bool:
    """Resolve legacy observed evidence within its original ID namespace (D415)."""
    record = None
    if key.startswith("inbox:"):
        if key != f"inbox:{record_id}":
            return False
        identifier = record_id
    else:
        record = timeline.get(record_id, connection=connection)
        if (
            record is None
            or record.event_type != EVENT_MESSAGE
            or record.actor_type
            not in (
                ActorType.USER,
                ActorType.PERSON,
            )
        ):
            return False
        if key.startswith("["):
            sample = language_sample(
                record, record.metadata.get("source_message_id"), _record_language_scope(record)
            )
            if key not in (sample.source_key, sample.previous_source_key):
                return False
        elif key not in (f"timeline:{record_id}", f"t:{record_id}"):
            return False
        identifier = record.metadata.get("inbox_message_id")
        if identifier is None:
            return True
    if type(identifier) is not int:
        return False
    original = InboxStore.read_original(connection, identifier)
    if (
        original is None
        or original.direction != "incoming"
        or not authored_text(original.perception)
    ):
        return False
    if record is None:
        return True
    return (
        record.actor_id == original.perception.sender_id
        and record.content == original.perception.content
        and record.visibility == original.perception.visibility
        and record.metadata.get("channel") == original.conversation.platform
        and record.metadata.get("message_type") == original.conversation.kind
        and record.metadata.get("account_id") == original.conversation.account_id
        and record.metadata.get("recipient_id") == original.conversation.recipient_id
        and record.metadata.get("temporary_group_id") == original.conversation.temporary_group_id
        and original.perception.route is not None
        and record.metadata.get("message_id") == original.perception.route.message_id
    )


def learning_evidence_current(
    scope: str,
    key: str,
    record_id: int,
    connection: sqlite3.Connection,
    *,
    robot_sender: Callable[[str, str, sqlite3.Connection], bool] | None = None,
) -> bool:
    """全局语料只核对原件的存续状态，不读取原话或重新应用来源路由权限。"""
    if not allows_learning_scope(scope, lambda _route: True):
        return False
    if key.startswith("inbox:"):
        return (
            key == f"inbox:{record_id}"
            and len(json.loads(scope)) == 5
            and InboxStore.has_learning_original(
                ConversationKey.from_scope_key(scope), record_id, connection, robot_sender
            )
        )
    exists, inbox_id = TimelineDatabase.learning_record_reference(record_id, connection)
    if not exists:
        return False
    if len(json.loads(scope)) == 2:
        return inbox_id is None
    return inbox_id is not None and InboxStore.has_learning_original(
        ConversationKey.from_scope_key(scope), inbox_id, connection, robot_sender
    )


def select_language_batch(
    pending: Sequence[QueuedLanguageSample], limit: int
) -> list[QueuedLanguageSample]:
    """以最早可学的入站为准选同会话样本；完成前不从缓冲移除。"""
    scope = pending[0].conversation
    return (
        [item for item in pending if item.conversation == scope][:limit]
        if scope is not None
        else [pending[0]]
    )


def speaker_key(record: TimelineRecord) -> str:
    """优先按已识别人物跨通道关联，未知时按通道和发言账号关联。"""
    person_id = record.metadata.get("person_id")
    if type(person_id) is int:
        return f"person:{person_id}"
    return json.dumps((record.metadata.get("channel"), record.actor_id), ensure_ascii=False)


def language_sample(
    record: TimelineRecord, source_message_id: str | None, conversation: str | None = None
) -> LanguageSample:
    """保存可回查的首次入站记录；通道重投时沿用稳定来源键。"""
    if record_source_kind(record) == "inbox":
        previous = (
            json.dumps(
                (conversation, record.metadata.get("channel"), record.actor_id, source_message_id),
                ensure_ascii=False,
            )
            if source_message_id
            else None
        )
        return LanguageSample(
            f"inbox:{record.id}",
            record.id,
            speaker_key(record),
            record.content,
            previous,
            conversation,
        )
    if not source_message_id:
        return LanguageSample(
            f"timeline:{record.id}", record.id, speaker_key(record), record.content
        )
    parts = (record.metadata.get("channel"), record.actor_id, source_message_id)
    key = json.dumps((conversation, *parts), ensure_ascii=False)
    previous = json.dumps(parts, ensure_ascii=False)
    return LanguageSample(
        key, record.id, speaker_key(record), record.content, previous, conversation
    )


def previous_language_scope(
    timeline: TimelineDatabase, record_id: int, previous_key: str
) -> str | None:
    """从旧观察的不可变时间线原件核对平台地址，不用当前重投地址猜。"""
    record = timeline.get(record_id)
    if record is None or previous_key not in (
        language_sample(record, record.metadata.get("source_message_id")).previous_source_key,
        language_sample(
            record, record.metadata.get("source_message_id"), _record_language_scope(record)
        ).source_key,
    ):
        return None
    return _record_language_scope(record)


def _record_language_scope(record: TimelineRecord) -> str | None:
    if record.event_type != EVENT_MESSAGE:
        return None
    if record.actor_type not in (ActorType.USER, ActorType.PERSON):
        return None
    metadata = record.metadata
    source_message = metadata.get("source_message_id")
    if not isinstance(source_message, str) or not source_message:
        return None
    channel, trust = metadata.get("channel"), metadata.get("trust")
    if channel in ("web", "terminal") and trust == TrustLevel.VERIFIED_USER:
        return json.dumps((channel, record.actor_id), separators=(",", ":"))
    if channel != "qq" or type(metadata.get("inbox_message_id")) is not int:
        return None
    account, kind, recipient, temporary_group = (
        metadata.get("account_id"),
        metadata.get("message_type"),
        metadata.get("recipient_id"),
        metadata.get("temporary_group_id"),
    )
    if (
        not isinstance(account, str)
        or not account
        or not isinstance(recipient, str)
        or not recipient
        or kind not in ("group", "private")
        or (temporary_group is not None and not isinstance(temporary_group, str))
    ):
        return None
    return ConversationKey(channel, account, kind, recipient, temporary_group).language_scope_key()


def _decode(text: str) -> Any:
    if len(text) > _MAX_RESPONSE_CHARS:
        return None
    text = text.strip()
    if text.startswith(("```json\n", "```\n")) and text.endswith("```"):
        text = text.split("\n", 1)[1][:-3]
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _parse_proposals(
    proposals: list[object],
    kind: LanguageKind,
    records: dict[str, LanguageSample],
    banned_names: set[str],
) -> list[LanguageProposal]:
    parsed: list[LanguageProposal] = []
    for proposal in proposals[: _MAX_PROPOSALS[kind]]:
        if not isinstance(proposal, dict):
            continue
        number = proposal.get("id")
        if type(number) is int:
            number = str(number)
        if not isinstance(number, str) or number not in records:
            continue
        sample = records[number]
        if kind == LanguageKind.EXPRESSION:
            phrase, detail = proposal.get("style"), proposal.get("situation")
            if not isinstance(phrase, str) or "SELF" in sample.content:
                continue
            phrase = phrase.strip()
            prefix = "使用：" if phrase.startswith("使用：") else "使用"
            phrase = phrase.removeprefix(prefix).strip()
            if not phrase or phrase.casefold() in banned_names:
                continue
        else:
            phrase, detail = proposal.get("content"), ""
        if isinstance(phrase, str) and isinstance(detail, str):
            parsed.append(LanguageProposal(kind, phrase, detail, (int(number),)))
    return parsed


async def learn_language(
    store: LanguageStore,
    organ: str,
    call: OrganCall,
    samples: Sequence[LanguageSample],
    *,
    conversation_key: str | None = None,
    bot_names: Sequence[str] = (),
    expression_quality: ExpressionQuality | None = None,
    kinds: Sequence[LanguageKind] = tuple(LanguageKind),
    minimum: int | None = None,
    learner: TrimmedLearner | None = None,
) -> bool:
    """独立抽取表达和候选黑话，并只对同会话的有效来源推断。"""
    try:
        if conversation_key is not None and not store.learning_source_allowed(conversation_key):
            return False
        if conversation_key is not None and minimum is not None:
            samples, _ = await asyncio.to_thread(
                store.partition_learning_samples,
                conversation_key,
                samples,
                kinds[0] if len(kinds) == 1 else None,
            )
            if len(samples) < minimum:
                return False
        if not await store.observe_learning_samples(samples, conversation_key):
            return False
        if conversation_key is None:
            return True

        async def call_if_allowed(request: OrganRequest) -> OrganResponse:
            if not store.learning_source_allowed(conversation_key):
                raise CallRejectedError(request.organ_id, "语言学习来源已撤权")
            return await call(request)

        banned_names = {name.strip().casefold() for name in bot_names if name.strip()}
        successful = True
        for kind in kinds:
            attempts, extracted = await _extract(
                store,
                organ,
                call_if_allowed,
                samples,
                conversation_key,
                kind,
                banned_names,
                expression_quality if kind == LanguageKind.EXPRESSION else None,
                minimum,
            )
            successful = successful and extracted
            if learner is not None and attempts:
                learner.awaiting_meaning = True
            for attempt in attempts:
                successful = (await _infer(store, organ, call_if_allowed, attempt)) and successful
            if learner is not None and successful:
                learner.awaiting_meaning = False
        if successful:
            await asyncio.to_thread(store.merge_frequency_terms, conversation_key, samples)
        return successful
    except sqlite3.Error:
        logger.exception("语言学习存储失败")
        return False


async def _extract(
    store: LanguageStore,
    organ: str,
    call: OrganCall,
    samples: Sequence[LanguageSample],
    scope: str,
    kind: LanguageKind,
    banned_names: set[str],
    expression_quality: ExpressionQuality | None,
    minimum: int | None,
) -> tuple[list[JargonInference], bool]:
    fresh = await asyncio.to_thread(store.pending_extraction, kind, samples)
    if not store.learning_source_allowed(scope):
        return [], False
    if not fresh:
        return [], True
    fresh, _ = await asyncio.to_thread(store.partition_learning_samples, scope, fresh, kind)
    if not fresh or (minimum is not None and len(fresh) < minimum):
        return [], False
    # Inbox IDs and timeline IDs overlap. Only prompt positions identify rows in this batch.
    evidence = dict(enumerate(fresh, start=1))
    presented = {label: sample.content[:_MAX_SAMPLE_CHARS] for label, sample in evidence.items()}
    result, succeeded = await _ask(call, build_extraction(organ, kind, tuple(presented.values())))
    if not succeeded:
        return [], False
    if not isinstance(result, list):
        return [], False
    records = {str(label): sample for label, sample in evidence.items()}
    proposals = _parse_proposals(result, kind, records, banned_names)
    quality = None
    if expression_quality is not None:
        quality = {}
        for candidate in expression_proposals(proposals, presented):
            sample = evidence[candidate.record_ids[0]]
            if await asyncio.to_thread(store.available_learning_samples, scope, [sample]):
                quality[candidate] = await expression_quality.assess(call, candidate)
    return await store.observe_learning_extraction(
        kind,
        scope,
        evidence,
        presented,
        proposals,
        quality=quality,
    )


async def _ask(call: OrganCall, request: OrganRequest) -> tuple[Any, bool]:
    try:
        result = _decode((await call(request)).suggestion)
        return result, result is not None
    except (CallRejectedError, OrganCallError):
        logger.info("语言学习器官本次没有返回提议：%s", request.context["task"])
        return None, False


def _meaning(result: object) -> str | None:
    if not isinstance(result, dict):
        return None
    value = result.get("meaning")
    if not isinstance(value, str) or len(value.strip()) > MAX_DETAIL:
        return None
    return value.strip()


async def _infer(
    store: LanguageStore, organ: str, call: OrganCall, attempt: JargonInference
) -> bool:
    if not await asyncio.to_thread(store.jargon_inference_current, attempt):
        return False
    contextual, succeeded = await _ask(
        call, build_with_context(organ, attempt.text, attempt.evidence, attempt.previous_meaning)
    )
    if not succeeded:
        return False
    if not isinstance(contextual, dict) or type(contextual.get("no_info")) is not bool:
        return False
    meaning = _meaning(contextual)
    if contextual["no_info"] or meaning == "":
        await asyncio.to_thread(store.record_jargon_inference, attempt, "insufficient")
        return True
    if meaning is None or not await asyncio.to_thread(store.jargon_inference_current, attempt):
        return False
    standalone_result, succeeded = await _ask(call, build_content_only(organ, attempt.text))
    if not succeeded:
        return False
    standalone = _meaning(standalone_result)
    if standalone is None or not await asyncio.to_thread(store.jargon_inference_current, attempt):
        return False
    comparison, succeeded = await _ask(call, build_comparison(organ, meaning, standalone))
    if not succeeded:
        return False
    if not isinstance(comparison, dict) or type(comparison.get("is_similar")) is not bool:
        return False
    if comparison["is_similar"]:
        await asyncio.to_thread(store.record_jargon_inference, attempt, "similar")
    else:
        await asyncio.to_thread(store.record_jargon_inference, attempt, "accepted", meaning)
    return True
