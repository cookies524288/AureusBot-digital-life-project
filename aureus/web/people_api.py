"""D167 的维护员人际页；只输出人物摘要，不返回归档聊天与证据原件。"""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from aureus.common.sqlite import WriteGateTimeoutError
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.social_observer import verified_social_speaker
from aureus.memory import MemoryIndex
from aureus.memory.resources import PERSON_CLUE_LIMIT
from aureus.people import AffinityBook, PeopleDirectory, PeopleError, Person, describe_affinity
from aureus.people.person import RobotMark
from aureus.people.social_ledger import THREAD_TOPIC_MAX, SocialLedger
from aureus.timeline import ActorType, TimelineDatabase

from .core_bridge import Bridge, SameLoopBridge
from .people_contracts import (
    PeopleOverviewResponse,
    PersonChange,
    PersonDetailResponse,
    PersonLinkResponse,
    PersonMarkResponse,
    PersonThreadResponse,
)
from .profile_sources import ProfileSources


class SpecialChange(BaseModel):
    """显式设置目标值，而非猜测按钮点击前的状态。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    special: bool


class RobotChange(BaseModel):
    """维护员可设置、验证或取消机器人标记。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    robot: bool
    verified: bool = False


class VerifiedRobot(BaseModel):
    """按平台账号手动登记已验证机器人。"""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    platform: str = Field(min_length=1, max_length=64)
    account_id: str = Field(min_length=1, max_length=200)
    verified: Literal[True]


class AccountLinkChange(BaseModel):
    """维护员指定的平台账号。"""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    platform: str = Field(min_length=1, max_length=64)
    account_id: str = Field(min_length=1, max_length=200)


class ThreadChange(BaseModel):
    """维护员用人物真实来信创建话题。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    topic: str = Field(min_length=1, max_length=THREAD_TOPIC_MAX)
    record_id: int = Field(gt=0)
    source_kind: Literal["timeline", "inbox"] = "timeline"
    ttl_days: int | None = Field(default=None, ge=1, le=30)


@dataclass(frozen=True)
class ThreadSources:
    """人物话题可以引用的原件库及会话读取权限。"""

    timeline: TimelineDatabase
    inbox: InboxStore | None
    allows_inbox: Callable[[ConversationKey], bool] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class PeopleServices:
    """Person-specific relationships, attention and memory clues."""

    affinity: AffinityBook | None = None
    attention: InboxAttention | None = None
    memory: MemoryIndex | None = None
    social_ledger: SocialLedger | None = None


def register_people_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    active: Callable[[str], bool],
    profiles: ProfileSources,
    *,
    services: PeopleServices = PeopleServices(),
    sources: ThreadSources | None = None,
    bridge: Bridge | None = None,
    on_change: Callable[[str], None] | None = None,
) -> None:
    """Register signed-in people views and publish successful changes to the console."""
    bridge = bridge if bridge is not None else SameLoopBridge()
    people = profiles.people
    refresh = profiles.refresh
    allows_profile_source = profiles.can_show_summary
    affinity = services.affinity
    attention = services.attention
    memory = services.memory
    social_ledger = services.social_ledger
    refresh_visible = profiles.refresh_visible

    def notify() -> None:
        if on_change is not None:
            on_change("people")

    def linked_contacts(directory: PeopleDirectory, person_id: int) -> list[dict[str, Any]]:
        return [
            {
                "person_id": related.id,
                "name": related.name,
                "accounts": directory.accounts_of(related.id),
            }
            for related_id in directory.linked_person_ids(person_id)
            if related_id != person_id and (related := directory.get(related_id)) is not None
        ]

    def card_fields(
        person: Person,
        accounts: list[tuple[str, str]],
        *,
        special: bool,
        mark: RobotMark | None,
        value: float | None,
        profile_summary: str,
    ) -> dict[str, Any]:
        return {
            "person_id": person.id,
            "name": person.name,
            "accounts": accounts,
            "is_user": person.is_user,
            "first_seen": person.first_seen.isoformat(),
            "special": special,
            "is_robot": bool(mark),
            "robot_verified": bool(mark and mark.verified),
            "robot_source": mark.marked_by if mark else None,
            "affinity": value,
            "affinity_text": describe_affinity(value, is_user=person.is_user)
            if value is not None
            else "好感记录未启用",
            "profile_summary": profile_summary,
        }

    def cards(
        directory: PeopleDirectory,
        person: Person,
        accounts: list[tuple[str, str]],
        *,
        special: bool,
        robots: dict[int, RobotMark],
        include_profile_details: bool = False,
    ) -> dict[str, Any]:
        value = affinity.current(person.id) if affinity else None
        profiles = directory.profile_recall.platform_profiles(
            person.id, refresh_visible=refresh_visible
        )
        sections = [profile.summary for profile in profiles if profile.summary]
        item = card_fields(
            person,
            accounts,
            special=special,
            mark=robots.get(person.id),
            value=value,
            profile_summary=next(iter(sections), ""),
        )
        if include_profile_details:
            item["profile_sections"] = sections
            item["profile_platforms"] = [
                {"platform": profile.platform or "", "summary": profile.summary}
                for profile in profiles
                if profile.summary
            ]
        return item

    @app.get("/api/people/overview", response_model=PeopleOverviewResponse)
    def overview(_token: Annotated[str, Depends(require_ready)]) -> dict[str, Any]:
        # 先验证登录，再读概览；撤销会话也在此刻被挡下（3.131 第 9 条）。
        if not active(_token):
            raise HTTPException(401, "请先登录。")
        groups: dict[str, list[dict[str, Any]]] = {"special": [], "robots": [], "others": []}
        if people is None:
            return {"enabled": False, **groups}
        attention_service = attention
        special = attention_service.special_ids() if attention_service is not None else frozenset()
        for item in people.overview(
            limit=None, extra_ids=special, affinity=affinity, refresh_visible=refresh_visible
        ):
            person = item.person
            if person.is_user or person.id in special:
                group = "special"
            elif item.robot is not None:
                group = "robots"
            else:
                group = "others"
            card = card_fields(
                person,
                list(item.accounts),
                special=group == "special",
                mark=item.robot,
                value=item.affinity,
                profile_summary=item.profile_summary,
            )
            group_accounts = set(item.linked_accounts)
            card["account_count"] = len(group_accounts)
            card["platform_count"] = len({platform for platform, _ in group_accounts})
            groups[group].append(card)
        groups["others"].sort(
            key=lambda item: (item["affinity"] or 0, item["first_seen"]), reverse=True
        )
        # 读完再确认一次，查询期间被撤销时不返回内容（保留改动前的行为）。
        if not active(_token):
            raise HTTPException(401, "请先登录。")
        return {"enabled": True, "can_change_special": attention is not None, **groups}

    @app.get("/api/people/{person_id}", response_model=PersonDetailResponse)
    def detail(person_id: int, _token: Annotated[str, Depends(require_ready)]) -> dict[str, Any]:
        if people is None:
            raise HTTPException(409, "人物资料当前关闭。")
        if (person := people.get(person_id)) is None:
            raise HTTPException(404, "未找到人物。")
        attention_service = attention
        # Read the atomically swapped snapshot directly without crossing CoreBridge (D426).
        special_ids = (
            attention_service.special_ids() if attention_service is not None else frozenset()
        )
        item = cards(
            people,
            person,
            people.accounts_of(person_id),
            special=person.is_user or person_id in special_ids,
            robots=people.robots.robot_marks(),
            include_profile_details=True,
        )
        item["linked_persons"] = linked_contacts(people, person_id)
        item["links"] = [
            {
                "platform": link.platform,
                "account_id": link.account_id,
                "owner_person_id": link.owner_person_id,
                "owner_name": link.owner_name,
                "direction": "outgoing" if link.target_person_id == person_id else "incoming",
            }
            for link in people.person_account_links(person_id)
        ]
        migrated: list[str] = []
        if memory is not None and (subjects := people.mapped_memory_subjects(person_id)):
            selected = memory.migrated_person_clues(subjects)
            if subjects == people.mapped_memory_subjects(person_id):
                migrated = selected
        clues: list[str] = []
        if memory is not None and allows_profile_source is not None:
            with memory.read_connection() as conn:
                conn.execute("BEGIN")
                facts = memory.profile_refresh_facts(conn, person_id, allows_profile_source)
                clues = [text for _, text in facts]
        if not active(_token):
            raise HTTPException(401, "请先登录。")
        if refresh is not None and allows_profile_source is not None:
            item["profile_refresh"] = refresh.details(person_id, allows_profile_source)
            if not active(_token):
                raise HTTPException(401, "请先登录。")
        item["clues"] = list(dict.fromkeys([*clues, *migrated]))[:PERSON_CLUE_LIMIT]
        if social_ledger is not None:
            item["social_ledger"] = {
                "open_threads": [
                    asdict(thread) for thread in social_ledger.open_threads(person_id)
                ],
                "interaction": asdict(
                    social_ledger.interaction(
                        person_id, affinity.current(person_id) if affinity else None
                    )
                ),
                "edges": [asdict(edge) for edge in social_ledger.edges(person_id)],
            }
        return item

    @app.post(
        "/api/people/{person_id}/profile-refresh/{version_id}/{action}", response_model=PersonChange
    )
    async def review_profile_refresh(
        person_id: int,
        version_id: int,
        action: Literal["adopt", "ignore", "rollback"],
        request: Request,
        token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, bool]:
        if not same_origin(request):
            raise HTTPException(403, "需要同源请求。")
        if refresh is None or allows_profile_source is None or not 0 < version_id < 2**63:
            raise HTTPException(404, "未找到自动画像版本。")
        if not await refresh.review(
            person_id, version_id, action, allows_profile_source, lambda: active(token)
        ):
            raise HTTPException(409, "画像版本或来源许可已变化，请重新读取。")
        notify()
        return {"changed": True}

    @app.post("/api/people/{person_id}/threads", response_model=PersonThreadResponse)
    async def add_thread(
        person_id: int,
        body: ThreadChange,
        request: Request,
        token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, int]:
        if not same_origin(request):
            raise HTTPException(403, "需要同源请求。")
        if social_ledger is None or people is None or sources is None:
            raise HTTPException(409, "关系账本当前关闭。")
        message = None
        if body.source_kind == "inbox":
            message = (
                await asyncio.to_thread(sources.inbox.get_message_by_id, body.record_id)
                if sources.inbox
                else None
            )
            if (
                message is None
                or message.direction != "incoming"
                or sources.allows_inbox is None
                or not sources.allows_inbox(message.conversation)
            ):
                raise HTTPException(422, "线头需要引用可访问的原始来信。")
            person = people.find(message.conversation.platform, message.perception.sender_id)
            source = inbox_message_to_record(message, person=person)
            if person is None or not verified_social_speaker(source, message.conversation, person):
                raise HTTPException(422, "线头需要引用已核验的原始来信。")
        else:
            source = await sources.timeline.async_read(sources.timeline.get, body.record_id)
        if (
            source is None
            or source.event_type != EVENT_MESSAGE
            or source.actor_type not in (ActorType.USER, ActorType.PERSON)
        ):
            raise HTTPException(422, "线头需要引用人物的原始来信。")
        metadata = source.metadata
        source_id = metadata.get("person_id")
        if type(source_id) is not int or source_id not in people.linked_person_ids(person_id):
            raise HTTPException(422, "引用来信不属于该人物。")
        platform = metadata.get("channel")
        if not isinstance(platform, str):
            raise HTTPException(422, "引用来信没有会话来源。")
        key = ConversationKey(
            platform,
            str(metadata.get("account_id", "")),
            str(metadata.get("message_type", "local")),
            str(metadata.get("recipient_id", source.actor_id)),
            metadata.get("temporary_group_id"),
        )
        if not active(token):
            raise HTTPException(401, "请先登录。")
        directory, inbox, allows = people, sources.inbox, sources.allows_inbox

        def current(conn: sqlite3.Connection) -> bool:
            if not active(token) or source_id not in directory.linked_person_ids(
                person_id, connection=conn
            ):
                return False
            if message is None:
                return True
            if inbox is None or allows is None or not allows(key):
                return False
            row = inbox.get_messages_by_ids([message.id], connection=conn).get(message.id)
            if row is None or row.direction != "incoming" or row.conversation != key:
                return False
            speaker = directory.find(key.platform, row.perception.sender_id, connection=conn)
            return (
                speaker is not None
                and speaker.id == source_id
                and row.perception.route == message.perception.route
                and row.perception.sender_id == message.perception.sender_id
                and row.perception.content == message.perception.content
                and verified_social_speaker(
                    inbox_message_to_record(row, person=speaker), key, speaker
                )
            )

        try:
            thread_id = await social_ledger.add_thread(
                person_id,
                body.topic,
                f"inbox:{source.id}" if body.source_kind == "inbox" else f"m{source.id}",
                key.language_scope_key(),
                body.ttl_days,
                manual=True,
                current=current,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if thread_id is None:
            raise HTTPException(409, "会话或话题来源已变化，请重新读取。")
        notify()
        return {"id": thread_id}

    @app.delete("/api/people/{person_id}/threads/{thread_id}", response_model=PersonChange)
    async def close_thread(
        person_id: int,
        thread_id: int,
        request: Request,
        token: Annotated[str, Depends(require_ready)],
        fulfilled: bool = False,
    ) -> dict[str, bool]:
        if not same_origin(request):
            raise HTTPException(403, "需要同源请求。")
        if social_ledger is None:
            raise HTTPException(409, "关系账本当前关闭。")
        if not active(token):
            raise HTTPException(401, "请先登录。")
        if not await social_ledger.close_thread(person_id, thread_id, fulfilled=fulfilled):
            raise HTTPException(404, "未找到该人物待结案的话题。")
        notify()
        return {"changed": True}

    def change_link(
        person_id: int, platform: str, account_id: str, request: Request, token: str, *, add: bool
    ) -> dict[str, Any]:
        if not same_origin(request):
            raise HTTPException(403, "需要同源请求。")
        if people is None or attention is None:
            raise HTTPException(409, "人物操作当前关闭。")

        def check_access() -> None:
            if not active(token):
                raise HTTPException(401, "请先登录。")

        operation = people.link_person_account if add else people.unlink_single_person_account
        try:
            changed = operation(person_id, platform, account_id, check_access=check_access)
        except PeopleError as error:
            raise HTTPException(409, str(error)) from error
        except (sqlite3.Error, WriteGateTimeoutError) as error:
            raise HTTPException(409, "暂时无法修改人物关联，没有修改。") from error
        if not changed:
            return {"changed": False}
        notify()
        return {"changed": True, "reason": "已建立人物关联。" if add else "已拆分人物关联。"}

    @app.post("/api/people/{person_id}/links", response_model=PersonLinkResponse)
    def add_link(
        person_id: int,
        body: AccountLinkChange,
        request: Request,
        token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, Any]:
        return change_link(person_id, body.platform, body.account_id, request, token, add=True)

    @app.delete("/api/people/{person_id}/links", response_model=PersonLinkResponse)
    def remove_link(
        person_id: int,
        request: Request,
        token: Annotated[str, Depends(require_ready)],
        query: Annotated[AccountLinkChange, Query()],
    ) -> dict[str, Any]:
        return change_link(person_id, query.platform, query.account_id, request, token, add=False)

    @app.post("/api/people/{person_id}/special", response_model=PersonMarkResponse)
    async def set_special(
        person_id: int,
        body: SpecialChange,
        request: Request,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, Any]:
        if not same_origin(request):
            raise HTTPException(403, "需要同源请求。")
        if attention is None:
            raise HTTPException(409, "特别关心当前关闭。")
        attention_service = attention
        if not await bridge.call(
            lambda: attention_service.set_special(
                person_id,
                body.special,
                by="maintainer",
                reason="维护员在人际页调整",
                active=lambda: active(_token),
            ),
            name="attention.set_special",
        ):
            raise HTTPException(409, "该人物不能这样调整，或状态未变化。")
        notify()
        return {"changed": True, "reason": "已更新特别关心。"}

    async def robot_update(
        target: int | tuple[str, str], robot: bool, verified: bool, request: Request, token: str
    ) -> dict[str, Any]:
        if not same_origin(request):
            raise HTTPException(403, "需要同源请求。")
        if attention is None:
            raise HTTPException(409, "人物操作当前关闭。")
        attention_service = attention
        if not await bridge.call(
            lambda: attention_service.set_robot(
                target,
                robot,
                by="maintainer",
                verified=verified,
                reason="维护员调整",
                active=lambda: active(token),
            ),
            name="attention.set_robot",
        ):
            raise HTTPException(409, "不能调整维护员、重复或无效的标记。")
        notify()
        return {"changed": True, "reason": "已更新机器人标记。"}

    @app.post("/api/people/{person_id}/robot", response_model=PersonMarkResponse)
    async def robot_change(
        person_id: int,
        body: RobotChange,
        request: Request,
        token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, Any]:
        return await robot_update(person_id, body.robot, body.verified, request, token)

    @app.post("/api/people/robots", response_model=PersonMarkResponse)
    async def robot_add(
        body: VerifiedRobot, request: Request, token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, Any]:
        return await robot_update((body.platform, body.account_id), True, True, request, token)
