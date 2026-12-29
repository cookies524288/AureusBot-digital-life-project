"""Overview projects authorized short-term thoughts, memos, and latest impulse (D343, D501)."""

from pathlib import Path

from pytest import MonkeyPatch

from aureus.agenda.memos import MemoStore
from aureus.agenda.thoughts import ThoughtDraft, ThoughtStore
from aureus.common import AureusPaths
from aureus.core.migrations import prepare_database
from aureus.heartbeat.impulse_arbiter import ImpulseKind, LastImpulseSnapshot
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.thought_runtime import ThoughtRuntime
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
        assert first.json()["thoughts"] == []
        assert first.json()["memos"] == []
        assert first.json()["memos_enabled"] is False
        assert first.json()["last_impulse"] is None

        thoughts: list[dict[str, object]] = [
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
            ImpulseKind.THOUGHT,
            "推进念头",
            0.7,
            ImpulseKind.REMINISCE,
            rig.clock.now(),
            "仍然想画速写",
        )

        async def idle_choices_snapshot() -> tuple[list[dict[str, object]], LastImpulseSnapshot]:
            return thoughts, impulse

        monkeypatch.setattr(
            rig.heartbeat, "idle_choices_snapshot", idle_choices_snapshot, raising=False
        )
        second = rig.client.get("/api/overview")
        assert second.status_code == 200
        body = second.json()
        assert body["stale"] is True
        assert [item["id"] for item in body["thoughts"]] == [1, 2, 3, 4, 5]
        assert body["thoughts"][0] == {
            "id": 1,
            "title": "练习画速写",
            "kind": "personal",
            "passion": 0.7,
            "due_at": None,
        }
        assert "synthetic-private-chat-body" not in second.text
        assert body["last_impulse"] == {
            "kind": "thought",
            "label": "推进念头",
            "score": 0.7,
            "runner_up_kind": "reminisce",
            "decided_at": impulse.decided_at.isoformat().replace("+00:00", "Z"),
            "reason": "仍然想画速写",
        }
    finally:
        rig.close()


def test_overview_shows_public_and_authorized_thoughts_and_memos(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    paths = AureusPaths(tmp_path / "thoughts")
    prepare_database(paths, Rig(tmp_path / "clock").clock)
    rig = Rig(tmp_path)
    try:
        rig.log_in()
        store = ThoughtStore(paths.database_file, rig.clock)
        runtime = ThoughtRuntime(store)
        memo_store = MemoStore(paths.database_file, rig.clock)
        allowed = ConversationKey("qq", "test-bot", "private", "allowed-test-peer")
        denied = ConversationKey("qq", "test-bot", "private", "denied-test-peer")
        public = store.add_thought(
            ThoughtDraft("流星雨的来源", "share", "exploration", detail="finding:7")
        )
        private = store.add_thought(
            ThoughtDraft(
                "合成会话私密标题",
                "share",
                "subagent",
                detail="合成会话私密正文",
                target_scope=allowed.language_scope_key(),
            )
        )
        inaccessible = store.add_thought(
            ThoughtDraft(
                "合成无授权会话标题",
                "share",
                "subagent",
                target_scope=denied.language_scope_key(),
            )
        )
        assert public is not None and private is not None and inaccessible is not None
        saved_memo = memo_store.add_memo("跟进合成任务")

        async def idle_choices_snapshot() -> tuple[list[dict[str, object]], None]:
            return await runtime.overview_thoughts(lambda key: key == allowed), None

        monkeypatch.setattr(
            rig.heartbeat, "idle_choices_snapshot", idle_choices_snapshot, raising=False
        )
        response = rig.client.get("/api/overview")
        assert response.status_code == 200
        summaries = {item["id"]: item for item in response.json()["thoughts"]}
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
        assert saved_memo.content not in response.text
    finally:
        rig.close()
