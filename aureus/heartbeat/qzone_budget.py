"""Daily QQ Space quotas and per-action pacing shared by execution and status (D464)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from math import ceil
from sqlite3 import Connection
from typing import Any

from aureus.common import BudgetCalendar
from aureus.common.config import QzoneConfig
from aureus.safety import PermissionChecker
from aureus.safety.permissions import ACTION_BROWSE_QZONE, ACTION_LIKE_QZONE, ACTION_WRITE_QZONE

_DELETE_INTERVAL_SECONDS = 60


@dataclass(frozen=True)
class QzoneBudget:
    """Read action limits from the active configuration and committed receipts."""

    config: QzoneConfig
    calendar: BudgetCalendar

    def _pacing(self, action: str) -> tuple[int, int]:
        match action:
            case "post":
                return self.config.max_posts_per_day, self.config.post_cooldown_seconds
            case "delete":
                return -1, _DELETE_INTERVAL_SECONDS
            case "comment":
                return self.config.max_comments_per_day, self.config.comment_cooldown_seconds
            case "like" | "unlike":
                return self.config.max_likes_per_day, 0
            case _:
                return self.config.max_browses_per_day, self.config.browse_cooldown_seconds

    def _limits(self, connection: Connection, action: str, now: datetime) -> tuple[int, int]:
        """Count successful receipts and pace attempts by action, including old rows."""
        maximum, interval = self._pacing(action)
        kinds = ("like", "unlike") if action in ("like", "unlike") else (action, action)
        remaining = maximum
        if maximum > 0:
            (count,) = connection.execute(
                "SELECT count(*) FROM qzone_action_ledger WHERE budget_day=? AND outcome='success' "
                "AND action_kind IN (?, ?)",
                (self.calendar.day_of(now).isoformat(), *kinds),
            ).fetchone()
            remaining = max(0, maximum - count)
        wait = 0
        if interval:
            (last,) = connection.execute(
                "SELECT max(recorded_at) FROM qzone_action_ledger "
                "WHERE action_kind IN (?, ?) AND outcome!='rejected'",
                kinds,
            ).fetchone()
            if last:
                wait = max(0, ceil(interval - (now - datetime.fromisoformat(last)).total_seconds()))
        return remaining, wait

    def allowed(self, connection: Connection, action: str, now: datetime) -> bool:
        """Check daily and interval constraints before an attempted action."""
        remaining, wait = self._limits(connection, action, now)
        return remaining != 0 and wait == 0

    def status(
        self,
        connection: Connection,
        now: datetime,
        connected: bool,
        permissions: PermissionChecker,
        has_own_post: Callable[[], bool],
    ) -> dict[str, Any]:
        """Report actual permissions and pacing, never promise a particular target."""
        result = {}
        for name, enabled, permission in (
            ("browse", self.config.browse_enabled, ACTION_BROWSE_QZONE),
            ("like", self.config.like_enabled, ACTION_LIKE_QZONE),
            ("comment", self.config.comment_enabled, ACTION_WRITE_QZONE),
            ("post", self.config.post_enabled, ACTION_WRITE_QZONE),
            ("delete", self.config.post_enabled, ACTION_WRITE_QZONE),
        ):
            maximum, interval = self._pacing(name)
            remaining, wait = self._limits(connection, name, now)
            if not self.config.enabled:
                reason = "空间服务已关闭"
            elif not enabled:
                reason = "权限已关闭"
            elif not connected:
                reason = "QQ 未连接"
            elif not permissions.check(permission).allowed:
                reason = "当前权限不允许"
            elif remaining == 0:
                reason = "每日上限为零" if maximum == 0 else "今日额度已用完"
            elif wait:
                reason = f"查询时还需等 {wait} 秒"
            elif name == "delete" and not has_own_post():
                reason = "没有确认可删的己方说说"
            else:
                reason = "额度和间隔允许，操作前仍会核验"
            result[name] = {
                "enabled": enabled,
                "daily_limit": maximum,
                "remaining": remaining,
                "interval_seconds": interval,
                "wait_seconds": wait,
                "reason": reason,
            }
        return result
