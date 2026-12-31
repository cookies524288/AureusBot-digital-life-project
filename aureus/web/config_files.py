"""网页配置文件服务：校验后原子写回；运行设置和密钥保留重启提示（D84、D86）。"""

import asyncio
import json
import logging
import tomllib
from collections.abc import AsyncIterator, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args

import tomlkit
from pydantic import BaseModel, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo
from tomlkit.toml_document import TOMLDocument

from aureus.agenda.memos import MemoStore
from aureus.common import (
    AureusPaths,
    ConfigError,
    HormonesConfig,
    RuntimeConfig,
    apply_toml_edit,
    validate_runtime_config,
)
from aureus.common.logging_setup import hide_secrets
from aureus.common.vault import SecretVault, VaultError
from aureus.core.model_runtime import validate_model_pair
from aureus.organs import (
    BUILTIN_ORGANS,
    KeyResolver,
    ModelKind,
    ModelsConfig,
    OrganStrategy,
    ProviderProtocol,
    ReasoningLevel,
    validate_models_config,
)
from aureus.organs.api_keys import KEY_NAME_PREFIX
from aureus.organs.context_window import detected_context_windows
from aureus.organs.model_config import (
    VERIFIED_REASONING_OFF,
    ModelConfig,
    OrganConfig,
    ProviderConfig,
)
from aureus.organs.model_probe import model_probe_capabilities
from aureus.organs.topology import organ_connections

from .config_reset import (
    DUEL_COOLDOWN,
    FOLLOWUP_COOLDOWN,
    MEMO_LIMIT,
    RETENTION_WARNINGS,
    RETIRED_OVERRIDES,
    RuntimeConflictError,
    check_expected,
    field_value,
    normalize_debounce,
    preserve_output_gates,
    protected_reset,
    remove_overrides,
    reset_snapshot,
)
from .core_bridge import Bridge

logger = logging.getLogger(__name__)

BIOCHEMICAL_SOURCES = {
    "cortisol.enabled": "部署开关",
    "cortisol.rise_seconds": "工程设定（参考应激研究的时间尺度）",
    "cortisol.half_life_seconds": "人体研究参考（内源性血浆皮质醇）",
    "cortisol.baseline_span": "工程设定（归一化的昼夜幅度）",
    "cortisol.failure_peak": "工程设定（归一化的失败增量）",
    "cortisol.defer_at": "工程设定（离线行为校准）",
    **{
        f"hormones.{name}": "工程设定（软件情绪，不是激素清除测量）"
        for name, field in HormonesConfig.model_fields.items()
        if field.annotation is not bool
    },
    "mood.half_life_seconds": "工程设定（较慢的心情整合）",
}
_BIOCHEMICAL_SECTIONS = {name.partition(".")[0] for name in BIOCHEMICAL_SOURCES}


def _runtime_fields() -> dict[str, FieldInfo]:
    fields: dict[str, FieldInfo] = {}
    for name, field in RuntimeConfig.model_fields.items():
        section = field.annotation
        if isinstance(section, type) and issubclass(section, BaseModel):
            fields.update({f"{name}.{key}": item for key, item in section.model_fields.items()})
        else:
            fields[name] = field
    return fields


def _metadata(field: FieldInfo) -> dict[str, Any]:
    extra = field.json_schema_extra
    assert isinstance(extra, dict)
    meta = extra["x-aureus-meta"]
    assert isinstance(meta, dict)
    return meta


_RUNTIME_FIELDS = _runtime_fields()
_READONLY_PATHS = (
    # 改错会关闭网页或改变开放范围，只能直接编辑文件（D84、2.12b）。
    "config_version",
    "web.enabled",
    "web.allow_remote",
    "web.port",
    "qq.enabled",
    "qq.endpoint",
    "qq.account_id",
    "qq.allowed_group_id",
    "qq.token_key",
    "qq.action_timeout_seconds",
    "qq.reconnect_seconds",
    "qq.inbound_event_queue_limit",
    "qq.inbound_event_backpressure_timeout_seconds",
    "heartbeat.chat_meme_glossary",
    *BIOCHEMICAL_SOURCES,
)
READONLY_CONFIG = tuple(
    dict.fromkeys(
        (
            *_READONLY_PATHS,
            *(key for key, field in _RUNTIME_FIELDS.items() if _metadata(field)["readonly_reason"]),
        )
    )
)
PASSWORD_SECTIONS = ("safety", "web")
HIDDEN_CONFIG = frozenset(
    {
        *(key for key, field in _RUNTIME_FIELDS.items() if _metadata(field)["hidden"]),
        # Retired names still accepted by the file compatibility reader.
        "heartbeat.working_memory_enabled",
        "heartbeat.focus_working_memory_enabled",
        "heartbeat.plan_organ",
        "heartbeat.reply_organ",
        "heartbeat.qq_emoji_semantic_enabled",
        "judge.organ",
        "judge.timeout_seconds",
        "exploration.organ",
        "language.organ",
        "language.expression_quality_organ",
        "language.expression_selector_organ",
        "language.reference_chars",
        "language.use_vector_expression",
        "diary.organ",
        "persona_growth.organ",
        "language.learning_enabled",
        "memory.heuristic_fact_max_results",
        "memory.removal_operations_enabled",
        "memory.max_results",
    }
)
NO_DEFAULT_CONFIG = frozenset({"exploration.search_endpoint"})
_WRITABLE_FIELDS = _RUNTIME_FIELDS.keys() - HIDDEN_CONFIG - set(READONLY_CONFIG)
_LIVE_FIELDS = {
    key
    for key in _WRITABLE_FIELDS
    if key != MEMO_LIMIT and _metadata(_RUNTIME_FIELDS[key])["effect"] == "live"
}
_VALIDATED_FIELDS: dict[str, TypeAdapter[Any]] = {
    key: TypeAdapter(_RUNTIME_FIELDS[key].rebuild_annotation())
    for key in (
        *RETENTION_WARNINGS,
        "style_guard.policy_error_patterns",
        "style_guard.rules",
        "speech_rules.groups",
        "speech_rules.bindings",
        "chinese_typo.blacklist",
        "heartbeat.qq_reaction_allowed_ids",
        "qzone.allowed_friend_account_ids",
    )
}
MODEL_ENTRY_TYPES = {"providers": ProviderConfig, "models": ModelConfig, "organs": OrganConfig}
ModelRename = tuple[str, str, str]


def model_defaults(section: str) -> dict[str, Any]:
    """从实际配置模型取默认值，供表单和稀疏写入共用。"""
    fields = MODEL_ENTRY_TYPES[section].model_json_schema()["properties"]
    return {name: prop["default"] for name, prop in fields.items() if "default" in prop}


class BiochemicalWriteError(ConfigError):
    """网页保存及恢复入口遇到生化配置时使用同一拒写规则（D89、D91）。"""


def check_biochemical_write(targets: Iterable[str] | dict[str, Any]) -> None:
    """在裁掉同值或写文件之前，检查整表、嵌套或点路径的原始目标。"""
    names = runtime_field_names(targets) if isinstance(targets, dict) else targets
    whole_cortisol = isinstance(targets, dict) and "cortisol" in targets

    def protected(name: str) -> bool:
        section, _, fields = name.partition(".")
        field = fields.partition(".")[0]
        return (
            name in _BIOCHEMICAL_SECTIONS
            or section == "cortisol"
            or f"{section}.{field}" in BIOCHEMICAL_SOURCES
        )

    if whole_cortisol or any(protected(name) for name in names):
        raise BiochemicalWriteError("生化参数只能在 config/aureus.toml 中修改或逐项恢复。")


def runtime_field_names(changes: dict[str, Any]) -> list[str]:
    """此次实际修改的字段名，供权限判断、响应和不含值的日志共用。"""
    names: list[str] = []
    for name, value in changes.items():
        if isinstance(value, dict):
            names.extend(f"{name}.{field}" for field in value)
        else:
            names.append(name)
    return names


def _runtime_restore_fields() -> set[str]:
    return {
        key
        for key in _WRITABLE_FIELDS - NO_DEFAULT_CONFIG
        if not _RUNTIME_FIELDS[key].is_required()
    }


def _runtime_schema() -> dict[str, Any]:
    schema = RuntimeConfig.model_json_schema()
    for name, node in schema["properties"].items():
        if "$ref" not in node:
            continue
        definition = node["$ref"].rsplit("/", 1)[-1]
        properties = schema["$defs"][definition]["properties"]
        for field in list(properties):
            key = f"{name}.{field}"
            if key in HIDDEN_CONFIG:
                del properties[field]
            elif key in _WRITABLE_FIELDS and _RUNTIME_FIELDS[key].default_factory is not None:
                # Pydantic omits factory defaults from JSON Schema.
                properties[field]["default"] = _RUNTIME_FIELDS[key].get_default(
                    call_default_factory=True
                )
    return schema


def check_runtime_value(key: str, value: Any) -> None:
    """Validate Web input before equality checks or conversion to TOML."""
    if key not in _RUNTIME_FIELDS:
        raise ConfigError("不认识这项配置。")
    if value is None and key in _WRITABLE_FIELDS and _RUNTIME_FIELDS[key].default is None:
        return
    if key in _VALIDATED_FIELDS:
        try:
            _VALIDATED_FIELDS[key].validate_json(json.dumps(value), strict=True)
        except ValidationError as error:
            raise ConfigError(f"{key} 格式无效，请检查各项的名称、类型和内容。") from error
        return
    if not isinstance(value, (bool, int, float, str)):
        raise ConfigError("配置的值只能是开关、数字或文字。")


def _visible_runtime_values(config: RuntimeConfig) -> dict[str, Any]:
    values = config.model_dump(mode="json", exclude={"heartbeat": {"chat_meme_glossary"}})
    values["heartbeat"][DUEL_COOLDOWN] = config.heartbeat.effective_qq_emoji_duel_cooldown_seconds
    for key in HIDDEN_CONFIG:
        section, _, field = key.partition(".")
        values[section].pop(field, None)
    return values


def _read_toml(path: Path, source: str) -> tuple[bool, dict[str, Any]]:
    try:
        return True, tomllib.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return False, {}
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise ConfigError(f"{source} 不是合法的 TOML。") from None
    except OSError:
        raise ConfigError(f"读不了 {source}。") from None


def _edit_model_table(table: Any, before: dict[str, Any], after: dict[str, Any]) -> None:
    if table.get("kind") == "vision" and (
        before["kind"] != after["kind"] or before["vision"] != after["vision"]
    ):
        # 旧版用一个值表示类型和视觉。改动其中一项时先拆开，避免旧写法盖过新值。
        table["kind"] = after["kind"]
        table["vision"] = after["vision"]
    for field, value in after.items():
        if field in before and before[field] == value:
            continue
        if value is None:
            table.pop(field, None)
        else:
            table[field] = value


def models_for_editing(config: ModelsConfig) -> dict[str, Any]:
    """保留首包字段缺省的语义：旧总时限较短时不能显式写入 30 秒。"""
    field = "first_token_timeout_seconds"
    values = config.model_dump(mode="json")
    for provider, row in zip(config.providers, values["providers"], strict=True):
        if field not in provider.model_fields_set:
            del row[field]
    return values


def _edit_models(
    document: TOMLDocument, submitted: ModelsConfig, rename: ModelRename | None
) -> None:
    """按名称复用现有表，只写值有变化的字段，并跟随提交顺序。"""
    current = validate_models_config(document.unwrap(), "models.toml")
    previous_values = models_for_editing(current)
    next_values = models_for_editing(submitted)
    for section in ("providers", "models"):
        old_entries = {item["name"]: item for item in previous_values[section]}
        entries = next_values[section]
        if section == "models":
            for table in document.get(section, []):
                if "thinking" in table:
                    table.pop("thinking")
                    table_value = old_entries[table["name"]]["extra_params"]
                    if table_value != table.get("extra_params", {}):
                        table["extra_params"] = table_value
        if list(old_entries.values()) == entries:
            continue
        old_tables = {table["name"]: table for table in document.get(section, [])}
        tables = tomlkit.aot()
        for entry in entries:
            name = entry["name"]
            previous_name = (
                rename[1] if rename and (section, name) == (rename[0], rename[2]) else name
            )
            if previous_name in old_entries:
                table = old_tables[previous_name]
                before = old_entries[previous_name]
            else:
                table = tomlkit.table()
                before = model_defaults(section)
                before.pop("first_token_timeout_seconds", None)
            _edit_model_table(table, before, entry)
            if section == "providers" and "first_token_timeout_seconds" not in entry:
                table.pop("first_token_timeout_seconds", None)
            tables.append(table)
        if entries:
            document[section] = tables
        else:
            document.pop(section, None)
    if current.organs != submitted.organs or list(current.organs) != list(submitted.organs):
        previous_tables = document.get("organs", {})
        organs = tomlkit.table(is_super_table=True)
        for name, entry in submitted.organs.items():
            previous = current.organs.get(name)
            table = previous_tables[name] if previous is not None else tomlkit.table()
            before = (
                previous.model_dump(mode="json")
                if previous is not None
                else model_defaults("organs")
            )
            _edit_model_table(table, before, entry.model_dump(mode="json"))
            organs[name] = table
        document["organs"] = organs
    if current.circuit_breaker != submitted.circuit_breaker:
        circuit = document.get("circuit_breaker", tomlkit.table())
        _edit_model_table(
            circuit, previous_values["circuit_breaker"], next_values["circuit_breaker"]
        )
        document["circuit_breaker"] = circuit
    if "config_version" not in document:
        document["config_version"] = 1


def models_require_password(current: ModelsConfig, submitted: ModelsConfig) -> bool:
    """已有服务商改地址或密钥引用、新增带密钥的服务商时，要重新确认密码。"""
    previous = {provider.name: provider for provider in current.providers}
    for provider in submitted.providers:
        old = previous.get(provider.name)
        if old is None:
            if provider.api_key_env is not None or provider.api_key_ref is not None:
                return True
        elif (
            old.protocol != provider.protocol and (provider.api_key_env or provider.api_key_ref)
        ) or (old.base_url, old.api_key_env, old.api_key_ref) != (
            provider.base_url,
            provider.api_key_env,
            provider.api_key_ref,
        ):
            return True
    return False


@dataclass(frozen=True)
class RuntimeUpdate:
    """同一次提交的文件值和可发布到当前进程的分区快照。"""

    saved: RuntimeConfig
    sections: dict[str, BaseModel]


class ConfigService:
    """配置文件与密钥快照；文件方法放进线程，不接触 SQLite 或心跳。"""

    def __init__(self, paths: AureusPaths, runtime: RuntimeConfig | None = None) -> None:
        self.paths = paths
        self._runtime = runtime if runtime is not None else RuntimeConfig()
        self.memos: MemoStore | None = None
        self._vault = SecretVault(
            paths.vault_file, paths.master_key_file, before_unbind=self._check_qq_unbind
        )
        self.key_resolver: KeyResolver | None = None
        self._pending_runtime: dict[str, Any] = {}
        self._offline_changes = False
        # to_thread 会让出执行权；串行处理网页写入，避免两个请求互相覆盖。
        self.write_lock = asyncio.Lock()

    def read_models(self) -> tuple[bool, ModelsConfig]:
        """读取文件的有效值；缺文件是空骨架，错误只使用相对来源名。"""
        exists, raw = _read_toml(self.paths.models_config_file, "models.toml")
        return exists, validate_models_config(raw, "models.toml")

    @property
    def runtime(self) -> RuntimeConfig:
        """当前进程生效的运行设置。"""
        if self.memos is not None:
            active = self.memos.max_items
            if active != self._runtime.heartbeat.memos_max_items:
                heartbeat = self._runtime.heartbeat.model_copy(update={"memos_max_items": active})
                return self._runtime.model_copy(update={"heartbeat": heartbeat})
        return self._runtime

    def memo_limit_applied(self) -> None:
        """Clear the temporary difference recorded before Agenda applied the saved limit."""
        self._pending_runtime.pop(MEMO_LIMIT, None)

    @property
    def restart_required(self) -> bool:
        """Return the aggregate overview status, independent of the last operation."""
        return self._offline_changes or bool(self._pending_runtime)

    def mark_offline_change(self) -> None:
        """Record a write made without a live model or credential consumer."""
        self._offline_changes = True

    def runtime_restart_required(self, changed: Iterable[str]) -> bool:
        """Report only pending differences affected by this operation."""
        return not self._pending_runtime.keys().isdisjoint(changed)

    def _compare_runtime(self, config: RuntimeConfig) -> dict[str, Any]:
        saved = _visible_runtime_values(config)
        running = _visible_runtime_values(self.runtime)
        pending: dict[str, Any] = {}
        for key in _WRITABLE_FIELDS:
            section, _, field = key.rpartition(".")
            current = running[section][field] if section else running[field]
            value = saved[section][field] if section else saved[field]
            if current != value:
                pending[key] = current
        self._pending_runtime = pending
        return saved

    def view_models(self) -> dict[str, Any]:
        """模型配置、由 Literal 得到的选项和当前密钥状态，不返回密钥原文。"""
        exists, config = self.read_models()
        names = [p.api_key_env for p in config.providers if p.api_key_env is not None]
        refs = [p.api_key_ref for p in config.providers if p.api_key_ref is not None]
        return {
            "exists": exists,
            "config": models_for_editing(config),
            "defaults": {section: model_defaults(section) for section in MODEL_ENTRY_TYPES},
            "choices": {
                "protocols": list(get_args(ProviderProtocol)),
                "kinds": list(get_args(ModelKind)),
                "strategies": list(get_args(OrganStrategy)),
                "reasoning_levels": list(get_args(ReasoningLevel)),
                "reasoning_off": {
                    protocol: {"hostname": hostname, "identifiers": sorted(identifiers)}
                    for protocol, (hostname, identifiers) in VERIFIED_REASONING_OFF.items()
                },
            },
            "key_status": self.key_status(names, refs),
            "key_entries": self.view_keys()["entries"],
            "builtin_organs": list(BUILTIN_ORGANS),
            "eligible_models": config.eligible_models(),
            "detected_context_windows": detected_context_windows(config),
            "probe_capabilities": {
                model.name: model_probe_capabilities(model) for model in config.models
            },
            "organ_connections": organ_connections(
                config.organs, self._runtime, config.configured_text_organs()
            ),
            "warnings": config.warnings(),
        }

    def key_status(self, names: Iterable[str], refs: Iterable[str] = ()) -> dict[str, bool]:
        """按环境变量、现读密钥库、现读 .env 的顺序，只返回是否有非空密钥。"""
        try:
            resolver = KeyResolver(self.paths.env_file, vault=self._vault)
        except VaultError as error:
            raise ConfigError(self.describe_vault_error(error)) from None
        return {
            **{name: resolver.get(name) is not None for name in names},
            **{ref: resolver.get_vault(ref) is not None for ref in refs},
        }

    def describe_vault_error(self, error: VaultError) -> str:
        """保留密钥库错误的原因，去掉本机路径。"""
        return (
            str(error)
            .replace(str(self.paths.vault_file), "secrets.vault")
            .replace(str(self.paths.master_key_file), "secrets.key")
        )

    def _validate_runtime_pair(self, raw: dict[str, Any], source: str) -> RuntimeConfig:
        runtime = validate_runtime_config(raw, source)
        _, models = self.read_models()
        settings = runtime.heartbeat
        validate_model_pair(
            models, settings.thought_deadline_seconds, settings.planner_subagent_organ
        )
        return runtime

    def _runtime_update(self, runtime: RuntimeConfig, changed: Iterable[str]) -> RuntimeUpdate:
        # 文件中可能还有未生效的修改。单独校验本次即时项与运行值的组合。
        live = _LIVE_FIELDS.intersection(changed)
        if not live:
            return RuntimeUpdate(runtime, {})
        # 必须保留隐式默认值，否则旧配置迁移会连带修改独立开关。
        sections = {key.partition(".")[0] for key in live}
        updates = {name: dict(getattr(self._runtime, name)) for name in sections}
        for key in live:
            section, field = key.split(".")
            updates[section][field] = getattr(getattr(runtime, section), field)
        if "heartbeat" in updates:
            # 旧版共用冷却时间，单独改动任一项时固定斗图实际值（D232）。
            source = runtime if f"heartbeat.{DUEL_COOLDOWN}" in live else self._runtime
            updates["heartbeat"][DUEL_COOLDOWN] = (
                source.heartbeat.effective_qq_emoji_duel_cooldown_seconds
            )
        candidate = validate_runtime_config(dict(self._runtime) | updates, "与运行值合并后的配置")
        return RuntimeUpdate(runtime, {name: getattr(candidate, name) for name in sections})

    async def apply_runtime(self, bridge: Bridge, update: RuntimeUpdate) -> None:
        """在核心循环连续发布已校验的分区快照，保留各组件持有的对象引用。"""
        if not update.sections:
            return

        def publish() -> None:
            for section, candidate in update.sections.items():
                active: BaseModel = getattr(self._runtime, section)
                active.__setstate__(candidate.__getstate__())

        await bridge.run(publish, name="config.apply_runtime")
        self._compare_runtime(update.saved)

    def _validate_models_pair(self, raw: dict[str, Any]) -> None:
        models = validate_models_config(raw, "提交的模型配置")
        _, saved = self.read_runtime()
        for settings in (self._runtime.heartbeat, saved.heartbeat):
            validate_model_pair(
                models, settings.thought_deadline_seconds, settings.planner_subagent_organ
            )

    def write_models(self, config: ModelsConfig, rename: ModelRename | None = None) -> None:
        """按文件当前内容写回模型配置；由接口热重载，不设置重启标志（D86）。"""
        apply_toml_edit(
            self.paths.models_config_file,
            lambda document: _edit_models(document, config, rename),
            self._validate_models_pair,
        )

    def view_keys(self) -> dict[str, Any]:
        """只列密钥库状态和名字；打不开时不当成空库。"""
        if not self.paths.vault_file.exists():
            return {"vault": "none", "names": [], "entries": []}
        try:
            entries = self._vault.load_entries()
        except VaultError:
            return {"vault": "unreadable", "names": [], "entries": []}
        entries.sort(key=lambda entry: entry.name)
        return {
            "vault": "ok",
            "names": [e.name for e in entries],
            "entries": [{"id": e.id, "name": e.name, "kind": e.kind} for e in entries],
        }

    def _check_qq_unbind(self, name: str) -> None:
        """Protect the running resolver and the next startup before a name disappears."""
        if not name.startswith(KEY_NAME_PREFIX):
            return
        running = self._runtime.qq
        if (
            running.enabled
            and running.token_key == name
            and self.key_resolver is not None
            and not self.key_resolver.has_external_source(name)
        ):
            raise ConfigError("当前 QQ 通道只使用这项密钥，请先为 QQ 配置其他可用凭据。")
        _, saved = self.read_runtime()
        if (
            saved.qq.enabled
            and saved.qq.token_key == name
            and KeyResolver(self.paths.env_file).get(name) is None
        ):
            raise ConfigError("已保存的 QQ 配置只使用这项密钥，删除或改名会导致启动失败。")

    @asynccontextmanager
    async def key_change(self) -> AsyncIterator[dict[str, bool]]:
        """Compare effective QQ values while holding the write lock across one mutation."""
        async with self.write_lock:
            qq = self._runtime.qq
            resolver = self.key_resolver
            receipt = {"ok": True, "restart_required": resolver is None}
            if qq.enabled and qq.token_key and resolver is not None:
                before = resolver.get(qq.token_key)
                yield receipt
                if before != resolver.get(qq.token_key):
                    receipt["qq_reconnect_required"] = True
            else:
                yield receipt

    def _keys_changed(self) -> None:
        entries, master_key = self._vault.load_entries(), self._vault.master_key()
        hide_secrets(e.value.get_secret_value() for e in entries)
        if master_key is not None:
            hide_secrets([master_key.decode("ascii")])
        if self.key_resolver is not None:
            self.key_resolver.replace_vault(entries, master_key)
        else:
            self.mark_offline_change()

    def create_key(self, name: str, kind: str, value: str) -> str:
        """新建类型化记录；不允许覆盖已有名称。"""
        hide_secrets([value, value.strip()])
        entry = self._vault.create(name, kind, value)
        self._keys_changed()
        logger.info("网页新建密钥")
        return entry.id

    def rename_key(self, entry_id: str, name: str) -> bool:
        """修改名称后同步内存，引用的 id 不变。"""
        renamed = self._vault.rename(entry_id, name)
        if renamed:
            self._keys_changed()
            logger.info("网页修改密钥名称")
        return renamed

    def update_key(self, entry_id: str, value: str) -> bool:
        """保存新值后同步内存中的密钥库。"""
        # 在途请求仍可能持有旧值，继续过滤两份原文。
        hide_secrets(self._vault.load().values())
        hide_secrets([value, value.strip()])
        updated = self._vault.update_value(entry_id, value)
        if updated:
            self._keys_changed()
            logger.info("网页修改密钥值")
        return updated

    def write_key(self, name: str, value: str) -> None:
        """录入密钥；首次创建、文件锁和加密均复用 SecretVault，不记录原文。"""
        hide_secrets([value, value.strip()])
        self._vault.set(name, value)
        self._keys_changed()
        logger.info("网页录入密钥：%s", name)

    def remove_key(self, name: str, *, by_id: bool = False) -> bool:
        """删除一个密钥；名字不存在时不写文件、不设置重启提示。"""
        # 先加入过滤，再删除，进行中的请求仍可能持有原文。
        hide_secrets(self._vault.load().values())
        removed = self._vault.remove_entry(name) if by_id else self._vault.remove(name)
        if removed:
            self._keys_changed()
            logger.info("网页删除密钥：%s", name)
        return removed

    def read_runtime(self) -> tuple[bool, RuntimeConfig]:
        """读取文件的有效运行配置，缺文件时使用默认值。"""
        exists, raw = _read_toml(self.paths.runtime_config_file, "aureus.toml")
        return exists, validate_runtime_config(raw, "aureus.toml")

    def view_runtime(self) -> dict[str, Any]:
        """提供当前文件配置、自动生成的 schema、只读项和需密码的节。"""
        exists, config = self.read_runtime()
        return {
            "exists": exists,
            "config": self._compare_runtime(config),
            "roleplay_mode": self._runtime.heartbeat.roleplay_mode,
            "pending_runtime": self._pending_runtime,
            "chat_meme_glossary_count": len(config.heartbeat.chat_meme_glossary),
            "schema": _runtime_schema(),
            "readonly": list(READONLY_CONFIG),
            "biochemical_sources": BIOCHEMICAL_SOURCES,
            "no_default": sorted(NO_DEFAULT_CONFIG),
            "password_sections": list(PASSWORD_SECTIONS),
            "protected_resets": sorted(
                key for key in _runtime_restore_fields() if protected_reset(key)
            ),
            "retention_warnings": RETENTION_WARNINGS,
        }

    def activate_theme_pack(self, pack_id: str) -> None:
        """保存已校验的材质包 ID，并即时更新当前进程的外观配置。"""

        def edit(document: TOMLDocument) -> None:
            if "web" not in document:
                document["web"] = tomlkit.table()
            document["web"]["theme_pack"] = pack_id

        config = apply_toml_edit(
            self.paths.runtime_config_file,
            edit,
            lambda raw: validate_runtime_config(raw, "材质包配置"),
        )
        self._runtime = self._runtime.model_copy(
            update={
                "web": self._runtime.web.model_copy(update={"theme_pack": config.web.theme_pack})
            }
        )

    def changed_runtime(
        self,
        changes: dict[str, Any],
        expected: dict[str, Any] | None = None,
        confirm_retention: bool = False,
    ) -> dict[str, Any]:
        """按当前文件的有效值去掉没变的字段；布尔不能冒充整数。"""
        _, config = self.read_runtime()
        current = _visible_runtime_values(config)
        keys = set(runtime_field_names(changes)) & _WRITABLE_FIELDS
        check_expected(current, keys, expected)
        for key in keys & RETENTION_WARNINGS.keys():
            new = field_value(changes, key)
            if (
                type(new) in (int, float)
                and new < field_value(current, key)
                and (not confirm_retention or expected is None)
            ):
                raise RuntimeConflictError(RETENTION_WARNINGS[key] + "请先确认缩短保留范围。")
        changed: dict[str, Any] = {}

        def same(before: Any, after: Any) -> bool:
            return type(before) is type(after) and before == after

        for name, value in changes.items():
            if isinstance(value, dict):
                previous = current.get(name, {})
                if not isinstance(previous, dict):
                    previous = {}
                fields = {
                    field: item
                    for field, item in value.items()
                    if not same(previous.get(field), item)
                }
                if fields:
                    changed[name] = fields
            elif not same(current.get(name), value):
                changed[name] = value
        return changed

    def write_runtime(
        self,
        changes: dict[str, Any],
        *,
        check_current: Callable[[RuntimeConfig], None] | None = None,
        expected: dict[str, Any] | None = None,
    ) -> RuntimeUpdate:
        """保留其他设置的有效值，落盘成功后返回可交给核心循环的分区快照。"""
        check_biochemical_write(changes)
        keys = set(runtime_field_names(changes))
        if not keys <= _WRITABLE_FIELDS:
            raise ConfigError("这项配置不能在网页中修改。")

        def edit(document: TOMLDocument) -> None:
            if expected is not None or check_current is not None:
                current = validate_runtime_config(document.unwrap(), "aureus.toml")
                check_expected(_visible_runtime_values(current), keys, expected)
                if check_current is not None:
                    check_current(current)
            for name, value in changes.items():
                if isinstance(value, dict):
                    if not isinstance(document.get(name), Mapping):
                        document[name] = tomlkit.table()
                    table = document[name]
                    preserve_output_gates(table, name, keys)
                    if name == "heartbeat":
                        normalize_debounce(table, keys)
                    if (
                        name == "heartbeat"
                        and FOLLOWUP_COOLDOWN in value
                        and DUEL_COOLDOWN not in value
                        and DUEL_COOLDOWN not in table
                    ):
                        default = RuntimeConfig().heartbeat.qq_emoji_duel_cooldown_seconds
                        table[DUEL_COOLDOWN] = table.get(FOLLOWUP_COOLDOWN, default)
                    for field, item in value.items():
                        if item is None and _RUNTIME_FIELDS[f"{name}.{field}"].default is None:
                            table.pop(field, None)
                        else:
                            table[field] = item
                        if legacy := RETIRED_OVERRIDES.get(f"{name}.{field}"):
                            table.pop(legacy, None)
                else:
                    document[name] = value

        update = apply_toml_edit(
            self.paths.runtime_config_file,
            edit,
            lambda raw: self._runtime_update(self._validate_runtime_pair(raw, "提交的配置"), keys),
        )
        self._compare_runtime(update.saved)
        logger.info("网页修改运行配置：%s", "、".join(runtime_field_names(changes)))
        return update

    def restore_runtime(
        self, key: str, expected: dict[str, Any] | None = None
    ) -> tuple[Any, bool, RuntimeUpdate]:
        """Restore one override after checking its displayed value."""
        check_biochemical_write([key])
        if key not in _runtime_restore_fields():
            raise ConfigError("这项设置没有可恢复的默认值。")
        if protected_reset(key) and expected is None:
            raise RuntimeConflictError("请核对受保护设置的当前值后再恢复。")
        config, changed, updates = self._restore_runtime_fields({key}, expected=expected)
        return field_value(config, key), bool(changed), updates

    @staticmethod
    def _reset_keys(fields: list[str] | None, protected: bool) -> set[str]:
        eligible = {key for key in _runtime_restore_fields() if protected_reset(key) == protected}
        return eligible if fields is None else eligible.intersection(fields)

    def _validate_reset(
        self, raw: dict[str, Any], keys: set[str], before: dict[str, Any], removed: list[str]
    ) -> tuple[RuntimeUpdate, list[str]]:
        saved = self._validate_runtime_pair(raw, "恢复默认后的配置")
        after = _visible_runtime_values(saved)
        # 旧版共享开关或冷却时间时，删除一条覆盖可能恢复多个已选字段。
        changed = [
            key
            for key in sorted(keys)
            if key in removed or field_value(before, key) != field_value(after, key)
        ]
        return self._runtime_update(saved, changed), changed

    def preview_runtime_reset(self, fields: list[str] | None, protected: bool) -> dict[str, Any]:
        """Dry-run the same TOML edit as confirmation, including legacy overrides."""
        keys = self._reset_keys(fields, protected)
        try:
            document = tomlkit.parse(self.paths.runtime_config_file.read_bytes().decode("utf-8"))
        except FileNotFoundError:
            document = tomlkit.document()
        running = _visible_runtime_values(self.runtime)
        snapshot = reset_snapshot(document, keys, running)
        before = _visible_runtime_values(validate_runtime_config(document.unwrap(), "aureus.toml"))
        removed = remove_overrides(document, keys)
        update, affected = self._validate_reset(document.unwrap(), keys, before, removed)
        after = _visible_runtime_values(update.saved)
        changes = [
            {
                "key": key,
                "before": field_value(before, key),
                "after": field_value(after, key),
                "running": field_value(running, key),
            }
            for key in affected
        ]
        return {"snapshot": snapshot, "changes": changes}

    def restore_all_runtime(
        self, fields: list[str] | None, protected: bool, snapshot: str
    ) -> tuple[dict[str, Any], list[str], RuntimeUpdate]:
        """Apply only a reviewed set of ordinary or protected overrides."""
        return self._restore_runtime_fields(self._reset_keys(fields, protected), snapshot=snapshot)

    def _restore_runtime_fields(
        self, keys: set[str], *, snapshot: str | None = None, expected: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any], list[str], RuntimeUpdate]:
        before: dict[str, Any] = {}
        removed: list[str] = []

        def edit(document: TOMLDocument) -> None:
            if snapshot is not None and snapshot != reset_snapshot(
                document, keys, _visible_runtime_values(self.runtime)
            ):
                raise RuntimeConflictError("预览已失效，请重新查看变更范围。")
            current = validate_runtime_config(document.unwrap(), "aureus.toml")
            before.update(_visible_runtime_values(current))
            check_expected(before, keys, expected)
            removed.extend(remove_overrides(document, keys))

        update, changed = apply_toml_edit(
            self.paths.runtime_config_file,
            edit,
            lambda raw: self._validate_reset(raw, keys, before, removed),
        )
        if changed:
            logger.info("网页恢复运行配置：%s", "、".join(changed))
        return self._compare_runtime(update.saved), changed, update
