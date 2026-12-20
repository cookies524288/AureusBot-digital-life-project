"""R43 and J02. Only synthetic configuration, transport and vault entries are used."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from aureus.channels.qq import QQChannel
from aureus.common import QQConfig, RuntimeConfig, shutdown_logging
from aureus.common.vault import SecretVault
from aureus.organs import KeyResolver
from tests.channels.test_qq_inbox import Receiver
from tests.web.config_rig import ConfigRig
from tests.web.test_config_pairs import _cold_registration, _models
from tests.web.test_timeline_api import GOOD

NAME = "AUREUS_KEY_SYNTHETIC_R43"
OLD = "fake-first-r43"
NEW = "fake-next-r43"
LIVE = {"ok": True, "restart_required": False}
RECONNECT = {**LIVE, "qq_reconnect_required": True}


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ConfigRig]:
    monkeypatch.delenv(NAME, raising=False)
    qq = QQConfig(
        enabled=True,
        endpoint="ws://localhost/onebot",
        account_id="101",
        token_key=NAME,
        reconnect_seconds=0.001,
    )
    made = ConfigRig(tmp_path, runtime=RuntimeConfig(qq=qq))
    made.paths.runtime_config_file.write_text(
        f'[qq]\nenabled = true\nendpoint = "{qq.endpoint}"\n'
        f'account_id = "101"\ntoken_key = "{NAME}"\n',
        encoding="utf-8",
    )
    made.log_in()
    try:
        yield made
    finally:
        made.close()
        shutdown_logging()


def _cold_resolver(rig: ConfigRig, environ: dict[str, str] | None = None) -> KeyResolver:
    vault = SecretVault(rig.paths.vault_file, rig.paths.master_key_file)
    return KeyResolver(rig.paths.env_file, environ=environ or {}, vault=vault)


def _write(rig: ConfigRig, name: str, value: str) -> dict[str, Any]:
    result = rig.client.put("/api/keys", json={"name": name, "value": value, "password": GOOD})
    assert result.status_code == 200 and value not in result.text
    return result.json()


@pytest.mark.asyncio
async def test_j02_pending_deadline_hot_model_and_next_handshake(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _write(rig, NAME, OLD) == RECONNECT
    resolver = rig.models.key_resolver
    qq = rig.service.runtime.qq
    handshakes: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
    disconnected = asyncio.Event()

    @asynccontextmanager
    async def connect(url: str, **kwargs: Any) -> AsyncIterator[object]:
        handshakes.put_nowait((url, kwargs["additional_headers"]["Authorization"]))
        yield object()

    async def serve(_self: object, _socket: object) -> bool:
        await disconnected.wait()
        disconnected.clear()
        return True

    monkeypatch.setattr("aureus.channels.onebot_transport._Connect", connect)
    monkeypatch.setattr("aureus.channels.onebot_transport.OneBotTransport._serve", serve)
    async with QQChannel(qq, lambda: resolver.get(NAME), Receiver(), lambda _: False):
        assert await asyncio.wait_for(handshakes.get(), 3) == (
            f"{qq.endpoint}?access_token={OLD}",
            f"Bearer {OLD}",
        )
        assert rig.client.put("/api/models", json={"config": _models(21)}).status_code == 200
        pending = {"thought_deadline_seconds": 30, "planner_subagent_organ": "vlm"}
        result = rig.client.put("/api/config", json={"changes": {"heartbeat": pending}})
        assert result.json()["restart_required"]
        assert rig.client.put("/api/models", json={"config": _models()}).status_code == 422
        assert rig.client.put("/api/models", json={"config": _models(23)}).status_code == 200
        assert rig.models.bus.is_registered("vlm") and "vlm" in _cold_registration(rig)
        entry_id = rig.client.get("/api/keys").json()["entries"][0]["id"]
        updated = rig.client.post(
            "/api/keys/update", json={"id": entry_id, "value": NEW, "password": GOOD}
        )
        assert updated.json() == RECONNECT
        assert rig.service.restart_required and handshakes.empty()
        assert resolver.get_vault(entry_id) == SecretStr(NEW)
        assert _write(rig, NAME, NEW) == LIVE
        assert _write(rig, NAME + "_OTHER", OLD) == LIVE
        disconnected.set()
        assert await asyncio.wait_for(handshakes.get(), 3) == (
            f"{qq.endpoint}?access_token={NEW}",
            f"Bearer {NEW}",
        )
        assert _cold_resolver(rig).get(NAME) == SecretStr(NEW)


def test_legacy_alias_survives_rename_and_sole_source_cannot_be_removed(rig: ConfigRig) -> None:
    _write(rig, NAME, OLD)
    entry_id = rig.client.get("/api/keys").json()["entries"][0]["id"]
    rename = rig.client.post(
        "/api/keys/rename", json={"id": entry_id, "name": "legacy", "password": GOOD}
    )
    assert rename.json() == LIVE
    before = rig.paths.vault_file.read_bytes()
    for identity in ({"id": entry_id}, {"name": NAME}):
        denied = rig.client.post("/api/keys/remove", json={**identity, "password": GOOD})
        assert denied.status_code == 422 and "QQ" in denied.text and OLD not in denied.text
        assert rig.paths.vault_file.read_bytes() == before
    assert rig.models.key_resolver.get(NAME) == _cold_resolver(rig).get(NAME) == SecretStr(OLD)


def test_saved_name_without_legacy_alias_cannot_be_renamed_away(rig: ConfigRig) -> None:
    pending = NAME + "_PENDING"
    path = rig.paths.runtime_config_file
    path.write_text(path.read_text(encoding="utf-8").replace(NAME, pending), encoding="utf-8")
    entry_id = rig.service.create_key("initial", "api_key", OLD)
    body = {"id": entry_id, "password": GOOD}
    assert rig.client.post("/api/keys/rename", json={**body, "name": pending}).json() == LIVE
    denied = rig.client.post("/api/keys/rename", json={**body, "name": "renamed"})
    assert denied.status_code == 422 and "QQ" in denied.text
    assert _cold_resolver(rig).get(pending) == SecretStr(OLD)


@pytest.mark.parametrize("environment", [False, True])
def test_shadowed_or_fallback_source_on_rotation_and_remove(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch, environment: bool
) -> None:
    values = {NAME: "fake-environment"} if environment else {}
    if environment:
        monkeypatch.setenv(NAME, values[NAME])
    rig.paths.env_file.write_text(f"{NAME}=fake-file\n", encoding="utf-8")
    rig.service.key_resolver = resolver = _cold_resolver(rig, values)
    expected = LIVE if environment else RECONNECT
    assert _write(rig, NAME, OLD) == expected
    assert _write(rig, NAME, NEW) == expected
    removed = rig.client.post("/api/keys/remove", json={"name": NAME, "password": GOOD})
    assert removed.json() == expected
    assert resolver.get(NAME) == _cold_resolver(rig, values).get(NAME)
    assert resolver.get(NAME) == SecretStr(values.get(NAME, "fake-file"))
