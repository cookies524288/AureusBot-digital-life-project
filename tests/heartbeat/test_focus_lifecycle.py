"""focus 审阅在关闭和急停时遵守后台任务生命周期。"""

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from aureus.heartbeat.pseudo_cli import ViewportPage
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["shutdown", "halt", "external_halt"])
async def test_focus_review_is_deduplicated_and_cancelled(tmp_path: Path, stop: str) -> None:
    entered = asyncio.Event()
    cancelled = asyncio.Event()
    calls: list[OrganRequest] = []

    class SlowFocus(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "working_memory_focus"
            calls.append(request)
            entered.set()
            try:
                await asyncio.Future[None]()
            finally:
                cancelled.set()
            raise AssertionError("审阅器官应随心跳停止")

    rig = make_rig([], tmp_path, None, organs=SlowFocus(None))
    heart = rig.heartbeat
    heart.update_available_organs(frozenset({"focus"}))
    record = await rig.timeline.async_append(
        "message", "一条待审消息", ActorType.PERSON, visibility=VisibilityScope.PRIVATE
    )
    page = ViewportPage("测试会话", 0, 1, False, False, 0, None, (record,))
    try:
        heart._navigation.pages.review_page(page)
        await asyncio.wait_for(entered.wait(), timeout=1)
        heart._navigation.pages.review_page(page)
        assert len(heart._focus_tasks) == 1
        if stop == "shutdown":
            await heart.shut_down()
        else:
            if stop == "halt":
                heart.halt("测试急停")
            else:
                heart._emergency_stop.engage("测试外部急停")
            await heart.beat()
        assert cancelled.is_set()
        assert len(calls) == 1
        assert not heart._focus_tasks
        assert not heart._navigation.pages._focus_review_ids
        assert heart.focus_memory_store.unseen([record.id]) == [record.id]
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_review_pages_with_same_id_and_different_sources(tmp_path: Path) -> None:
    seen: list[str] = []
    release = asyncio.Event()

    class SlowFocus(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            [item] = json.loads(request.prompt)["messages"]
            seen.append(item["source_kind"])
            await release.wait()
            return OrganResponse(request.organ_id, '{"items": []}')

    rig = make_rig([], tmp_path, None, organs=SlowFocus(None))
    heart = rig.heartbeat
    heart.update_available_organs(frozenset({"focus"}))
    record = await rig.timeline.async_append("message", "本地消息", ActorType.PERSON)
    page = ViewportPage("本地", 0, 1, False, False, 0, None, (record,))
    inbox_record = record.model_copy(
        update={"metadata": {"source_kind": "inbox"}, "content": "群消息"}
    )
    inbox_page = replace(page, scope_label="群", messages=(inbox_record,))
    try:
        for view in (page, inbox_page, inbox_page):
            heart._navigation.pages.review_page(view)
        assert len(heart._focus_tasks) == 2
        release.set()
        await asyncio.gather(*heart._focus_tasks)
        assert sorted(seen) == ["inbox", "timeline"]
        assert not heart._navigation.pages._focus_review_ids
    finally:
        release.set()
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()
