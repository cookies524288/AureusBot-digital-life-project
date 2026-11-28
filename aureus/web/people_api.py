"""D167 的维护者人际页；只输出人物摘要，不返回归档聊天与证据原件。"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.people import AffinityBook, HistoricalKind, PeopleDirectory, Person, describe_affinity
from aureus.people.directory import RobotMark


class SpecialChange(BaseModel):
    """显式设置目标值，而非猜测按钮点击前的状态。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    special: bool


def register_people_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    people: PeopleDirectory | None,
    affinity: AffinityBook | None,
    attention: InboxAttention | None,
) -> None:
    """复用已登录维护者和同源检查；不创建独立的名单。"""

    def cards(
        directory: PeopleDirectory,
        person: Person,
        accounts: list[tuple[str, str]],
        *,
        special: bool,
        robots: dict[int, RobotMark],
    ) -> dict[str, Any]:
        value = affinity.current(person.id) if affinity else None
        mark = robots.get(person.id)
        sections = [
            entry.record.summary or entry.record.impression
            for entry in directory.history_for(person.id, limit=10)
            if not entry.pending_reason
            and entry.record.kind
            in (
                HistoricalKind.PROFILE,
                HistoricalKind.PROFILE_SNAPSHOT,
                HistoricalKind.PROFILE_OVERRIDE,
                HistoricalKind.LOCAL_PROFILE_OVERRIDE,
            )
            and (entry.record.summary or entry.record.impression)
        ]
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
            "profile_summary": next(iter(sections), ""),
            "profile_sections": sections,
        }

    @app.get("/api/people/overview")
    def overview(_token: Annotated[str, Depends(require_ready)]) -> dict[str, Any]:
        groups: dict[str, list[dict[str, Any]]] = {"special": [], "robots": [], "others": []}
        if people is None:
            return {"enabled": False, **groups}
        robots = people.robot_marks()
        special = attention.special_ids() if attention else frozenset()
        known = affinity.known_person_ids() if affinity else set()
        candidates = {person.id: (person, accounts) for person, accounts in people.browse_people()}
        for person_id in (special | robots.keys()) - candidates.keys():
            if (person := people.get(person_id)) is not None:
                candidates[person_id] = (person, people.accounts_of(person_id))
        for person, accounts in candidates.values():
            if person.is_user or person.id in special:
                group = "special"
            elif person.id in robots:
                group = "robots"
            elif person.id in known or people.has_profile_or_history(person.id):
                group = "others"
            else:
                continue
            item = cards(people, person, accounts, special=group == "special", robots=robots)
            del item["profile_sections"]
            groups[group].append(item)
        groups["others"].sort(
            key=lambda item: (item["affinity"] or 0, item["first_seen"]), reverse=True
        )
        return {"enabled": True, "can_change_special": attention is not None, **groups}

    @app.get("/api/people/{person_id}")
    def detail(person_id: int, _token: Annotated[str, Depends(require_ready)]) -> dict[str, Any]:
        if people is None:
            raise HTTPException(409, "人物资料当前关闭。")
        if (person := people.get(person_id)) is None:
            raise HTTPException(404, "未找到人物。")
        item = cards(
            people,
            person,
            people.accounts_of(person_id),
            special=person.is_user or bool(attention and person_id in attention.special_ids()),
            robots=people.robot_marks(),
        )
        item["clues"] = [
            entry.record.relation_type
            for entry in people.history_for(person_id, limit=10)
            if not entry.pending_reason
            and entry.record.kind is HistoricalKind.RELATION
            and entry.record.relation_type
        ]
        return item

    @app.post("/api/people/{person_id}/special")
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
        if not await attention.set_special(
            person_id, body.special, by="maintainer", reason="维护者在人际页调整"
        ):
            raise HTTPException(409, "该人物不能这样调整，或状态未变化。")
        return {"changed": True, "reason": "已更新特别关心。"}
