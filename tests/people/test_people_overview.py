"""3.131 人物概览批量查询；只使用合成人物、画像和好感。"""

from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.people.history import latest_profile_summaries

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


@pytest.fixture
def directory(tmp_path: Path) -> Iterator[PeopleDirectory]:
    people = PeopleDirectory(tmp_path / "aureus.db", ManualClock(NOW))
    people.open()
    try:
        yield people
    finally:
        people.close()


def _info(subject: str, platform: str) -> HistoricalRecord:
    return HistoricalRecord(
        instance="synthetic",
        kind=HistoricalKind.PROFILE,
        source_key=subject,
        subject_key=subject,
        account=(platform, subject),
    )


def _snapshot(
    subject: str,
    source: str,
    *,
    version: int | None = None,
    age: int = 0,
    expires_in: int = 3600,
) -> HistoricalRecord:
    return HistoricalRecord(
        instance="synthetic",
        kind=HistoricalKind.PROFILE_SNAPSHOT,
        source_key=source,
        subject_key=subject,
        summary=source,
        profile_version=version,
        occurred_at=NOW.timestamp() - age,
        expires_at=NOW.timestamp() + expires_in,
    )


def test_overview_profile_summary_batch(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    directory.publish_history(
        [
            _info("first", "qq"),
            _info("second", "wechat"),
            _snapshot("first", "旧摘要", version=1, age=30),
            _snapshot("first", "过期摘要", version=9, expires_in=-1),
            _snapshot("first", "禁用摘要", version=8),
            _snapshot("second", "新摘要", version=2, age=10),
            _snapshot("unmapped", "待定摘要", version=7),
        ]
    )
    first = directory.find("qq", "first")
    second = directory.find("wechat", "second")
    assert first is not None and second is not None
    assert directory.link_person_account(first.id, "wechat", "second")
    with write_transaction(tmp_path / "aureus.db", operation="test.disable") as conn:
        conn.execute(
            "UPDATE people_history SET bundle_disabled = 1 WHERE source_key = '禁用摘要'"
        )

    with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
        per_person = latest_profile_summaries(
            conn, [first.id, second.id], NOW.timestamp()
        )
        assert per_person == {first.id: "旧摘要", second.id: "新摘要"}
        grouped = latest_profile_summaries(
            conn,
            [],
            NOW.timestamp(),
            groups={first.id: (first.id, second.id)},
        )
        assert grouped == {first.id: "新摘要"}

    with write_transaction(tmp_path / "aureus.db", operation="test.unmap") as conn:
        conn.execute("DELETE FROM historical_person_keys WHERE person_key = 'first'")
    with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
        assert latest_profile_summaries(conn, [first.id], NOW.timestamp()) == {}
        grouped = latest_profile_summaries(
            conn,
            [],
            NOW.timestamp(),
            groups={first.id: (first.id, second.id)},
        )
        assert grouped == {first.id: "新摘要"}


def test_latest_profile_summaries_keeps_newest_valid_snapshot(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    directory.publish_history(
        [
            _info("first", "qq"),
            _snapshot("first", "旧摘要", version=3, age=20),
            _snapshot("first", "新摘要", version=4, age=10),
            _snapshot("first", "没有版本", age=1),
        ]
    )
    first = directory.find("qq", "first")
    assert first is not None
    with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
        assert latest_profile_summaries(conn, [first.id], NOW.timestamp()) == {
            first.id: "新摘要"
        }