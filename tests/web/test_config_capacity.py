"""Reviewed memo capacity across settings, protected resets and the shared store (D508)."""

import asyncio
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from aureus.agenda.memos import MemoStore
from aureus.common import AureusPaths, ManualClock, RuntimeConfig, load_runtime_config
from aureus.common import sqlite as database
from aureus.heartbeat.live import TOPIC_CONSOLE, LiveEventHub
from aureus.web.api_contracts import RuntimeEditRequest
from aureus.web.config_capacity import MemoCapacity
from aureus.web.config_files import RuntimeUpdate
from aureus.web.core_bridge import SameLoopBridge
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD, NOW

CONFIG = "/api/config"
PREVIEW = f"{CONFIG}/memos/preview"
SINGLE = f"{CONFIG}/restore-default"
BULK = f"{CONFIG}/restore-defaults"
LIMIT = "heartbeat.memos_max_items"


@contextmanager
def opened(
    home: Path,
    *,
    active: int = 3,
    saved: int | None = None,
    count: int = 3,
    runtime: RuntimeConfig | None = None,
) -> Iterator[tuple[ConfigRig, MemoStore, list[str]]]:
    clock = ManualClock(NOW)
    path = AureusPaths(home).database_file
    store = MemoStore(path, clock, max_items=active)
    events: list[str] = []
    live = LiveEventHub()
    live.subscribe(
        lambda event: (
            events.append(str(event.data["section"])) if event.topic == TOPIC_CONSOLE else None
        )
    )
    rig = ConfigRig(home, clock=clock, memos=store, live_hub=live, runtime=runtime)
    try:
        rig.log_in()
        rig.client.headers["Origin"] = "http://testserver"
        configured = active if saved is None else saved
        rig.paths.runtime_config_file.write_text(
            f"[heartbeat]\nmemos_max_items = {configured}\n", encoding="utf-8"
        )
        source = MemoStore(path, clock, max_items=max(active, count))
        for index in range(count):
            source.add_memo(f"合成备忘录 {index}")
        yield rig, store, events
    finally:
        rig.close()


def change(saved: int, target: int, review: dict[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "changes": {"heartbeat": {"memos_max_items": target}},
        "expected": {LIMIT: saved},
        "confirm_retention": True,
    }
    if review is not None:
        body["memo_capacity_snapshot"] = review["snapshot"]
    return body


def test_memo_capacity_confirmation_binds_the_reviewed_rows(tmp_path: Path) -> None:
    with opened(tmp_path) as (rig, store, events):
        client = rig.client
        before = rig.paths.runtime_config_file.read_bytes()
        rows = store.list_memos()
        review = client.post(PREVIEW, json={"max_items": 2}).json()
        assert (review["saved_limit"], review["active_limit"], review["target_limit"]) == (3, 3, 2)
        assert review["count"] == 3
        assert review["candidates"] == client.get("/api/memos").json()["items"][-1:]
        for body in (change(3, 2), {"changes": change(3, 2)["changes"]}):
            result = client.put(CONFIG, json=body)
            assert result.status_code == 409
            assert result.json()["detail"]["code"] == "memo_capacity_review_required"
        assert not events and store.list_memos() == rows
        assert rig.paths.runtime_config_file.read_bytes() == before and store.max_items == 3

        # The same text, order and timestamp still require review of the new revision.
        oldest = rows[-1]
        store.update_memo(oldest.id, oldest.content, revision=oldest.revision)
        refused = client.put(CONFIG, json=change(3, 2, review))
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "memo_capacity_review_required"
        refreshed = client.post(PREVIEW, json={"max_items": 2}).json()
        assert refreshed["snapshot"] != review["snapshot"]
        rig.clock.advance(timedelta(seconds=1))
        store.update_memo(oldest.id, "更新后应保留", revision=2)
        assert client.put(CONFIG, json=change(3, 2, refreshed)).status_code == 409
        assert not events and store.max_items == 3
        assert rig.paths.runtime_config_file.read_bytes() == before
        reviewed = client.post(PREVIEW, json={"max_items": 2}).json()
        assert [row["id"] for row in reviewed["candidates"]] == [rows[1].id]
        accepted = client.put(CONFIG, json=change(3, 2, reviewed))
        assert accepted.json() == {
            "ok": True,
            "changed": [LIMIT],
            "memos_removed": 1,
            "restart_required": False,
        }
        assert store.max_items == load_runtime_config(rig.paths).heartbeat.memos_max_items == 2
        assert [row.id for row in store.list_memos()] == [oldest.id, rows[0].id]
        assert client.get(CONFIG).json()["pending_runtime"] == {}
        assert client.get("/api/overview").json()["memos_max_items"] == 2
        assert client.put(CONFIG, json=change(3, 2, reviewed)).status_code == 409
        assert events == ["config", "memos"]


@pytest.mark.parametrize("bulk", [False, True])
def test_reset_derives_the_default_and_rechecks_both_snapshots(tmp_path: Path, bulk: bool) -> None:
    with opened(tmp_path, active=25, count=25) as (rig, store, events):
        client = rig.client
        before = rig.paths.runtime_config_file.read_bytes()
        original = store.list_memos()
        scope = {"fields": [LIMIT], "protected": True}
        preview = client.post(BULK + "/preview", json=scope).json()
        review = client.post(PREVIEW, json={"restore_default": True}).json()
        assert preview["memo_capacity"] == review
        assert review["target_limit"] == 20
        assert [row["id"] for row in review["candidates"]] == list(range(1, 6))
        for excluded in ({"protected": False}, {**scope, "fields": ["heartbeat.thoughts_enabled"]}):
            assert not client.post(BULK + "/preview", json=excluded).json().get("memo_capacity")
        if bulk:
            route = BULK
            body = {**scope, "snapshot": preview["snapshot"], "password": GOOD}
        else:
            route = SINGLE
            body = rig.reviewed_field(LIMIT)
        assert client.post(route, json={**body, "password": ""}).status_code == 403
        assert client.post(route, json=body).status_code == 409
        body["memo_capacity_snapshot"] = review["snapshot"]
        stale = {"snapshot": "obsolete"} if bulk else {"expected": {LIMIT: 24}}
        assert client.post(route, json={**body, **stale}).status_code == 409
        assert store.list_memos() == original and not events
        store.update_memo(original[-1].id, "被另一处编辑", revision=1)
        assert client.post(route, json=body).status_code == 409
        assert rig.paths.runtime_config_file.read_bytes() == before
        assert store.max_items == 25 and len(store.list_memos()) == 25 and not events
        fresh = client.post(PREVIEW, json={"restore_default": True}).json()
        body["memo_capacity_snapshot"] = fresh["snapshot"]
        restored = client.post(route, json=body)
        assert restored.status_code == 200, restored.text
        assert restored.json()["memos_removed"] == 5 and not restored.json()["restart_required"]
        assert store.max_items == 20 and store.list_memos() == original[:20]
        assert LIMIT not in client.get(CONFIG).json()["pending_runtime"]
        assert client.post(route, json=body).status_code == 409
        assert events == ["config", "memos"] and store.list_memos() == original[:20]


def test_raise_retains_overflow_and_only_explicit_cleanup_removes_it(tmp_path: Path) -> None:
    with opened(tmp_path, active=2, saved=5, count=5) as (rig, store, events):
        client = rig.client
        original = store.list_memos()
        assert client.get(CONFIG).json()["pending_runtime"][LIMIT] == 2
        assert client.put(CONFIG, json=change(5, 3)).json()["memos_removed"] == 0
        assert store.max_items == 3 and events == ["config", "memos"]
        assert store.list_memos() == original and client.get("/api/memos").json()["over_capacity"]
        assert not client.put(CONFIG, json=change(3, 3)).json()["changed"]
        review = client.post(PREVIEW, json={"max_items": 3}).json()
        extra = {"changes": {"log_level": "DEBUG"}, "memo_capacity_snapshot": review["snapshot"]}
        assert client.put(CONFIG, json=extra).status_code == 409
        assert client.put(CONFIG, json={"changes": extra["changes"]}).json()["restart_required"]
        assert client.get(CONFIG).json()["pending_runtime"] == {"log_level": "INFO"}
        assert store.list_memos() == original
        before = rig.paths.runtime_config_file.read_bytes()
        body = change(3, 3, review)
        del body["confirm_retention"]
        result = client.put(CONFIG, json=body)
        assert result.json() == {
            "ok": True,
            "changed": [],
            "restart_required": False,
            "memos_removed": 2,
        }
        assert rig.service.restart_required and store.list_memos() == original[:3]
        assert not client.get("/api/memos").json()["over_capacity"]
        assert client.put(CONFIG, json=body).status_code == 409
        assert rig.paths.runtime_config_file.read_bytes() == before
        assert events == ["config", "memos", "config", "memos"]


@pytest.mark.parametrize("saved", [2, 4])
def test_normal_save_at_the_active_limit_keeps_all_rows(tmp_path: Path, saved: int) -> None:
    with opened(tmp_path, active=3, saved=saved, count=4) as (rig, store, events):
        original = store.list_memos()
        assert rig.client.put(CONFIG, json=change(saved, 3)).status_code == 200
        assert events == ["config"] and store.list_memos() == original
        assert not rig.service.restart_required


def test_reduction_of_active_limit_rechecks_saved_value_even_for_empty_diff(tmp_path: Path) -> None:
    with opened(tmp_path, active=4, saved=3, count=4) as (rig, store, events):
        client = rig.client
        original = store.list_memos()
        assert client.get(CONFIG).json()["pending_runtime"] == {LIMIT: 4}
        review = client.post(PREVIEW, json={"max_items": 3}).json()
        path = rig.paths.runtime_config_file
        path.write_text("[heartbeat]\nmemos_max_items = 2\n", encoding="utf-8")
        before = path.read_bytes()
        stale = client.put(CONFIG, json=change(3, 3, review))
        assert stale.status_code == 409
        assert stale.json()["detail"]["code"] == "memo_capacity_review_required"
        assert client.put(CONFIG, json=change(2, 3, review)).status_code == 409
        assert client.put(CONFIG, json=change(2, 2)).status_code == 409
        fresh = client.post(PREVIEW, json={"max_items": 2}).json()
        body = change(2, 2, fresh)
        assert client.put(CONFIG, json={**body, "confirm_retention": False}).status_code == 409
        assert client.put(CONFIG, json={**body, "expected": None}).status_code == 409
        assert store.max_items == 4 and store.list_memos() == original and not events
        accepted = client.put(CONFIG, json=body).json()
        assert accepted["changed"] == [] and accepted["memos_removed"] == 2
        assert store.max_items == 2 and store.list_memos() == original[:2]
        assert path.read_bytes() == before and events == ["memos"]
        assert not rig.service.restart_required


def test_reduction_with_no_removals_rechecks_count_and_entire_submission(tmp_path: Path) -> None:
    with opened(tmp_path, count=0) as (rig, store, events):
        client = rig.client
        before = rig.paths.runtime_config_file.read_bytes()
        review = client.post(PREVIEW, json={"max_items": 2}).json()
        assert review["count"] == 0 and review["candidates"] == []
        store.add_memo("仍然无需清理")
        assert client.put(CONFIG, json=change(3, 2, review)).status_code == 409
        fresh = client.post(PREVIEW, json={"max_items": 2}).json()
        body = change(3, 2, fresh)
        body["changes"]["diary"] = {"write_after_hour": 99}
        body["expected"]["diary.write_after_hour"] = rig.service.runtime.diary.write_after_hour
        assert client.put(CONFIG, json=body).status_code == 422
        assert rig.paths.runtime_config_file.read_bytes() == before and not events
        body["changes"]["diary"]["write_after_hour"] = 5
        result = client.put(CONFIG, json=body).json()
        assert result["memos_removed"] == 0 and not result["restart_required"]
        assert not client.get(CONFIG).json()["pending_runtime"]
        assert rig.service.runtime.diary.write_after_hour == 5
        assert events == ["config", "memos"] and store.max_items == 2


def test_memo_access_is_rechecked_for_preview_and_confirmation(tmp_path: Path) -> None:
    with opened(tmp_path) as (rig, store, events):
        client = rig.client
        target = {"max_items": 2}
        for invalid in (True, None, 0, 101, "2", 2.5):
            assert client.post(PREVIEW, json={"max_items": invalid}).status_code == 422
            assert client.put(CONFIG, json={"changes": {"heartbeat": invalid}}).status_code == 422
        assert client.put(CONFIG, json={"changes": {LIMIT: 2}}).status_code == 422
        review = client.post(PREVIEW, json=target).json()
        body = change(3, 2, review)
        foreign = {"Origin": "https://other.invalid"}
        assert client.post(PREVIEW, headers=foreign, json=target).status_code == 403
        assert client.put(CONFIG, headers=foreign, json=body).status_code == 403
        store.enabled = False
        for result in (client.post(PREVIEW, json=target), client.put(CONFIG, json=body)):
            assert result.status_code == 409 and "合成备忘录" not in result.text
        store.enabled = True
        rig.sessions.revoke_all()
        assert client.post(PREVIEW, json=target).status_code == 401
        assert client.put(CONFIG, json=body).status_code == 401
        assert len(store.list_memos()) == store.max_items == 3 and not events


@pytest.mark.parametrize("policy", [{"roleplay_mode": True}, {"memos_enabled": False}])
def test_memo_capacity_respects_loaded_permissions(tmp_path: Path, policy: dict[str, bool]) -> None:
    runtime = RuntimeConfig.model_validate({"heartbeat": policy})
    with opened(tmp_path, active=25, runtime=runtime) as (rig, store, events):
        client = rig.client
        original = store.list_memos()
        before = rig.paths.runtime_config_file.read_bytes()
        for result in (
            client.post(PREVIEW, json={"max_items": 1}),
            client.post(BULK + "/preview", json={"protected": True}),
            client.put(CONFIG, json=change(25, 1, {"snapshot": "stale"})),
        ):
            assert result.status_code == 409 and "合成备忘录" not in result.text
        assert store.list_memos() == original and store.max_items == 25 and not events
        assert rig.paths.runtime_config_file.read_bytes() == before


@pytest.mark.parametrize("confirm", [False, True])
def test_access_revoked_during_review_or_queued_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, confirm: bool
) -> None:
    with opened(tmp_path) as (rig, store, events):
        client = rig.client
        original = store.list_memos()
        before = rig.paths.runtime_config_file.read_bytes()
        review = client.post(PREVIEW, json={"max_items": 2}).json()
        read = rig.service.read_runtime

        def revoke_during_read() -> tuple[bool, RuntimeConfig]:
            result = read()
            rig.sessions.revoke_all()
            return result

        monkeypatch.setattr(rig.service, "read_runtime", revoke_during_read)
        if confirm:
            response = client.put(CONFIG, json=change(3, 2, review))
        else:
            response = client.post(PREVIEW, json={"max_items": 2})
        assert response.status_code == 401 and "合成备忘录" not in response.text
        assert store.list_memos() == original and store.max_items == 3 and not events
        assert rig.paths.runtime_config_file.read_bytes() == before


def test_memo_database_unavailable_at_preview_or_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with opened(tmp_path) as (rig, store, events):
        client = rig.client
        original = store.list_memos()
        before = rig.paths.runtime_config_file.read_bytes()
        review = client.post(PREVIEW, json={"max_items": 2}).json()

        def failed_read(*args: Any, **kwargs: Any) -> sqlite3.Connection:
            raise sqlite3.OperationalError("synthetic private detail")

        with monkeypatch.context() as patch:
            patch.setattr("aureus.agenda.memos.open_connection", failed_read)
            for result in (
                client.post(PREVIEW, json={"max_items": 2}),
                client.put(CONFIG, json=change(3, 2, review)),
            ):
                assert result.status_code == 503 and "重新预览" in result.json()["detail"]
                assert "synthetic private detail" not in result.text
        assert store.list_memos() == original and store.max_items == 3 and not events
        assert rig.paths.runtime_config_file.read_bytes() == before


@pytest.mark.parametrize("failure", ["replace", "commit", "notify"])
def test_interruption_preserves_committed_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    with opened(tmp_path, active=5, count=5) as (rig, store, events):
        client = rig.client
        review = client.post(PREVIEW, json={"max_items": 2}).json()
        original = store.list_memos()
        rejected_commits: list[bool] = []
        if failure == "replace":

            def fail_file(*args: Any) -> None:
                raise OSError("synthetic failure")

            monkeypatch.setattr("aureus.common.toml_edit.replace_bytes", fail_file)
        elif failure == "commit":
            connect = database.open_connection

            def deny_commit(*args: Any, **kwargs: Any) -> sqlite3.Connection:
                connection = connect(*args, **kwargs)
                deleting = False

                def authorize(code: int, name: str | None, *_: object) -> int:
                    nonlocal deleting
                    if code == sqlite3.SQLITE_DELETE and name == "memos":
                        deleting = True
                    if deleting and code == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                        rejected_commits.append(True)
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                connection.set_authorizer(authorize)
                return connection

            monkeypatch.setattr(database, "open_connection", deny_commit)
        else:
            publish = LiveEventHub.publish

            def fail_notify(self: LiveEventHub, event: Any) -> None:
                publish(self, event)
                if event.topic == TOPIC_CONSOLE:
                    raise RuntimeError("synthetic failure")

            monkeypatch.setattr(LiveEventHub, "publish", fail_notify)
        response = client.put(CONFIG, json=change(5, 2, review))
        saved = load_runtime_config(rig.paths).heartbeat.memos_max_items
        assert saved == store.max_items == (5 if failure == "replace" else 2)
        assert not rig.service.restart_required
        reopened = MemoStore(rig.paths.database_file, rig.clock, max_items=saved)
        if failure == "replace":
            assert response.status_code == 500 and not events
            assert reopened.list_memos() == original
        elif failure == "commit":
            assert response.status_code == 500 and rejected_commits == [True]
            detail = response.json()["detail"]
            assert detail["code"] == "memo_cleanup_incomplete"
            assert detail["saved_limit"] == detail["active_limit"] == 2
            assert client.get("/api/memos").json()["over_capacity"]
            assert events == ["config", "memos"] and reopened.list_memos() == original
        else:
            assert response.status_code == 200 and response.json()["memos_removed"] == 3
            assert events == ["config", "memos"] and reopened.list_memos() == original[:2]


@pytest.mark.asyncio
async def test_cancellation_holds_the_settings_lock_through_notification(tmp_path: Path) -> None:
    with opened(tmp_path) as (rig, store, events):
        review = rig.client.post(PREVIEW, json={"max_items": 2}).json()
        submission = RuntimeEditRequest.model_validate(change(3, 2, review))
        entered, release = Event(), Event()
        service = rig.service
        capacity = MemoCapacity(service, lambda: None, events.append, SameLoopBridge())

        def save() -> tuple[dict[str, Any], RuntimeUpdate]:
            database.ensure_not_in_write_transaction(rig.paths.database_file, "settings")
            entered.set()
            assert release.wait(5)
            update = service.write_runtime(submission.changes, expected=submission.expected)
            return {"changed": [LIMIT]}, update

        async def submit() -> None:
            async with service.write_lock:
                await capacity.commit(submission, save)

        task = asyncio.create_task(submit())
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            task.cancel()
            await asyncio.sleep(0)
            assert service.write_lock.locked() and not events
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not service.write_lock.locked() and events == ["config", "memos"]
        assert len(store.list_memos()) == store.max_items == 2
