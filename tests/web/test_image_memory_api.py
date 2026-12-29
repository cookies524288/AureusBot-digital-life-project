"""T11. Exercise the signed-in resource routes with real local image owners."""

import asyncio
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aureus.common import AureusPaths, RuntimeConfig
from aureus.heartbeat.live import TOPIC_RESOURCES, LiveEvent
from aureus.memory import MemoryIndex
from aureus.memory.image_occurrences import ImageWitness
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import BudgetExceededError
from aureus.timeline import TimelineDatabase
from aureus.web.config_files import ConfigService
from aureus.web.server import create_app_from_context
from tests.heartbeat.test_image_history import Archive, _drain
from tests.heartbeat.test_image_memory_work import _A
from tests.memory.test_image_interop import _bundle
from tests.web.test_timeline_api import GOOD, Rig

_ROOT = "/api/resources/image-memory"
_ITEMS = _ROOT + "/items"
_WORK = _ROOT + "/work"
_HISTORY = _ROOT + "/history"
_OBSERVATIONS = _ROOT + "/observations"
_PREVIEW = _ROOT + "/changes/preview"
_APPLY = _ROOT + "/changes/apply"
_ORIGIN = {"origin": "http://testserver"}
_LIMITS = {"recognition": 0, "summary": 0, "vector": 0}


class Console:
    def __init__(self, tmp_path: Path) -> None:
        self.archive = Archive(tmp_path)
        self.allowed = {"group"}
        self.web = Rig(
            tmp_path,
            allows=lambda key: key.kind in self.allowed,
            config_files=ConfigService(AureusPaths(tmp_path / "config"), RuntimeConfig()),
        )
        context = self.web.context
        stores = replace(
            context.stores,
            inbox_store=self.archive.store,
            resource_images=self.archive.index,
            resource_database=self.archive.store.db_path,
        )
        services = replace(context.services, image_history=self.archive.service)
        app = create_app_from_context(replace(context, stores=stores, services=services))
        self.client = TestClient(app, client=("127.0.0.1", 50000), headers=_ORIGIN)

    def login(self) -> None:
        assert self.client.post("/api/login", json={"password": GOOD}).is_success


@pytest.fixture
def console(tmp_path: Path) -> Iterator[Console]:
    instance = Console(tmp_path)
    try:
        with instance.client:
            yield instance
    finally:
        instance.web.close()


def test_authorized_image_management(console: Console) -> None:
    client = console.client
    archive = console.archive
    archive.worker.attach(archive.archive)
    archive.put("first", note=_A)
    archive.put("second", data="first")
    archive.put("private", data="first", private=True, note=_A)
    asyncio.run(archive.worker.run_slice())
    logged_out = client.get(_ITEMS)
    assert logged_out.status_code == 401 and logged_out.headers["cache-control"] == "no-store"
    console.login()
    response = client.get(_ITEMS)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    page = response.json()
    assert page["total"] == 1
    assert page["counts"]["occurrences"] == 2
    item = page["items"][0]
    assert item["available"] and item["occurrences"] == 2
    detail = f"{_ITEMS}/{item['handle']}"
    first = client.get(detail, params={"limit": 1}).json()
    assert first["total"] == 2 and first["next_offset"] == 1
    row = first["items"][0]
    assert row["occurrence"] == row["handle"]
    body = {
        "operation": "add",
        "occurrence": row["handle"],
        "text": "  补充说明  ",
        "expected_revision": row["revision"],
    }
    assert client.post(_OBSERVATIONS, json=body | {"text": " "}).status_code == 422
    assert (
        client.post(
            _OBSERVATIONS, json=body, headers={"origin": "https://example.invalid"}
        ).status_code
        == 403
    )
    assert (
        client.post(_OBSERVATIONS, json=body | {"expected_revision": first["revision"]}).status_code
        == 409
    )
    archive.worker.config = archive.worker.config.model_copy(update={"image_write_enabled": False})
    events: list[LiveEvent] = []
    unsubscribe = console.web.context.core.live_hub.subscribe(events.append)
    added = client.post(_OBSERVATIONS, json=body)
    assert added.status_code == 200, added.text
    assert client.post(_OBSERVATIONS, json=body).status_code == 409
    unsubscribe()
    assert events == [LiveEvent(TOPIC_RESOURCES, {"resource": "memory"})]
    assert client.get(_ITEMS, params={"q": "补充说明"}).json()["total"] == 1
    correction = body | {
        "operation": "correct",
        "observation": added.json()["handle"],
        "expected_revision": added.json()["revision"],
        "text": "纠正后",
    }
    assert client.post(_OBSERVATIONS, json=correction).is_success
    assert client.get(_ITEMS, params={"q": "补充说明"}).json()["total"] == 0
    notes = client.get(detail, params={"section": "observations"}).json()["items"]
    assert [r["state"] for r in notes[:2]] == ["active", "superseded"]
    assert notes[1]["superseded_by"] == notes[0]["handle"]
    source = client.get(f"{_ITEMS}/{row['handle']}").json()["item"]
    media = f"/api/resources/media/{source['thumbnail']}?kind=image_memory"
    original = client.get(media)
    assert original.is_success and original.headers["cache-control"] == "no-store"
    change = {
        "target": "occurrence",
        "handles": [row["handle"]],
        "action": "disable",
        "expected_revision": source["revision"],
    }
    preview = client.post(_PREVIEW, json=change)
    assert preview.status_code == 200, preview.text
    review = preview.json()
    apply = change | {"reference": review["reference"], "counts": review["counts"]}
    assert (
        client.post(_APPLY, json=apply | {"counts": review["counts"] | {"links": 7}}).status_code
        == 409
    )
    assert client.post(_APPLY, json=apply).is_success
    assert client.get(media).status_code == 404
    assert client.get(_ITEMS, params={"state": "disabled"}).json()["total"] == 1
    assert client.get(_ITEMS, params={"q": "纠正后"}).json()["total"] == 0
    console.allowed.clear()
    assert client.get(detail).status_code == 404
    assert client.get(_ITEMS).json()["total"] == 0
    assert client.post(_APPLY, json=apply).status_code == 404


def test_history_approval_and_control(console: Console) -> None:
    client = console.client
    archive = console.archive
    archive.put("public")
    archive.put("private", private=True)
    console.login()
    work = client.get(_WORK)
    assert work.is_success, work.text
    assert work.json()["total"] == 0
    [choice] = work.json()["conversations"]
    body = {
        "mode": "selected",
        "conversation": choice["key"],
        "tier": 1,
        "kinds": ["image"],
        "limits": _LIMITS,
    }
    review = client.post(_HISTORY + "/preview", json=body)
    assert review.is_success, review.text
    plan = review.json()
    assert plan["eligible"] == 1
    start = {
        "reference": plan["reference"],
        "tier": 1,
        "limits": _LIMITS,
        "confirmed_count": 1,
        "intent": "start_image_history",
    }
    response = client.post(_HISTORY + "/start", json=start)
    assert response.is_success, response.text
    job = response.json()
    assert job["state"] == "running"
    path = f"{_HISTORY}/{job['key']}"
    for action in ("pause", "resume", "cancel"):
        updated = client.post(path + "/" + action, json={"revision": job["revision"]})
        assert updated.is_success, updated.text
        assert (
            client.post(path + "/" + action, json={"revision": job["revision"]}).status_code == 409
        )
        job = updated.json()
    assert not archive.calls


def test_same_asset_explicit_selection_and_expired_references(console: Console) -> None:
    client = console.client
    archive = console.archive
    archive.worker.attach(archive.archive)
    for key in ("left", "middle", "right"):
        archive.put(key, data="same")
    archive.put("hidden", private=True, data="same")
    archive.put("another")
    while archive.worker.due():
        asyncio.run(archive.worker.run_slice())
    console.login()
    response = client.get(_ITEMS, params={"limit": 1}).json()
    assert response["total"] == 2 and response["next_offset"] == 1
    page = client.get(_ITEMS, params={"offset": 1, "limit": 1}).json()
    assert response["revision"] == page["revision"]
    assert page["items"][0]["occurrences"] == 3
    assert client.get(_ITEMS, params={"view": "occurrences"}).json()["total"] == 4
    params = {
        "source": "received",
        "kind": "image",
        "availability": "available",
        "conversation": page["conversations"][0]["key"],
        "sender": page["senders"][0]["key"],
        "state": "active",
    }
    assert client.get(_ITEMS, params=params).json()["counts"] == page["counts"]
    assert client.get(_ITEMS, params={"before_date": "1980-01-01"}).json()["total"] == 0
    assert client.get(_ITEMS, params={"from_date": "1980-01-01"}).json()["total"] == 2
    for invalid in (
        {"limit": 101},
        {"offset": -1},
        {"extra": "yes"},
        {"q": "x" * 257},
        {"from_date": "2026-01-02", "before_date": "2026-01-01"},
    ):
        assert client.get(_ITEMS, params=invalid).status_code == 422
    item = page["items"][0]
    detail = _ITEMS + "/" + item["handle"]
    rows = [client.get(detail, params={"offset": i, "limit": 1}).json()["items"][0] for i in (0, 2)]
    assert rows[0]["handle"] != rows[1]["handle"]
    selection = {
        "handles": [r["handle"] for r in rows],
        "target": "asset_selection",
        "action": "remove",
        "expected_revision": item["revision"],
    }
    assert (
        client.post(
            _PREVIEW, json=selection | {"expected_revision": rows[0]["revision"]}
        ).status_code
        == 409
    )
    preview = client.post(_PREVIEW, json=selection)
    assert preview.is_success, preview.text
    impact = preview.json()
    assert impact["counts"]["occurrences"] == 2
    assert impact["counts"]["surviving_occurrences"] == 1
    change = selection | {
        "expected_revision": impact["revision"],
        "reference": impact["reference"],
        "counts": impact["counts"],
    }
    assert client.post(_APPLY, json=change).status_code == 409
    assert client.post(_APPLY, json=change | {"destructive": True}).is_success
    assert client.get(_ITEMS).json()["counts"]["occurrences"] == 2
    assert client.get(detail).status_code == 404
    unselected = response["items"][0]
    media = f"/api/resources/media/{unselected['thumbnail']}?kind=image_memory"
    assert client.get(media).is_success
    assert client.post("/api/logout").is_success
    assert client.get(media).status_code == 401
    console.login()
    assert client.get(media).status_code == 404
    assert client.get(_ITEMS + "/" + unselected["handle"]).status_code == 404


def test_mixed_job_is_hidden_before_paging_and_approval_is_private(console: Console) -> None:
    client = console.client
    archive = console.archive
    archive.put("first")
    archive.put("secret", private=True)
    console.allowed.add("private")
    console.login()
    body = {"mode": "all", "tier": 1, "limits": _LIMITS, "kinds": ["image"]}
    plan = client.post(_HISTORY + "/preview", json=body).json()
    assert plan["eligible"] == 2
    start = {
        "reference": plan["reference"],
        "tier": 1,
        "limits": _LIMITS,
        "confirmed_count": 2,
        "intent": "start_image_history",
    }
    assert client.post("/api/logout").is_success
    console.login()
    assert client.post(_HISTORY + "/start", json=start).status_code == 404
    start["reference"] = client.post(_HISTORY + "/preview", json=body).json()["reference"]
    assert client.post(_HISTORY + "/start", json=start | {"confirmed_count": 1}).status_code == 409
    assert client.post(_HISTORY + "/start", json=start | {"tier": True}).status_code == 422
    assert client.post(_HISTORY + "/start", json=start | {"intent": "start"}).status_code == 422
    job = client.post(_HISTORY + "/start", json=start).json()
    work = client.get(_WORK, params={"purpose": "history", "limit": 1}).json()
    assert len(work["items"]) == 1 and work["total"] == 2
    assert work["jobs"] == [job] and work["next_offset"] == 1
    console.allowed.remove("private")
    hidden = client.get(_WORK).json()
    assert hidden["items"] == hidden["jobs"] == []
    assert hidden["oldest_due"] is None and hidden["stages"] == {} and hidden["total"] == 0
    assert (
        client.post(
            f"{_HISTORY}/{job['key']}/cancel", json={"revision": job["revision"]}
        ).status_code
        == 404
    )


def test_work_retry_rechecks_processor_and_budget(console: Console) -> None:
    client = console.client
    archive = console.archive
    archive.put("first")
    console.login()

    async def blocked(request: OrganRequest) -> OrganResponse:
        raise BudgetExceededError(request.organ_id, "private-provider-error")

    service = archive.service
    service.media = replace(service.media, call=blocked)
    limits = _LIMITS | {"vector": 1}
    body = {"mode": "all", "tier": 2, "limits": limits, "kinds": ["image"]}
    review = client.post(_HISTORY + "/preview", json=body)
    plan = review.json()
    assert plan["cost"] is None and plan["requests"]["vector"] == 1
    start = {
        "reference": plan["reference"],
        "tier": 2,
        "limits": limits,
        "confirmed_count": 1,
        "intent": "start_image_history",
    }
    assert client.post(_HISTORY + "/start", json=start).is_success
    assert asyncio.run(_drain(service)).deferred == 1
    response = client.get(_WORK, params={"state": "deferred"})
    assert "private-provider-error" not in response.text
    [row] = response.json()["items"]
    assert row["retryable"] and row["reason"] == "budget" and row["remaining"] == 1
    retry = f"{_WORK}/{row['key']}/resume"
    receipt = {"revision": row["revision"], "remaining": 1}
    assert client.post(retry, json=receipt | {"remaining": 0}).status_code == 409
    archive.generation = "2"
    [outdated] = client.get(_WORK, params={"state": "deferred"}).json()["items"]
    assert not outdated["retryable"] and outdated["reason"] == "processor_changed"
    assert client.post(retry, json=receipt).status_code == 409
    archive.generation = "1"
    assert client.post(retry, json=receipt).is_success
    assert client.post(retry, json=receipt).status_code == 409


def test_package_target_and_thumbnail_recheck_installation(console: Console) -> None:
    client = console.client
    archive = console.archive
    timeline = TimelineDatabase(archive.store.db_path, archive.clock)
    timeline.open()
    index = MemoryIndex(archive.store.db_path, timeline, archive.clock)
    index.open()
    try:
        owner = index.install_bundle(_bundle("private-bundle-name"), "merge")["installation_id"]
        console.login()
        response = client.get(_ITEMS, params={"source": "package"})
        assert response.is_success, response.text
        assert owner not in response.text
        [item] = response.json()["items"]
        assert item["links"] == 1 and item["thumbnail"]
        media = f"/api/resources/media/{item['thumbnail']}?kind=image_memory"
        assert client.get(media).is_success
        detail = f"{_ITEMS}/{item['handle']}?section=links"
        [link] = client.get(detail).json()["items"]
        target = f"{_ITEMS}/{link['target']}?section=links"
        result = client.get(target).json()
        assert result["item"]["handle"] == link["occurrence"]
        assert result["items"] == [link] and link["text"]
        selection = {
            "target": "link",
            "handles": [link["handle"]],
            "action": "unlink",
            "expected_revision": link["revision"],
        }
        impact = client.post(_PREVIEW, json=selection).json()
        assert client.post(
            _APPLY, json=selection | {"counts": impact["counts"], "reference": impact["reference"]}
        ).is_success
        assert client.get(target).status_code == 404
        assert client.get(detail).json()["total"] == 0
        assert client.get(media).is_success
        assert index.set_bundle_installed(owner, False)
        assert client.get(target).status_code == 404
        assert client.get(detail).status_code == 404
        assert client.get(media).status_code == 404
        assert client.get(_ITEMS).json()["total"] == 0
    finally:
        index.close()
        timeline.close()


def test_missing_image_owner_is_unavailable(tmp_path: Path) -> None:
    web = Rig(tmp_path)
    try:
        with web.client as client:
            web.log_in()
            assert client.get(_ITEMS).status_code == 503
            assert client.get(_WORK).status_code == 503
    finally:
        web.close()


def test_previews_are_paged_and_authorized_independently(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = console.archive
    source = archive.worker.source
    archive.worker.attach(archive.archive)
    for key in ("a", "b", "c", "d"):
        asyncio.run(archive.add(key))
    client = console.client
    console.login()
    reads: list[str] = []
    read = source.original

    def observed(witness: ImageWitness, *, management: bool = False) -> bytes | None:
        reads.append(witness.location.row_id)
        return read(witness, management=management)

    monkeypatch.setattr(source, "original", observed)
    source.learns = lambda _: False
    [card] = client.get(_ITEMS, params={"limit": 1}).json()["items"]
    assert card["available"] and len(reads) == 1
    reads.clear()
    detail = client.get(
        f"{_ITEMS}/{card['handle']}", params={"section": "similar", "limit": 1, "offset": 1}
    ).json()
    assert detail["total"] == 3 and detail["next_offset"] == 2
    [match] = detail["items"]
    assert match["score"] == 1 and match["thumbnail"]
    assert len(reads) == 2
    media = f"/api/resources/media/{match['thumbnail']}?kind=image_memory"
    assert client.get(media).is_success
    source.delivers = lambda _: True
    console.allowed.clear()
    assert client.get(media).status_code == 404


def test_unavailable_writer_and_invalid_request_redaction(
    console: Console, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = console.client
    archive = console.archive
    archive.worker.attach(archive.archive)
    asyncio.run(archive.add("writer"))
    console.login()
    [card] = client.get(_ITEMS, params={"view": "occurrences"}).json()["items"]
    body = {
        "operation": "add",
        "occurrence": card["handle"],
        "expected_revision": card["revision"],
        "text": "non-public-draft",
    }
    invalid = client.post(_OBSERVATIONS, json=body | {"operation": "correct"})
    assert invalid.status_code == 422 and invalid.headers["cache-control"] == "no-store"
    assert body["text"] not in invalid.text
    events: list[LiveEvent] = []
    unsubscribe = console.web.context.core.live_hub.subscribe(events.append)

    def fail(*args: object, **kwargs: object) -> None:
        raise sqlite3.OperationalError("internal-storage-detail")

    monkeypatch.setattr(archive.store, "run_queued_write", fail)
    failed = client.post(_OBSERVATIONS, json=body)
    unsubscribe()
    assert failed.status_code == 503 and "internal-storage-detail" not in failed.text
    assert not events and client.get(_ITEMS, params={"q": body["text"]}).json()["total"] == 0
