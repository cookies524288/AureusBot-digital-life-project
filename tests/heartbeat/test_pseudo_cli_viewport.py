"""3.208 伪 CLI 页面内容、位置与快照投影。"""

from datetime import UTC, datetime

from aureus.heartbeat.pseudo_cli import ViewportPage, render_conversation_cli, render_lobby_cli
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope


def test_conversation_snapshot_is_complete_screen_for_observer_and_planner() -> None:
    now = datetime(2026, 12, 8, tzinfo=UTC)
    message = TimelineRecord(
        id=42,
        timestamp=now,
        actor_type=ActorType.PERSON,
        actor_id="person-7",
        event_type="message",
        content="记得这个约定",
        visibility=VisibilityScope.GROUP,
    )
    tools = {"navigation": [{"name": "scroll_page", "description": "翻页"}]}
    snapshot = render_conversation_cli(
        "群聊：测试群",
        ViewportPage("测试群", 1, 3, True, True, 2, "已翻到更早一页", (message,)),
        tools,
        now,
    )

    assert snapshot.full_screen_text.startswith(snapshot.title_bar)
    assert snapshot.full_screen_text == "\n".join(
        (snapshot.title_bar, snapshot.body_text, snapshot.status_bar,
         "[窗口与翻页]\nscroll_page — 翻页")
    )
    assert "42" in snapshot.body_text and "person-7" in snapshot.body_text
    assert "12-08 08:00" in snapshot.body_text
    assert "[来信编号 m42]" in snapshot.body_text and "记得这个约定" in snapshot.body_text
    assert "2 条新消息" in snapshot.status_bar
    assert snapshot.page_index == 1 and snapshot.has_older and snapshot.has_newer


def test_lobby_snapshot_renders_existing_tool_categories() -> None:
    now = datetime(2026, 12, 8, tzinfo=UTC)
    snapshot = render_lobby_cli(
        "聊天软件大厅",
        "web [local] 用户 (local) 未读 1",
        {"lobby": [{"name": "start_exploration", "description": "探索"}]},
        now,
    )

    assert snapshot.mode == "lobby"
    assert "start_exploration — 探索" in snapshot.full_screen_text
    assert snapshot.full_screen_text == "\n".join(
        (
            snapshot.title_bar,
            snapshot.body_text,
            "[大厅行动]",
            "start_exploration — 探索",
        )
    )
