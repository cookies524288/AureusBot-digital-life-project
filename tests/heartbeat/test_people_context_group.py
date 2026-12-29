"""3.105 关联组人物上下文格式化的纯合成测试。"""

from aureus.heartbeat.people_context import (
    PEOPLE_CONTEXT_TEMPLATE,
    format_people_context,
    format_people_context_group,
)
from aureus.people import (
    HistoricalEntry,
    HistoricalKind,
    HistoricalRecord,
    PersonPlatformProfile,
    PersonRecallGroup,
)


def _profile(
    entry_id: int, platform: str, summary: str, aliases: tuple[str, ...] = ()
) -> PersonPlatformProfile:
    return PersonPlatformProfile(
        platform=platform,
        summary=summary,
        aliases=aliases,
        entry_id=entry_id,
        owner_person_id=entry_id,
        profile_version=1,
        occurred_at=1,
    )


def test_group_context_has_one_common_line_and_all_platforms() -> None:
    group = PersonRecallGroup(
        person_ids=(1, 2),
        common={"name": "甲／乙", "nickname": "小甲／小乙", "aliases": "同事"},
        platforms=(_profile(10, "qq", "QQ画像", ("同事",)), _profile(11, "wechat", "微信画像")),
        others=(),
    )

    text = format_people_context_group(group, 1, 900)

    assert text.count("[人物公共资料]") == 1
    assert text.count("称呼：") == 1
    assert "[平台 qq · 画像 #10]" in text
    assert "[平台 wechat · 画像 #11]" in text
    assert text.count("同事") == 1


def test_group_context_keeps_whole_lines_under_budget() -> None:
    group = PersonRecallGroup(
        person_ids=(1, 2),
        common={"name": "甲"},
        platforms=(_profile(10, "qq", "短画像"), _profile(11, "wechat", "很长" * 400)),
        others=(),
    )
    header = len(PEOPLE_CONTEXT_TEMPLATE.fill(people_records=""))

    text = format_people_context_group(group, 1, header + len("[人物公共资料] 称呼：甲"))

    assert "[人物公共资料]" in text
    assert "[平台 qq" not in text
    assert "[平台 wechat" not in text


def test_group_context_without_links_is_identical_to_legacy_formatter() -> None:
    entry = HistoricalEntry(
        1,
        HistoricalRecord(
            instance="synthetic",
            kind=HistoricalKind.PROFILE,
            source_key="person",
            name="甲",
            impression="印象",
        ),
        1,
        None,
        None,
    )
    group = PersonRecallGroup(person_ids=(1,), common={}, platforms=(), others=(entry,))

    assert format_people_context_group(group, 1, 900) == format_people_context([entry], 1, 900)
