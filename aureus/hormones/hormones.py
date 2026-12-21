"""激素计算和触发规则（D69，路线图 2.3）。

这里只算数字和映射触发规则，不读写任何状态、不调用器官、不碰时间线。
"""

import math
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, cast

from aureus.common import EmpathyConfig, HormonesConfig
from aureus.common.clock import ensure_aware
from aureus.timeline import VisibilityScope
from aureus.timeline.focus_memory import FocusSourceKind

if TYPE_CHECKING:
    from aureus.heartbeat.judging import OtherEmotion, TowardMe

# 共情的原因文字里的动词；键是激素的值（判断器官报的情绪值和激素的值一致，09 号术语表）。
_EMPATHY_VERBS = {
    "anger": "生气",
    "joy": "高兴",
    "hurt": "难过",
    "surprise": "惊讶",
}
# 对象写成这个词，表示情绪属于发消息的人本人（和 heartbeat.judging.SENDER_SUBJECT 一致）。
_SENDER = "sender"


class HormoneKind(StrEnum):
    """激素的种类（09 号文档术语表）。"""

    ANGER = "anger"  # 怒气
    JOY = "joy"  # 愉悦
    HURT = "hurt"  # 低落
    SURPRISE = "surprise"  # 惊讶


# 判断器官「冲着它来的事」的种类（值和 heartbeat.judging.TowardMeKind 一致）对应的激素和原因。
# 这里按值写字符串，不 import heartbeat：心跳要用本模块，反过来 import 会循环。
_TOWARD_ME_RULES: dict[str, tuple[HormoneKind, str]] = {
    "offense": (HormoneKind.ANGER, "被冒犯了"),
    "praise": (HormoneKind.JOY, "被夸了"),
    "rejection": (HormoneKind.HURT, "被拒绝或冷落了"),
}


@dataclass(frozen=True)
class HormoneTrigger:
    """一次触发：浓度上涨量、时刻、原因。写进时间线 EVENT_HORMONE_TRIGGERED 的 metadata。"""

    kind: HormoneKind
    # 浓度上涨了多少；记录里写这个数，不写触发前后的浓度：
    # 某一刻的浓度等于所有触发衰减后的和，启动时从历史触发重算能得到和运行中一样的结果。
    rise: float
    # 触发的时刻（UTC），由调用方（心跳或启动恢复）从时钟对象取。
    triggered_at: datetime
    # 对象：哪个人触发的，记人物 ID（None 表示不针对某个人，比如反馈触发的惊讶）。
    person_id: int | None
    # 原因：简短的文字（D69：事实摘要里会写，可见范围过滤后可能只写「另一段对话里的事」）。
    reason: str
    # 来源：触发事件在时间线里的记录序号（判断的记录，或者记结果的记录）。
    source_record_id: int
    # 来源记录的可见范围，用于回复别人时决定能不能写原因的细节（D69 第 3 条）。
    source_visibility: VisibilityScope
    # 共情来的触发（D72）：替谁难过或生气，"sender" 表示替发消息的人，否则是消息里提到的称呼。
    # None 表示是直接冲着它来的事或反馈。共情的怒气不触发回击（D72 第 4 条）。
    empathy_for: str | None = None
    # 共情时那个对象的好感（0 到 100），留痕用。
    empathy_affinity: float | None = None
    # Only new empathy evidence identifies the store of the original message (D360).
    source_kind: FocusSourceKind | None = None
    feedback_id: int | None = None
    # D476: legacy or undirected events remain salient without adding affect.
    surprise_direction: Literal[-1, 0, 1] = 0

    @property
    def is_empathy(self) -> bool:
        """是不是共情来的触发。"""
        return self.empathy_for is not None

    def to_metadata(self) -> dict[str, object]:
        """写进时间线 metadata 的样子：可以序列化成 JSON，还原时能重建。"""
        extra: dict[str, object] = {}
        if self.empathy_for is not None:
            extra = {"empathy_for": self.empathy_for, "empathy_affinity": self.empathy_affinity}
            if self.source_kind is not None:
                extra["source_kind"] = self.source_kind
        if self.feedback_id is not None:
            extra["feedback_id"] = self.feedback_id
        if self.surprise_direction:
            extra["surprise_direction"] = self.surprise_direction
        return {
            **extra,
            "kind": self.kind.value,
            "rise": self.rise,
            "triggered_at": self.triggered_at.isoformat(),
            "person_id": self.person_id,
            "reason": self.reason,
            "source_record_id": self.source_record_id,
            "source_visibility": self.source_visibility.value,
        }

    @classmethod
    def from_metadata(cls, metadata: Mapping[str, object]) -> "HormoneTrigger | None":
        """从时间线 metadata 还原；任何一处看不懂就返回 None，由调用方跳过并记日志。"""
        try:
            kind = HormoneKind(metadata["kind"])
            rise = metadata["rise"]
            triggered_at = metadata["triggered_at"]
            person_id = metadata["person_id"]
            reason = metadata["reason"]
            source_record_id = metadata["source_record_id"]
            visibility = VisibilityScope(metadata["source_visibility"])
        except (KeyError, ValueError):
            return None
        if (
            not isinstance(rise, (int, float))
            or isinstance(rise, bool)
            or not math.isfinite(rise)
            or rise < 0
            or not isinstance(triggered_at, str)
            or not isinstance(reason, str)
            or isinstance(source_record_id, bool)
            or not isinstance(source_record_id, int)
            or (
                person_id is not None
                and (isinstance(person_id, bool) or not isinstance(person_id, int))
            )
        ):
            return None
        feedback_id = metadata.get("feedback_id")
        if feedback_id is not None and (
            isinstance(feedback_id, bool) or not isinstance(feedback_id, int) or feedback_id <= 0
        ):
            return None
        direction = metadata.get("surprise_direction")
        if (
            kind is not HormoneKind.SURPRISE
            or type(direction) is not int
            or direction not in (-1, 1)
        ):
            direction = 0
        empathy_for = metadata.get("empathy_for")
        source_kind = metadata.get("source_kind")
        if source_kind not in (None, "timeline", "inbox"):
            return None
        affinity = metadata.get("empathy_affinity")
        if empathy_for is not None and not isinstance(empathy_for, str):
            return None
        if affinity is not None and (
            isinstance(affinity, bool)
            or not isinstance(affinity, (int, float))
            or not math.isfinite(affinity)
        ):
            return None
        try:
            moment = ensure_aware(datetime.fromisoformat(triggered_at))
        except ValueError:
            return None
        return cls(
            kind=kind,
            rise=float(rise),
            triggered_at=moment,
            person_id=person_id,
            reason=reason,
            source_record_id=source_record_id,
            source_visibility=visibility,
            empathy_for=empathy_for,
            empathy_affinity=None if affinity is None else float(affinity),
            source_kind=cast(FocusSourceKind | None, source_kind),
            feedback_id=feedback_id,
            surprise_direction=cast(Literal[-1, 0, 1], direction),
        )


def make_triggers_from_judgment(
    toward_me: Sequence["TowardMe"],
    *,
    person_id: int,
    source_record_id: int,
    source_visibility: VisibilityScope,
    now: datetime,
    config: HormonesConfig,
    recent_triggers: Iterable[HormoneTrigger],
) -> list[HormoneTrigger]:
    """判断器官报的「冲着它来的事」变成触发（D69 第 2 条）。

    冒犯 → 怒气，夸奖 → 愉悦，拒绝 → 低落。上涨量 = 基础量 × 强度 × 把握，单次不超过上限；
    把握低于 min_confidence 的不算；同一人在窗口里反复触发同一种激素，第 n 次乘以
    repeat_decay 的 n−1 次方（刷屏刷不出情绪）。

    Args:
        toward_me: 判断结果里冲着它来的事。
        person_id: 发消息的人。
        source_record_id: 判断记录在时间线里的序号。
        source_visibility: 判断记录的可见范围。
        now: 触发时刻（UTC，由心跳从时钟对象取）。
        config: 配置。
        recent_triggers: 已有的触发（只数窗口内、这个人、同一种激素的）。

    Returns:
        触发列表，可能是空。
    """
    if not config.enabled:
        return []
    window_start = now - timedelta(seconds=config.repeat_window_seconds)
    earlier_counts: Counter[HormoneKind] = Counter(
        trigger.kind
        for trigger in recent_triggers
        if trigger.person_id == person_id
        and not trigger.is_empathy
        and trigger.triggered_at >= window_start
    )
    triggers: list[HormoneTrigger] = []
    for item in toward_me:
        rule = _TOWARD_ME_RULES.get(item.kind.value)
        if rule is None or item.confidence < config.min_confidence:
            continue
        kind, reason = rule
        if not kind_enabled(kind, config):
            continue
        # 第 n 次（n 从 1 数）乘以 repeat_decay 的 n−1 次方：已有 k 次，这次乘 decay 的 k 次方。
        decay = config.repeat_decay ** earlier_counts[kind]
        rise = min(
            config.base_amount * item.intensity * item.confidence * decay, config.max_single_rise
        )
        if rise <= 0.0:
            continue
        earlier_counts[kind] += 1  # 同一批里的第二条也算刷屏
        triggers.append(
            HormoneTrigger(
                kind=kind,
                rise=rise,
                triggered_at=now,
                person_id=person_id,
                reason=reason,
                source_record_id=source_record_id,
                source_visibility=source_visibility,
            )
        )
    return triggers


def make_triggers_from_empathy(
    others: Sequence["OtherEmotion"],
    *,
    person_id: int,
    affinity_of: Callable[[str], float],
    source_record_id: int,
    source_visibility: VisibilityScope,
    now: datetime,
    config: HormonesConfig,
    empathy: EmpathyConfig,
    recent_triggers: Iterable[HormoneTrigger],
    source_kind: FocusSourceKind | None = None,
) -> list[HormoneTrigger]:
    """判断器官报的「别人的情绪」变成共情触发（D72）。

    同种情绪上涨：上涨量 = 基础量 × 强度 × 把握 × 好感系数 × 刷屏递减，好感系数 =
    下限 + (1 − 下限) × 好感 ÷ 100，单次不超过上限。把握不够的不算；
    同一个人在窗口里反复触发同一种共情，第 n 次乘 repeat_decay 的 n−1 次方。

    Args:
        others: 判断结果里别人的情绪。
        person_id: 发消息的人（刷屏递减按这个人数）。
        affinity_of: 对象（"sender" 或消息里提到的称呼）当前的好感，0 到 100。
        source_record_id: Original message ID in its own store.
        source_kind: Store of the original message.
        source_visibility: Visibility of the original message.
        now: 触发时刻（UTC）。
        config: 激素配置（单次上限、递减、窗口、最低把握）。
        empathy: 同理心配置（开关、基础量、好感系数下限）。
        recent_triggers: 已有的触发。
    """
    if not config.enabled or not empathy.enabled:
        return []
    window_start = now - timedelta(seconds=config.repeat_window_seconds)
    earlier: Counter[HormoneKind] = Counter(
        trigger.kind
        for trigger in recent_triggers
        if trigger.person_id == person_id
        and trigger.is_empathy
        and trigger.triggered_at >= window_start
    )
    triggers: list[HormoneTrigger] = []
    for item in others:
        if item.confidence < config.min_confidence:
            continue
        kind = HormoneKind(item.emotion.value)
        affinity = affinity_of(item.subject)
        factor = empathy.affinity_floor + (1 - empathy.affinity_floor) * affinity / 100.0
        decay = config.repeat_decay ** earlier[kind]
        rise = min(
            empathy.base_amount * item.intensity * item.confidence * factor * decay,
            config.max_single_rise,
        )
        if rise <= 0.0:
            continue
        earlier[kind] += 1
        who = "对方" if item.subject == _SENDER else item.subject
        triggers.append(
            HormoneTrigger(
                kind=kind,
                rise=rise,
                triggered_at=now,
                person_id=person_id,
                reason=f"替{who}{_EMPATHY_VERBS[kind.value]}",
                source_record_id=source_record_id,
                source_visibility=source_visibility,
                empathy_for=item.subject,
                empathy_affinity=affinity,
                source_kind=source_kind,
            )
        )
    return triggers


def make_triggers_from_feedback(
    *,
    expected: float | None,
    succeeded: bool,
    feedback_id: int | None = None,
    source_record_id: int,
    source_visibility: VisibilityScope,
    now: datetime,
    config: HormonesConfig,
) -> list[HormoneTrigger]:
    """反馈结果变成触发（D69 第 2 条）。

    比预期顺利 → 愉悦，比预期糟糕 → 低落，差得很多（差距不小于 surprise_gap）→ 再加惊讶。
    冲动（没写预期）不触发：没有预期就谈不上意外。触发不针对某个人（person_id 是 None）。

    Args:
        expected: 写下的预期把握 [0, 1]，冲动时是 None。
        succeeded: 结果是成功还是失败。
        feedback_id: Original settlement ID for the joint mood limit.
        source_record_id: 记结果的记录序号。
        source_visibility: 来源记录的可见范围。
        now: 触发时刻（UTC）。
        config: 配置。
    """
    if not config.enabled or expected is None:
        return []
    gap = (1.0 if succeeded else 0.0) - expected
    if gap == 0.0:
        return []
    better = gap > 0.0
    rise = min(config.base_amount * abs(gap), config.max_single_rise)
    specs = [
        (
            HormoneKind.JOY if better else HormoneKind.HURT,
            rise,
            "比预期顺利" if better else "比预期糟糕",
        )
    ]
    if abs(gap) >= config.surprise_gap:
        specs.append(
            (
                HormoneKind.SURPRISE,
                min(config.base_amount, config.max_single_rise),
                "结果和预期差得很多",
            )
        )
    return [
        HormoneTrigger(
            kind=kind,
            rise=amount,
            triggered_at=now,
            person_id=None,
            reason=reason,
            source_record_id=source_record_id,
            source_visibility=source_visibility,
            feedback_id=feedback_id,
            surprise_direction=(1 if better else -1) if kind is HormoneKind.SURPRISE else 0,
        )
        for kind, amount, reason in specs
    ]


def kind_enabled(kind: HormoneKind, config: HormonesConfig) -> bool:
    """这种激素现在算不算数：总开关和这一种的开关都开着才算（D69 第 8 条）。"""
    if not config.enabled:
        return False
    return {
        HormoneKind.ANGER: config.anger_enabled,
        HormoneKind.JOY: config.joy_enabled,
        HormoneKind.HURT: config.hurt_enabled,
        HormoneKind.SURPRISE: config.surprise_enabled,
    }[kind]


def half_life_seconds_of(kind: HormoneKind, config: HormonesConfig) -> float:
    """这种激素的半衰期（秒）。"""
    return {
        HormoneKind.ANGER: config.anger_half_life_seconds,
        HormoneKind.JOY: config.joy_half_life_seconds,
        HormoneKind.HURT: config.hurt_half_life_seconds,
        HormoneKind.SURPRISE: config.surprise_half_life_seconds,
    }[kind]


def level_at(
    triggers: list[HormoneTrigger],
    kind: HormoneKind,
    now: datetime,
    config: HormonesConfig,
    person_id: int | None = None,
    *,
    exclude_empathy: bool = False,
) -> float:
    """算某一刻某种激素的浓度。

    浓度 = 该种激素的所有触发按各自半衰期衰减后的和，封顶 1。
    用闭式解直接算，不按心跳的拍推进，所以结果和心跳快慢无关（D69 第 1 条）。

    Args:
        triggers: 所有触发（会过滤出指定种类、指定对象的）。
        kind: 哪种激素。
        now: 算哪一刻的浓度（UTC），不在触发之前的触发不算。
        config: 配置（用到半衰期）。
        person_id: 只算针对哪个人的触发（None 表示算所有触发，不按人过滤）。
        exclude_empathy: 不算共情来的触发（回击只看直接冲着它来的怒气，D72 第 4 条）。

    Returns:
        浓度 [0, 1]，这种激素被关掉时是 0。
    """
    total = 0.0
    for _, rise in decayed_triggers(triggers, kind, now, config, person_id, exclude_empathy):
        total += rise
    return min(1.0, total)


def decayed_triggers(
    triggers: Iterable[HormoneTrigger],
    kind: HormoneKind,
    now: datetime,
    config: HormonesConfig,
    person_id: int | None = None,
    exclude_empathy: bool = False,
) -> Iterator[tuple[HormoneTrigger, float]]:
    """Project each original event before combining magnitudes or signed effects."""
    if not kind_enabled(kind, config):
        return
    half_life_seconds = half_life_seconds_of(kind, config)
    decay_rate = math.log(2) / half_life_seconds
    for trigger in triggers:
        if trigger.kind != kind:
            continue
        if person_id is not None and trigger.person_id != person_id:
            continue
        if exclude_empathy and trigger.is_empathy:
            continue
        if trigger.triggered_at > now:
            # 触发时刻在 now 之后，不算。不假设触发已经排好序：重启时从时间线读回来的顺序不保证。
            continue
        elapsed_seconds = (now - trigger.triggered_at).total_seconds()
        yield trigger, trigger.rise * math.exp(-decay_rate * elapsed_seconds)
