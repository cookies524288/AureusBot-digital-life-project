"""人物目录和概览查询共享的只读人物资料。"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class PersonKind(StrEnum):
    """这个人是谁。"""

    USER = "user"  # 用户本人，只有一个
    CONTACT = "contact"  # 其他人


@dataclass(frozen=True)
class RobotMark:
    """当前人物级机器人标记（D167）。"""

    person_id: int
    marked_at: datetime
    marked_by: str
    verified: bool
    reason: str


@dataclass(frozen=True)
class Person:
    """一份人物档案。"""

    id: int
    kind: PersonKind
    # 用户是身份配置里的称呼；其他人优先用来信显示名，没有时是临时称呼（D130）。
    name: str
    first_seen: datetime

    @property
    def is_user(self) -> bool:
        """是不是用户本人。"""
        return self.kind is PersonKind.USER


@dataclass(frozen=True)
class PersonOverview:
    """人物概览一行需要的资料；不包含完整分平台画像（3.131）。

    ``affinity`` 与旧卡片一致：用户没有变化时是用户初值，联系人没有变化时是陌生人
    初值；``affinity_recorded`` 只表示该联系人有没有真实的好感变化记录，用来决定
    是否进入「其他用户」分组。``linked_accounts`` 是关联组内全部账号的并集，
    只用于计算账号数和平台数，不把别人的字段带到卡片上。
    """

    person: Person
    accounts: tuple[tuple[str, str], ...]
    linked_accounts: tuple[tuple[str, str], ...]
    profile_summary: str
    has_history: bool
    affinity: float | None
    affinity_recorded: bool
    robot: RobotMark | None
