"""表达召回：快速模型选择与失败回退（D119）。"""

import asyncio
import json
import threading
from pathlib import Path

import pytest

from aureus.common import LanguageConfig
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.round_trace import CURRENT_TRACE
from aureus.memory import ExpressionVectorIndex, LanguageContent, LanguageKind, LanguageStore
from aureus.memory.expression_index import ExpressionIndexConflictError
from aureus.organs import LOCAL_EXPRESSION_EMBEDDING, OrganCallError, OrganRequest, OrganResponse
from tests.heartbeat.test_main_loop import Factory, ScriptedOrgans
from tests.planner_fixtures import plan_response

SPACE = "synthetic-expression-space"
PLAN = Plan(
    should_reply=True,
    intent="回应",
    length=None,
    reason="",
    monologue="我想表达合成方向",
)


class FakeCall:
    """应答本地嵌入和表达选择，并记录选择请求。"""

    def __init__(self, selected: list[object] | None = None, failure: Exception | None = None):
        self.requests: list[OrganRequest] = []
        self.selected = selected
        self.failure = failure

    async def __call__(self, request: OrganRequest) -> OrganResponse:
        if request.organ_id == LOCAL_EXPRESSION_EMBEDDING:
            return OrganResponse(
                request.organ_id,
                "",
                metadata={"embedding_space": SPACE},
                embeddings=((1.0, 0.0),),
            )
        self.requests.append(request)
        if self.failure is not None:
            raise self.failure
        return OrganResponse(request.organ_id, json.dumps({"selected_ids": self.selected}))

    @property
    def selection_requests(self) -> list[OrganRequest]:
        return [
            request
            for request in self.requests
            if request.context.get("task") == "expression_selection"
        ]


def build_recall(
    tmp_path: Path,
    count: int = 20,
    *,
    selected: list[object] | None = None,
    failure: Exception | None = None,
) -> tuple[ExpressionRecall, FakeCall]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    for index in range(count):
        store.add_entry(
            LanguageKind.EXPRESSION,
            LanguageContent(f"说法{index:02}", f"场景{index:02}"),
        )
    index = ExpressionVectorIndex(tmp_path / "language.sqlite")
    entries = store.expression_candidates(None)
    index.publish(SPACE, entries, [(1.0, position / 100) for position in range(len(entries))])
    call = FakeCall(selected, failure)
    recall = ExpressionRecall(store, index, LanguageConfig(), call)
    recall.space = SPACE
    return recall, call


def _candidate_styles(prompt: str) -> list[str]:
    block = prompt.split("候选表达方式：\n", 1)[1]
    return [line.split("风格=")[1] for line in block.splitlines()]


@pytest.mark.asyncio
async def test_background_backfill_does_not_inherit_active_round(tmp_path, monkeypatch):
    recall, _call = build_recall(tmp_path)
    seen = []

    async def probe(_space, _scope):
        seen.append(CURRENT_TRACE.get())

    monkeypatch.setattr(recall, "_build", probe)
    trace = object()
    token = CURRENT_TRACE.set(trace)
    try:
        recall.backfill(None)
        await asyncio.sleep(0)
        assert seen == [None]
        assert CURRENT_TRACE.get() is trace
    finally:
        CURRENT_TRACE.reset(token)
        await recall.close()


@pytest.mark.asyncio
async def test_background_backfill_conflict_is_logged_without_unhandled_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    recall, _call = build_recall(tmp_path)

    async def fail_publish(*_args: object, **_kwargs: object) -> None:
        raise ExpressionIndexConflictError(SPACE)

    monkeypatch.setattr(recall, "_publish_missing", fail_publish)
    caplog.set_level("WARNING", logger="aureus.heartbeat.expression_recall")
    try:
        recall.backfill(None)
        task = recall._backfill
        assert task is not None
        await task
        assert not task.cancelled()
        assert task.exception() is None
        assert any(
            "表达向量补建未完成（ExpressionIndexConflictError）" in record.getMessage()
            for record in caplog.records
        )
    finally:
        await recall.close()


@pytest.mark.asyncio
async def test_expression_selection_uses_fast_model(tmp_path: Path) -> None:
    """召回后交给 fast_model 按 0–5 条协议挑选。"""
    recall, call = build_recall(tmp_path, selected=[2])
    block = await recall.reference(PLAN, None)
    assert block is not None
    [request] = call.selection_requests
    assert request.organ_id == "fast_model"
    assert request.context["task"] == "expression_selection"
    assert "0 到 5 条" in request.prompt
    assert '{"selected_ids":[1,2]}' in request.prompt
    styles = _candidate_styles(request.prompt)
    assert len(styles) == 20
    assert f"可用「{styles[1]}」" in block
    assert f"可用「{styles[0]}」" not in block


@pytest.mark.asyncio
async def test_default_candidate_limit_is_twenty(tmp_path: Path) -> None:
    """默认配置只把 20 条候选交给 fast_model，最终仍最多选中 5 条（D184）。"""
    recall, call = build_recall(tmp_path, count=60, selected=[1, 2, 3, 4, 5, 6])
    block = await recall.reference(PLAN, None)
    assert block is not None
    [request] = call.selection_requests
    assert len(_candidate_styles(request.prompt)) == 20
    assert len([line for line in block.splitlines() if line.startswith("- 当「")]) == 5


@pytest.mark.asyncio
async def test_expression_selection_falls_back_to_top_five(tmp_path: Path) -> None:
    """没有 fast_model 或调用失败时退回向量前 5，不整池注入。"""
    failures: list[Exception] = [
        ValueError("器官 fast_model 未注册"),
        OrganCallError("fast_model", ["合成失败"]),
    ]
    for index, failure in enumerate(failures):
        recall, _call = build_recall(tmp_path / str(index), count=60, failure=failure)
        block = await recall.reference(PLAN, None)
        assert block is not None
        assert len([line for line in block.splitlines() if line.startswith("- 当「")]) == 5


@pytest.mark.asyncio
async def test_expression_selection_empty_array_injects_nothing(tmp_path: Path) -> None:
    """选择结果为空数组时本轮不注入表达块。"""
    recall, _call = build_recall(tmp_path, selected=[])
    assert await recall.reference(PLAN, None) == ""


@pytest.mark.asyncio
async def test_expression_selection_filters_invalid_ids(tmp_path: Path) -> None:
    """越界、重复和非整数编号被过滤，全部无效按空数组处理。"""
    recall, _call = build_recall(tmp_path, selected=[0, 1, 1, "2", 99, 2.0])
    block = await recall.reference(PLAN, None)
    assert block is not None
    assert len([line for line in block.splitlines() if line.startswith("- 当「")]) == 1


@pytest.mark.asyncio
async def test_vector_selection_records_usage_off_event_loop_and_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recall, _call = build_recall(tmp_path, selected=[2])
    loop_thread = threading.get_ident()
    recorded: list[tuple[str, ...]] = []
    worker_threads: list[int] = []

    def record_usage(kind: LanguageKind, keys: list[str], _now: object) -> None:
        assert kind == LanguageKind.EXPRESSION
        recorded.append(tuple(keys))
        worker_threads.append(threading.get_ident())

    monkeypatch.setattr(recall._language, "record_usage", record_usage)

    factory = Factory(tmp_path / "timeline.sqlite")
    try:
        harness = factory.make()
        harness.heartbeat._conversation.expression_recall = recall
        harness.heartbeat._conversation._capabilities._language = recall._language
        harness.heartbeat.wake_up()
        await harness.exchange("测试场景")
        replies = [r for r in harness.organs.requests if r.context.get("task") == "reply"]
        assert len(replies) == 1
        assert any("可用「" in text for _, text in replies[0].preceding_messages)
    finally:
        await recall.close()
        factory.close()
    assert len(recorded) == 1
    assert len(recorded[0]) == 1
    assert worker_threads[0] != loop_thread


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [False, True])
async def test_planner_only_is_read_only_and_reply_records_its_prompt_once(
    tmp_path: Path, reply: bool
) -> None:
    from contextlib import closing
    from sqlite3 import connect

    from aureus.memory import LanguageProposal, LanguageSample

    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    samples = [
        LanguageSample(f"t:{index}", index, f"person:{index}", "GG 跑步向前冲")
        for index in range(1, 5)
    ]
    store.observe(
        samples,
        [
            LanguageProposal(LanguageKind.JARGON, "GG", "午后训练", (1, 2, 3, 4)),
            LanguageProposal(LanguageKind.EXPRESSION, "向前冲", "跑步", (1,)),
        ],
    )

    class Caller(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                self.requests.append(request)
                return plan_response(request, {"reply": reply, "intent": "跑步"})
            return await super().call(request)

    factory = Factory(tmp_path / "timeline.sqlite")
    try:
        harness = factory.make(Caller())
        harness.heartbeat._conversation._capabilities._language = store
        harness.heartbeat.wake_up()
        await harness.exchange("GG 跑步")
        plans = [r for r in harness.organs.requests if r.context.get("task") == "plan"]
        assert plans and "午后训练" in plans[0].prompt
        replies = [r for r in harness.organs.requests if r.context.get("task") == "reply"]
        assert len(replies) == int(reply)
        if replies:
            assert any(
                "午后训练" in text and "向前冲" in text for _, text in replies[0].preceding_messages
            )
        with closing(connect(path)) as connection:
            counts = connection.execute("SELECT use_count FROM language_usage").fetchall()
        assert counts == ([(1,), (1,)] if reply else [])
    finally:
        factory.close()


@pytest.mark.asyncio
async def test_reference_loads_candidates_once_for_initial_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recall, _call = build_recall(tmp_path, selected=[1])
    recall.has_reranker = True
    candidates = recall._candidates
    loads = 0
    current = recall._language.current_expressions
    rechecks = []

    def recheck(entries):
        rechecks.append(len(entries))
        return current(entries)

    def counted(scope, avoid):
        nonlocal loads
        loads += 1
        return candidates(scope, avoid)

    async def rerank(_query, entries, _preference):
        return [(entry, 1.0) for entry in entries]

    monkeypatch.setattr(recall, "_candidates", counted)
    monkeypatch.setattr(recall._language, "current_expressions", recheck)
    monkeypatch.setattr(recall, "_rerank", rerank)
    try:
        result = await recall.reference(PLAN, None)
        assert result
        assert loads == 1
        assert len(rechecks) == 3
        assert rechecks[0] == rechecks[1] == 20
        assert 0 < rechecks[2] < rechecks[1]
    finally:
        await recall.close()
