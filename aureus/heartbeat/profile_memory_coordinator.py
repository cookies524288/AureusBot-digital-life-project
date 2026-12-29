"""画像记忆的后台刷新协调（D312）。"""

from collections.abc import Awaitable, Callable, Coroutine
from datetime import timedelta
from typing import Any

from aureus.common import Clock
from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.memory import MemoryIndex
from aureus.organs import ModelPreference, OrganRequest, OrganResponse


class ProfileMemoryCoordinator:
    """维护画像刷新的节奏，采用与草稿规则由画像刷新服务执行。"""

    def __init__(self, clock: Clock, memory: MemoryIndex | None, *, enabled: bool) -> None:
        self._clock = clock
        self._refresh = (
            ProfileRefresh(memory, clock, debounce=True) if memory is not None and enabled else None
        )
        self._next_refresh = clock.now()

    async def prepare(
        self,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        preference: ModelPreference,
        allowed: Callable[[], bool],
        *,
        busy: bool,
        has_organ: bool,
    ) -> Coroutine[Any, Any, bool] | None:
        """达到刷新间隔且当前允许时，交付一项后台刷新。"""
        now = self._clock.now()
        if (
            self._refresh is None
            or busy
            or now < self._next_refresh
            or not has_organ
            or not allowed()
        ):
            return None
        self._next_refresh = now + timedelta(minutes=1)
        material = await self._refresh.prepare(allowed)
        if material is None or not allowed():
            return None
        return self._refresh.run(call, preference, allowed, prepared=material)
