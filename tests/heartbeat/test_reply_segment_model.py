"""验证回复原文、`///` 内嵌分段、再审与安全网关之间的边界。"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import BudgetCalendar, HeartbeatConfig, ManualClock, SafetyConfig
from aureus.heartbeat import (
    EVENT_MESSAGE,
    Heartbeat,
    MessageKind,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.reply_segments import prepare_reply
from aureus.identity import Identity
from aureus.organs import CallAttempt, OrganBus, OrganRequest, OrganResponse, assemble_messages
from aureus.safety import EmergencyStop, Ledger, PermissionChecker, SafetyGateway
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope

_REVIEW = "请换成不重复的说法"
_FINAL = "我晚一点到///先喝杯茶吧"


@dataclass
class _Script:
    requests: list[OrganRequest] = field(default_factory=list)
    allow_review: bool = True
    reply: str = _FINAL


@dataclass
class _Organ:
    organ_id: str
    script: _Script

    async def process(self, request: OrganRequest) -> OrganResponse:
        self.script.requests.append(request)
        task = request.context["task"]
        text = self.script.reply
        if task == "plan":
            allow = self.script.allow_review or _REVIEW not in request.prompt
            text = json.dumps({"reply": allow, "intent": "简短答复"})
        elif (
            task == "reply"
            and sum(item.context["task"] == "reply" for item in self.script.requests) == 1
        ):
            sentinel = re.search(r"<(reply_review_[0-9a-f]{32})>", request.prompt)
            assert sentinel is not None
            text = f"<{sentinel[1]}>{_REVIEW}</{sentinel[1]}>"
        from tests.planner_fixtures import plan_response

        response = (
            plan_response(request, text) if task == "plan" else OrganResponse(self.organ_id, text)
        )
        response.attempts.append(CallAttempt("合成模型", "测试服务商", 10, 1))
        return response


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[tuple[ManualClock, TimelineDatabase, Ledger]]:
    clock = ManualClock(datetime(2026, 11, 23, 12, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    ledger = Ledger(database, clock, calendar=BudgetCalendar(UTC))
    timeline.open()
    ledger.open()
    yield clock, timeline, ledger
    ledger.close()
    timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_review", [True, False], ids=["reply", "silence"])
async def test_replyer_splits_inline_without_calling_fast_model(
    tmp_path: Path, storage: tuple[ManualClock, TimelineDatabase, Ledger], allow_review: bool
) -> None:
    clock, timeline, ledger = storage
    script = _Script(allow_review=allow_review)
    bus = OrganBus()
    for name in ("planner", "replyer", "fast_model"):
        bus.register(_Organ(name, script))
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    permissions = PermissionChecker(stop)
    sent: list[OutgoingMessage] = []
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=SafetyGateway(bus, ledger, timeline, clock, SafetyConfig(), permissions),
        config=HeartbeatConfig(),
        permissions=permissions,
        emergency_stop=stop,
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试助手", "birthday": "2026-11-23"},
                "user": {"name": "维护员"},
                "persona": {"immutable": "温和。"},
            }
        ),
    )
    heart.attach_channel("terminal", sent.append)
    heart.update_available_organs(frozenset(bus.list_organs()))
    heart.wake_up()
    assert heart.submit(
        Perception(
            "terminal", "local", "悄悄告诉你", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
        )
    )
    try:
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        expected = ["plan", "reply", "plan", "reply"]
        assert [item.context["task"] for item in script.requests] == (
            expected if allow_review else expected[:3]
        )
        assert all(item.organ_id != "fast_model" for item in script.requests)
        for request in script.requests[1::2]:
            # D434 keeps split instructions in the stable Replyer prefix, including on review.
            system, *dialogue = assemble_messages(request)
            assert system["role"] == "system"
            assert system["content"].count("第一条消息///第二条消息") == 1
            assert all("///" not in row["content"] for row in dialogue)
            assert all(
                "<n>" not in row["content"] and "<!>" not in row["content"]
                for row in (system, *dialogue)
            )
        assert _REVIEW in script.requests[2].prompt
        assert ledger.tokens_used_in_month(clock.now()) == (44 if allow_review else 33)
        replies = [message.content for message in sent if message.kind is MessageKind.REPLY]
        if allow_review:
            assert replies == ["我晚一点到"]
            [record] = [
                row
                for row in timeline.query(TimelineQuery(event_type=EVENT_MESSAGE))
                if row.actor_type is ActorType.ME
            ]
            assert record.metadata["reply_segments"] == ["我晚一点到", "先喝杯茶吧"]
            assert "///" not in record.content
        else:
            assert replies == []
    finally:
        await heart.shut_down()


def test_plain_line_breaks_stay_in_one_bubble() -> None:
    text = "我晚一点到\n先喝杯茶吧"
    assert prepare_reply(text).segments(4) == (text,)


def test_prepare_reply_splits_triple_slash_and_ignores_four_slashes_and_escaped() -> None:
    text = "甲 /// 乙////丙 \\/// 丁///戊。"
    draft = prepare_reply(text)
    assert draft.sections == ("甲", "乙////丙 \\/// 丁", "戊。")
    assert draft.segments(2) == ("甲", "乙////丙 \\/// 丁\n戊。")


def test_code_url_quotes_and_parentheses_protect_triple_slash() -> None:
    inline = r"`print('///')`"
    block = "```python\n" + r"print('///')" + "\n```"
    file_url = "file:///E:/workshop/a.txt"
    http_url = "https://example.invalid/a///b"
    text = (
        f"他的原话“我是甲///你是乙”和说明（甲///乙）{file_url} {http_url} "
        f"{inline}///{block}///结束。"
    )
    draft = prepare_reply(text)
    assert draft.segments(5) == (
        f"他的原话“我是甲///你是乙”和说明（甲///乙）{file_url} {http_url} {inline}",
        block,
        "结束。",
    )


def test_tilde_code_fence_and_straight_quotes_protect_triple_slash() -> None:
    code = "~~~python\n" + r"print('///')" + "\n~~~~"
    text = f"{code}///He said 'let's see///not today'。///明天再聊吧。"
    draft = prepare_reply(text)
    assert draft.segments(4) == (
        code,
        "He said 'let's see///not today'。",
        "明天再聊吧。",
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("(///下一句", ("(", "下一句")),
        ("（///下一句", ("（", "下一句")),
        ("甲(///乙///丙", ("甲(", "乙", "丙")),
        ("(((///你好", ("(((", "你好")),
        ("“没闭合///下一句", ("“没闭合", "下一句")),
        ('"没闭合///下一句', ('"没闭合', "下一句")),
        ("'没闭合///下一句", ("'没闭合", "下一句")),
        ("[没闭合///下一句", ("[没闭合", "下一句")),
        ("【没闭合///下一句", ("【没闭合", "下一句")),
        ("[0, 1)///下一句", ("[0, 1)", "下一句")),
        ("难过:(///安慰一下", ("难过:(", "安慰一下")),
        ("(不是）///下一句", ("(不是）", "下一句")),
        ("（不是)///下一句", ("（不是)", "下一句")),
    ],
)
def test_unclosed_opening_delimiters_do_not_break_splitting(
    raw: str, expected: tuple[str, ...]
) -> None:
    assert prepare_reply(raw).sections == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("开场(内部(不是)///下一句", ("开场(内部(不是)", "下一句")),
        ("开场(前面:)///下一句", ("开场(前面:)", "下一句")),
        ("开场(前面:-)///下一句", ("开场(前面:-)", "下一句")),
        ("开场(前面;)///下一句", ("开场(前面;)", "下一句")),
        ("开场(前面=)///下一句", ("开场(前面=)", "下一句")),
        ("开场(前面^_^)///下一句", ("开场(前面^_^)", "下一句")),
        ("开场(///1) 下一句", ("开场(", "1) 下一句")),
        ("开场(///a) 下一句", ("开场(", "a) 下一句")),
        ("开场(///\n1) 下一句", ("开场(", "1) 下一句")),
        ("哈哈(///其实不是)", ("哈哈(", "其实不是)")),
        ("害羞(///▽///)///好啊", ("害羞(///▽///)", "好啊")),
        ("(///ω///)///好害羞", ("(///ω///)", "好害羞")),
        ("表情(///)///下一句", ("表情(///)", "下一句")),
        ("表情（///）///下一句", ("表情（///）", "下一句")),
        ("说明（甲///乙）///丙", ("说明（甲///乙）", "丙")),
    ],
)
def test_paren_edge_cases_and_blushing_kaomoji(raw: str, expected: tuple[str, ...]) -> None:
    assert prepare_reply(raw).sections == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("（他难过 :( ）///安慰", ("（他难过 :( ）", "安慰")),
        ("“他说（真好玩”///然后呢", ("“他说（真好玩”", "然后呢")),
        ('（他说"算了）///走吧', ('（他说"算了）', "走吧")),
    ],
)
def test_crossed_unclosed_inner_delimiters_stay_inside_outer_container(
    raw: str, expected: tuple[str, ...]
) -> None:
    assert prepare_reply(raw).sections == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("friends' house///dogs' toys", ("friends' house", "dogs' toys")),
        ("'cause I like it///'til tomorrow", ("'cause I like it", "'til tomorrow")),
        ('27"显示器///14"笔记本', ('27"显示器', '14"笔记本')),
        (r'a\\"///b', (r'a\\"', "b")),
        (r'他说"a\"///b"///c', (r'他说"a\"///b"', "c")),
        ('他说"甲///乙"///下一句', ('他说"甲///乙"', "下一句")),
    ],
)
def test_straight_quotes_and_apostrophes(raw: str, expected: tuple[str, ...]) -> None:
    assert prepare_reply(raw).sections == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("按 ` 键///就能打开", ("按 ` 键", "就能打开")),
        ("用 ``` 包起来///就行了", ("用 ``` 包起来", "就行了")),
        ("好开心\n~~~\n明天见///晚安", ("好开心\n~~~\n明天见", "晚安")),
        ("```\na///b\n````///结束", ("```\na///b\n````", "结束")),
        ("````\n```\na///b\n```\n````///结束", ("````\n```\na///b\n```\n````", "结束")),
        ("```\n`a///b`\n```///结束", ("```\n`a///b`\n```", "结束")),
    ],
)
def test_code_spans_and_fences_handle_unclosed_and_nested_delimiters(
    raw: str, expected: tuple[str, ...]
) -> None:
    assert prepare_reply(raw).sections == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("[文档](https://example.com)///你看一下", ("[文档](https://example.com)", "你看一下")),
        ("(https://example.com) /// 下一句", ("(https://example.com)", "下一句")),
        ("（https://example.com）///下一句", ("（https://example.com）", "下一句")),
        (
            "(https://en.wikipedia.org/wiki/Foo_(bar))///下一句",
            ("(https://en.wikipedia.org/wiki/Foo_(bar))", "下一句"),
        ),
        ("看 https://example.com。///我觉得不错", ("看 https://example.com。", "我觉得不错")),
        ("看 https://example.com///我觉得不错", ("看 https://example.com", "我觉得不错")),
        ("看 https://example.com/// 下一句", ("看 https://example.com", "下一句")),
        ("file:///E:/a/b.txt///你看看", ("file:///E:/a/b.txt", "你看看")),
        ("看 https://example.com(///不对", ("看 https://example.com(", "不对")),
        (
            "看 https://example.invalid/a///b 和 https://example.invalid/help?q=///&end=1///完成",
            (
                "看 https://example.invalid/a///b 和 https://example.invalid/help?q=///&end=1",
                "完成",
            ),
        ),
    ],
)
def test_urls_do_not_swallow_surrounding_delimiters_or_split_markers(
    raw: str, expected: tuple[str, ...]
) -> None:
    assert prepare_reply(raw).sections == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (">_<///太尴尬了", (">_<", "太尴尬了")),
        (">w<///好耶", (">w<", "好耶")),
        ("> 原话 /// 不拆\n下一句///再下一句", ("> 原话 /// 不拆\n下一句", "再下一句")),
        (">> 嵌套引用 /// 不拆\n下一句///再下一句", (">> 嵌套引用 /// 不拆\n下一句", "再下一句")),
    ],
)
def test_blockquotes_protect_lines_without_swallowing_kaomoji(
    raw: str, expected: tuple[str, ...]
) -> None:
    assert prepare_reply(raw).sections == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("<think>想想(不对</think>你好///世界", ("你好", "世界")),
        ("<think>想想(</think>你好)///世界", ("你好)", "世界")),
        ('<analysis>思考"未闭合</analysis>甲///乙', ("甲", "乙")),
    ],
)
def test_unclosed_delimiter_inside_wrapper_does_not_hide_closing_tag(
    raw: str, expected: tuple[str, ...]
) -> None:
    assert prepare_reply(raw).sections == expected
