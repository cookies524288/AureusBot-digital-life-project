"""D456 legacy runtime compatibility, fresh learning and effective source status."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.common import ManualClock, load_runtime_config
from aureus.core.runtime import open_core
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.language_runner import MIN_LEARNING_MESSAGES
from aureus.memory import LanguageKind
from aureus.memory.language import LanguageContent
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from aureus.web.assemble import open_web
from aureus.web.auth import PasswordStore
from tests.heartbeat.test_judging_flow import NOW
from tests.test_exploration_runtime import _paths
from tests.test_language_runtime import enable_learning, learning_samples
from tests.web.test_timeline_api import FAST_HASHER, GOOD

GROUP = ConversationKey("qq", "42", "group", "10")
SCOPES = ('["web","local"]', '["terminal","local"]', GROUP.language_scope_key())
RETIRED = ("working_memory_enabled", "focus_working_memory_enabled")


@pytest.mark.asyncio
@pytest.mark.parametrize("ordinary", [False, True])
@pytest.mark.parametrize("curated", [False, True])
async def test_j06_learning_and_restart_with_legacy_switches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ordinary: bool, curated: bool
) -> None:
    paths = _paths(tmp_path)
    clock = ManualClock(NOW)
    paths.runtime_config_file.write_text(
        f"[heartbeat]\nworking_memory_enabled = {str(ordinary).lower()}\n"
        f"focus_working_memory_enabled = {str(curated).lower()}\n"
        "working_memory_capacity = 60\nworking_memory_retain = 10\n"
        '[qq]\nenabled = true\naccount_id = "42"\nendpoint = "ws://127.0.0.1:1"\n',
        encoding="utf-8",
    )
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(GOOD)
    before = paths.runtime_config_file.read_bytes()
    with open_core(paths, clock=clock, fake_organs=True, to_console=False) as core:
        assert core.language is not None
        for kind in LanguageKind:
            core.language.add_entry(kind, LanguageContent("历史合成词", "已学习内容"))
        heart = core.heartbeat
        heart.attach_channel("terminal", lambda _: None)
        heart.wake_up()
        assert core.inbox_store is not None
        inbox = core.inbox_store
        calls: list[tuple[str, list[str]]] = []

        async def learn(request: OrganRequest) -> OrganResponse:
            calls.append((request.context["task"], [s["text"] for s in learning_samples(request)]))
            return OrganResponse(request.organ_id, "[]")

        monkeypatch.setattr(heart, "_call_organ", learn)
        heart.update_available_organs(frozenset({"summarizer"}))

        async def admit(number: int) -> None:
            for channel in ("web", "terminal"):
                assert heart.submit(
                    Perception(
                        channel,
                        "local",
                        f"{channel}-{number}",
                        VisibilityScope.USER_ONLY,
                        TrustLevel.VERIFIED_USER,
                    )
                )
            message = inbox.add(
                Perception(
                    "qq",
                    "friend",
                    f"qq-{number}",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    source_message_id=f"qq:{number}",
                    route=MessageRoute("42", "group", "10", str(number)),
                )
            )
            assert message is not None
            heart._submit_inbox([message])
            heart._submit_inbox([message])
            await heart._take_in_perceptions()
            heart._unanswered.drain()

        try:
            with open_web(core, clock) as server:
                await admit(0)
                assert heart._language_pending() == 0
                assert server is not None and isinstance(server.app, FastAPI)
                with TestClient(server.app, client=("127.0.0.1", 50000)) as client:
                    assert client.post("/api/login", json={"password": GOOD}).is_success
                    config = client.get("/api/config").json()
                    for key in RETIRED:
                        assert key not in config["config"]["heartbeat"]
                        assert key not in config["schema"]["$defs"]["HeartbeatConfig"]["properties"]
                        payload = {"changes": {"heartbeat": {key: False}}}
                        assert client.put("/api/config", json=payload).status_code == 403
                        path = "/api/config/restore-default"
                        assert (
                            client.post(path, json={"field": "heartbeat." + key}).status_code == 403
                        )

                    def badges() -> dict[str, bool]:
                        rows = (
                            client.get("/api/webui/expression/chats")
                            .raise_for_status()
                            .json()["data"]
                        )
                        return {row["chat_id"]: row["enable_learning"] for row in rows}

                    assert badges() == dict.fromkeys(SCOPES, False)
                    await enable_learning(heart, *SCOPES)
                    assert badges() == dict.fromkeys(SCOPES, True)
            for number in range(1, MIN_LEARNING_MESSAGES + 1):
                await admit(number)
            assert not calls
            for scope in SCOPES:
                for kind in LanguageKind:
                    pending = heart._language_learners[scope, kind].pending.snapshot()
                    assert (
                        len(pending)
                        == len({item.source_key for item in pending})
                        == MIN_LEARNING_MESSAGES
                    )
                    assert all(not item.content.endswith("-0") for item in pending)
            for _ in range(len(SCOPES) * len(LanguageKind)):
                heart._maybe_learn_language()
                await heart.wait_for_thought()
                await heart._collect_finished_thought()
            assert sorted(calls) == sorted(
                (task, [f"{channel}-{number}" for number in range(1, MIN_LEARNING_MESSAGES + 1)])
                for task in ("learn_style", "learn_jargon")
                for channel in ("web", "terminal", "qq")
            )
            assert heart._language_pending() == 0
        finally:
            await heart.shut_down()
    assert paths.runtime_config_file.read_bytes() == before
    assert load_runtime_config(paths).heartbeat.working_memory_capacity == 60
    with open_core(paths, clock=clock, fake_organs=True, to_console=False) as restarted:
        restarted.heartbeat.wake_up()
        try:
            assert restarted.language is not None
            for kind in LanguageKind:
                assert [entry.text for entry in restarted.language.entries(kind)] == ["历史合成词"]
            assert restarted.heartbeat._language_pending() == 0
            assert restarted.heartbeat.working_memory_capacity() == 60
            assert restarted.heartbeat._working_memory is not None
            assert restarted.heartbeat._working_memory.is_ready
        finally:
            await restarted.heartbeat.shut_down()
