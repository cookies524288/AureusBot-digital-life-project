"""Bind the actual space operation and its safe tool activity in one writer commit."""

import asyncio
from datetime import datetime
from sqlite3 import Connection

from aureus.attention.action_memory import ActionReceipt, OutcomeState, admit_action
from aureus.attention.focus_memory import FocusMemory
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat import qzone_threads
from aureus.heartbeat.events import EVENT_QZONE_ACTION
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord
from aureus.timeline.database import PrivateEvent
from aureus.timeline.focus_memory import TOOL_PROJECTION

_VERBS = {
    "like": "点赞",
    "unlike": "取消点赞",
    "comment": "评论",
    "delete": "删除说说",
    "post": "发布说说",
}
_STATES: dict[str, tuple[OutcomeState, str]] = {
    "success": ("confirmed", "平台已确认"),
    "failed": ("unconfirmed", "平台未确认"),
    "rejected": ("blocked", "未获准"),
}


async def record_space_action(
    timeline: TimelineDatabase,
    memory: FocusMemory | None,
    account: str,
    action: str,
    target: str,
    status: str,
    detail: str,
    now: datetime,
    day: str,
    *,
    source_id: int | None = None,
    message_id: str | None = None,
    image_ids: tuple[str, ...] = (),
) -> None:
    """Settle a single response without consulting the potentially changed active account."""
    state, label = _STATES[status]
    verb = "定向回复" if action == "comment" and message_id else _VERBS[action]
    admit = admit_action(memory, "QQ空间")

    def change(connection: Connection) -> tuple[None, list[PrivateEvent]]:
        connection.execute(
            "INSERT INTO qzone_action_ledger("
            "action_kind,target_id,budget_day,outcome,detail,recorded_at) "
            "VALUES (?,?,?,?,?,?)",
            (action, target, day, status, detail, now.isoformat()),
        )
        origin = None
        if status != "rejected" and action in ("like", "unlike", "comment"):
            origin = qzone_threads.observation_id(connection, account, target, message_id)
        if status == "success" and action in ("like", "unlike"):
            connection.execute(
                "UPDATE qzone_feeds SET liked_by_me=? WHERE feed_id=?",
                (action == "like", target),
            )
        if status == "success" and action == "comment":
            connection.execute(
                "UPDATE qzone_messages SET answered=1 "
                "WHERE account_id=? AND feed_id=? AND message_id=?",
                (account, target, message_id or ""),
            )
            if message_id is None:
                connection.execute(
                    "UPDATE qzone_feeds SET commented_by_me=1 WHERE feed_id=?", (target,)
                )
        receipt = ActionReceipt(
            action,
            state,
            f"QQ空间{verb}（{label}）",
            target if status != "rejected" else "",
            account,
            origin,
        )
        data = {
            "channel": "qzone",
            "account_id": account,
            "action": action,
            "target_id": target,
            "outcome": status,
            **({"message_id": message_id} if message_id else {}),
            **({"image_asset_ids": image_ids} if image_ids else {}),
            **({"source_id": source_id} if action in ("comment", "post", "delete") else {}),
            **receipt.metadata(memory),
        }
        return None, [PrivateEvent(EVENT_QZONE_ACTION, detail, ActorType.ME, data)]

    def on_insert(connection: Connection, records: list[TimelineRecord]) -> None:
        if admit is not None:
            admit(connection, records)
        if memory is not None:
            [record] = records
            memory.store.add_activity_in_transaction(
                connection,
                TOOL_PROJECTION,
                f"尝试在QQ空间{verb}",
                scope_label="QQ空间",
                now=record.timestamp,
                receipt_id=record.id,
            )

    try:
        await wait_for_cleanup(
            asyncio.create_task(timeline.audited_change(change, after_insert=on_insert))
        )
        if memory and action == "delete" and status == "success":
            memory.invalidate_observations()
    except Exception as error:
        if status == "success":
            error.add_note(f"QQ空间{verb}已获平台确认，本地结果写入失败，请勿重发。")
        raise
