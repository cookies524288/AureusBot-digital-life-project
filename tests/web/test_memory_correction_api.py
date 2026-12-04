"""维护者只能用当前授权回滚可见的纠错操作。"""

import httpx
import pytest
from alembic import command
from fastapi import FastAPI, HTTPException, Request

from aureus.common.write_queue import DatabaseWriteQueue
from aureus.core.migrations import _alembic_config
from aureus.memory import SummaryScope, parse_delta
from aureus.web.memory_lifecycle_api import register_memory_lifecycle_routes
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig

_PATH = "/api/resources/memory/corrections"
_ORIGIN = "http://testserver"
_ID_HEADERS = {"authorization": "maintainer"}
_HEADERS = {**_ID_HEADERS, "origin": _ORIGIN}


@pytest.mark.asyncio
async def test_maintainer_rolls_back_visible_correction_and_conflicts(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0004_hybrid_memory")
    queue = DatabaseWriteQueue(rig.path)
    rig.index._write_queue = queue
    try:
        for offset, text, place, replaces in (
            (1, "我目前住在晴桂巷。", "晴桂巷", None),
            (3, "我搬到梧桐路。", "梧桐路", 1),
            (5, "我搬到青松路。", "青松路", 2),
        ):
            identifier = f"m{offset}"
            rig.add(identifier, text)
            rig.add(f"m{offset + 1}", "合成上下文")
            window = rig.window()
            delta = parse_delta(_answer(place, text, message=identifier, replaces=replaces), window)
            assert await rig.index.async_commit_summary(window, delta, rig.source.check_window)

        async def token(request: Request) -> str:
            if request.headers.get("authorization") != "maintainer":
                raise HTTPException(401)
            return "maintainer"

        visible = True
        active = True
        changes: list[str] = []

        def allowed(scope: SummaryScope) -> bool:
            return visible and scope == rig.scope

        app = FastAPI()
        register_memory_lifecycle_routes(
            app,
            token,
            rig.index,
            lambda request: request.headers.get("origin") == _ORIGIN,
            lambda _token: active,
            allowed,
            changes.append,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=_ORIGIN
        ) as client:
            assert (await client.get(_PATH)).status_code == 401
            assert (
                await client.get(_PATH, headers={**_HEADERS, "origin": "http://elsewhere"})
            ).status_code == 403
            listing = await client.get(_PATH, headers=_ID_HEADERS)
            assert listing.status_code == 200 and listing.headers["cache-control"] == "no-store"
            assert listing.json()["total"] == 2
            newest, older = listing.json()["items"]
            assert set(newest) == {
                "operation_id",
                "status",
                "created_at",
                "rolled_back_at",
                "can_rollback",
            }
            assert newest["can_rollback"] and not older["can_rollback"]
            rollback = f"{_PATH}/{newest['operation_id']}/rollback"
            conflict = f"{_PATH}/{older['operation_id']}/rollback"
            assert (await client.post(rollback, headers=_ID_HEADERS)).status_code == 403
            visible = False
            assert (await client.get(_PATH, headers=_ID_HEADERS)).json()["items"] == []
            assert (await client.post(rollback, headers=_HEADERS)).status_code == 404
            visible, active = True, False
            assert (await client.post(rollback, headers=_HEADERS)).status_code == 404
            active = True
            assert (await client.post(conflict, headers=_HEADERS)).status_code == 409
            result = await client.post(rollback, headers=_HEADERS)
            assert result.json() == {"rolled_back": True}
            assert (await client.post(rollback, headers=_HEADERS)).status_code == 409
            records = (await client.get(_PATH, headers=_ID_HEADERS)).json()["items"]
            assert records[0]["status"] == "rolled_back" and records[1]["can_rollback"]
        assert changes == ["memory"]
        [entry] = rig.index.search_graph_recall(("阿青",), 3, summary_scope=rig.scope)
        assert entry.text == "阿青：居住地点是梧桐路。"
    finally:
        queue.close()
