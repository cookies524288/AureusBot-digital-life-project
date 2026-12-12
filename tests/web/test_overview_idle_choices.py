"""总览只显示未完念头摘要和最新仲裁结果（D343）。"""

from pathlib import Path

from pytest import MonkeyPatch

from aureus.agenda.open_loops import OpenLoopDraft, OpenLoopStore
from aureus.common import AureusPaths
from aureus.core.migrations import prepare_database
from aureus.heartbeat.impulse_arbiter import ImpulseKind, LastImpulseSnapshot
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.open_loop_runtime import OpenLoopRuntime
from tests.web.test_timeline_api import Rig


def test_idle_choices_project_public_fields_and_refresh_during_cached_overview(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    rig = Rig(tmp_path, overview_snapshot_cache_enabled=True)
    try:
        rig.log_in()
        first = rig.client.get("/api/overview")
        assert first.status_code == 200
        assert first.json()["open_loops"] == []
        assert first.json()["thought_todos"] == []
        assert first.json()["last_impulse"] is None

        loops: list[dict[str, object]] = [
            {
                "id": index,
                "title": "练习画速写",
                "kind": "personal",
                "passion": 0.7,
                "due_at": None,
                "detail": "synthetic-private-chat-body",
                "target_scope": "closed",
            }
            for index in range(1, 7)
        ]
        impulse = LastImpulseSnapshot(
            ImpulseKind.OPEN_LOOP,
            "推进未完之事",
            0.7,
            ImpulseKind.REMINISCE,
            rig.clock.now(),
            "仍然想画速写",
        )

        async def idle_choices_snapshot() -> tuple[list[dict[str, object]], LastImpulseSnapshot]:
            return loops, impulse

        monkeypatch.setattr(
            rig.heartbeat, "idle_choices_snapshot", idle_choices_snapshot, raising=False
        )
        second = rig.client.get("/api/overview")
        assert second.status_code == 200
        body = second.json()
        assert body["stale"] is True
        assert [item["id"] for item in body["open_loops"]] == [1, 2, 3, 4, 5]
        assert body["open_loops"][0] == {
            "id": 1,
            "title": "练习画速写",
            "kind": "personal",
            "passion": 0.7,
            "due_at": None,
        }
        assert "synthetic-private-chat-body" not in second.text
        assert body["last_impulse"] == {
            "kind": "open_loop",
            "label": "推进未完之事",
            "score": 0.7,
            "runner_up_kind": "reminisce",
            "decided_at": impulse.decided_at.isoformat().replace("+00:00", "Z"),
            "reason": "仍然想画速写",
        }
    finally:
        rig.close()


def test_overview_shows_public_and_authorized_titles_without_private_details(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    rig = Rig(tmp_path)
    try:
        rig.log_in()
        paths = AureusPaths(tmp_path / "open-loops")
        prepare_database(paths, rig.clock)
        store = OpenLoopStore(paths.database_file, rig.clock)
        runtime = OpenLoopRuntime(store)
        allowed = ConversationKey("qq", "test-bot", "private", "allowed-test-peer")
        denied = ConversationKey("qq", "test-bot", "private", "denied-test-peer")
        public = store.add(
            OpenLoopDraft("流星雨的来源", "share", "exploration", detail="finding:7")
        )
        private = store.add(
            OpenLoopDraft(
                "合成会话私密标题",
                "share",
                "subagent",
                detail="合成会话私密正文",
                target_scope=allowed.language_scope_key(),
            )
        )
        inaccessible = store.add(
            OpenLoopDraft(
                "合成无授权会话标题",
                "share",
                "subagent",
                target_scope=denied.language_scope_key(),
            )
        )
        assert public is not None and private is not None and inaccessible is not None

        visible_todos = [
            store.add(
                OpenLoopDraft(
                    f"合成待办{importance}",
                    "follow_up",
                    "reflection",
                    intent="ask",
                    importance=importance,
                    thought_record_id=43,
                    detail="记得那次聊过望远镜。",
                    target_scope=allowed.language_scope_key(),
                )
            )
            for importance in (2, 5)
        ]
        denied_todo = store.add(
            OpenLoopDraft(
                "合成隐藏待办",
                "share",
                "reflection",
                intent="say",
                importance=4,
                thought_record_id=48,
                detail="合成隐藏独白",
                target_scope=denied.language_scope_key(),
            )
        )
        assert denied_todo is not None
        internal_todo = store.add(
            OpenLoopDraft(
                "合成仅供回想待办",
                "share",
                "reflection",
                intent="say",
                importance=1,
                thought_record_id=49,
                detail="来自旧素材的独白",
                internal_only=True,
            )
        )
        assert internal_todo is not None

        async def idle_choices_snapshot() -> tuple[list[dict[str, object]], None]:
            return await runtime.overview(lambda key: key == allowed), None

        monkeypatch.setattr(
            rig.heartbeat, "idle_choices_snapshot", idle_choices_snapshot, raising=False
        )
        response = rig.client.get("/api/overview")
        assert response.status_code == 200
        summaries = {item["id"]: item for item in response.json()["open_loops"]}
        assert summaries == {
            public.id: {
                "id": public.id,
                "title": public.title,
                "kind": "share",
                "passion": 0.7,
                "due_at": None,
            },
            private.id: {
                "id": private.id,
                "title": private.title,
                "kind": "share",
                "passion": 0.7,
                "due_at": None,
            },
        }
        assert inaccessible.title not in response.text
        assert private.detail not in response.text
        todos = response.json()["thought_todos"]
        assert [todo["id"] for todo in todos] == [
            todo.id for todo in reversed(visible_todos) if todo is not None
        ] + [internal_todo.id]
        assert [todo["importance"] for todo in todos] == [5, 2, 1]
        assert todos[-1]["target"] == "仅供自己回想"
        assert todos[-1]["thought_excerpt"] == internal_todo.detail
        assert todos[0]["thought_excerpt"] == "记得那次聊过望远镜。"
        assert todos[0]["thought_record_id"] == 43
        assert todos[0]["target"] == "私聊 allowed-test-peer"
        assert denied_todo.title not in response.text and denied_todo.detail not in response.text
    finally:
        rig.close()
