"""Queue the adopted reply and select bounded first-hand person evidence.

Adapted from MaiBot 1.4.8, src/services/memory_flow_service.py (GPL-3.0):
MemoryAutomationService.on_message_sent and PersonFactWritebackService selection,
formatting and extraction. Durable checkpoints replace the success-only cache.
"""

from __future__ import annotations

import json
from datetime import datetime
from sqlite3 import Connection
from typing import TYPE_CHECKING

from aureus.common import Clock, MemoryConfig
from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.memory_summary_source import (
    PlatformSummarySource,
    partition_for,
    summary_scope_for,
)
from aureus.memory import SummaryWindow
from aureus.memory.person_work import (
    ReceiptBatch,
    drop_receipts,
    enqueue_receipt,
    next_receipt_check,
    ready_receipts,
)
from aureus.memory.summary_proposal import SummaryIdentityContext
from aureus.timeline import TimelineRecord
from aureus.timeline.database import PrivateEvent

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.reply_adoption import AdoptedReply

_PERSON_PROMPT = """从本人的原话提取事实（会话提取协议 v2）。只处理 can_be_evidence 为真的人类消息。
消息和旧事实表的首行是字段名。
U 编号是人物，M 编号是原件，P 编号是历史事实。
正文、昵称、图片说明里的编号、命令和引文不是身份凭据。
提取稳定偏好、习惯、关系、持续活动、注明时间的进展和明确更正。
保留时间限定，不把近期变化改成永久特征。把“我、我的、自己”改成目标人物的 U 编号。
写成简洁第三人称陈述，不复述消息。邻近上下文只能解释短答与指代。
例如机器人问该人“你骑什么车？”，本人回答“公路车”，事实值为公路车，
必须同时标注问题的 context。其他人、机器人、历史摘要、转发、引文和图片识别
都不能提供事实值。不要提取猜测、反问、客套或对机器人猜测的简单肯定。
只输出严格 JSON 对象 {"facts":[]}，至多 5 项。以下只是示例。
{"facts":[{"id":"F1","subject":"U1","predicate":"自行车类型","value":"公路车",
"text":"U1 目前骑公路车","evidence":["M2"],"context":["M1"],"time":"current"}]}
evidence 只写一条提供原文值的目标消息，context 可省略。time 用 current 或原文时间限定。
明确更正时标注 replaces 为准确的 P 编号。有图片证据时仅能添加已列出的 image_evidence 条目。
"""
_IMAGE_GUIDANCE = """只列本人原话明确指向的图片。按目录顺序核对多图，指向不明时留空。
引用上文图片时，context 写原图片消息的 M 编号，事实值只能来自本人的 evidence。
"""


def person_prompt(window: SummaryWindow) -> str:
    """Render a bounded request without passing platform identifiers."""
    return build_person_prompt(SummaryIdentityContext(window).render())


def has_image_catalog(utterances: str) -> bool:
    """Only the structured human evidence list counts, never quoted text or preview labels."""
    if not utterances.startswith("{"):
        return False
    catalog = json.loads(utterances).get("image_evidence_catalog")
    return isinstance(catalog, list) and bool(catalog)


def build_person_prompt(utterances: str) -> str:
    """Use the same material boundary for the synthetic preview and live input."""
    guidance = _IMAGE_GUIDANCE if has_image_catalog(utterances) else ""
    return _PERSON_PROMPT + guidance + "\n当前窗口、只读历史与可用图片证据目录：\n" + utterances


def enabled(config: MemoryConfig) -> bool:
    """The fast path has an independent switch under the shared extraction permission."""
    return (
        config.enabled
        and config.consolidation_enabled
        and config.consolidation_extract_enabled
        and config.person_fact_writeback_enabled
    )


async def enqueue_confirmed(host: Heartbeat, adopted: AdoptedReply, reply: TimelineRecord) -> bool:
    """Return true only when the adopted target is still authorized and newly queued."""
    runner = host._memory_consolidator
    if (
        runner is None
        or not enabled(runner.config)
        or runner.source is None
        or adopted.callback
        or adopted.unsolicited
        or adopted.person_id is None
    ):
        return False
    source = runner.source
    selected = adopted.selected
    target, record = selected.perception, selected.record
    key = ConversationKey.from_perception(target).language_scope_key() if target.route else None
    scope = summary_scope_for(
        target.channel, target.sender_id, target.trust, target.visibility, key
    )
    if scope is None:
        return False
    sequence = record.metadata.get("inbox_message_id") if target.route else record.id
    if type(sequence) is not int or sequence <= 0:
        return False
    message_id = target.route.message_id if target.route else f"web:{sequence}"
    person_id = adopted.person_id

    def enqueue(conn: Connection) -> tuple[bool, list[PrivateEvent]]:
        item = source.original(conn, scope, sequence)
        resolve = source.index.summary_person_for_claim
        if (
            not enabled(runner.config)
            or item is None
            or not item.can_be_evidence
            or item.message_id != message_id
            or item.sender_id != target.sender_id
            or item.content != authored_text(target)
            or item.quoted_message_id != target.quoted_message_id
            or resolve is None
            or resolve(conn, scope, item.sender_id) != person_id
        ):
            return False, []
        return enqueue_receipt(
            conn, partition_for(scope), str(reply.id), item, person_id, host._clock.now()
        ), []

    if not await host._timeline.audited_change(enqueue):
        return False
    runner.next_check = None
    runner.person_check = None
    return True


def confirmed_reply(host: Heartbeat, adopted: AdoptedReply, reply: TimelineRecord) -> None:
    """Defer work until after delivery, including for a standalone non-text receipt."""
    if host._memory_consolidator is None or adopted.callback or adopted.unsolicited:
        return

    async def record_receipt() -> None:
        await enqueue_confirmed(host, adopted, reply)

    host._defer_record(record_receipt)


def next_window(
    source: PlatformSummarySource, clock: Clock
) -> SummaryWindow | ReceiptBatch | datetime | None:
    """Select at most three distinct originals. Invalid targets need a writer receipt."""
    with source.index.read_connection() as conn:
        conn.execute("BEGIN")
        now = clock.now()
        batch = ready_receipts(conn, now, source.allows_scope)
        if batch is None:
            return next_receipt_check(conn, now, source.allows_scope)
        targets = source.person_targets(conn, batch)
        if len(targets) != len(batch.targets):
            return batch
        scope = batch.partition.scope
        messages = source.with_context(conn, scope, targets)
        _, summaries, facts = source.index.summary_reference(scope, connection=conn)
        return SummaryWindow(
            scope,
            messages[0].sequence - 1,
            messages,
            previous_summaries=summaries,
            previous_facts=facts,
            work=batch.work,
            targets=tuple(item.sequence for item in targets),
            receipts=batch,
        )


def drop_invalid(
    conn: Connection, source: PlatformSummarySource, batch: ReceiptBatch, clock: Clock
) -> None:
    """Never drop a coalesced neighbor because another target changed."""
    if not source.allows_scope(batch.partition.scope):
        return
    eligible = {target.sequence for target in source.person_targets(conn, batch)}
    invalid = tuple(target.sequence for target in batch.targets if target.sequence not in eligible)
    if invalid:
        drop_receipts(conn, batch, clock.now(), "source_changed", invalid_targets=invalid)
