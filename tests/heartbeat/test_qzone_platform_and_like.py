"""D300 的平台回执、动态去重及真实账号配额。"""

from datetime import UTC, timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.common import BudgetCalendar, QQConfig
from aureus.common.config import QzoneConfig
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.events import EVENT_QZONE_FEED_READ
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.people import PeopleDirectory
from aureus.safety import PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery
from tests.safety.test_gateway import Harness

pytest_plugins = ("tests.safety.test_gateway",)


@pytest.mark.asyncio
async def test_space_browsing_deduplicates_and_checks_cooldown(
    harness: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "qzone.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    command.upgrade(_alembic_config(), "head")
    requests = []

    async def space(action, parameters):
        requests.append((action, parameters))
        if action == "get_qzone_feeds":
            return [{"tid": "feed", "uin": 2000, "nickname": "朋友", "content": "合成动态"}]
        return None

    async def profile_like(target, times):
        requests.append((target, times))

    timeline = TimelineDatabase(database, harness.clock)
    timeline.open()
    people = PeopleDirectory(database, harness.clock)
    people.open()
    try:
        platform = QzonePlatform(
            database,
            QzoneConfig(enabled=True, browse_cooldown_seconds=300, max_browses_per_day=2),
            QQConfig(account_id="1000", profile_like_max_per_target_per_day=2),
            timeline,
            harness.clock,
            BudgetCalendar(UTC),
            PermissionChecker(harness.emergency_stop),
            people,
            lambda: True,
            space,
            profile_like,
            (),
        )
        assert "合成动态" in await platform.browse(2)
        assert "冷却" in await platform.browse(2)
        harness.clock.advance(timedelta(minutes=5))
        assert "合成动态" not in await platform.browse(2)
        harness.clock.advance(timedelta(minutes=5))
        assert "配额" in await platform.browse(2)
        [entry] = timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))
        person = people.find("qq", "2000")
        assert person and entry.metadata["person_id"] == person.id
        assert "确认点赞" in await platform.like("feed", False)
        assert "确认取消" in await platform.like("feed", True)
        assert "目标未知" in await platform.profile_like("9999", 1, frozenset())
        assert "平台确认" in await platform.profile_like("2000", 2, frozenset())
        assert "配额" in await platform.profile_like("2000", 1, frozenset())
        assert requests == [
            ("get_qzone_feeds", {"page_num": 1, "count": 2}),
            ("get_qzone_feeds", {"page_num": 1, "count": 2}),
            ("like_qzone", {"tid": "feed", "target_uin": 2000}),
            ("unlike_qzone", {"tid": "feed", "target_uin": 2000}),
            ("2000", 2),
        ]
        assert len(platform.snapshot()["feeds"]) == 1
    finally:
        people.close()
        timeline.close()
