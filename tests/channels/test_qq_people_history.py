"""Replay QQ binding and restart with an independent budget for natural recall."""

import asyncio
import json
from hashlib import md5
from pathlib import Path

import httpx
import pytest
from websockets.asyncio.server import serve

from aureus.cli.main import main
from aureus.common import AureusPaths, ManualClock
from aureus.core.runtime import open_core
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.memory import HistoricalMemory, MemorySource
from aureus.people import HistoricalKind, PeopleDirectory
from aureus.web import PasswordStore
from tests.channels.test_qq_runtime import (
    ACCOUNT,
    IDENTITY,
    PASSWORD,
    FakeOneBot,
    available_port,
    event,
    login,
    run_chat,
)
from tests.cli.test_maibot_migration import SOURCE_ARGS, create_source, run_command
from tests.cli.test_maibot_people import _publish
from tests.heartbeat.test_judging_flow import NOW

QUESTION = "我说过 信物？" + "请帮我想一想。" * 16
OWNER_FACT = "重要信物放在青铜匣。"
CONTACT_FACT = "纪念信物收在白玉瓶。"
NATURAL_RECALL_LIMIT = 900
RECALL_HEADING = "【启发式记忆·内部参考】"
BRIEF_HEADING = "【人物画像（简略）·内部参考】"


async def wait_for_reply_reviews(log: Path, count: int) -> None:
    """假 OneBot 收到消息时心跳尚未处理回执，等复查发给模拟器官再停机。"""
    marker = "上一条回复已送达。".encode()
    async with asyncio.timeout(10):
        while sum(marker in line for line in log.read_bytes().splitlines()) < count:
            await asyncio.sleep(0.02)


def stage_people(tmp_path: Path) -> Path:
    staging = tmp_path / "stage.sqlite"
    for role, schema in (
        (
            "main",
            """
            CREATE TABLE person_info (id INTEGER PRIMARY KEY, person_id, platform,
                                      user_id, user_nickname);
            INSERT INTO person_info VALUES (1,'alpha','qq','2100','同名'),
                                         (2,'beta','qq','2200','同名');
            CREATE TABLE mai_messages (id INTEGER PRIMARY KEY, message_id, timestamp,
                                       platform, user_id, user_nickname, session_id,
                                       processed_plain_text);
            INSERT INTO mai_messages VALUES
                (71,'71','2026-10-22','qq','2100','同名','group','信物藏在青铜匣'),
                (72,'72','2026-10-23','qq','2200','同名','group','信物藏在白玉瓶');
        """,
        ),
        (
            "people",
            """
            CREATE TABLE events (id INTEGER PRIMARY KEY, person_id, kind, ts, detail);
            INSERT INTO events VALUES (1,'alpha','经历',100,'一起修过铜钟'),
                                      (2,'beta','经历',101,'一起绘过星图');
        """,
        ),
        (
            "memory",
            """
            CREATE TABLE person_profile_overrides (person_id TEXT PRIMARY KEY, override_text);
            INSERT INTO person_profile_overrides VALUES ('alpha','善于辨音'),
                                      ('beta','喜欢观星'), ('unknown','孤立画像');
        """,
        ),
    ):
        source, package = tmp_path / f"{role}.sqlite", tmp_path / f"{role}.zip"
        # 使用上游人物主键格式，让两个同昵称账号对应不同的记忆来源键。
        for alias, account in (("alpha", "2100"), ("beta", "2200")):
            key = md5(f"qq_{account}".encode(), usedforsecurity=False).hexdigest()
            schema = schema.replace(f"'{alias}'", f"'{key}'")
        create_source(source, schema)
        assert run_command("export", role, source, package) == 0
        assert run_command("import", role, package, staging) == 0
    return staging


@pytest.mark.asyncio
@pytest.mark.parametrize("focus_full", [True, False], ids=["default-full", "reduced-context"])
@pytest.mark.parametrize("planner_target", [0, 24000], ids=["automatic", "uncompacted"])
async def test_verified_qq_recalls_imported_person_after_restart(
    tmp_path: Path, focus_full: bool, planner_target: int
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_bytes(IDENTITY)
    PasswordStore(paths.web_password_file).set_password(PASSWORD)
    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False):
        pass
    staging = stage_people(tmp_path)
    assert _publish(staging, paths.home) == 0
    assert (
        main(
            [
                "migrate-maibot",
                "publish-memory",
                str(staging),
                "--instance",
                SOURCE_ARGS[1],
                "--source-timezone",
                "UTC",
                "--main-media-root",
                str(tmp_path),
                "--memory-media-root",
                str(tmp_path),
                "--target-home",
                str(paths.home),
            ]
        )
        == 0
    )
    people = PeopleDirectory(paths.database_file, ManualClock(NOW))
    people.open()
    try:
        user = people.find("web", "local")
        contact = people.find("qq", "2100")
        other = people.find("qq", "2200")
        assert user and contact and other and len({user.id, contact.id, other.id}) == 3
    finally:
        people.close()
    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        assert core.memory is not None
        assert (
            core.memory.publish(
                [
                    HistoricalMemory(
                        MemorySource("fixture", "memory", "paragraphs", (account,)),
                        fact,
                        "同名",
                        person_key=f"aureus:{person.id}",
                    )
                    for account, person, fact in (
                        ("alpha", user, OWNER_FACT),
                        ("beta", other, CONTACT_FACT),
                    )
                ]
            )
            == 2
        )
    fake = FakeOneBot()
    fake.reply_with.clear()
    fake.receipt_ids[:] = [6011, 6012, 6013]
    url = f"http://127.0.0.1:{available_port()}"
    headers = {"Origin": url}
    log = tmp_path / "requests.jsonl"
    focus_setting = (
        ""
        if focus_full
        else (
            "focus_working_memory_enabled = false\n"
            "working_memory_retain = 2\nfocus_activity_retain = 5\n"
        )
    )
    async with asyncio.timeout(60), serve(fake.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        paths.runtime_config_file.write_text(
            f"[web]\nport = {url.rsplit(':', 1)[1]}\n"
            "[heartbeat]\nplanning_enabled = true\nsplit_reply_enabled = false\n"
            "lobby_idle_wakeup_minutes = 0\nmessage_debounce_mode = 'off'\n"
            f"planner_context_max_tokens = {planner_target}\n"
            f"tick_interval_seconds = 1\n{focus_setting}"
            "[body]\nsleep_enabled = false\n"
            "[judge]\nenabled = false\n[diary]\nenabled = false\n"
            "[memory]\nenabled = true\nrecall_enabled = true\nheuristic_recall_enabled = true\n"
            f'[qq]\nenabled = true\naccount_id = "{ACCOUNT}"\n'
            f'endpoint = "ws://127.0.0.1:{port}/onebot"\n',
            encoding="utf-8",
        )
        async with (
            run_chat(paths, clock_start=NOW, request_log=log),
            httpx.AsyncClient(base_url=url, trust_env=False) as web,
        ):
            remote = await fake.connections.get()
            await login(web)
            issued = await web.post("/api/qq-link", json={"account_id": "2100"}, headers=headers)
            assert issued.json()["effect"] == "transfer"
            assert issued.status_code == 200, issued.text
            command = issued.json()["command"]
            await fake.send(remote, **event(10, 2100, command, time=int(NOW.timestamp())))
            async with asyncio.timeout(5):
                while (
                    confirmed := await web.post(
                        "/api/qq-link/confirm",
                        headers=headers,
                        json={"challenge_id": issued.json()["challenge_id"]},
                    )
                ).status_code == 409:
                    await asyncio.sleep(0.02)
            assert confirmed.json() == {"account_id": "2100"}
            await fake.send(remote, **event(11, 2100, QUESTION, time=int(NOW.timestamp())))
            first_reply = await fake.messages.get()
            assert first_reply["user_id"] == "2100"
            assert first_reply["message"] == [{"type": "text", "data": {"text": "收到。"}}]
            await wait_for_reply_reviews(log, 1)
        assert _publish(staging, paths.home) == 0
        async with run_chat(paths, clock_start=NOW, request_log=log, browse_inbox=True):
            remote = await fake.connections.get()
            for number, sender in [(13, 2200), (12, 2100)]:
                message = event(number, sender, QUESTION, time=int(NOW.timestamp()))
                message["sender"] = {"nickname": "同名"}
                await fake.send(remote, **message)
            for sender in (2100, 2200):
                reply = await fake.messages.get()
                assert reply["user_id"] == str(sender)
                assert reply["message"] == [{"type": "text", "data": {"text": "收到。"}}]
            await wait_for_reply_reviews(log, 3)
    requests = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    turns = [item for item in requests if item["task"] in ("plan", "reply")]
    assert [item["task"] for item in turns] == ["plan", "reply", "plan"] * 3
    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        inbox = core.inbox_store
        assert inbox is not None
        for number, sender, plan, reply, review in zip(
            (11, 12, 13), (2100, 2100, 2200), turns[::3], turns[1::3], turns[2::3], strict=True
        ):
            assert "上一条回复已送达。" in review["prompt"]
            assert "收到新消息。" not in review["prompt"]
            assert not review["in_reply_to_inbox_ids"]
            conversation = ConversationKey("qq", str(ACCOUNT), "private", str(sender))
            incoming = inbox.find_platform_message(conversation, str(number))
            assert incoming is not None and incoming.direction == "incoming"
            assert incoming.perception.sender_id == str(sender)
            assert incoming.perception.content == QUESTION
            outgoing = inbox.find_platform_message(conversation, str(6000 + number))
            assert outgoing is not None and outgoing.direction == "outgoing"
            assert outgoing.perception.content == "收到。"

            candidate_id = incoming.id
            assert plan["in_reply_to_inbox_ids"] == reply["in_reply_to_inbox_ids"] == [candidate_id]
            assert plan["in_reply_to"] == reply["in_reply_to"] == []
            is_contact = sender == 2200
            prompt = reply["prompt"]
            assert ("善于辨音" in prompt) == (not is_contact)
            assert ("一起修过铜钟" in prompt) == (not is_contact)
            assert ("喜欢观星" in prompt) is is_contact
            assert ("一起绘过星图" in prompt) is is_contact
            _, heading, handoff = prompt.partition("【本次回复的内心独白】\n")
            assert (
                heading
                and handoff.split("【当前页面信息】", 1)[0].strip().splitlines()[-1]
                == "我想回应消息"
            )
            for request in (plan, reply):
                text = request["prompt"]
                assert any(
                    f"消息 {number}]" in line and f"账号 {sender}" in line and QUESTION in line
                    for line in text.splitlines()
                )
                assert "mai_messages/" not in text
                assert "信物藏在青铜匣" not in text and "信物藏在白玉瓶" not in text
                assert "孤立画像" not in text and command not in text
                assert (OWNER_FACT in text) is not is_contact
                assert (CONTACT_FACT in text) is is_contact
                sections = [
                    block
                    for block in text.split("\n\n")
                    if block.startswith((RECALL_HEADING, BRIEF_HEADING, "事实召回\n"))
                ]
                [recall] = [block for block in sections if block.startswith(RECALL_HEADING)]
                assert (CONTACT_FACT if is_contact else OWNER_FACT) in recall
                assert len("\n\n".join(sections)) <= NATURAL_RECALL_LIMIT
                if is_contact:
                    focus = text.split("【短期记忆】", 1)[1].split("\n\n", 1)[0]
                    working, _, activity = focus.partition("[近期自我轨迹]")
                    # 自动窗口下规划器压缩精选记忆，回复器仍有独立的上下文预算。
                    compact = request is plan and planner_target == 0
                    if compact:
                        assert "[近期自我轨迹]" not in focus
                    else:
                        assert len(focus) > NATURAL_RECALL_LIMIT
                    items = [
                        line
                        for line in working.splitlines()
                        if line.startswith(("[timeline:", "[inbox:"))
                    ]
                    expected = [
                        ("inbox", QUESTION),
                        ("inbox", QUESTION),
                        ("timeline", "收到。"),
                        ("timeline", "收到。"),
                    ]
                    if compact and not focus_full:
                        assert "[略去精选消息数 2]" in working
                        expected = expected[-2:]
                    else:
                        assert "[略去精选消息数" not in working
                    assert [
                        (line[1:].split(":")[0], line.rsplit(" | ", 1)[1]) for line in items
                    ] == expected
                    assert len({line.split("]")[0] for line in items}) == len(expected)
                    if not focus_full:
                        assert len(activity.splitlines()[1:]) <= 5
    people.open()
    try:
        bound = people.find("qq", "2100")
        same_name = people.find("qq", "2200")
        assert bound is not None and bound.id == user.id
        assert same_name is not None and same_name.id == other.id
        assert {entry.record.subject_key for entry in people.history_for(user.id)} == {
            md5(b"qq_2100", usedforsecurity=False).hexdigest()
        }
        unresolved = people.historical_record(
            SOURCE_ARGS[1], HistoricalKind.PROFILE_OVERRIDE, '["unknown"]'
        )
        assert unresolved and unresolved.pending_reason == "unresolved_person_reference"
        assert unresolved.person_id is None and unresolved.record.summary == "孤立画像"
    finally:
        people.close()
    assert paths.identity_file.read_bytes() == IDENTITY
