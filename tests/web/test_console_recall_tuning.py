"""用真实目录、配置和浏览器验证检修调优；不调用模型。"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from sqlite3 import Connection

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import AureusPaths, MemoryConfig, RuntimeConfig, WebConfig
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import (
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
)
from aureus.memory import HistoricalMemory, MemoryGraphSource, MemorySource, parse_delta
from aureus.memory.fact_supports import ScopeCheck
from aureus.organs.model_config import ModelsConfig
from aureus.people import PeopleDirectory
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.config_files import ConfigService
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig
from tests.web.app_builder import build_web_app
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_memory_graph_api import EDGE, LEFT, RIGHT
from tests.web.test_timeline_api import FAST_HASHER, GOOD, FakeHeartbeat

ENDPOINT = "/api/resources/memory/recall-tuning"


@dataclass
class TuningService:
    app: FastAPI
    config: ConfigService
    allowed: set[ConversationKey]
    first: str
    second: str
    people: PeopleDirectory
    graph_sources: list[MemorySource]


@pytest.fixture
def tuning(tmp_path: Path, rig: Rig) -> Iterator[TuningService]:
    allowed: set[ConversationKey] = set()
    rig.source.allows = allowed.__contains__
    rig.index.summary_scope_allowed = rig.source.allows_scope
    sources: list[str] = []
    for number, area in enumerate(("东", "西", "无权", "撤回"), start=301):
        recipient = str(number)
        key = ConversationKey("qq", "100", "group", recipient)
        message = f"tune-{recipient}"
        allowed.add(key)
        value = f"晴桂巷{area}段"
        original = f"不要展示合成原始对话：我住在{value}。"
        rig.add(message, original, recipient=recipient)
        rig.add(f"context-{recipient}", "合成上下文", recipient=recipient)
        window = rig.window()
        delta = parse_delta(_answer(value, original, message=message), window)
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        [hit] = rig.index.search(["晴桂巷"], (), 1, summary_scope=window.scope)
        assert hit.source is not None
        sources.append(hit.source.encode())
        if area == "无权":
            allowed.remove(key)
        elif area == "撤回":
            rig.inbox.mark_recalled(key, message)
        rig.clock.advance(timedelta(seconds=1))
    assert (
        rig.index.publish(
            [
                HistoricalMemory(
                    MemorySource("imported", "memory", "fact_claims", (1,)), "迁入晴桂巷"
                )
            ]
        )
        == 1
    )

    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    config = ConfigService(paths, RuntimeConfig(memory=MemoryConfig(query_default_limit=1)))
    web = WebConfig()
    sessions = SessionStore(rig.path, rig.clock, web.session_days)
    timeline = TimelineDatabase(rig.path, rig.clock)
    sessions.open()
    timeline.open()
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    graph_sources: list[MemorySource] = []
    passwords = PasswordStore(paths.web_password_file, FAST_HASHER)
    passwords.set_password(GOOD)
    try:
        app = build_web_app(
            config=web,
            auth=WebAuth(passwords, sessions, LoginLimiter(web, rig.clock)),
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=sessions,
                timeline_db=timeline,
                inbox_store=rig.inbox,
                resource_memory=rig.index,
                people_directory=people,
            ),
            services=WebServiceDeps(
                allows_inbox_conversation=allowed.__contains__,
                config_service=config,
                memory_graph_grants=lambda _token: tuple(graph_sources),
            ),
        )
        yield TuningService(app, config, allowed, sources[0], sources[1], people, graph_sources)
    finally:
        people.close()
        sessions.close()
        timeline.close()


def test_recall_tuning_catalog_counts_only_current_authorized_summary_facts(
    tuning: TuningService,
) -> None:
    with TestClient(tuning.app, client=("127.0.0.1", 50000)) as client:
        endpoint = ENDPOINT + "/samples"
        assert client.get(endpoint).status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).is_success
        for offset, key, area in ((0, tuning.second, "西"), (1, tuning.first, "东")):
            response = client.get(endpoint, params={"q": "晴桂巷", "offset": offset, "limit": 1})
            assert response.is_success and response.headers["cache-control"] == "no-store"
            assert response.json() == {
                "items": [{"key": key, "text": f"阿青：居住地点是晴桂巷{area}段。"}],
                "total": 2,
            }
        tuning.allowed.remove(ConversationKey("qq", "100", "group", "301"))
        assert client.get(endpoint, params={"q": "晴桂巷", "offset": 1}).json() == {
            "items": [],
            "total": 1,
        }
        empty = client.get(endpoint, params={"q": "无权"})
        assert empty.json() == {"items": [], "total": 0}
        assert not tuning.config.paths.runtime_config_file.exists()


_PREVIEW = ENDPOINT + "/preview"
_ORIGIN = {"origin": "http://testserver"}


def test_preview_is_read_only_and_returns_only_current_management_ids(
    tuning: TuningService, rig: Rig
) -> None:
    body = {"text": "晴桂巷"}
    with TestClient(tuning.app, client=("127.0.0.1", 50000)) as client:
        assert client.post(_PREVIEW, json=body).status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).is_success
        assert client.post(_PREVIEW, json=body).status_code == 403
        with rig.index.read_connection() as reader:
            before = reader.execute("PRAGMA data_version").fetchone()[0]
            response = client.post(_PREVIEW, json=body, headers=_ORIGIN)
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
            assert reader.execute("PRAGMA data_version").fetchone()[0] == before
        result = response.json()
        assert result["state"] == "ready" and result["terms"]
        assert result["branches"]["text"] >= 3 and result["branches"]["vector"] is None
        assert 0 < result["projected_chars"] <= result["character_limit"] == 900
        assert result["coverage"]["revision"]
        assert all(item["reason"] == "selected" for item in result["selected"])
        assert not any(
            term in response.text for term in ("阿青", "迁入", "无权", "撤回", "原始对话")
        )
        before_ids = [item["id"] for item in result["selected"] + result["rejected"]]
        first, second = [
            sha256(key.encode()).hexdigest()[:12] for key in (tuning.first, tuning.second)
        ]
        assert first in before_ids and second in before_ids
        assert len(before_ids) == len(set(before_ids))
        # Runtime can still see the source. Management permission is independently revoked.
        rig.index.summary_scope_allowed = lambda _scope: True
        tuning.allowed.remove(ConversationKey("qq", "100", "group", "301"))
        changed = client.post(_PREVIEW, json=body, headers=_ORIGIN).json()
        after_ids = [item["id"] for item in changed["selected"] + changed["rejected"]]
        assert first not in after_ids and second in after_ids
        assert changed["branches"]["text"] < result["branches"]["text"]


def test_preview_validates_identity_and_local_date_bounds(tuning: TuningService, rig: Rig) -> None:
    owner = tuning.people.meet("qq", "test-1", "合成持有人")
    for account in ("unknown-1", "unknown-2"):
        tuning.people.meet("qq", account, "同名人")
    entries = [
        HistoricalMemory(
            MemorySource("imported", "memory", "fact_claims", (number,)),
            "海棠树" + label,
            person_key=key,
            recorded_at=stamp,
        )
        for number, (label, key, stamp) in enumerate(
            (
                ("持有人", f"aureus:{owner.id}", rig.clock.now()),
                ("无时间", f"aureus:{owner.id}", None),
                ("无归属", None, rig.clock.now()),
            ),
            10,
        )
    ]
    rig.index.publish(entries)
    body = {
        "text": "海棠树",
        "person": "合成持有人",
        "from_date": (rig.clock.now() - timedelta(days=1)).date().isoformat(),
        "before_date": (rig.clock.now() + timedelta(days=2)).date().isoformat(),
    }
    with TestClient(tuning.app, client=("127.0.0.1", 50000), headers=_ORIGIN) as client:
        assert client.post("/api/login", json={"password": GOOD}).is_success
        for invalid in (
            {"person": "无人"},
            {"person": "同名人"},
            {"person": "候选记录 1"},
            {"text": "   "},
            {"text": "树" * 1001},
            {"channel": "qq"},
            {"before_date": body["from_date"]},
            {"from_date": "2027-02-29"},
        ):
            assert client.post(_PREVIEW, json=body | invalid).status_code == 422
        result = client.post(_PREVIEW, json=body).json()
        [entry] = result["selected"]
        assert entry["id"] == sha256(entries[0].source.encode().encode()).hexdigest()[:12]
        assert entry["rank"] == entry["text_rank"] == 1
        assert {item["reason"] for item in result["rejected"]} == {"wrong_person", "time"}
        empty = client.post(_PREVIEW, json={"text": "哈哈"}).json()
        assert empty["state"] == "no_terms" and empty["branches"]["text"] is None


def test_preview_requires_independent_graph_permissions(tuning: TuningService, rig: Rig) -> None:
    rig.index.publish(
        [HistoricalMemory(source, "合成授权原件") for source in (EDGE, LEFT, RIGHT)],
        snapshot=(LEFT.instance, "本地检索"),
        graph_sources=[
            MemoryGraphSource(LEFT, "entity", "active", name="星辰"),
            MemoryGraphSource(RIGHT, "entity", "active", name="落叶"),
            MemoryGraphSource(
                EDGE,
                "relation",
                "active",
                predicate="连接",
                subject_source=LEFT,
                object_source=RIGHT,
            ),
        ],
    )
    body = {"text": "星辰"}
    with TestClient(tuning.app, client=("127.0.0.1", 50000), headers=_ORIGIN) as client:
        assert client.post("/api/login", json={"password": GOOD}).is_success
        tuning.graph_sources.extend([LEFT, RIGHT])
        hidden = client.post(_PREVIEW, json=body).json()
        assert hidden["branches"]["graph"] == 0
        tuning.graph_sources.append(EDGE)
        visible = client.post(_PREVIEW, json=body).json()
        assert visible["branches"]["graph"] == 1
        [selected] = visible["selected"]
        assert selected["id"] == sha256(EDGE.encode().encode()).hexdigest()[:12]
        assert selected["graph_rank"] == 1
        tuning.graph_sources.remove(RIGHT)
        assert client.post(_PREVIEW, json=body).json()["branches"]["graph"] == 0


def test_preview_projects_count_and_character_rejections(tuning: TuningService) -> None:
    tuning.config._runtime = RuntimeConfig(
        memory=MemoryConfig(
            heuristic_max_results=1, max_recall_chars=100, graph_recall_enabled=False
        )
    )
    with TestClient(tuning.app, client=("127.0.0.1", 50000), headers=_ORIGIN) as client:
        assert client.post("/api/login", json={"password": GOOD}).is_success
        projection = client.post(_PREVIEW, json={"text": "晴桂巷"}).json()
        assert projection["branches"]["graph"] is None
        assert not projection["selected"] and projection["projected_chars"] == 0
        assert {item["reason"] for item in projection["rejected"]} == {
            "count_limit",
            "character_limit",
            "duplicate",
        }


def test_preview_rejects_disabled_and_stale_visible_sources(
    tuning: TuningService, rig: Rig
) -> None:
    disabled, stale = [MemorySource("fixture", "memory", "fact_claims", (i,)) for i in (1, 2)]
    rig.index.publish(
        [
            HistoricalMemory(disabled, "紫薇花合成停用"),
            HistoricalMemory(stale, "紫薇花合成过期", valid_to=rig.clock.now() - timedelta(days=1)),
        ]
    )
    [record], _, _ = rig.index.browse_text_resources("紫薇花合成停用", "fact_claims", "", "", 0, 1)
    assert rig.index.update_resource("history", record["entry_id"], None, False)
    with TestClient(tuning.app, client=("127.0.0.1", 50000), headers=_ORIGIN) as client:
        assert client.post("/api/login", json={"password": GOOD}).is_success
        response = client.post(_PREVIEW, json={"text": "紫薇花"})
        assert response.is_success and "合成" not in response.text
        result = response.json()
        assert not result["selected"] and result["state"] == "no_match"
        assert {item["reason"] for item in result["rejected"]} == {"disabled", "stale"}


def test_only_bound_authorized_original_is_inspectable(
    tuning: TuningService, rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    endpoint = "/api/resources/memory/facts/evidence"
    source = MemorySource.decode(tuning.first)
    fact = rig.index.summary_resource(source, rig.source.allows_scope)
    assert fact and fact.evidence[0].source and fact.entry_id
    body = {"source": tuning.first, "original": fact.evidence[0].source.encode()}
    route = ConversationKey("qq", "100", "group", "301")
    with TestClient(tuning.app, client=("127.0.0.1", 50000)) as client:
        assert client.post(endpoint, json=body).status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).is_success
        assert client.post(endpoint, json=body).status_code == 403
        client.headers.update(_ORIGIN)
        for invalid in (
            {"original": tuning.second},
            {"source": tuning.second},
            {"source": "bad"},
            {"source": "[1,2,3,null]"},
        ):
            assert client.post(endpoint, json=body | invalid).status_code == 404
        detail = client.get(
            "/api/resources/memory/facts/detail", params={"source": tuning.first}
        ).json()
        assert detail["source_id"] == sha256(tuning.first.encode()).hexdigest()[:12]
        with rig.index.read_connection() as reader:
            before = reader.execute("PRAGMA data_version").fetchone()[0]
            result = client.post(endpoint, json=body)
            assert reader.execute("PRAGMA data_version").fetchone()[0] == before
        assert result.is_success and result.headers["cache-control"] == "no-store"
        assert set(result.json()) == {"text", "observed_at"}
        assert result.json()["text"].startswith("不要展示合成原始对话")
        tuning.allowed.remove(route)
        assert client.post(endpoint, json=body).status_code == 404
        tuning.allowed.add(route)
        with monkeypatch.context() as patch:
            read = rig.index.summary_resource

            def revoke(
                source: MemorySource, check: ScopeCheck, *, connection: Connection | None = None
            ) -> HistoricalMemory | None:
                original = read(source, check, connection=connection)
                tuning.allowed.discard(route)
                return original

            patch.setattr(rig.index, "summary_resource", revoke)
            assert client.post(endpoint, json=body).status_code == 404
        tuning.allowed.add(route)
        rig.inbox.mark_recalled(route, "tune-301")
        assert client.post(endpoint, json=body).status_code == 404


def test_original_preserves_components_after_manual_correction(
    tuning: TuningService, rig: Rig
) -> None:
    route = ConversationKey("qq", "100", "group", "306")
    tuning.allowed.add(route)
    excerpt = "我住在海棠谷。"
    assert rig.inbox.add(
        Perception(
            "qq",
            "200",
            excerpt + "转发占位含不应披露的内容。" + "合成末段",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("100", "group", "306", "parts"),
            components=(
                MessageComponent("text", 0, text=excerpt),
                MessageComponent("forward", 1, text="转发占位含不应披露的内容。"),
                MessageComponent("text", 2, text="合成末段"),
            ),
        ),
        sender_name="阿青",
    )
    rig.add("after", "合成上下文", recipient="306")
    window = rig.window()
    delta = parse_delta(_answer("海棠谷", excerpt, message="parts"), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    [hit] = rig.index.search(["海棠谷"], (), 1, summary_scope=window.scope)
    assert hit.source is not None
    fact = rig.index.summary_resource(hit.source, rig.source.allows_scope)
    assert fact and fact.evidence[0].source
    selection = {"source": hit.source.encode(), "original": fact.evidence[0].source.encode()}
    with TestClient(tuning.app, client=("127.0.0.1", 50000), headers=_ORIGIN) as client:
        assert client.post("/api/login", json={"password": GOOD}).is_success
        expected = client.post("/api/resources/memory/facts/evidence", json=selection)
        assert expected.is_success and expected.json()["text"] == excerpt + "\n合成末段"
        endpoint = "/api/resources/memory/maintenance"
        change = {
            "source": selection["source"],
            "action": "correct",
            "text": "阿青：居住地点是合成山谷。",
        }
        plan = client.post(endpoint + "/preview", json=change).json()
        assert client.post(f"{endpoint}/{plan['plan_id']}/apply").is_success
        current = client.get(
            "/api/resources/memory/facts/detail", params={"source": selection["source"]}
        )
        assert current.json()["text"] == change["text"]
        original = client.post("/api/resources/memory/facts/evidence", json=selection)
        assert original.json() == expected.json()


def test_history_uses_identified_person_local_dates_and_summary_pricing(
    tuning: TuningService, rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = tuning.people.meet("qq", "owner", "合成人物")
    tuning.allowed.clear()
    tuning.allowed.add(ConversationKey("qq", "100", "group", "309"))
    rig.add("first", "待处理原件", sender="owner", recipient="309")
    rig.add("other", "其他发言", sender="other", recipient="309")
    rig.index.summary_person_for_claim = lambda _conn, _scope, sender: (
        owner.id if sender == "owner" else None
    )
    with rig.index.write_tx("test.freeze_history") as conn:
        conn.execute(
            """UPDATE memory_summary_cutover SET sequence=(SELECT max(id) FROM inbox_messages)
               WHERE family='inbox'"""
        )
    routes = ModelsConfig.model_validate(
        {
            "providers": [
                {
                    "name": "mock",
                    "protocol": "openai",
                    "base_url": "https://example.invalid/v1",
                    "api_key_env": "AUREUS_KEY_MOCK",
                }
            ],
            "models": [
                {
                    "name": "test",
                    "identifier": "model",
                    "provider": "mock",
                    "max_tokens": 123,
                    "price_in": 2.0,
                    "price_out": 4.0,
                }
            ],
            "organs": {
                "memory": {"models": ["test"], "max_tokens": 100},
                "summarizer": {"models": ["test"], "max_tokens": 500},
            },
        }
    )
    monkeypatch.setattr(tuning.config, "read_models", lambda: (True, routes))
    local_date = (
        rig.clock.now().astimezone(tuning.config.runtime.time.build_calendar().timezone).date()
    )
    endpoint = "/api/resources/memory/backfill/preview"
    with TestClient(tuning.app, client=("127.0.0.1", 50000), headers=_ORIGIN) as client:
        assert client.post("/api/login", json={"password": GOOD}).is_success
        status = client.get("/api/resources/memory/work?include_history=true").json()["history"]
        [room] = status["conversations"]
        body = {
            "mode": "selected",
            "person": "合成人物",
            "conversation": room["key"],
            "from_date": local_date.isoformat(),
            "before_date": (local_date + timedelta(days=1)).isoformat(),
        }
        plan = client.post(endpoint, json=body).json()
        assert plan["eligible"] == plan["windows"] == plan["excluded"] == 1
        assert plan["output_limit"] == 500
        assert plan["estimated_cost"] == pytest.approx(
            (plan["input_chars"] * 2 + 500 * 4) / 1_000_000
        )
        prior = {
            "from_date": (local_date - timedelta(days=1)).isoformat(),
            "before_date": local_date.isoformat(),
        }
        assert client.post(endpoint, json=body | prior).json()["eligible"] == 0
        assert client.post(endpoint, json=body | {"person": "无人"}).status_code == 422
