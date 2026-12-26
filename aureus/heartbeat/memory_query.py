"""Resolve explicit Memory filters without accepting an account or person ID (D517)."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Annotated, Literal

from pydantic import Field

from aureus.heartbeat import conversation_identity
from aureus.heartbeat.inbox_projection import reply_handle
from aureus.heartbeat.perception import TrustLevel
from aureus.memory import MemoryHit
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineRecord

type CivilDate = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
type PersonReference = Annotated[str, Field(min_length=1, max_length=64)]
type MemoryKind = Literal["lived", "episode"]
_MESSAGE = re.compile(r"(?:候选记录\s*|m)([1-9][0-9]{0,18})")


class MemoryQueryRejectedError(ValueError):
    """A validly shaped request whose scope could not be resolved."""


def civil_date(value: str | None) -> date | None:
    """Keep both endpoints representable when converted to UTC."""
    if value is None:
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError("请填写有效的当地日期 YYYY-MM-DD") from error
    if day.year in (date.min.year, date.max.year):
        raise ValueError("日期超出可检索范围")
    return day


def check_range(start: str | None, end: str | None) -> None:
    """An omitted endpoint leaves that side open."""
    first, last = civil_date(start), civil_date(end)
    if first and last and first >= last:
        raise ValueError("起始日期必须早于截止日期")


def local_bounds(
    start: date | None, end: date | None, timezone: tzinfo | None
) -> tuple[datetime | None, datetime | None]:
    """Resolve civil midnights separately across 23-hour and 25-hour days."""
    try:
        return (
            datetime.combine(start, time.min, timezone).astimezone(UTC) if start else None,
            datetime.combine(end, time.min, timezone).astimezone(UTC) if end else None,
        )
    except (OverflowError, OSError, ValueError) as error:
        raise MemoryQueryRejectedError("所选日期超出当地时区的有效范围。") from error


@dataclass(frozen=True)
class MemoryQuery:
    """A Planner query, before resolving a displayed reference under current permissions."""

    keywords: tuple[str, ...]
    limit: int | None
    kind: MemoryKind | None
    local_date: date | None
    person: str | None
    from_date: date | None
    before_date: date | None

    def bounds(self, timezone: tzinfo | None) -> tuple[datetime | None, datetime | None]:
        """Expand a single date using the same exclusive upper bound as a range."""
        if self.local_date:
            return local_bounds(self.local_date, self.local_date + timedelta(days=1), timezone)
        return local_bounds(self.from_date, self.before_date, timezone)

    def labels(self) -> tuple[str, ...]:
        """Name every applied constraint in the rendered tool result."""
        labels = []
        if self.kind == "lived":
            labels.append(f"亲历事件 {self.local_date}" if self.local_date else "亲历事件")
        elif self.kind == "episode":
            labels.append("会话事件和导入经历")
        if self.person:
            labels.append(f"人物 {self.person}")
        if self.from_date:
            labels.append(f"自 {self.from_date} 起")
        if self.before_date:
            labels.append(f"早于 {self.before_date}")
        return (*labels, *self.keywords)


@dataclass(frozen=True)
class ResolvedPerson:
    """A verified group of linked account keys, with an optional original speaker."""

    identifier: int
    keys: tuple[str, ...]
    speaker: tuple[str, tuple[int, ...]] | None = None
    handle: int | None = None

    def check_questions(self, messages: Sequence[TimelineRecord]) -> None:
        """A name cannot switch a first-person question to a different participant."""
        questions = [row for row in messages if conversation_identity._self_recall(row.content)]
        if not questions:
            return
        if self.handle is not None:
            if any(reply_handle(row) == self.handle for row in questions):
                return
        elif {conversation_identity._person_id_of(row) for row in questions} == {self.identifier}:
            return
        raise MemoryQueryRejectedError("请按提问者本人查询，多人提问时使用对应的候选记录编号。")

    def bind(self, hits: Sequence[MemoryHit]) -> list[MemoryHit]:
        """Keep current People bindings attached through dispatch and adoption."""
        return [
            replace(hit, first_person=(self.identifier, self.keys), candidate_speaker=self.speaker)
            for hit in hits
        ]


def resolve_person(
    people: PeopleDirectory | None, reference: str, messages: Sequence[TimelineRecord] = ()
) -> ResolvedPerson:
    """A displayed candidate can identify its verified sender. Bare IDs cannot."""
    rejected = MemoryQueryRejectedError(
        "无法唯一确认人物，请核对完整称呼或使用当前来信的候选记录编号。"
    )
    if people is None:
        raise rejected
    speaker = handle = None
    if match := _MESSAGE.fullmatch(reference):
        handle = int(match[1])
        rows = [row for row in messages if reply_handle(row) == handle]
        if len(rows) != 1:
            raise rejected
        record = rows[0]
        platform = record.metadata.get("channel")
        if not isinstance(platform, str) or not record.actor_id:
            raise rejected
        binding = people.account_bindings(platform, (record.actor_id,)).get(record.actor_id)
        if (
            not binding
            or conversation_identity._person_id_of(record) != binding[0]
            or record.metadata.get("qq_social_notice")
            or not (
                (
                    record.actor_type is ActorType.PERSON
                    and record.metadata.get("trust") == TrustLevel.VERIFIED_CONTACT
                )
                or (
                    record.actor_type is ActorType.USER
                    and binding[1]
                    and record.metadata.get("trust") == TrustLevel.VERIFIED_USER
                )
            )
        ):
            raise rejected
        identifier = binding[0]
        if platform == "qq":
            speaker = (record.actor_id, (handle,))
    else:
        identifier = people.profile_recall.unique_profile_names((reference,)).get(reference)
        if identifier is None:
            raise rejected
    keys = people.memory_person_keys(identifier)
    if not keys:
        raise rejected
    return ResolvedPerson(identifier, keys, speaker, handle)


def episode_speaker(
    people: PeopleDirectory | None, messages: Sequence[TimelineRecord]
) -> ResolvedPerson | None:
    """Bind an implicit first-person request to its author before episode lookup."""
    questions = [row for row in messages if conversation_identity._self_recall(row.content)]
    if not questions:
        return None
    if len({conversation_identity._person_id_of(row) for row in questions}) != 1:
        raise MemoryQueryRejectedError("多人提问时，请使用对应的候选记录编号。")
    return resolve_person(people, f"m{reply_handle(questions[-1])}", messages)
