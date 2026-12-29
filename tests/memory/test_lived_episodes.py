"""D499 episode admission, provenance, independent extraction and maintenance."""

from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from aureus.agenda import FindingStore
from aureus.common import ManualClock, MemoryConfig
from aureus.common.sqlite import open_connection, write_transaction
from aureus.heartbeat.recall import MemoryTracker, memory_entry
from aureus.memory import MemoryHit, MemoryIndex
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord

DAY = datetime(2026, 12, 21, tzinfo=UTC)


@dataclass
class LivedRig:
    path: Path
    timeline: TimelineDatabase
    index: MemoryIndex
    clock: ManualClock
    findings: FindingStore

    def observe(self, text: str, **fields: Any) -> TimelineRecord:
        data = dict(channel="qzone", account_id="11", author="林", author_id="22", id="post")
        data.update(fields)
        actor = ActorType.ME if data["author_id"] == data["account_id"] else ActorType.PERSON
        return self.timeline.append("qzone_feed_read", text, actor, metadata=data)

    def act(
        self,
        action: str,
        observation: TimelineRecord | None = None,
        *,
        status: str = "confirmed",
        marked: bool = True,
        account: str = "11",
        target: str = "post",
    ) -> TimelineRecord:
        receipt = dict(
            version=1,
            action=action,
            status=status,
            text="不复制的工具参数",
            account_id=account,
            target=target,
            observation_id=observation.id if observation else None,
        )
        data: dict[str, Any] = dict(
            channel="qzone",
            account_id=account,
            target_id=target,
            action=action,
            outcome="success" if status == "confirmed" else "failed",
            action_memory=receipt,
        )
        if marked:
            data["lived_episode"] = 1
        if observation and observation.metadata.get("message_id"):
            data["message_id"] = observation.metadata["message_id"]
        return self.timeline.append("qzone_action", "不复制的审计", ActorType.ME, metadata=data)

    def index_all(self) -> None:
        while self.index.index_more(
            4, lambda r: memory_entry(r, people=None, findings=self.findings)
        ):
            pass

    def lived(self, *terms: str) -> list[MemoryHit]:
        return self.index.search(terms, (), 20, kind="lived", since=DAY)


@pytest.fixture
def lived(tmp_path: Path) -> Iterator[LivedRig]:
    path = tmp_path / "lived.db"
    clock = ManualClock(DAY + timedelta(hours=9))
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    index = MemoryIndex(path, timeline, clock)
    index.open()
    findings = FindingStore(path, clock)
    findings.open()
    yield LivedRig(path, timeline, index, clock, findings)
    findings.close()
    index.close()
    timeline.close()


def test_only_supported_encounters_are_indexed(lived: LivedRig) -> None:
    root = lived.observe("小车测试", observation_batch="page")
    directed = lived.observe(
        "周几测试",
        author="蕊",
        author_id="33",
        message_id="nested",
        recipient_id="11",
        observation_batch="page",
        root_observation_offset=1,
        lived_episode=1,
    )
    invalid = dict(message_id="other", recipient_id="11", lived_episode=1)
    lived.observe("仅提及", **(invalid | {"recipient_id": "22"}))
    lived.observe("自己说", author_id="11", **invalid)
    lived.observe("跨批次", observation_batch="other", root_observation_offset=4, **invalid)
    lived.observe(
        "同名不同账号",
        account_id="99",
        root_observation_id=root.id,
        **(invalid | {"recipient_id": "99"}),
    )
    lived.act("like", root, account="99")
    lived.act("like", root, target="other")
    lived.act("unlike", root, marked=False)
    lived.act("comment", directed, status="unconfirmed")
    lived.act("like", root, status="failed")
    lived.act("browse", root)
    like = lived.act("like", root)
    unlike = lived.act("unlike", root)
    comment = lived.act("comment", directed)
    post = lived.act("post", target="")
    for kind in ("tool_called", "message", "working_memory_summary", "initiative_result"):
        lived.timeline.append(kind, "不复制的原件", ActorType.ME, metadata={"lived_episode": 1})
    lived.index_all()
    hits = lived.lived()
    assert [h.record_id for h in hits] == [post.id, comment.id, unlike.id, like.id, directed.id]
    assert "林（QQ 22）" in hits[-1].text and "蕊（QQ 33）" in hits[-1].text
    assert hits[-1].evidence[1].reference == f"timeline:{root.id}"
    assert hits[1].evidence[1].reference == f"timeline:{directed.id}"
    assert "小车" not in hits[0].text and "蕊" in hits[1].text
    assert lived.index.recheck_resource_hits(hits) == hits
    assert not lived.index.search(("不复制",), (), 20)
    assert not lived.index.consolidation_batch(1)
    rows, total, counts = lived.index.browse_text_resources("", "episodes", "", "", 0, 20)
    assert total == len(hits) == counts["episodes"]
    assert all(row["lived_episode"] and row["kind"] == "live" for row in rows)
    assert not lived.index.knowledge_missing("synthetic")
    diary = lived.timeline.append("diary_written", "小车日记", ActorType.ME)
    lived.index_all()
    batch = lived.index.consolidation_batch(1)
    assert batch and batch.items[0].reference == f"timeline:{diary.id}"
    assert lived.index.save_consolidation(batch, [])
    assert [item.text for item in lived.index.consolidated_candidates(5)] == [diary.content]


@pytest.mark.asyncio
async def test_agenda_and_findings_reuse_one_anchor_across_restart(lived: LivedRig) -> None:
    origin = lived.timeline.append(
        "exploration_started", "审计", ActorType.ME, metadata={"interest_id": 1, "query": "小车"}
    )
    found = lived.findings.add(1, "车轮结构", "合成资料", "https://example.invalid")
    result = dict(
        started_id=origin.id,
        interest_id=1,
        finding_id=found.id,
        outcome="found",
        action_memory=dict(version=1, action="explore", status="confirmed"),
    )
    record = lived.timeline.append(
        "exploration_result", "审计", ActorType.ME, metadata={**result, "lived_episode": 1}
    )
    for extra in (
        {},
        {"lived_episode": 1, "action_memory": {}},
        {"lived_episode": 1, "started_id": 0},
        {"lived_episode": 1, "started_id": str(origin.id)},
        {"lived_episode": 1, "outcome": "record_failed"},
    ):
        lived.timeline.append("exploration_result", "审计", ActorType.ME, metadata=result | extra)
    for status in ("expired", "cancelled", "dropped", "done"):
        closed = lived.timeline.append(
            "agenda_closed",
            "审计",
            ActorType.ME,
            metadata=dict(
                status=status,
                content="修好车轮",
                item_id=2,
                lived_episode=1,
                action_memory=dict(action="agenda_done", version=1, status="confirmed"),
            ),
        )
    disabled = MemoryConfig(record_lived_episodes=False)
    tracker = MemoryTracker(lived.index, disabled, None, lived.findings)
    await tracker.index_more()
    assert not tracker.failed
    lived.index.close()
    lived.index.open()
    completion, finding = lived.lived()
    assert completion.record_id == closed.id and "修好车轮" in completion.text
    assert finding.record_id == record.id and "小车" in finding.text and "车轮结构" in finding.text
    assert finding.evidence[1].reference == f"timeline:{origin.id}"
    assert finding.evidence[2].reference == str(found.id)
    assert len(lived.index.search(["车轮结构"], (), 10)) == 5
    assert lived.index.consolidation_batch(4) is not None
    with pytest.raises(ValidationError):
        MemoryConfig.model_validate({"record_lived_episodes": "false"})


def test_dependency_before_limit_and_before_adoption(lived: LivedRig) -> None:
    other = lived.observe("相同小车", account_id="88")
    valid = lived.act("like", other, account="88")
    root = lived.observe("相同小车")
    for _ in range(24):
        lived.act("like", root)
    lived.index_all()
    pending = lived.index.search(["小车"], (), 1)
    assert pending[0].record_id != valid.id
    deletion = lived.act("delete")
    assert not lived.index.recheck_resource_hits(pending)
    assert lived.index.search(["小车"], (), 1)[0].record_id == valid.id
    assert lived.index.browse_text_resources("小车", "", "", "", 0, 1)[1] == 1
    assert lived.index.browse_live_page("小车", 0, 1)[1] == 1
    lived.index_all()
    newest, remaining = lived.lived()
    assert newest.record_id == deletion.id and "小车" not in newest.text
    assert remaining.record_id == valid.id


@pytest.mark.asyncio
@pytest.mark.parametrize("batched", [False, True])
async def test_mismatched_finding_cannot_back_an_episode(lived: LivedRig, batched: bool) -> None:
    finding = lived.findings.add(2, "合成资料", "标题", "https://example.invalid")
    old = lived.timeline.append(
        "exploration_result",
        "旧收获",
        ActorType.ME,
        metadata={"outcome": "found", "finding_id": finding.id},
    )
    for fields in ({"interest_id": 1}, {"interest_id": 2, "open_loop_id": 7}):
        start = lived.timeline.append(
            "exploration_started", "审计", ActorType.ME, metadata={**fields, "query": "无关主题"}
        )
        lived.timeline.append(
            "exploration_result",
            "审计",
            ActorType.ME,
            metadata={
                **fields,
                "outcome": "found",
                "started_id": start.id,
                "finding_id": finding.id,
                "lived_episode": 1,
                "action_memory": {"version": 1, "action": "explore", "status": "confirmed"},
            },
        )
    if batched:
        await MemoryTracker(lived.index, MemoryConfig(), None, lived.findings).index_more()
    else:
        lived.index_all()
    assert not lived.lived()
    assert [hit.record_id for hit in lived.index.search(["合成资料"], (), 8)] == [old.id]


def test_lifecycle_rebuild_and_long_edits(lived: LivedRig) -> None:
    root = lived.observe("小车测试")
    action = lived.act("like", root)
    lived.index_all()
    [original] = lived.lived("小车")
    target = ("live", action.id)
    assert lived.index.update_resource("live", action.id, None, False)
    assert not lived.lived() and not lived.index.recheck_resource_hits([original])
    assert lived.index.update_resource("live", action.id, None, True)
    assert lived.index.set_resources_removed([target], True)
    assert not lived.lived()
    assert lived.index.set_resources_removed([target], False)
    revised = "更正" + "车" * 200
    assert lived.index.update_resource("live", action.id, revised, None)
    [first] = lived.lived("更正")
    assert first.actor_label == original.actor_label and first.recall_key == original.recall_key
    assert "维护者修订" in first.text and not lived.lived("小车")
    assert lived.lived("点赞")[0].recall_key == first.recall_key
    assert lived.index.search(("空间已点赞",), (), 1)[0].actor_label == original.actor_label
    assert lived.index.recheck_resource_hits([first]) == [first]
    assert lived.index.update_resource("live", action.id, revised + "改变", None)
    assert first.text == lived.lived()[0].text and not lived.index.recheck_resource_hits([first])
    for removed in (False, True):
        if removed:
            [row], _, _ = lived.index.browse_text_resources("", "episodes", "", "", 0, 1)
            assert lived.index.permanently_remove([("live", action.id, row["removal_version"])])
        with write_transaction(lived.path, operation="test.rebuild") as connection:
            connection.execute("DELETE FROM memory_index")
            connection.execute("UPDATE memory_index_state SET indexed_through=0")
        lived.index_all()
        with closing(open_connection(lived.path, read_only=True)) as connection:
            assert [r[0] for r in connection.execute("SELECT rowid FROM memory_index")] == (
                [] if removed else [action.id]
            )
        assert bool(lived.lived("更正")) != removed
        assert lived.timeline.get(action.id) == action
