"""Fairness within the existing preemptible, one-at-a-time thought slot (D518)."""

from typing import Literal

type Activity = Literal["person", "summary", "profile", "episode", "history", "routine", "image"]
_PRIORITY: tuple[Activity, ...] = (
    "person",
    "summary",
    "profile",
    "episode",
    "history",
    "routine",
    "image",
)
_MAX_BURST = 3
EPISODE_TASK = "aureus-conversation-episodes"


class IdleRotation:
    """Count actual admissions only. All candidates still pass their own eligibility checks."""

    def __init__(self) -> None:
        self._last: Activity | None = None
        self._consecutive = 0
        self._order = 0
        self._served = dict.fromkeys(_PRIORITY, 0)

    def priorities(self) -> tuple[Activity, ...]:
        """Profiles and episodes are peers. A burst also yields to older lower classes."""
        peers = sorted(_PRIORITY[2:4], key=self._served.__getitem__)
        order: tuple[Activity, ...] = (*_PRIORITY[:2], *peers, *_PRIORITY[4:])
        if self._consecutive < _MAX_BURST or self._last is None:
            return order
        if self._last == "profile":
            waiting = sorted(order[4:], key=self._served.__getitem__)
            return ("person", "summary", *waiting, *peers)
        index = order.index(self._last)
        waiting = sorted(order[index + 1 :], key=self._served.__getitem__)
        return (*order[:index], *waiting, self._last)

    def admit(self, activity: Activity) -> None:
        """Record the class taking the slot, without counting a failed readiness probe."""
        priority = "profile" if activity == "episode" else activity
        self._consecutive = self._consecutive + 1 if priority == self._last else 1
        self._last = priority
        self._order += 1
        self._served[activity] = self._order
