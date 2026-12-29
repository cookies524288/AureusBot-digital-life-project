"""Offline D500 comparison. Run python -m tests.heartbeat.measure_interaction on each tree."""

import asyncio
import json
import re
from dataclasses import replace
from io import BytesIO
from os.path import commonprefix
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

import pytest
from alembic import command
from PIL import Image

from aureus.attention.focus_memory import FocusContext
from aureus.common.prompt_text import PromptText
from aureus.common.token_estimate import estimate_tokens
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.dialogue_format import DialogueText
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_focus import compact_focus
from aureus.heartbeat.planner_tool_catalog import result_reader
from aureus.heartbeat.prompt_sources import _sections
from aureus.heartbeat.pseudo_cli_context import model_context_text
from aureus.heartbeat.tool_result_store import ReadToolResult, ToolResultStore
from aureus.organs import (
    OrganRequest,
    OrganResponse,
    ToolCall,
    ToolExchange,
    ToolResult,
    VisionImage,
    assemble_messages,
)
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_judging_flow import NOW, ScriptedOrgans, make_rig
from tests.heartbeat.test_memory_journey import Rover
from tests.heartbeat.test_qzone_threads import comment
from tests.heartbeat.test_residence import (
    Organs,
    finish_round,
    immediate_config,
    running_heart,
    save,
)

_TARGET = 12000
_QUESTION = "现在转向恢复了吗？"


class Capture(ScriptedOrgans):
    def __init__(self, case: str) -> None:
        super().__init__(None)
        self.case = case
        self.reads = 0

    async def call(self, request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "plan"
        self.requests.append(request)
        n = len(self.requests)
        action = ToolCall("stop", "done", {})
        if self.case == "scroll" and n < 3:
            action = ToolCall("scroll_page", f"page{n}", {"direction": "older"})
        elif self.case == "narrow" and n == 1:
            handle = re.search(r"result-[0-9]+", request.prompt)
            if handle:
                self.reads += 1
                action = ToolCall(
                    "read_tool_result", "read", {"result_id": handle[0], "offset": 340, "limit": 80}
                )
        return OrganResponse("planner", "", tool_calls=(action,))


def _page_tokens(text: str) -> int:
    # Stop at the D500 page section, including controls and nested template material.
    # D499 bound each entire screen (and any off-page supplement) to DialogueText.
    if isinstance(text, DialogueText):
        return estimate_tokens(text)
    if not isinstance(text, PromptText) or not text.parts:
        return 0
    if text.parts[0] == "【当前页面信息】":
        return estimate_tokens(text)
    return sum(_page_tokens(item) for item in text.parts)


def measure(case: str, requests: list[OrganRequest], reads: int = 0) -> dict[str, Any]:
    last = requests[-1]
    budget = PlannerBudget(_TARGET)
    sections = list(_sections(last.prompt))
    focus = [p for p in sections if isinstance(p, FocusContext)]
    page = _page_tokens(last.prompt)
    assert page > 0
    tokens = [budget.estimate(r) for r in requests]
    prompt = estimate_tokens(last.prompt)
    static = estimate_tokens(last.system_context)
    text = model_context_text(last)
    timings = []
    for _ in range(11):
        start = perf_counter()
        assemble_messages(last)
        PlannerBudget(_TARGET).estimate(last)
        model_context_text(last)
        timings.append((perf_counter() - start) * 1000)
    protected = sum(min(len(item.rows), item.retain) for item in focus)
    if case in ("fifty", "narrow"):
        assert protected == 20
    if case == "thread":
        assert protected == 5
    return dict(
        case=case,
        calls=0 if case in ("tool", "image") else len(requests),
        tokens=tokens,
        prefix_chars=len(commonprefix([r.system_context for r in requests])),  # noqa: RUF071
        static=static,
        prompt=prompt,
        memory=sum(map(estimate_tokens, focus)),
        page=page,
        other=tokens[-1] - static - prompt,
        protected=protected,
        reads=reads,
        repeated_question=max(0, text.count(_QUESTION) - 1),
        render_ms=round(median(timings), 3),
        monitor_text_bytes=len(text.encode()),
        media_bytes=sum(len(image.data) for image in last.vision_images),
        compact=sum(estimate_tokens(compact_focus(p, _TARGET)) for p in focus),
        json_rows=sum(
            estimate_tokens(json.dumps({"精选消息": p.rows}, ensure_ascii=False)) for p in focus
        ),
    )


def derived(original: OrganRequest) -> None:
    # Hold the decision fixed and isolate the extra costs of image routing and tool fitting.
    buffer = BytesIO()
    Image.new("RGB", (512, 512), "blue").save(buffer, format="PNG")
    image = VisionImage(buffer.getvalue(), "image/png", 1, "蓝色小车")
    print(json.dumps(measure("image", [replace(original, vision_images=(image,))])))
    body = "定位路面转向异常" * 4000
    history = ToolExchange((ToolCall("read_history", "tool", {}),), (ToolResult("tool", body),))
    store = ToolResultStore(300)
    request = replace(original, tool_history=(history,))
    budget = PlannerBudget(_TARGET, _TARGET)
    fitted = budget.fit(request, store, lambda: (*request.tools, result_reader().definition()))
    handle = re.search(r"result-[0-9]+", fitted.tool_history[0].results[0].content)
    assert handle and budget.estimate(fitted) <= _TARGET
    page = json.loads(store.read(ReadToolResult(handle[0], 500, 80)))
    assert page["content"] == body[500:580]
    print(json.dumps(measure("tool", [fitted], 1)))


async def seed_thread(database: Path) -> None:
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("AUREUS_DB_PATH", str(database))
        command.upgrade(_alembic_config(), "head")
    zone = Rover(database)
    try:
        zone.pages[1] = [
            {
                "tid": "rover",
                "uin": 2000,
                "nickname": "Lin",
                "content": "遥控车已经装好",
                "comments": [comment(n, 3000, f"第{n}轮试车", name="Rui") for n in range(1, 5)],
            }
        ]
        [post] = await zone.view()
        assert len(post["messages"]) == 4
    finally:
        zone.close()


async def run(path: Path, case: str) -> None:
    path.mkdir()
    limit = _TARGET if case == "narrow" else None
    config = immediate_config(
        viewport_page_size=10, planner_context_max_tokens=_TARGET, planner_input_limit_tokens=limit
    )
    if case == "dense":
        planner = Organs()
        planner.reply = False
        async with running_heart(path, config, planner) as (heart, store, _, sent):
            for i in range(60):
                row = save(store, "17", f"观察 {i} " + "检查转向" * 40, sender=str(100 + i))
                store.mark_read([row.id])
            heart.on_inbox_message(save(store, "17", _QUESTION, mentioned=True))
            await finish_round(heart)
            assert not sent
            print(json.dumps(measure(case, planner.plans)))
        return
    if case == "thread":
        await seed_thread(path / "aureus.db")
    capture = Capture(case)
    rig = make_rig([], path, None, enabled=False, organs=capture, config=config)
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        if case in ("fifty", "narrow"):
            size = 600 if limit else 40
            rows = [
                rig.timeline.append(
                    "message", f"回忆{i:02d}" + chr(0x4E00 + i) * size, ActorType.USER
                )
                for i in range(50)
            ]
            await heart._focus_memory.record_rule_items(
                rows, reason="观察", scope_label="模型交流", now=NOW
            )
        if case == "scroll":
            for n in range(30):
                rig.timeline.append(
                    "message", f"翻页样本{n}", ActorType.USER, metadata={"channel": "web"}
                )
        assert heart.submit(
            Perception(
                "web", "local", _QUESTION, VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await heart.beat()
        await heart.wait_for_thought()
        assert not rig.sent and capture.requests
        if case == "scroll":
            assert len(capture.requests) == 3
        if limit:
            assert capture.reads and all(
                PlannerBudget().estimate(r) <= limit for r in capture.requests
            )
            page = json.loads(capture.requests[-1].tool_history[-1].results[0].content)
            assert len(page["content"]) == 80 and page["offset"] == 340
        print(json.dumps(measure(case, capture.requests, capture.reads)))
        if case == "text":
            derived(capture.requests[0])
    finally:
        await heart.shut_down()
        rig.ledger.close()
        rig.timeline.close()


async def main() -> None:
    with TemporaryDirectory() as root:
        for case in ("text", "fifty", "dense", "thread", "scroll", "narrow"):
            await run(Path(root) / case, case)


if __name__ == "__main__":
    asyncio.run(main())
