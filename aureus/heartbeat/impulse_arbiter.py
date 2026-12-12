"""按当下身体状态与机会分配空闲思考（D343）。"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from random import Random


class ImpulseKind(StrEnum):
    """可参与竞争的空闲行动。"""

    OPEN_LOOP = "open_loop"
    SOCIAL_OUTREACH = "social_outreach"
    BOREDOM_LOBBY = "boredom_lobby"
    EXPLORE_INTEREST = "explore_interest"
    VISIT_QZONE = "visit_qzone"
    REMINISCE = "reminisce"


LABELS = {
    ImpulseKind.OPEN_LOOP: "推进未完之事",
    ImpulseKind.SOCIAL_OUTREACH: "主动联系",
    ImpulseKind.BOREDOM_LOBBY: "进大厅解闷",
    ImpulseKind.EXPLORE_INTEREST: "探索兴趣",
    ImpulseKind.VISIT_QZONE: "逛 QQ 空间",
    ImpulseKind.REMINISCE: "回顾过往",
}
_REPEAT_WINDOW = timedelta(hours=1)
_REJECTION_COOLDOWN = timedelta(minutes=5)
_DUE_WINDOW = timedelta(hours=12)


@dataclass(frozen=True)
class ImpulseSignals:
    """仲裁所需的当下读数，生理读数在 0 到 1 之间。"""

    boredom: float = 0.0
    energy: float = 0.5
    fatigue_high: bool = False
    open_loop_passion: float = 0.0
    open_loop_due: datetime | None = None


@dataclass(frozen=True)
class LastImpulseSnapshot:
    """可观察的最近一次仲裁结果。"""

    kind: ImpulseKind
    label: str
    score: float
    runner_up_kind: ImpulseKind | None
    decided_at: datetime
    reason: str


class ImpulseArbiter:
    """给已通过准入检查的冲动打分，跟踪完成与拒绝的冷却。"""

    def __init__(
        self,
        *,
        minimum: float = 0.35,
        penalty: float = 0.25,
        jitter: float = 0.08,
        random: Random | None = None,
    ) -> None:
        self._minimum, self._penalty, self._jitter = minimum, penalty, jitter
        self._random = random if random is not None else Random()
        self._completed_at: dict[ImpulseKind, datetime] = {}
        self._retry_at: dict[ImpulseKind, datetime] = {}
        self.last: LastImpulseSnapshot | None = None

    def decide(
        self,
        now: datetime,
        signals: ImpulseSignals,
        eligible: Collection[ImpulseKind],
    ) -> LastImpulseSnapshot | None:
        """只选出达到门槛的最高分冲动。"""
        scores = _scores(now, signals)
        ranked = sorted(
            (
                (
                    max(
                        0.0,
                        score
                        - self._repeat(now, kind)
                        + self._random.uniform(-self._jitter, self._jitter),
                    ),
                    kind,
                    reason,
                )
                for kind, (score, reason) in scores.items()
                if kind in eligible and self._retry_at.get(kind, now) <= now
            ),
            key=lambda item: item[0],
            reverse=True,
        )
        if not ranked or ranked[0][0] < self._minimum:
            return None
        score, kind, reason = ranked[0]
        return LastImpulseSnapshot(
            kind,
            LABELS[kind],
            score,
            ranked[1][1] if len(ranked) > 1 else None,
            now,
            reason,
        )

    def record_start(self, decision: LastImpulseSnapshot, *, started: bool) -> None:
        """公开最近一次胜出决策，并冷却未能启动的冲动。"""
        if started:
            self.last = decision
        else:
            self.defer_retry(decision.kind, decision.decided_at)

    def defer_retry(self, kind: ImpulseKind, now: datetime) -> None:
        """短暂冷却未真正推进的冲动。"""
        self._retry_at[kind] = now + _REJECTION_COOLDOWN

    def record_completion(self, kind: ImpulseKind, now: datetime) -> None:
        """从真正完成时开始衰减重复惩罚。"""
        self._completed_at[kind] = now

    def _repeat(self, now: datetime, kind: ImpulseKind) -> float:
        last = self._completed_at.get(kind)
        if last is None:
            return 0.0
        return self._penalty * max(0.0, 1.0 - max(now - last, timedelta()) / _REPEAT_WINDOW)


def open_loop_priority(now: datetime, passion: float, due_at: datetime | None) -> float:
    """比较同类条目及它们参与全局竞争时的权重。"""
    urgency = 0.0
    if due_at is not None:
        urgency = 0.25 * max(0.0, 1.0 - max(due_at - now, timedelta()) / _DUE_WINDOW)
    return passion + urgency


def _scores(now: datetime, state: ImpulseSignals) -> dict[ImpulseKind, tuple[float, str]]:
    fatigue = float(state.fatigue_high)
    return {
        ImpulseKind.OPEN_LOOP: (
            open_loop_priority(now, state.open_loop_passion, state.open_loop_due) - 0.12 * fatigue,
            "有件事还想继续推进",
        ),
        ImpulseKind.SOCIAL_OUTREACH: (
            0.45 + 0.2 * state.boredom - 0.25 * fatigue,
            "想和可联系的人聊聊",
        ),
        ImpulseKind.BOREDOM_LOBBY: (0.9 * state.boredom, "无聊时想打开大厅看看"),
        ImpulseKind.EXPLORE_INTEREST: (
            0.32 + 0.32 * state.boredom + 0.2 * state.energy - 0.1 * fatigue,
            "有可探索的兴趣，还有精力看看",
        ),
        ImpulseKind.VISIT_QZONE: (
            0.35 + 0.48 * state.boredom - 0.1 * fatigue,
            "想看看朋友最近的动态",
        ),
        ImpulseKind.REMINISCE: (
            state.boredom * (0.4 + 0.52 * (1 - state.energy)),
            "现在适合安静回顾过去",
        ),
    }
