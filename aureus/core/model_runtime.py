"""模型运行接线：准备新器官，文件写入成功后在原总线上热切换（D86）。"""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from hashlib import sha256

from aureus.common.clock import Clock, SystemClock
from aureus.common.config import DEFAULT_THOUGHT_DEADLINE_SECONDS, ConfigError
from aureus.organs import (
    LOCAL_EXPRESSION_EMBEDDING,
    RERANKER,
    FakePlanner,
    FakeReplyer,
    FakeReranker,
    KeyResolver,
    LLMOrgan,
    ModelRoute,
    ModelsConfig,
    Organ,
    OrganBus,
    PromptStore,
)
from aureus.organs.context_window import ContextAllowance, context_allowance
from aureus.organs.embedding_organ import ImageEmbeddingRoute
from aureus.organs.llm_adapter import (
    EmbeddingOrgan,
    RerankerOrgan,
    conversational_routes,
    local_expression_endpoint,
)
from aureus.organs.model_breaker import ModelCircuitBreaker
from aureus.organs.topology import resolve_task_organ

EMBEDDING_ORGANS = {"text_embedding": "embedding", "image_embedding": "image_embedding"}


def _registered_routes(config: ModelsConfig) -> Iterator[tuple[str, tuple[ModelRoute, ...]]]:
    """Match startup registration, including empty ordinary organs and derived local routes."""
    for name in config.organs:
        if name == LOCAL_EXPRESSION_EMBEDDING:
            continue
        routes = config.eligible_routes(name)
        if name in EMBEDDING_ORGANS:
            if routes:
                yield name, routes
                if name == "text_embedding":
                    local = next(
                        (route for route in routes if local_expression_endpoint(route)), None
                    )
                    if local is not None:
                        yield LOCAL_EXPRESSION_EMBEDDING, (local,)
            continue
        if name in (RERANKER, "vlm", "voice") and not routes:
            continue
        yield name, routes


def validate_model_pair(
    config: ModelsConfig, thought_deadline_seconds: float, planner_subagent_organ: str
) -> None:
    """Validate the cross-file settings used by startup and hot preparation."""
    if thought_deadline_seconds:
        for provider in config.providers:
            first = provider.first_chunk_timeout
            if first is not None and thought_deadline_seconds <= first:
                raise ConfigError(
                    "[heartbeat] thought_deadline_seconds 必须大于服务商 "
                    f"{provider.name} 的生效首包时限 first_token_timeout_seconds。"
                )
    if planner_subagent_organ and not any(
        name == planner_subagent_organ for name, _ in _registered_routes(config)
    ):
        raise ConfigError(f"子代理器官 {planner_subagent_organ} 没有在 models.toml 里配置。")


def _image_processors(config: ModelsConfig, available: set[str], *, fake: bool) -> tuple[str, str]:
    """Seal ordered effective routes and billing rules, without any credential fields."""

    def fingerprint(names: tuple[str, ...]) -> str:
        routes = [
            (
                name,
                route.provider.name,
                route.provider.protocol,
                route.provider.base_url,
                route.provider.max_retry,
                route.provider.timeout_seconds,
                route.provider.first_chunk_timeout,
                route.model.name,
                route.model.identifier,
                route.temperature
                if route.model.kind != "llm" or route.model.send_temperature
                else None,
                route.max_tokens,
                route.reasoning_effort,
                route.model.price_in,
                route.model.price_out,
                route.model.price_cache_in,
                [period.model_dump() for period in route.model.price_periods],
                # Keep the existing identity for automatic streaming and non-chat models.
                *(
                    ("force_stream",)
                    if route.model.kind == "llm" and route.model.force_stream
                    else ()
                ),
            )
            for name in names
            if name in available
            for route in config.eligible_routes(name)
        ]
        return sha256(json.dumps((fake, routes), sort_keys=True).encode()).hexdigest()

    summary = resolve_task_organ("summarizer", "memory_consolidation", available)
    return fingerprint(("image_embedding",)), fingerprint(("vlm", summary))


@dataclass(frozen=True)
class PreparedModels:
    """已校验和构造的器官，以及确有可用对话模型的器官名。"""

    organs: tuple[Organ, ...]
    available: frozenset[str]
    vision_organs: frozenset[str] = frozenset()
    context_allowances: dict[str, ContextAllowance] = field(default_factory=dict)
    image_processors: tuple[str, str] = ("", "")


@dataclass(frozen=True)
class EmbeddingSpaces:
    """同一次热切换接管的实际空间；比较快照身份可发现中途切换。"""

    expression: str | None = None
    text: tuple[tuple[int, str], ...] = ()
    image: tuple[tuple[int, str], ...] = ()
    image_routes: tuple[ImageEmbeddingRoute, ...] = ()


class ModelRuntime:
    """保留原总线和启动时的密钥解析器，不替换安全网关或重置任何计数。"""

    def __init__(
        self,
        bus: OrganBus,
        resolver: KeyResolver,
        *,
        fake_organs: bool,
        fake_reply_organ: str | None = None,
        fake_plan_organ: str | None = None,
        prompts: PromptStore | None = None,
        clock: Clock | None = None,
        thought_deadline_seconds: float = DEFAULT_THOUGHT_DEADLINE_SECONDS,
        planner_subagent_organ: str = "",
    ) -> None:
        self.bus = bus
        self._resolver = resolver
        self.prompts = prompts
        # 分时计费按请求时刻取价格（D134），时间一律从时钟对象取（D26）。
        self._clock = clock or SystemClock()
        self._thought_deadline_seconds = thought_deadline_seconds
        self._planner_subagent_organ = planner_subagent_organ
        # 来源是启动参数 --fake；热重载不能把假器官切换成真实调用。
        self._fake_organs = fake_organs
        self.embedding_spaces = EmbeddingSpaces()
        self.image_processors = ("", "")
        self._fake_reply_organ = fake_reply_organ if fake_organs else None
        self._fake_plan_organ = fake_plan_organ if fake_organs else None
        # 来源是实际应用的模型路线，只影响可选总结任务是否可以启动。空模型就是关闭。
        self.available_organs: frozenset[str] = frozenset(bus.list_organs())
        self.vision_organs: frozenset[str] = frozenset()
        self.context_allowances: dict[str, ContextAllowance] = {}
        self.on_reload: Callable[[frozenset[str]], None] | None = None

    @property
    def key_resolver(self) -> KeyResolver:
        """所有运行中器官共用的内存解析器，供网页刷新密钥快照。"""
        return self._resolver

    @property
    def clock(self) -> Clock:
        """所有运行中器官共用的时钟，网页测速也用它算分时费用。"""
        return self._clock

    @property
    def can_test_models(self) -> bool:
        """假器官模式下禁止发出真实模型测试。"""
        return not self._fake_organs

    @property
    def local_expression_space(self) -> str | None:
        """心跳补建和查询共用的本地表达空间。"""
        return self.embedding_spaces.expression

    def prepare(self, config: ModelsConfig) -> PreparedModels:
        """只构造、不应用；可在线程中执行，失败时文件和原器官都不改变。"""
        validate_model_pair(config, self._thought_deadline_seconds, self._planner_subagent_organ)
        organs: list[Organ] = []
        available: set[str] = set()
        vision_organs: set[str] = set()
        allowances: dict[str, ContextAllowance] = {}
        circuit_breaker = ModelCircuitBreaker(config.circuit_breaker, self._clock)
        for name, routes in _registered_routes(config):
            if name == RERANKER:
                organs.append(
                    FakeReranker()
                    if self._fake_organs
                    else RerankerOrgan(
                        name,
                        routes,
                        self._resolver,
                        clock=self._clock,
                        circuit_breaker=circuit_breaker,
                    )
                )
                available.add(name)
                continue
            if name in EMBEDDING_ORGANS or name == LOCAL_EXPRESSION_EMBEDDING:
                if not self._fake_organs:
                    organs.append(
                        EmbeddingOrgan(
                            name,
                            routes,
                            self._resolver,
                            clock=self._clock,
                            circuit_breaker=circuit_breaker,
                        )
                    )
                    if name != LOCAL_EXPRESSION_EMBEDDING:
                        available.add(name)
                continue
            supported = conversational_routes(name, routes)
            if name in ("planner", "replyer") and any(route.model.vision for route in supported):
                vision_organs.add(name)
            if supported:
                available.add(name)
                if supported[0].model.kind == "llm":
                    allowances[name] = context_allowance(supported)
            if name == self._fake_plan_organ:
                organs.append(FakePlanner(organ_id=name))
                continue
            organs.append(
                FakeReplyer(organ_id=name)
                if self._fake_organs
                else LLMOrgan(
                    name,
                    routes,
                    self._resolver,
                    prompts=self.prompts,
                    clock=self._clock,
                    circuit_breaker=circuit_breaker,
                )
            )
        # 启动时的假回复器来自心跳配置，models.toml 可以没有同名条目。
        if (
            self._fake_reply_organ is not None
            and self._fake_reply_organ not in config.organs
            and self._fake_reply_organ != self._fake_plan_organ
        ):
            organs.append(FakeReplyer(organ_id=self._fake_reply_organ))
        if self._fake_plan_organ is not None and self._fake_plan_organ not in config.organs:
            organs.append(FakePlanner(organ_id=self._fake_plan_organ))
        return PreparedModels(
            tuple(organs),
            frozenset(available),
            frozenset(vision_organs),
            allowances,
            _image_processors(config, available, fake=self._fake_organs),
        )

    def apply(self, prepared: PreparedModels) -> None:
        """在事件循环中切换；进行中的旧调用继续完成，不重建网关或账本。"""
        embeddings = {
            organ.organ_id: organ for organ in prepared.organs if isinstance(organ, EmbeddingOrgan)
        }
        expression = embeddings.get(LOCAL_EXPRESSION_EMBEDDING)
        text = embeddings.get("text_embedding")
        image = embeddings.get("image_embedding")
        self.bus.replace_all(prepared.organs)
        self.embedding_spaces = EmbeddingSpaces(
            expression.local_expression_space if expression else None,
            text.spaces() if text else (),
            image.spaces() if image else (),
            image.image_routes() if image else (),
        )
        self.available_organs = prepared.available
        self.image_processors = prepared.image_processors
        self.vision_organs = prepared.vision_organs
        self.context_allowances = prepared.context_allowances
        if self.on_reload is not None:
            self.on_reload(prepared.available)
