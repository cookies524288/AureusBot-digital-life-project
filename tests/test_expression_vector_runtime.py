"""一个离线运行检查：经过收件、真实回复请求、持久向量及失效回退。"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from aureus.common import Clock, ManualClock
from aureus.core import model_runtime, runtime
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.memory import ExpressionVectorIndex, LanguageContent, LanguageKind, LanguageStore
from aureus.memory.language_matching import ExpressionReviewStatus
from aureus.organs import LOCAL_EXPRESSION_EMBEDDING, KeyResolver, ModelRoute, ModelsConfig
from aureus.organs.llm_adapter import EmbeddingOrgan, LLMOrgan, _import_litellm
from aureus.organs.model_breaker import ModelCircuitBreaker
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_judging_flow import NOW
from tests.test_exploration_runtime import _paths


def test_test_module_collection_does_not_import_litellm_or_connect(tmp_path: Path) -> None:
    program = """
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

connections = []

def reject_network(event, arguments):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        connections.append(event)
        raise OSError("network disabled")

sys.addaudithook(reject_network)
import tests.test_expression_vector_runtime
assert "litellm" not in sys.modules
assert "tiktoken" not in sys.modules
from aureus.organs import _offline_encoding
from aureus.organs.http_transport import count_prompt_tokens

directories = []
prepare = _offline_encoding._prepare_cache
def record_cache(source, destination):
    directories.append(destination)
    prepare(source, destination)
_offline_encoding._prepare_cache = record_cache
messages = [{"role": "user", "content": "你好，今天怎么样？"}]
with ThreadPoolExecutor(max_workers=4) as pool:
    counts = list(pool.map(count_prompt_tokens, [messages] * 4))
assert counts[0] > 0 and len(set(counts)) == 1
assert len(directories) == 1 and not directories[0].exists()
assert os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] == "False"
assert os.environ["TIKTOKEN_CACHE_DIR"] == os.environ["CUSTOM_TIKTOKEN_CACHE_DIR"] == sys.argv[1]
import tiktoken
for name in ("cl100k_base", "p50k_base", "o200k_base"):
    assert tiktoken.get_encoding(name).encode("你好")
assert not list(Path(sys.argv[1]).iterdir())
assert not connections, connections
"""
    completed = subprocess.run(
        [sys.executable, "-c", program, str(tmp_path)],
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
        env={
            **os.environ,
            "LITELLM_LOCAL_MODEL_COST_MAP": "False",
            "TIKTOKEN_CACHE_DIR": str(tmp_path),
            "CUSTOM_TIKTOKEN_CACHE_DIR": str(tmp_path),
        },
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_switch", ("", "use_vector_expression = false\n"))
async def test_local_expression_vectors_reach_actual_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy_switch: str
) -> None:
    paths = _paths(tmp_path)
    config = (
        # 本用例只测回复后的按需补建；自动建索引另有测试覆盖（D125）。
        "[indexing]\nauto_build_enabled = false\n"
        "[heartbeat]\nplanning_enabled = true\ninbox_debounce_enabled = false\n"
        # Each turn must reach the mock while the manual clock stays fixed.
        "[body]\nsleep_enabled = false\nfatigue_batch_seconds = 0\n[judge]\nenabled = false\n"
        "[language]\n"
    )
    paths.runtime_config_file.write_text(config + legacy_switch, encoding="utf-8")
    store = LanguageStore(paths.database_file)
    store.open()
    kind = LanguageKind.EXPRESSION
    keys = [
        store.add_entry(kind, LanguageContent(f"向量暗号-{i:02}", f"无关场景-{i:02}", "例句不外送"))
        for i in range(10)
    ]
    assert store.review_expressions([keys[0]], ExpressionReviewStatus.REJECTED, "旧审核", NOW) == 1
    store.add_entry(kind, LanguageContent("词法暗号", "普通跑步"))
    store.add_entry(kind, LanguageContent("禁用暗号", "其他场景"))
    models = ModelsConfig.model_validate(
        {
            "providers": [
                {
                    "name": "chat",
                    "protocol": "openai",
                    "base_url": "https://chat.invalid/v1",
                    "api_key_env": "AUREUS_KEY_VECTOR_FIXTURE",
                },
                {"name": "local", "protocol": "openai", "base_url": "http://localhost:12345/v1"},
            ],
            "models": [
                {"name": "chat", "identifier": "chat-model", "provider": "chat"},
                {
                    "name": "local",
                    "identifier": "local-embed",
                    "provider": "local",
                    "kind": "embedding",
                },
                {
                    "name": "remote",
                    "identifier": "remote-embed",
                    "provider": "chat",
                    "kind": "embedding",
                },
            ],
            "organs": {
                "planner": {"models": ["chat"]},
                "replyer": {"models": ["chat"]},
                "text_embedding": {"models": ["remote", "local"]},
            },
        }
    )
    monkeypatch.setattr(runtime, "load_models_config", lambda _paths: models)
    monkeypatch.setenv("AUREUS_KEY_VECTOR_FIXTURE", "sk-fixture")
    reply_prompts: list[str] = []
    batches: list[list[str]] = []
    query_vector = [1.0, 0.0]
    avoid = ["禁用暗号"]
    batch_received = asyncio.Event()

    def local(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1" and request.url.path == "/v1/embeddings"
        body = json.loads(request.content)
        assert body["model"] == "local-embed"
        texts: list[str] = body["input"]
        batches.append(texts)
        vectors = []
        for text in texts:
            if text.startswith("情景："):
                assert "\n风格：" in text and "例句不外送" not in text
                vector = (
                    [1.0, 0.0]
                    if "暗号-00" in text or "禁用暗号" in text
                    else [0.0, 1.0]
                    if "暗号-01" in text
                    else [-1.0, 0.0]
                )
            else:
                vector = query_vector
            vectors.append({"index": len(vectors), "embedding": vector})
        if len(texts) > 1:
            batch_received.set()
        return httpx.Response(200, json={"data": vectors, "usage": {"prompt_tokens": 999}})

    def chat(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "chat.invalid" and request.url.path == "/v1/chat/completions"
        messages = json.loads(request.content)["messages"]
        text = "\n".join(item["content"] for item in messages)
        if "你需要对当前局面进行判断" in text:
            arguments = json.dumps(
                {
                    "intent": "继续聊天",
                    "reason": "不应嵌入的理由",
                    "monologue": "我想表达合成方向",
                    "expression_intent": {"scene": "普通跑步", "avoid": avoid},
                },
                ensure_ascii=False,
            )
            message = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "synthetic_reply",
                        "type": "function",
                        "function": {"name": "reply", "arguments": arguments},
                    }
                ],
            }
            finish_reason = "tool_calls"
        else:
            assert messages[0]["role"] == "system"
            assert "不要向对方透露用户的称呼、聊天内容" in messages[0]["content"]
            reply_prompts.append(text)
            message = {"role": "assistant", "content": "收到。"}
            finish_reason = "stop"
        return httpx.Response(
            200,
            json={
                "id": "synthetic",
                "object": "chat.completion",
                "created": 1,
                "model": "chat-model",
                "choices": [
                    {
                        "index": 0,
                        "message": message,
                        "finish_reason": finish_reason,
                    }
                ],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
            },
        )

    transport = httpx.MockTransport(local)

    class MockEmbedding(EmbeddingOrgan):
        def __init__(
            self,
            organ_id: str,
            routes: tuple[ModelRoute, ...],
            resolver: KeyResolver,
            *,
            clock: Clock | None = None,
            circuit_breaker: ModelCircuitBreaker | None = None,
        ) -> None:
            super().__init__(
                organ_id,
                routes,
                resolver,
                transport=transport,
                clock=clock,
                circuit_breaker=circuit_breaker,
            )

    class MockLLM(LLMOrgan):
        def __init__(
            self,
            organ_id: str,
            routes: tuple[ModelRoute, ...],
            key_resolver: KeyResolver,
            completion: object = None,
            token_counter: object = None,
            sleep: object = None,
            *,
            prompts: object = None,
            transport: object = None,
            clock: Clock | None = None,
            circuit_breaker: ModelCircuitBreaker | None = None,
        ) -> None:
            super().__init__(
                organ_id,
                routes,
                key_resolver,
                transport=httpx.MockTransport(chat),
                clock=clock,
                circuit_breaker=circuit_breaker,
            )

    monkeypatch.setattr(model_runtime, "EmbeddingOrgan", MockEmbedding)
    monkeypatch.setattr(model_runtime, "LLMOrgan", MockLLM)
    clock = ManualClock(NOW)

    async def reply(core: runtime.Core, number: int) -> str:
        heart = core.heartbeat
        assert heart.submit(
            Perception(
                "smoke",
                "local",
                "刚才普通跑步。",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                MessageRoute("bot", "group", "group", str(number)),
                mentioned=True,
            )
        )
        for _ in range(3):
            await heart.beat()
            await heart.wait_for_thought()
        assert len(reply_prompts) == number
        return reply_prompts[-1]

    async with httpx.AsyncClient(transport=httpx.MockTransport(chat)) as client:
        litellm = _import_litellm()
        monkeypatch.setattr(litellm, "aclient_session", client)
        litellm.in_memory_llm_clients_cache.flush_cache()
        try:
            with runtime.open_core(paths, clock=clock, to_console=False) as core:
                core.heartbeat.attach_channel("smoke", lambda _message: None)
                core.heartbeat.wake_up()
                assert "词法暗号" in await reply(core, 1)
                await asyncio.wait_for(batch_received.wait(), 5)
                assert core.models is not None
                space = core.models.local_expression_space
                assert space is not None
                index = ExpressionVectorIndex(paths.database_file)
                for _ in range(100):
                    if len(index.indexed(space, store.expression_candidates(None))) == 12:
                        break
                    await asyncio.sleep(0.01)
                assert len(index.indexed(space, store.expression_candidates(None))) == 12
                await core.heartbeat.shut_down()
            with runtime.open_core(paths, clock=clock, to_console=False) as core:
                core.heartbeat.attach_channel("smoke", lambda _message: None)
                core.heartbeat.wake_up()
                first = await reply(core, 2)
                query_vector[:] = [0.0, 1.0]
                second = await reply(core, 3)
                expected_query = (
                    "表达选择意图： - 表达场景：普通跑步 - 避免表达：禁用暗号 "
                    "本次回复的内心独白： 我想表达合成方向"
                )
                assert batches[1:] == [
                    [expected_query + " 内心独白：我想表达合成方向"],
                    [expected_query + " 内心独白：我想表达合成方向 我想表达合成方向"],
                ]
                assert first.index("向量暗号-00") < first.index("向量暗号-01")
                assert second.index("向量暗号-01") < second.index("向量暗号-00")
                # D432 retains prior tool arguments. Account for every match in the wire payload.
                for previous, prompt in enumerate((first, second), 1):
                    [history] = [
                        json.loads(line)["自我轨迹"]
                        for line in prompt.splitlines()
                        if line.startswith('{"自我时间线说明"')
                    ]
                    prior_avoid = [
                        item
                        for item in history
                        if item["kind"] == "tool"
                        and item["summary"].startswith("reply(")
                        and '"avoid": ["禁用暗号"]' in item["summary"]
                    ]
                    assert prompt.count("禁用暗号") == len(prior_avoid) == previous
                # The same high-scoring expression must be selected when explicitly allowed.
                avoid.clear()
                assert "可用「禁用暗号」" in await reply(core, 4)
                assert "禁用暗号" not in batches[-1][0]
                avoid.append("禁用暗号")
                assert store.set_removed(kind, keys[:3], True)
                count = len(batches)
                assert "词法暗号" in await reply(core, 5)
                assert len(batches) == count == 4
                assert all(
                    entry.cost == 0
                    for entry in core.ledger.latest_entries(30)
                    if entry.organ_id == LOCAL_EXPRESSION_EMBEDDING
                )
                assert core.ledger.tokens_used_in_month(clock.now()) < 999
                assert store.set_removed(kind, keys[:3], False)
                assert core.models is not None
                for number, expression_models in enumerate((("remote",), ()), start=6):
                    organs = models.model_dump()["organs"]
                    organs["text_embedding"]["models"] = list(expression_models)
                    changed = ModelsConfig.model_validate({**models.model_dump(), "organs": organs})
                    core.models.apply(core.models.prepare(changed))
                    assert core.models.local_expression_space is None
                    assert "词法暗号" in await reply(core, number)
                    assert len(batches) == count
                await core.heartbeat.shut_down()
        finally:
            litellm.in_memory_llm_clients_cache.flush_cache()
