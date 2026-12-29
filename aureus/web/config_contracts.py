"""Model editor, capability checks and public key metadata for the console."""

from typing import Literal, NotRequired

from typing_extensions import TypedDict

from aureus.common.vault import SecretKind
from aureus.organs.model_config import (
    ModelKind,
    OrganStrategy,
    PricePeriod,
    ProviderProtocol,
    ReasoningLevel,
)

from .api_contracts import OkResponse, PlannerToolResponse, PromptTextPart


class KeyMetadata(TypedDict):
    """The public projection contains only the entry identity and category."""

    id: str
    name: str
    kind: SecretKind


class KeysResponse(TypedDict):
    """Distinguish an unreadable vault from one that has never been created."""

    vault: Literal["none", "unreadable", "ok"]
    names: list[str]
    entries: list[KeyMetadata]


class KeyChangeResponse(TypedDict):
    """Only a change to the effective running QQ credential requests reconnection."""

    ok: bool
    restart_required: bool
    qq_reconnect_required: NotRequired[bool]


class KeyCreatedResponse(KeyChangeResponse):
    """A new entry also returns the identifier used by model references."""

    id: str


class ProviderDefaults(TypedDict):
    """Defaults used to initialize a new provider row."""

    base_url: str | None
    api_key_env: str | None
    api_key_ref: str | None
    timeout_seconds: float
    first_token_timeout_seconds: float
    max_retry: int


class EditableProvider(TypedDict):
    """Old configurations preserve an omitted first-token deadline on round-trip."""

    name: str
    protocol: ProviderProtocol
    base_url: str | None
    api_key_env: str | None
    api_key_ref: str | None
    timeout_seconds: float
    first_token_timeout_seconds: NotRequired[float]
    max_retry: int


class ModelDefaults(TypedDict):
    """The defaults supplied by the model schema exclude factory-created fields."""

    kind: ModelKind
    vision: bool
    enabled: bool
    price_in: float | None
    price_out: float | None
    price_cache_in: float | None
    price_periods: list[PricePeriod]
    temperature: float | None
    send_temperature: bool
    force_stream: bool
    max_tokens: int | None
    context_window_tokens: int | None
    reasoning_levels: list[ReasoningLevel]
    web_search: bool


class EditableModel(ModelDefaults):
    """Provider-specific extra parameters retain arbitrary nested JSON values."""

    name: str
    identifier: str
    provider: str
    extra_params: dict[str, object]


class EditableOrgan(TypedDict):
    """An ordered binding, including an unbound organ with an empty model list."""

    models: list[str]
    strategy: OrganStrategy
    temperature: float | None
    max_tokens: int | None
    reasoning_effort: ReasoningLevel | None


class CircuitBreakerSettings(TypedDict):
    """All effective circuit breaker settings, including defaults."""

    enabled: bool
    failure_threshold: int
    cooldown_seconds: float


class EditableModelsConfig(TypedDict):
    """The saved editing view retains configured and legacy organ names."""

    config_version: int
    providers: list[EditableProvider]
    models: list[EditableModel]
    organs: dict[str, EditableOrgan]
    circuit_breaker: CircuitBreakerSettings


class ModelEditorDefaults(TypedDict):
    """Defaults by editable section."""

    providers: ProviderDefaults
    models: ModelDefaults
    organs: EditableOrgan


class ReasoningOffSupport(TypedDict):
    """Host and model identifiers verified for disabling reasoning."""

    hostname: str
    identifiers: list[str]


class ReasoningOffProtocols(TypedDict):
    """Each supported protocol has its own verification record."""

    openai: ReasoningOffSupport
    openai_responses: ReasoningOffSupport
    anthropic: ReasoningOffSupport
    gemini: ReasoningOffSupport


class ModelEditorChoices(TypedDict):
    """Available choices follow the model configuration literals."""

    protocols: list[ProviderProtocol]
    kinds: list[ModelKind]
    strategies: list[OrganStrategy]
    reasoning_levels: list[ReasoningLevel]
    reasoning_off: ReasoningOffProtocols


class OrganConnection(TypedDict):
    """Null endpoints represent the caller of an organ or the recipient of its result."""

    source: str | None
    target: str | None
    kind: Literal["call", "return", "relay"]
    label: str


class AppliedPlannerContext(TypedDict):
    """Running Planner target and optional known input limit."""

    target: int
    limit: int | None


class ModelsResponse(TypedDict):
    """Dynamic lookups use configured key references, organ names or model names."""

    exists: bool
    config: EditableModelsConfig
    defaults: ModelEditorDefaults
    choices: ModelEditorChoices
    key_status: dict[str, bool]
    key_entries: list[KeyMetadata]
    builtin_organs: list[str]
    eligible_models: dict[str, list[str]]
    detected_context_windows: dict[str, int]
    probe_capabilities: dict[str, list[str]]
    organ_connections: list[OrganConnection]
    warnings: list[str]
    applied_organs: NotRequired[list[str]]
    applied_vision_organs: NotRequired[list[str]]
    local_expression_embedding: NotRequired[bool]
    applied_planner_context: NotRequired[AppliedPlannerContext]
    language_curation_enabled: bool
    expression_rerank_enabled: bool
    planner_organ: NotRequired[str]


class ModelsEditResponse(OkResponse):
    """Save result and warnings for the submitted model routes."""

    changed: bool
    restart_required: bool
    warnings: list[str]


class ProviderCatalogResponse(TypedDict):
    """Unique identifiers in the order returned by the provider."""

    models: list[str]


class ProviderProbeResponse(TypedDict):
    """Elapsed time and the actual HTTP status from the connectivity check."""

    latency_ms: int
    status: int


class ProbeImageURL(TypedDict):
    """URL of the synthetic test image."""

    url: str


class ProbeImagePart(TypedDict):
    """Vision probes include a data URL in the user message."""

    type: Literal["image_url"]
    image_url: ProbeImageURL


class ProbeMessage(TypedDict):
    """Text-only or multimodal input to a language model check."""

    role: Literal["user"]
    content: str | list[PromptTextPart | ProbeImagePart]


class ProbeTool(TypedDict):
    """Function declaration shown with the submitted test message."""

    type: Literal["function"]
    function: PlannerToolResponse


class LanguageProbeInput(TypedDict):
    """Only a reasoning capability check specifies a reasoning level."""

    messages: list[ProbeMessage]
    tools: list[ProbeTool]
    reasoning_effort: NotRequired[ReasoningLevel]


class ProbeEmbeddingImage(TypedDict):
    """Raw base64 image for providers using object input."""

    image: str


class EmbeddingProbeInput(TypedDict):
    """Embedding probes accept text, an image URI or a raw image object."""

    input: list[str] | list[ProbeEmbeddingImage]


class TranscriptionProbeInput(TypedDict):
    """Description of the synthetic audio file."""

    file: str


class RerankerProbeInput(TypedDict):
    """Documents and result limit submitted to the reranker."""

    query: str
    documents: list[str]
    top_n: int


class ModelProbeCheck(TypedDict):
    """A rejected or failed probe retains the input and any received reply."""

    capability: str
    input: LanguageProbeInput | EmbeddingProbeInput | TranscriptionProbeInput | RerankerProbeInput
    reply: str
    sent: bool
    error: NotRequired[str]
    latency_ms: NotRequired[int]


class ModelProbeResponse(TypedDict):
    """Ordered checks with the first check's latency when available."""

    model: str
    provider: str
    kind: ModelKind
    checks: list[ModelProbeCheck]
    latency_ms: int | None
