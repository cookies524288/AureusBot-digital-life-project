"""合成资料验证资源目录的业务分类、稳定定位与只读边界。"""

from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection
from aureus.memory import MemoryEntry, MemoryIndex
from aureus.memory.history import HistoricalMemory, MemoryEvidence, MemorySource
from aureus.memory.imported_messages import ImportedPlatformHistory
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord, VisibilityScope
from aureus.timeline.platform_history import LegacyPlatformHistory
from aureus.web.profile_sources import ProfileSources
from aureus.web.resource_api import ResourceStores, register_resource_routes


async def _require_session(request: Request) -> str:
    if request.cookies.get("session") != "test":
        raise HTTPException(401)
    return "test"


def test_memory_catalog_keeps_non_message_categories_and_edit_ids_separate(tmp_path: Path) -> None:
    path = tmp_path / "memory.db"
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    memory = MemoryIndex(path, timeline, clock)
    memory.open()
    stamp = clock.now()
    source = MemorySource("demo", "memory", "paragraphs", (1,))
    message_source = MemorySource("demo", "main", "mai_messages", (71,))
    evidence = (MemoryEvidence("message", "sample:71", message_source),)
    live = timeline.append("diary_written", "同期现场日记", ActorType.ME)
    excluded = timeline.append("diary_written", "同期未入索引日记", ActorType.ME)
    message = timeline.append(
        "message",
        "同期现场消息",
        ActorType.USER,
        visibility=VisibilityScope.GROUP,
        metadata={
            "channel": "qq",
            "account_id": "sample-account",
            "message_type": "group",
            "recipient_id": "sample-group",
        },
    )

    def describe(record: TimelineRecord) -> MemoryEntry | None:
        return None if record.id == excluded.id else MemoryEntry("合成人物", record.content)

    try:
        memory.index_more(10, describe)
        memory.publish(
            [
                HistoricalMemory(source, "同期迁入总结", recorded_at=stamp, evidence=evidence),
                HistoricalMemory(message_source, "同期迁入消息", recorded_at=stamp),
                HistoricalMemory(
                    MemorySource("demo", "memory", "fact_claims", (1,)),
                    "过期事实原件",
                    valid_to=stamp - timedelta(days=1),
                ),
                HistoricalMemory(
                    MemorySource("demo", "memory", "image_assets", (1,)),
                    "同期图片原件",
                    recorded_at=stamp,
                ),
            ]
        )
        app = FastAPI()
        register_resource_routes(
            app, _require_session, ResourceStores(memory=memory), same_origin=lambda _: True
        )
        with TestClient(app) as client:
            endpoint = "/api/resources/memory"
            params = {"q": "同期", "limit": 1}
            assert client.get(endpoint, params=params).status_code == 401
            client.cookies.set("session", "test")
            first = client.get(endpoint, params=params).json()
            assert first == client.get(endpoint, params={**params, "kind": "all"}).json()
            [history] = first["items"]
            assert first["total"] == 2 and first["counts"] == {"paragraphs": 2}
            assert first["next_offset"] == 1 and history["labels"] == ["paragraphs"]
            assert (
                history["kind"] == "history" and history["evidence"][0]["reference"] == "sample:71"
            )

            second = client.get(endpoint, params={**params, "offset": 1}).json()
            assert (
                second == client.get(endpoint, params={**params, "kind": "all", "offset": 1}).json()
            )
            [local] = second["items"]
            assert second["total"] == 2 and second["next_offset"] is None
            assert local["kind"] == "live" and local["labels"] == ["paragraphs"]
            assert local["entry_id"] == history["entry_id"] == live.id
            category = client.get(endpoint, params={"q": "同期", "category": "paragraphs"}).json()
            assert category["items"] == [history, local]
            legacy_history = client.get(
                endpoint, params={"kind": "history", "source_table": "paragraphs", "q": "同期"}
            ).json()
            assert legacy_history["total"] == 1 and not legacy_history["next_offset"]
            assert [item["text"] for item in legacy_history["items"]] == ["同期迁入总结"]
            legacy_live = client.get(endpoint, params={"kind": "live", "q": "现场"}).json()
            assert legacy_live["total"] == 1 and not legacy_live["next_offset"]
            raw, _ = memory.browse_live_page("", 0, 100)
            original = next(row for row in raw if row.record_id == live.id)
            # Freeze the pre-D517 live protocol. Search-only ownership must stay internal.
            legacy_fields = (
                "record_id",
                "recorded_at",
                "actor_label",
                "text",
                "source",
                "time_precision",
                "evidence",
                "relevance",
                "sparse_score",
                "is_enabled",
                "is_recallable",
                "original_text",
                "_source_fingerprint",
                "_is_interest_change",
                "first_person",
                "candidate_speaker",
                "matched_by_name",
                "requires_resource_recheck",
            )
            values = asdict(original)
            expected = TypeAdapter(dict[str, Any]).dump_python(
                {name: values[name] for name in legacy_fields}, mode="json"
            )
            assert legacy_live["items"] == [expected]
            assert {"owner_key", "is_shared_fact", "has_independent_support"}.isdisjoint(
                legacy_live["items"][0]
            )
            assert "_source_fingerprint" in expected and "_is_interest_change" in expected
            assert "kind" not in expected and "labels" not in expected
            assert [item["text"] for item in legacy_live["items"]] == ["同期现场日记"]
            for text in (excluded.content, "同期图片原件"):
                assert client.get(endpoint, params={"q": text}).json()["total"] == 0
            assert client.get(endpoint, params={"kind": "all"}).json()["counts"] == {
                "paragraphs": 2,
                "fact_claims": 1,
            }
            [platform_live] = LegacyPlatformHistory(path).page(
                ("qq", "sample-account", "group", "sample-group", None), before_id=None, limit=10
            )
            [platform_imported] = ImportedPlatformHistory(path).page(before_id=None, limit=10)
            assert platform_live == message
            assert platform_imported.source == message_source
            assert platform_imported.entry_id is not None
            assert platform_imported.text == "同期迁入消息"
            assert client.get(endpoint, params={"category": "messages"}).json()["items"] == []
            hidden_history = client.get(
                endpoint, params={"kind": "history", "source_table": "mai_messages"}
            ).json()
            assert hidden_history["items"] == []
            for kind, entry_id, original_text in (
                ("live", message.id, message.content),
                ("history", platform_imported.entry_id, platform_imported.text),
            ):
                for browse in ("all", kind):
                    page = client.get(endpoint, params={"kind": browse, "q": original_text}).json()
                    assert page["items"] == []
                assert not memory.search([original_text], (), 5)
                message_target = {"kind": kind, "entry_id": entry_id}
                edit = client.patch(endpoint, json={**message_target, "text": "不可修改"})
                removal = client.patch(
                    f"{endpoint}/batch", json={"targets": [message_target], "removed": True}
                )
                assert edit.status_code == 404 and removal.status_code == 409
            assert memory.get_history(message_source) is None
            assert timeline.get(message.id) == message
            assert ImportedPlatformHistory(path).page(before_id=None, limit=10) == [
                platform_imported
            ]

            target = {"kind": local["kind"], "entry_id": local["entry_id"]}
            assert client.patch(
                endpoint, json={**target, "text": "正文已修订", "is_enabled": False}
            ).is_success
            active = client.get(endpoint, params={**params, "recall": "enabled"}).json()
            assert active["total"] == 1 and active["items"][0]["text"] == "同期迁入总结"
            disabled = client.get(
                endpoint, params={**params, "q": "正文已修订", "recall": "disabled"}
            ).json()
            [item] = disabled["items"]
            assert item["text"] == "正文已修订" and item["original_text"] == live.content
            assert not memory.search(["正文已修订"], set(), 5)
            assert client.patch(endpoint, json={**target, "is_enabled": True}).is_success

            memory.close()
            with closing(open_connection(path)) as conn, conn:
                conn.execute("DROP TABLE memory_index")
                conn.execute("DROP TABLE memory_index_state")
            memory.open()
            memory.index_more(10, describe)
            assert [hit.text for hit in memory.search(["正文已修订"], set(), 5)] == ["正文已修订"]
            assert not memory.search([live.content], set(), 5)
            assert not memory.search([message.content, platform_imported.text], (), 5)
            original = memory.get_history(source)
            assert original is not None and original.text == "同期迁入总结"
            assert original.evidence == evidence
            facts = client.get(endpoint, params={"kind": "all", "category": "fact_claims"}).json()
            assert facts["items"][0]["is_recallable"] is False
            expired = {"kind": "history", "entry_id": facts["items"][0]["entry_id"]}
            assert client.patch(
                f"{endpoint}/batch", json={"targets": [expired], "removed": True}
            ).is_success
            assert not client.get(endpoint).json()["has_legacy_removals"]
            legacy = client.get(endpoint, params={"removed": True}).json()
            assert legacy["total"] == 1 and legacy["items"][0]["entry_id"] == expired["entry_id"]
            assert "has_legacy_removals" not in legacy
            recovery = client.get(endpoint, params={"removed": True, "recoverable_only": True})
            assert recovery.json()["total"] == 0 and not recovery.json()["has_legacy_removals"]
            assert client.get(endpoint, params={"recoverable_only": True}).status_code == 422
            assert client.patch(
                f"{endpoint}/batch", json={"targets": [expired], "removed": False}
            ).is_success
    finally:
        memory.close()
        timeline.close()


def test_people_catalog_keeps_recent_three_profiles_per_bound_person(tmp_path: Path) -> None:
    path = tmp_path / "people.db"
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    people = PeopleDirectory(path, clock)
    people.open()
    try:
        people.publish_history(
            [
                HistoricalRecord(
                    instance="demo",
                    kind=HistoricalKind.PROFILE,
                    source_key="[1]",
                    subject_key="[1]",
                    account=("qq", "synthetic-a"),
                    nickname="同名",
                ),
                HistoricalRecord(
                    instance="demo",
                    kind=HistoricalKind.PROFILE,
                    source_key="[2]",
                    subject_key="[2]",
                    account=("qq", "synthetic-b"),
                    nickname="同名",
                ),
                HistoricalRecord(
                    instance="demo",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key="[3]",
                    subject_key="[1]",
                    nickname="同名",
                    summary="第一份画像",
                    evidence=[71],
                ),
                HistoricalRecord(
                    instance="demo",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key="[5]",
                    subject_key="[1]",
                    profile_version=2,
                    summary="第二份画像",
                    evidence=[72],
                ),
                HistoricalRecord(
                    instance="demo",
                    kind=HistoricalKind.PROFILE_OVERRIDE,
                    source_key="[4]",
                    subject_key="[missing]",
                    nickname="同名",
                    summary="待关联画像",
                ),
            ]
        )
        people.publish_history(
            [
                HistoricalRecord(
                    instance="demo",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key=f"v{version}",
                    subject_key="[1]",
                    profile_version=version,
                    summary=f"近况{version}",
                    occurred_at=float(version),
                )
                for version in (3, 4)
            ]
        )
        people.publish_history(
            [
                HistoricalRecord(
                    instance="demo",
                    kind=HistoricalKind.ALIAS_OVERRIDE,
                    source_key="alias",
                    subject_key="[1]",
                    aliases=["小名"],
                    occurred_at=8,
                )
            ]
        )
        first_person = people.find("qq", "synthetic-a")
        second_person = people.find("qq", "synthetic-b")
        assert first_person is not None and second_person is not None
        assert first_person.id != second_person.id
        app = FastAPI()
        register_resource_routes(
            app, _require_session, ResourceStores(), profiles=ProfileSources(people=people)
        )
        with TestClient(app) as client:
            endpoint = "/api/resources/profiles"
            assert client.get(endpoint).status_code == 401
            client.cookies.set("session", "test")
            first = client.get(endpoint, params={"limit": 2}).json()
            assert first["total"] == 3 and first["next_offset"] == 2
            second = client.get(endpoint, params={"limit": 2, "offset": 2}).json()
            rows = first["items"] + second["items"]
            assert all(item["person_id"] == first_person.id for item in rows)
            assert [item["record"]["source_key"] for item in rows] == ["v4", "v3", "[5]"]
            assert second["next_offset"] is None
            assert client.get(endpoint, params={"q": "第一份画像"}).json()["total"] == 0
            assert client.get(endpoint, params={"q": "待关联画像"}).json()["total"] == 0
            assert client.get(endpoint, params={"include_versions": False}).json()["total"] == 1
    finally:
        people.close()
