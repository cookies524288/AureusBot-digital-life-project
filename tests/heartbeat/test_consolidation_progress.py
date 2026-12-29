"""Exercise D401 with a manual clock, isolated inbox and fake summarizer."""

import json
import sqlite3
from contextlib import closing
from datetime import timedelta

import pytest

from aureus.common import MemoryConfig
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.memory_consolidation import ConsolidationOutcome
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.memory import LifecycleAction, MemorySource, parse_delta
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_memory_summary import _EMPTY, _PREFERENCE, Rig, _answer, _proposal
from tests.heartbeat.test_memory_summary import rig as rig


@pytest.mark.asyncio
@pytest.mark.parametrize("web", [False, True], ids=["qq", "web"])
async def test_quiet_tail_waits_an_hour_after_last_eligible_message(rig: Rig, web: bool) -> None:
    rig.runner.config = MemoryConfig()
    rig.source.timeline = rig.timeline
    rig.source.web_enabled = lambda: web
    scope = WEB_PRIVATE_SCOPE if web else rig.scope
    requests: list[OrganRequest] = []

    def add(message_id: str) -> None:
        if web:
            rig.timeline.append(
                "message",
                message_id,
                ActorType.USER,
                actor_id="local",
                visibility=VisibilityScope.USER_ONLY,
                metadata={"channel": "web", "trust": "verified_user"},
            )
        else:
            rig.add(message_id, message_id)

    async def answer(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(request.organ_id, _EMPTY)

    add("earlier")
    rig.clock.advance(timedelta(minutes=55))
    add("latest")
    rig.clock.advance(timedelta(minutes=59, seconds=59))
    idle = await rig.runner.run(answer, _PREFERENCE)
    rig.runner.finish(idle, rig.clock.now())
    assert "静默" in rig.runner.describe(rig.clock.now())
    assert not requests
    assert rig.index.summary_reference(scope)[0] == 0
    rig.clock.advance(timedelta(seconds=1))
    assert "等待复查" in rig.runner.describe(rig.clock.now())
    outcome = await rig.runner.run(answer, _PREFERENCE)
    assert outcome.completed
    rig.runner.finish(outcome, rig.clock.now())
    assert "写入 0 项" in rig.runner.describe(rig.clock.now())
    assert len(requests) == 1
    assert "earlier" in requests[0].prompt and "latest" in requests[0].prompt
    assert rig.index.summary_reference(scope)[0] == 2
    idle = await rig.runner.run(answer, _PREFERENCE)
    rig.runner.finish(idle, rig.clock.now())
    state = rig.runner.describe(rig.clock.now())
    assert "暂无" in state and "写入 0 项" in state and "静默" not in state
    assert "earlier" not in state and "latest" not in state and scope[0] not in state
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("reason", "category"),
    [
        ("evidence", "证据"),
        ("commit_rejected", "写入前复核"),
        ("source_changed", "授权"),
        ("OrganCallError", "模型调用失败"),
        ("PermissionDeniedError", "权限"),
        ("BudgetExceededError", "预算"),
        ("private_error", "未完成"),
    ],
)
def test_consolidation_reports_categories_without_text(
    rig: Rig, reason: str, category: str
) -> None:
    now = rig.clock.now()
    rejected = ConsolidationOutcome(scope=rig.scope, reason=reason)
    rig.runner.finish(rejected, now)
    rig.runner.finish(ConsolidationOutcome(reason="idle"), now)
    status = rig.runner.describe(now)
    assert category in status and "冷却" in status
    assert "private_" not in status and rig.scope[0] not in status
    assert "冷却" not in rig.runner.describe(now + timedelta(minutes=1))


@pytest.mark.asyncio
@pytest.mark.parametrize("delay", [0, 61])
@pytest.mark.parametrize("failure", ["format", "write"])
async def test_rejected_scope_does_not_block_a_healthy_scope(
    rig: Rig, delay: int, failure: str
) -> None:
    second = ConversationKey("qq", "100", "group", "301")
    rig.source.allows = lambda key: key in (rig.key, second)
    rig.add("a1", "first window")
    rig.add("a2", "first window")
    rig.clock.advance(timedelta(seconds=1))
    rig.add("b1", "second window", recipient="301")
    rig.add("b2", "second window", recipient="301")
    visits: list[str] = []
    if failure == "write":
        with closing(sqlite3.connect(rig.path)) as db, db:
            db.execute(
                """CREATE TRIGGER fail_cursor BEFORE INSERT ON memory_summary_cursors
                WHEN NEW.sequence = 2 BEGIN SELECT RAISE(ABORT, 'cursor failure'); END"""
            )

    async def answer(request: OrganRequest) -> OrganResponse:
        first = "first window" in request.prompt
        visits.append("first" if first else "second")
        return OrganResponse(request.organ_id, "{}" if first and failure == "format" else _EMPTY)

    rejected = await rig.runner.run(answer, _PREFERENCE)
    assert not rejected.completed
    assert rejected.reason == ("format" if failure == "format" else "error")
    rig.runner.finish(rejected, rig.clock.now())
    status = rig.runner.describe(rig.clock.now())
    assert "冷却" in status and ("格式" if failure == "format" else "存储") in status
    rig.clock.advance(timedelta(seconds=delay))
    assert rig.runner.due(rig.clock.now())
    accepted = await rig.runner.run(answer, _PREFERENCE)
    assert visits == ["first", "second"]
    assert accepted.completed
    rig.runner.finish(accepted, rig.clock.now())
    assert rig.index.summary_reference(rig.scope)[0] == 0
    assert rig.index.summary_reference((second.language_scope_key(), VisibilityScope.GROUP))[0] == 4
    if not delay:
        idle = await rig.runner.run(answer, _PREFERENCE)
        rig.runner.finish(idle, rig.clock.now())
        assert visits == ["first", "second"] and not rig.runner.due(rig.clock.now())
        rig.clock.advance(timedelta(minutes=1))
    assert rig.runner.due(rig.clock.now())
    assert not (await rig.runner.run(answer, _PREFERENCE)).completed
    # A failed transaction can retry the checkpoint without another organ call.
    assert visits == (["first", "second", "first"] if failure == "format" else ["first", "second"])


def _seed_fact(rig: Rig, index: int, sender: str = "200") -> None:
    place = f"City{index:02d}"
    message = f"m{index}"
    rig.add(message, f"I live in {place}.", sender=sender)
    rig.add(f"context{index}", "OK.")
    window = rig.window()
    delta = parse_delta(_answer(place, place, message=message, sender=sender), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)


@pytest.mark.parametrize("same_window", [True, False])
def test_shared_claim_identity(rig: Rig, same_window: bool) -> None:
    def batch(*projects: str, place: str = "海桐馆", replaces: int | None = None) -> int:
        start = rig.index.summary_reference(rig.scope)[0]
        facts, relations = [], []
        for n, project in enumerate(projects):
            key = f"venue{start + n}"
            excerpt = f"{project}演练{'改为' if replaces else '定在'}{place}"
            rig.add(key, excerpt + "。")
            facts.append(
                {
                    "fact_id": key,
                    "text": f"{project}的演练地点是{place}。",
                    "predicate": "演练地点",
                    "value": place,
                    "shared": True,
                    "replaces": replaces,
                    "source": {"message_id": key, "sender_id": "200", "excerpt": excerpt},
                    "image_evidence": [],
                }
            )
            relations.append({"subject": project, "predicate": "演练地点", "object": place})
        if len(projects) == 1:
            rig.add(f"filler{start}", "OK.")
        window = rig.window()
        delta = parse_delta(
            json.dumps(
                {
                    "facts": facts,
                    "relations": relations,
                    "entities": [*projects, place],
                    "summary": f"{'和'.join(projects)}的演练场地已确定为{place}。",
                }
            ),
            window,
        )
        with closing(sqlite3.connect(rig.path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            result = rig.index.commit_summary_in_transaction(
                conn, window, delta, rig.source.check_window
            )
        assert result is not None
        assert rig.index.summary_reference(rig.scope)[0] == start + 2
        return result

    if same_window:
        assert batch("星舟项目", "云山项目") == 2
    else:
        assert batch("星舟项目") == batch("云山项目") == 1
    assert batch("云山项目") == 0
    assert len(rig.index.search(["海桐馆"], (), 5, summary_scope=rig.scope, fact_only=True)) == 2
    assert len(rig.index.search_graph_recall(("海桐馆",), 5, summary_scope=rig.scope)) == 2
    assert batch("星舟项目", place="日光厅", replaces=1) == 1
    rig.index.close()
    rig.index.open()
    for project, venue in (("星舟项目", "日光厅"), ("云山项目", "海桐馆")):
        [hit] = rig.index.search_graph_recall((project,), 5, summary_scope=rig.scope)
        assert venue in hit.text


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.parametrize("position", [16, 17])
async def test_correction_beyond_window(rig: Rig, position: int) -> None:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_person_for_claim = lambda _conn, _scope, account: int(account)
    _seed_fact(rig, 0)
    for n in range(1, position):
        _seed_fact(rig, n, sender="201")
    old = MemorySource("aureus", "memory", "summary_facts", (1,))
    await rig.index.reinforce_recall([old.encode()])
    rig.add("change", "我搬到NewTown。")
    rig.add("ack", "OK.")
    window = rig.window()
    assert len(window.previous_facts) == 16
    shown = any(f.identifier == 1 for f in window.previous_facts)
    assert shown == (position == 16)
    delta = parse_delta(
        _answer("NewTown", "NewTown", message="change", replaces=1 if shown else None), window
    )
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    assert not rig.index.search(["City00"], (), 5, summary_scope=rig.scope)
    assert rig.index.search(["City01"], (), 5, summary_scope=rig.scope)
    with rig.index.read_connection() as conn:
        [(_, text)] = rig.index.profile_refresh_facts(conn, 200, rig.source.allows_scope)
        assert "NewTown" in text
        assert conn.execute(
            "SELECT 1 FROM memory_stale_marks WHERE target_kind='profile' AND target_key='200'"
        ).fetchone()
        operation = conn.execute("SELECT operation_id FROM memory_correction_audits").fetchone()[0]
    assert await rig.index.rollback_memory_correction(operation)
    assert rig.index.search(["City00"], (), 5, summary_scope=rig.scope)
    assert not rig.index.search(["NewTown"], (), 5, summary_scope=rig.scope)


def test_ambiguous_old_correction_preserves_active_values(rig: Rig) -> None:
    for n in range(18):
        _seed_fact(rig, n, sender="200" if n < 2 else "201")
    rig.add("change", "我搬到NewTown。")
    rig.add("ack", "OK.")
    window = rig.window()
    delta = parse_delta(_answer("NewTown", "NewTown", message="change"), window)
    assert not rig.index.commit_summary(window, delta, rig.source.check_window)
    assert rig.index.summary_reference(rig.scope)[0] == window.start
    for place in ("City00", "City01"):
        assert rig.index.search([place], (), 5, summary_scope=rig.scope)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["edit", "disable", "withdraw", "during", "unrelated"])
async def test_summary_context_revision(rig: Rig, change: str) -> None:
    _seed_fact(rig, 0)
    rig.add("next", "More news.")
    rig.add("ack", "OK.")
    prepared = await rig.runner.prepare()
    assert not isinstance(prepared, ConsolidationOutcome)
    if change == "withdraw":
        rig.inbox.mark_recalled(rig.key, "m0")
    elif change == "unrelated":
        rig.add("other", "Other room.", recipient="301")
    elif change != "during":
        allows = rig.source.allows_scope
        rig.index.summary_scope_allowed = allows
        source = MemorySource(
            "aureus", "memory", "summary_deltas" if change == "edit" else "summary_facts", (1,)
        )
        plan = rig.index.preview_lifecycle(
            source,
            "correct" if change == "edit" else "disable",
            "New summary." if change == "edit" else None,
            allows,
            lambda: True,
        )
        assert plan and rig.index.apply_lifecycle(
            str(plan["plan_id"]), allows, lambda: True, undo=False
        )
    calls = 0

    async def summarize(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        if change == "during":
            rig.inbox.mark_recalled(rig.key, "m0")
        return OrganResponse(request.organ_id, _EMPTY)

    result = await rig.runner.run(summarize, _PREFERENCE, prepared=prepared, daytime=True)
    assert calls == int(change in ("unrelated", "during"))
    assert result.completed == (change == "unrelated")
    assert rig.index.summary_reference(rig.scope)[0] == (4 if result.completed else 2)
    assert bool(rig.runner.daytime_gate(rig.clock.now())) == result.completed
    if not result.completed:
        assert rig.window().previous_summaries == (("New summary.",) if change == "edit" else ())


@pytest.mark.asyncio
@pytest.mark.parametrize("switch", ["consolidation_enabled", "consolidation_extract_enabled"])
async def test_disabled_producer_stops_prepared_work(rig: Rig, switch: str) -> None:
    _seed_fact(rig, 0)
    rig.add("next", "More news.")
    rig.add("ack", "OK.")
    prepared = await rig.runner.prepare()
    assert not isinstance(prepared, ConsolidationOutcome)
    rig.runner.config = rig.runner.config.model_copy(update={switch: False})

    async def forbidden(request: OrganRequest) -> OrganResponse:
        raise AssertionError("disabled producer was called")

    assert not (await rig.runner.run(forbidden, _PREFERENCE, prepared=prepared)).completed
    assert rig.index.summary_reference(rig.scope)[0] == 2
    assert rig.index.search(["City00"], (), 5, summary_scope=rig.scope)


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", [1, 17], ids=["recent", "outside-reference"])
@pytest.mark.parametrize("mixed", [False, True])
async def test_duplicate_facts_advance_once_and_only_new_evidence_is_published(
    rig: Rig, existing: int, mixed: bool
) -> None:
    for index in range(existing):
        _seed_fact(rig, index)
    rig.add("repeat", "I live in City00.")
    rig.add("other", "I live in NewTown.", sender="201", name="小花")
    answer = json.loads(_proposal("City00"))
    if mixed:
        answer["summary"] = [
            {"text": "U1：居住地点是City00。", "supports": ["F1"]},
            {"text": "U2居住在NewTown。", "supports": ["F2"]},
        ]
        answer["entities"].extend(["U2", "NewTown"])
        answer["relations"].append(
            {"subject": "U2", "predicate": "居住地点", "object": "NewTown", "supports": ["F2"]}
        )
        answer["facts"].append(
            {
                "id": "F2",
                "subject": "U2",
                "text": "U2居住在NewTown。",
                "predicate": "居住地点",
                "value": "NewTown",
                "evidence": ["M2"],
                "image_evidence": [],
            }
        )

    async def propose(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, json.dumps(answer))

    outcome = await rig.runner.run(propose, _PREFERENCE)
    assert outcome.completed
    assert outcome.reason == "deduplicated" and outcome.facts_written == int(mixed)
    rig.runner.finish(outcome, rig.clock.now())
    status = rig.runner.describe(rig.clock.now())
    assert "重复 1 项" in status and f"写入 {int(mixed)} 项" in status
    assert "City00" not in status and "NewTown" not in status
    assert outcome.duplicates == 1
    assert rig.index.summary_reference(rig.scope)[0] == 2 * existing + 2
    assert rig.source.next_window(2) is None
    with closing(sqlite3.connect(rig.path)) as connection:
        facts = connection.execute(
            "SELECT value, evidence FROM memory_summary_facts ORDER BY id"
        ).fetchall()
        deltas = connection.execute(
            "SELECT summary, entities, relations FROM memory_summary_deltas ORDER BY id"
        ).fetchall()
        dependencies = connection.execute(
            "SELECT fact_id FROM memory_fact_dependencies ORDER BY delta_id"
        ).fetchall()
    # A v2 relation has its own revision-bound projection. A verbatim copy
    # of its sole fact must not add a searchable paragraph.
    assert len(facts) == existing + int(mixed)
    assert len(deltas) == existing + 2 * int(mixed)
    assert dependencies == ([(existing + 1,)] if mixed else [])
    assert json.loads(facts[0][1]) == [[1, "m0", []]]
    if mixed:
        assert facts[-1][0] == "NewTown"
        assert json.loads(facts[-1][1]) == [[2 * existing + 2, "other", []]]
        assert all(not item[0] for item in deltas[existing:])
        assert json.loads(deltas[-1][2]) == [
            {"subject": "小花", "predicate": "居住地点", "object": "NewTown"}
        ]


def test_repeated_claim_still_needs_current_evidence_and_cannot_replace_itself(rig: Rig) -> None:
    _seed_fact(rig, 0)
    rig.add("repeat", "I live in City00.")
    rig.add("repeat2", "我搬到City00。")
    window = rig.window()
    with pytest.raises(ValueError):
        parse_delta(_answer("City00", "invented", message="repeat"), window)
    with pytest.raises(ValueError):
        parse_delta(_answer("City00", "City00", message="repeat2", replaces=1), window)
    assert rig.index.summary_reference(rig.scope)[0] == 2


@pytest.mark.parametrize("action", ["correct", "disable", "remove"])
@pytest.mark.parametrize("withdrawn", [False, True])
def test_duplicate_does_not_override_maintenance(
    rig: Rig, action: LifecycleAction, withdrawn: bool
) -> None:
    _seed_fact(rig, 0)
    [hit] = rig.index.search(["City00"], (), 2, summary_scope=rig.scope)
    assert hit.source is not None
    rig.index.summary_scope_allowed = rig.source.allows_scope
    text = "Corrected city." if action == "correct" else None
    allows = rig.source.allows_scope
    plan = rig.index.preview_lifecycle(hit.source, action, text, allows, lambda: True)
    assert plan is not None
    assert rig.index.apply_lifecycle(str(plan["plan_id"]), allows, lambda: True, undo=False)
    if withdrawn:
        rig.inbox.mark_recalled(rig.key, "m0")
    rig.add("repeat", "I live in City00.")
    rig.add("other", "I like being here.")
    window = rig.window()
    delta = parse_delta(_answer("City00", "City00", message="repeat"), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    assert rig.index.summary_reference(rig.scope)[0] == 4
    assert not rig.index.search(["City00"], (), 2, summary_scope=rig.scope)
    with closing(sqlite3.connect(rig.path)) as connection:
        assert connection.execute("SELECT count(*) FROM memory_summary_facts").fetchone() == (1,)


def test_independent_confirmation_can_replace_a_withdrawn_source(rig: Rig) -> None:
    _seed_fact(rig, 0)
    rig.inbox.mark_recalled(rig.key, "m0")
    rig.add("repeat", "I live in City00.")
    rig.add("other", "I like being here.")
    window = rig.window()
    delta = parse_delta(_answer("City00", "City00", message="repeat"), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    [hit] = rig.index.search(["City00"], (), 2, summary_scope=rig.scope)
    assert hit.evidence[0].reference == "repeat"


@pytest.mark.asyncio
@pytest.mark.parametrize("earlier_change", [True, False])
async def test_old_duplicate_cannot_consume_an_unresolved_correction(
    rig: Rig, earlier_change: bool
) -> None:
    _seed_fact(rig, 0)
    for index in range(1, 17):
        _seed_fact(rig, index, sender="201")
    rig.add("other", "我搬到NewTown。" if earlier_change else "OK.")
    rig.add("repeat", "我住在City00。" if earlier_change else "我更正一下，我住在City00。")
    window = rig.window()
    assert not any(fact.sender_id == "200" for fact in window.previous_facts)

    async def propose(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, _proposal("City00", "M2"))

    outcome = await rig.runner.run(propose, _PREFERENCE)
    assert not outcome.completed
    assert rig.index.summary_reference(rig.scope)[0] == window.start


@pytest.mark.asyncio
async def test_old_revision_beyond_sixteen_is_corrected_from_the_original(rig: Rig) -> None:
    _seed_fact(rig, 0)
    for index in range(1, 17):
        _seed_fact(rig, index, sender="201")
    rig.clock.advance(timedelta(days=32))
    rig.add("change", "我的居住地点换成NewTown了。")
    rig.add("context", "知道了。")

    async def propose(request: OrganRequest) -> OrganResponse:
        assert "City00" not in request.prompt
        assert request.context["task"] == "memory_consolidation"
        return OrganResponse(request.organ_id, _proposal("NewTown"))

    outcome = await rig.runner.run(propose, _PREFERENCE)
    assert outcome.completed and outcome.facts_written == 1
    assert not rig.index.search(["City00"], (), 5, summary_scope=rig.scope)
    assert rig.index.search(["NewTown"], (), 5, summary_scope=rig.scope)
    with rig.index.read_connection() as connection:
        assert (
            connection.execute(
                "SELECT superseded_by FROM memory_summary_facts WHERE id=1"
            ).fetchone()[0]
            == 18
        )


@pytest.mark.asyncio
async def test_withdrawal_after_scan_prevents_an_optional_call(rig: Rig) -> None:
    rig.add("first", "synthetic standalone")
    rig.add("second", "context")
    prepared = await rig.runner.prepare()
    assert not isinstance(prepared, ConsolidationOutcome)
    rig.inbox.mark_recalled(rig.key, "first")

    async def forbidden(request: OrganRequest) -> OrganResponse:
        raise AssertionError("withdrawn original reached the summarizer")

    outcome = await rig.runner.run(forbidden, _PREFERENCE, prepared=prepared, daytime=True)
    assert not outcome.completed and outcome.reason == "source_changed"
    assert rig.index.summary_reference(rig.scope) == (0, (), ())


@pytest.mark.asyncio
async def test_new_arrival_while_summarizing_invalidates_a_quiet_tail(rig: Rig) -> None:
    rig.add("earlier", "I live in City00.")
    rig.clock.advance(timedelta(hours=1))
    window = rig.window()
    assert window.quiet_tail

    async def propose(request: OrganRequest) -> OrganResponse:
        rig.add("latest", "我搬到NewTown。")
        return OrganResponse(request.organ_id, _proposal("City00"))

    outcome = await rig.runner.run(propose, _PREFERENCE)
    assert not outcome.completed
    assert rig.index.summary_reference(rig.scope) == (0, (), ())
    assert not rig.window().quiet_tail
