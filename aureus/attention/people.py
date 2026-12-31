"""人物的特别关心和机器人标记，共用一个变更锁与私有审计（D236）。"""

import asyncio
import sqlite3
from collections.abc import Callable

from aureus.common.async_cleanup import wait_for_cleanup
from aureus.people.directory import PeopleDirectory
from aureus.people.robot_marks import MarkSource
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery
from aureus.timeline.database import PrivateEvent

EVENT_SPECIAL_CONTACT = "special_contact_changed"


class PeopleAttention:
    """核心循环上的人物名单服务，不依赖平台收件箱。"""

    def __init__(
        self, people: PeopleDirectory, timeline: TimelineDatabase, *, special_enabled: bool
    ) -> None:
        self.people = people
        self._timeline = timeline
        self._special_enabled = special_enabled
        self._special: set[int] = set()
        self._special_snapshot: frozenset[int] = frozenset()
        self._special_lock = asyncio.Lock()

    def restore(self) -> None:
        """启动时重放特别关心变动；用户绑定不受规划器改动。"""
        self._special.clear()
        for record in self._timeline.query(
            TimelineQuery(event_type=EVENT_SPECIAL_CONTACT, limit=-1)
        ):
            person_id = record.metadata.get("person_id")
            if type(person_id) is int:
                if record.metadata.get("add") is True:
                    self._special.add(person_id)
                else:
                    self._special.discard(person_id)
        self._special_snapshot = frozenset(self._special)

    def special_ids(self) -> frozenset[int]:
        """Return an atomically swapped snapshot of adjustable special contacts."""
        return self._special_snapshot

    async def set_robot(
        self,
        target: int | tuple[str, str],
        robot: bool,
        *,
        by: MarkSource,
        verified: bool,
        reason: str,
        source_record_id: int | None = None,
        active: Callable[[], bool] = lambda: True,
    ) -> bool:
        """机器人身份、自动移出特别关心及对应审计在同一事务提交。"""
        if by == "maintainer" and not self._special_enabled:
            return False
        people = self.people
        async with self._special_lock:
            if not active():
                return False
            actor = ActorType.USER if by == "maintainer" else ActorType.ME
            summary = reason if by == "planner" else "维护员在人际页调整"
            special = self.special_ids()

            def change(conn: sqlite3.Connection) -> tuple[tuple[int, bool], list[PrivateEvent]]:
                if not active():
                    return (0, False), []
                if isinstance(target, tuple):
                    person = people.find(*target, connection=conn)
                    if person is None:
                        if not robot:
                            return (0, False), []
                        person_id = people.meet_robot_account(conn, *target)
                    else:
                        person_id = person.id
                else:
                    person_id = target
                    person = people.get(person_id, connection=conn)
                if person is not None and person.is_user:
                    changed, rejection = False, "不能调整维护员的机器人标记。"
                elif (
                    not robot
                    and by == "planner"
                    and people.robots.robot_is_verified(conn, person_id)
                ):
                    changed, rejection = False, "已验证机器人仅维护员可取消。"
                else:
                    changed = people.robots.change_robot(
                        conn, person_id, robot=robot, by=by, verified=verified, reason=summary
                    )
                    rejection = ""
                meta = {
                    "person_id": person_id,
                    "robot": robot,
                    "verified": verified,
                    "by": by,
                    "reason": summary,
                    "source_record_id": source_record_id,
                    "changed": changed,
                }
                events = (
                    [
                        PrivateEvent(
                            "robot_mark_changed",
                            "调整机器人标记。" if changed else rejection,
                            actor,
                            meta,
                        )
                    ]
                    if changed or (by == "planner" and rejection)
                    else []
                )
                if changed and robot and person_id in special:
                    events.append(
                        PrivateEvent(
                            EVENT_SPECIAL_CONTACT,
                            "移除特别关心。",
                            actor,
                            {
                                "person_id": person_id,
                                "add": False,
                                "by": by,
                                "reason": "转为机器人",
                                "source_record_id": source_record_id,
                            },
                        )
                    )
                return (person_id, changed), events

            async def apply() -> bool:
                person_id, changed = await self._timeline.audited_change(change)
                if changed and robot:
                    self._special.discard(person_id)
                    self._special_snapshot = frozenset(self._special)
                return changed

            task = asyncio.create_task(apply())
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise

    async def set_special(
        self,
        person_id: int,
        special: bool,
        *,
        by: MarkSource,
        reason: str,
        source_record_id: int | None = None,
        active: Callable[[], bool] = lambda: True,
    ) -> bool:
        """先追加来源事件再更新排队名单，不授予权限或抢占正在进行的思考。"""
        async with self._special_lock:
            if not self._special_enabled or (person_id in self._special) == special:
                return False

            event = PrivateEvent(
                EVENT_SPECIAL_CONTACT,
                "添加特别关心。" if special else "移除特别关心。",
                ActorType.ME if by == "planner" else ActorType.USER,
                metadata={
                    "person_id": person_id,
                    "add": special,
                    "by": by,
                    "source_record_id": source_record_id,
                    "reason": reason[:200],
                },
            )

            def change(conn: sqlite3.Connection) -> tuple[bool, list[PrivateEvent]]:
                person = self.people.get(person_id, connection=conn)
                if (
                    not active()
                    or person is None
                    or person.is_user
                    or (special and self.people.robots.is_robot(person_id, connection=conn))
                ):
                    return False, []
                return True, [event]

            async def apply() -> bool:
                if not await self._timeline.audited_change(change):
                    return False
                if special:
                    self._special.add(person_id)
                else:
                    self._special.discard(person_id)
                self._special_snapshot = frozenset(self._special)
                return True

            return await wait_for_cleanup(asyncio.create_task(apply()))
