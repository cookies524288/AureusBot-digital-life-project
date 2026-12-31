"""网页配置接口：中文错误、密码确认留在主线程，文件读写交给线程（D84）。"""

import asyncio
import math
import re
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from functools import partial
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ValidationError
from tomlkit.exceptions import TOMLKitError

from aureus.common import ConfigError, RuntimeConfig
from aureus.common.budget_calendar import FIXED_TIMEZONES
from aureus.common.vault import ENTRY_ID_PATTERN, MAX_SECRET_CHARS, VaultError
from aureus.core.model_runtime import ModelRuntime
from aureus.heartbeat.planner_limits import planner_limits
from aureus.organs import (
    API_KEY_ENV_PATTERN,
    BUILTIN_ORGANS,
    ModelsConfig,
    OrganCallError,
    OrganResponse,
    ToolDefinition,
    validate_models_config,
)
from aureus.organs.llm_adapter import ModelProbeError, model_probe_inputs, probe_model
from aureus.organs.model_catalog import list_provider_models, probe_provider
from aureus.safety import CallRejectedError

from .api_contracts import (
    MemoCapacityRequest,
    MemoCapacityReview,
    PlannerToolGroup,
    PlannerToolMode,
    PlannerToolResponse,
    PlannerToolsResponse,
    RuntimeConfigResponse,
    RuntimeEditRequest,
    RuntimeEditResponse,
    RuntimePasswordRequest,
    RuntimeResetPreview,
    RuntimeResetRequest,
    RuntimeResetScope,
    RuntimeRestoreAllResponse,
    RuntimeRestoreRequest,
    RuntimeRestoreResponse,
)
from .auth import LoginLockedError, LoginRejectedError, WebAuth, is_loopback
from .config_capacity import MemoCapacity
from .config_contracts import (
    KeyChangeResponse,
    KeyCreatedResponse,
    KeysResponse,
    ModelProbeResponse,
    ModelsEditResponse,
    ModelsResponse,
    ProviderCatalogResponse,
    ProviderProbeResponse,
)
from .config_files import (
    HIDDEN_CONFIG,
    NO_DEFAULT_CONFIG,
    PASSWORD_SECTIONS,
    READONLY_CONFIG,
    BiochemicalWriteError,
    ConfigService,
    ModelRename,
    RuntimeUpdate,
    check_biochemical_write,
    check_runtime_value,
    models_for_editing,
    models_require_password,
    runtime_field_names,
)
from .config_reset import RuntimeConflictError, protected_reset
from .core_bridge import Bridge, SameLoopBridge

# 无实测依据：远超常见密钥长度，只为挡住超大的录入请求（D84）。
MAX_KEY_CHARS = MAX_SECRET_CHARS
LOCAL_KEYS_ONLY = "密钥只能在本机的网页上录入。其他设备请到本机的网页，或用 aureus keys set。"
# 与前端 PROBE_TIMEOUT_MARGIN_MS 对齐的余量：服务商超时之后还要留出排队和收尾时间。
PROBE_TIMEOUT_MARGIN_SECONDS = 30.0


def probe_bridge_timeout(provider: Any) -> float:
    """一次模型探测的过桥超时：按服务商超时、重试次数和前端余量计算（D203）。"""
    attempts = max(int(getattr(provider, "max_retry", 0)), 0) + 1
    return float(provider.timeout_seconds) * attempts + PROBE_TIMEOUT_MARGIN_SECONDS


@contextmanager
def _translate_errors(service: ConfigService) -> Iterator[None]:
    try:
        yield
    except LoginLockedError as error:
        seconds = max(1, math.ceil(error.retry_after.total_seconds()))
        raise HTTPException(429, detail=str(error), headers={"Retry-After": str(seconds)}) from None
    except LoginRejectedError:
        raise HTTPException(403, detail="密码不对。") from None
    except BiochemicalWriteError as error:
        raise HTTPException(403, detail=str(error)) from None
    except RuntimeConflictError as error:
        raise HTTPException(409, detail=str(error)) from None
    except ConfigError as error:
        raise HTTPException(422, detail=str(error)) from None
    except VaultError as error:
        raise HTTPException(422, detail=service.describe_vault_error(error)) from None
    except (UnicodeDecodeError, TOMLKitError):
        raise HTTPException(422, detail="配置文件不是合法的 TOML。") from None
    except OSError:
        raise HTTPException(500, detail="写不进配置文件。") from None


async def _body(request: Request) -> dict[str, Any]:
    # 不用会把输入写进 422 的请求模型，特别是新录入的密钥还不在日志过滤器里。
    try:
        raw = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, detail="请求内容不是合法的 JSON。") from None
    if not isinstance(raw, dict):
        raise HTTPException(422, detail="请求内容必须是对象。")
    return raw


def _request_contract(model: type[BaseModel]) -> dict[str, Any]:
    # 配置路由先检查登录再手动校验 JSON，让 422 保留原文而且不回显密码。
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": model.model_json_schema()}},
        }
    }


def _runtime_request[T: BaseModel](model: type[T], raw: dict[str, Any]) -> T:
    try:
        return model.model_validate(raw, strict=True)
    except ValidationError:
        raise HTTPException(422, detail="请核对修改范围和预览信息。") from None


async def _confirm(auth: WebAuth, body: dict[str, Any], request: Request) -> None:
    password = body.get("password")
    await asyncio.to_thread(
        auth.confirm_password,
        password if isinstance(password, str) else "",
        request.client.host if request.client else "",
    )


def _require_local(request: Request) -> None:
    if not is_loopback(request.client.host if request.client else ""):
        # 必须在确认密码之前，局域网来源不能借密钥接口尝试密码或耗尽限流。
        raise HTTPException(403, detail=LOCAL_KEYS_ONLY)


def _key_name(body: dict[str, Any]) -> str:
    name = body.get("name")
    if not isinstance(name, str) or not re.fullmatch(API_KEY_ENV_PATTERN, name):
        raise HTTPException(
            422, detail="密钥名要以 AUREUS_KEY_ 开头，只能用大写字母、数字和下划线。"
        )
    return name


def _entry_id(body: dict[str, Any]) -> str:
    value = body.get("id")
    if not isinstance(value, str) or not re.fullmatch(ENTRY_ID_PATTERN, value):
        raise HTTPException(422, detail="密钥引用格式不对。")
    return value


def _check_runtime_changes(changes: dict[str, Any]) -> None:
    check_biochemical_write(changes)
    _check_hidden_runtime_fields(runtime_field_names(changes))
    for section, value in changes.items():
        if isinstance(value, dict):
            for field, item in value.items():
                check_runtime_value(f"{section}.{field}", item)
        else:
            check_runtime_value(section, value)


def _check_hidden_runtime_fields(names: list[str]) -> None:
    if HIDDEN_CONFIG.intersection(names):
        raise HTTPException(403, detail="这项设置不能在网页中修改。")


async def _confirm_runtime_edit(
    names: list[str], auth: WebAuth, body: RuntimePasswordRequest, request: Request
) -> None:
    check_biochemical_write(names)
    _check_hidden_runtime_fields(names)
    if any(name in READONLY_CONFIG for name in names):
        raise HTTPException(
            403,
            detail="这一项只能在本机直接编辑 config/aureus.toml。",
        )
    if any(name.split(".")[0] in PASSWORD_SECTIONS for name in names) or (
        isinstance(body, RuntimeRestoreRequest)
        and body.field not in NO_DEFAULT_CONFIG
        and protected_reset(body.field)
    ):
        await _confirm(auth, {"password": body.password}, request)


def _model_rename(
    body: dict[str, Any], current: ModelsConfig, submitted: ModelsConfig
) -> ModelRename | None:
    rename = body.get("rename")
    if rename is None:
        return None
    if isinstance(rename, list) and len(rename) == 3:
        section, old, new = rename
        if section in ("providers", "models") and isinstance(old, str) and isinstance(new, str):
            before = {entry.name for entry in getattr(current, section)}
            after = {entry.name for entry in getattr(submitted, section)}
            if old in before - after and new in after - before:
                return section, old, new
    raise HTTPException(422, detail="找不到改名前后的配置条目。")


def register_config_routes(
    app: FastAPI,
    service: ConfigService,
    auth: WebAuth,
    require_ready: Callable[..., Awaitable[str]],
    model_runtime: ModelRuntime | None = None,
    run_model_test: Callable[[Callable[[], Awaitable[OrganResponse]]], Awaitable[OrganResponse]]
    | None = None,
    *,
    require_active: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    active_session: Callable[[str], bool],
    planner_tool_definitions: Callable[[PlannerToolMode], tuple[ToolDefinition, ...]] | None = None,
    bridge: Bridge | None = None,
    on_change: Callable[[str], None] | None = None,
) -> None:
    """注册配置接口；统一要求已登录且已修改默认密码。

    on_change: 写操作成功后按分区名通知网页刷新（3.151）；为 None 时不通知。
    """

    def notify(*sections: str) -> None:
        if on_change is not None:
            for section in sections:
                on_change(section)

    bridge = bridge if bridge is not None else SameLoopBridge()
    if model_runtime is not None:
        service.key_resolver = model_runtime.key_resolver

    @app.get("/api/models", response_model=ModelsResponse)
    async def view_models(_token: Annotated[str, Depends(require_ready)]) -> dict[str, Any]:
        with _translate_errors(service):
            models = await asyncio.to_thread(service.view_models)
        runtime = model_runtime
        if runtime is not None:
            heartbeat = service.runtime.heartbeat
            (
                models["applied_organs"],
                models["applied_vision_organs"],
                models["local_expression_embedding"],
                (target, limit),
            ) = await bridge.run(
                lambda: (
                    sorted(runtime.available_organs),
                    sorted(runtime.vision_organs),
                    runtime.embedding_spaces.expression is not None,
                    planner_limits(heartbeat, runtime.context_allowances, heartbeat.plan_organ),
                ),
                name="model_runtime.available_organs",
            )
            models["applied_planner_context"] = {"target": target, "limit": limit}
        models["language_curation_enabled"] = service.runtime.language.curation_enabled
        models["expression_rerank_enabled"] = service.runtime.language.expression_rerank_enabled
        if planner_tool_definitions is not None:
            models["planner_organ"] = service.runtime.heartbeat.plan_organ
        return models

    @app.get("/api/organs/{organ}/planner-tools", response_model=PlannerToolsResponse)
    async def view_planner_tools(
        organ: str, _token: Annotated[str, Depends(require_ready)]
    ) -> PlannerToolsResponse:
        read_tools = planner_tool_definitions
        if read_tools is None or organ != service.runtime.heartbeat.plan_organ:
            raise HTTPException(404, detail="该器官不负责会话规划。")

        def read_group(mode: PlannerToolMode) -> PlannerToolGroup:
            tools = tuple(PlannerToolResponse.model_validate(tool) for tool in read_tools(mode))
            return PlannerToolGroup(mode=mode, tools=tools)

        lobby, conversation, qq_group, qq_private, subagent = await bridge.run(
            lambda: (
                read_group("lobby"),
                read_group("in_conversation"),
                read_group("qq_group"),
                read_group("qq_private"),
                read_group("subagent"),
            ),
            name="planner_tools",
        )
        return PlannerToolsResponse(
            tools=conversation.tools,
            planner_tool_groups=(lobby, conversation, qq_group, qq_private, subagent),
        )

    @app.post("/api/models/catalog", response_model=ProviderCatalogResponse)
    async def catalog(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, list[str]]:
        with _translate_errors(service):
            name = (await _body(request)).get("provider")
            _, current = await asyncio.to_thread(service.read_models)
            provider = next((item for item in current.providers if item.name == name), None)
            if provider is None:
                raise HTTPException(404, detail="请先保存API供应商配置。")
            return {"models": await list_provider_models(provider, service.key_resolver)}

    @app.post("/api/models/provider-test", response_model=ProviderProbeResponse)
    async def test_provider(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, int]:
        if request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, detail="请从当前网页发起网络测试。")
        with _translate_errors(service):
            body = await _body(request)
            name = body.get("provider")
            _, current = await asyncio.to_thread(service.read_models)
            provider = next((item for item in current.providers if item.name == name), None)
            if provider is None:
                raise HTTPException(404, detail="请先保存API供应商配置。")
            if "expected_provider" in body and (
                body["expected_provider"]
                != models_for_editing(current)["providers"][current.providers.index(provider)]
            ):
                raise HTTPException(409, detail="厂商配置已变化，请刷新后再测试。")
            return await probe_provider(provider)

    @app.post("/api/models/test", response_model=ModelProbeResponse)
    async def test_model(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, Any]:
        if request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, detail="请从当前网页发起模型测试。")
        if model_runtime is None or run_model_test is None:
            raise HTTPException(403, detail="当前运行模式不可调用真实模型。")
        runtime = model_runtime
        tester = run_model_test
        if not await bridge.run(
            lambda: runtime.can_test_models, name="model_runtime.can_test_models"
        ):
            raise HTTPException(403, detail="当前运行模式不可调用真实模型。")
        with _translate_errors(service):
            body = await _body(request)
            name = body.get("model")
            _, current = await asyncio.to_thread(service.read_models)
            model = next((item for item in current.models if item.name == name), None)
            if model is None:
                raise HTTPException(404, detail="请先保存模型配置。")
            provider = next(item for item in current.providers if item.name == model.provider)
            plan = model_probe_inputs(model)
            if "capability" in body:
                # A step cannot follow a renamed or edited target during a paused run.
                expected = models_for_editing(current)
                if (
                    body.get("expected_model") != expected["models"][current.models.index(model)]
                    or body.get("expected_provider")
                    != expected["providers"][current.providers.index(provider)]
                ):
                    raise HTTPException(409, detail="模型或厂商配置已变化，请刷新后重新测试。")
                step = body["capability"]
                if not isinstance(step, str) or step not in plan:
                    raise HTTPException(422, detail="该模型没有声明这项测试能力。")
                plan = {step: plan[step]}
            checks: list[dict[str, Any]] = []
            for capability, inputs in plan.items():
                row: dict[str, Any] = {
                    "capability": capability,
                    "input": inputs,
                    "reply": "",
                    "sent": False,
                }
                try:
                    result = await bridge.call(
                        lambda capability=capability: tester(
                            partial(
                                probe_model,
                                model,
                                provider,
                                runtime.key_resolver,
                                capability,
                                clock=runtime.clock,
                            )
                        ),
                        timeout=probe_bridge_timeout(provider),
                        name="gateway.test_model",
                    )
                except OrganCallError as error:
                    row.update(error="；".join(error.failures), sent=bool(error.attempts))
                    if isinstance(error, ModelProbeError):
                        row["reply"] = error.reply
                except CallRejectedError as error:
                    row.update(error=str(error), sent=error.sent)
                else:
                    row.update(
                        sent=True, reply=result.suggestion, latency_ms=result.metadata["latency_ms"]
                    )
                checks.append(row)
            return {
                "model": model.name,
                "provider": provider.name,
                "kind": model.kind,
                "checks": checks,
                "latency_ms": checks[0].get("latency_ms"),
            }

    @app.put("/api/models", response_model=ModelsEditResponse)
    async def edit_models(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, Any]:
        with _translate_errors(service):
            body = await _body(request)
            raw = body.get("config")
            if not isinstance(raw, dict):
                raise HTTPException(422, detail="提交的模型配置必须是对象。")
            submitted = validate_models_config(raw, "提交的模型配置")
            async with service.write_lock:
                _, current = await asyncio.to_thread(service.read_models)
                # Compare under the same write lock that covers validation and replacement.
                if "expected_config" in body:
                    expected = body["expected_config"]
                    if expected != models_for_editing(current) or list(expected["organs"]) != list(
                        current.organs
                    ):
                        raise HTTPException(409, "模型配置已被修改，请核对最新配置后再保存。")
                submitted = submitted.model_copy(update={"config_version": current.config_version})
                rename = _model_rename(body, current, submitted)
                removed = set(current.organs) - set(submitted.organs)
                if removed:
                    kind = "默认" if removed.intersection(BUILTIN_ORGANS) else "已有"
                    raise HTTPException(422, detail=f"{kind}器官不可删除，可以清空它使用的模型。")
                if set(submitted.organs).difference(current.organs, BUILTIN_ORGANS):
                    raise HTTPException(422, detail="器官由程序登记，不能在配置页新增。")
                if (
                    models_require_password(current, submitted)
                    and request.headers.get("origin")
                    != f"{request.url.scheme}://{request.url.netloc}"
                ):
                    raise HTTPException(403, detail="请从当前网页保存API供应商。")
                changed = models_for_editing(current) != models_for_editing(submitted) or list(
                    current.organs
                ) != list(submitted.organs)
                if changed:
                    prepared = (
                        await asyncio.to_thread(model_runtime.prepare, submitted)
                        if model_runtime is not None
                        else None
                    )
                    if rename is None:
                        await asyncio.to_thread(service.write_models, submitted)
                    else:
                        await asyncio.to_thread(service.write_models, submitted, rename)
                    if model_runtime is not None and prepared is not None:
                        runtime = model_runtime
                        prepared_models = prepared
                        await bridge.run(
                            lambda: runtime.apply(prepared_models), name="model_runtime.apply"
                        )
                    else:
                        service.mark_offline_change()
                    notify("models", "organs")
            return {
                "ok": True,
                "changed": changed,
                "restart_required": changed and model_runtime is None,
                "warnings": submitted.warnings(),
            }

    @app.get("/api/keys", response_model=KeysResponse)
    async def view_keys(_token: Annotated[str, Depends(require_ready)]) -> dict[str, Any]:
        with _translate_errors(service):
            return await asyncio.to_thread(service.view_keys)

    @app.put("/api/keys", response_model=KeyChangeResponse)
    async def edit_key(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, bool]:
        _require_local(request)
        with _translate_errors(service):
            body = await _body(request)
            await _confirm(auth, body, request)
            name = _key_name(body)
            value = body.get("value")
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value.strip()) > MAX_KEY_CHARS
            ):
                raise HTTPException(422, detail=f"密钥不能为空，且最多 {MAX_KEY_CHARS} 个字。")
            async with service.key_change() as receipt:
                await asyncio.to_thread(service.write_key, name, value.strip())
            notify("keys")
            return receipt

    @app.post("/api/keys", response_model=KeyCreatedResponse)
    async def create_key(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, Any]:
        _require_local(request)
        with _translate_errors(service):
            body = await _body(request)
            await _confirm(auth, body, request)
            name, kind, value = body.get("name"), body.get("kind"), body.get("value")
            if not isinstance(name, str) or not isinstance(kind, str):
                raise HTTPException(422, detail="请填写密钥名称并选择类型。")
            if not isinstance(value, str) or not value or len(value) > MAX_KEY_CHARS:
                raise HTTPException(422, detail=f"密钥不能为空，且最多 {MAX_KEY_CHARS} 个字。")
            async with service.key_change() as receipt:
                entry_id = await asyncio.to_thread(service.create_key, name, kind, value)
            notify("keys")
            return {**receipt, "id": entry_id}

    @app.post("/api/keys/rename", response_model=KeyChangeResponse)
    async def rename_key(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, bool]:
        _require_local(request)
        with _translate_errors(service):
            body = await _body(request)
            await _confirm(auth, body, request)
            entry_id, name = _entry_id(body), body.get("name")
            if not isinstance(name, str):
                raise HTTPException(422, detail="请填写密钥名称。")
            async with service.key_change() as receipt:
                renamed = await asyncio.to_thread(service.rename_key, entry_id, name)
            if not renamed:
                raise HTTPException(404, detail="没有这个密钥。")
            notify("keys")
            return receipt

    @app.post("/api/keys/update", response_model=KeyChangeResponse)
    async def update_key(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, bool]:
        _require_local(request)
        with _translate_errors(service):
            body = await _body(request)
            await _confirm(auth, body, request)
            entry_id, value = _entry_id(body), body.get("value")
            if not isinstance(value, str) or not value or len(value) > MAX_KEY_CHARS:
                raise HTTPException(422, detail=f"密钥不能为空，且最多 {MAX_KEY_CHARS} 个字。")
            async with service.key_change() as receipt:
                updated = await asyncio.to_thread(service.update_key, entry_id, value)
            if not updated:
                raise HTTPException(404, detail="没有这个密钥。")
            notify("keys")
            return receipt

    @app.get("/api/config/timezones")
    async def timezones(_token: Annotated[str, Depends(require_active)]) -> list[str]:
        """Offer the calendar's supported fixed UTC offsets in ascending order."""
        return list(FIXED_TIMEZONES)

    @app.get("/api/config", response_model=RuntimeConfigResponse, response_model_exclude_unset=True)
    async def view_config(_token: Annotated[str, Depends(require_active)]) -> dict[str, Any]:
        with _translate_errors(service):
            async with service.write_lock:
                return await asyncio.to_thread(service.view_runtime)

    def memo_capacity(request: Request, token: str) -> MemoCapacity:
        origin_matches = same_origin(request)

        def require_access() -> None:
            if not origin_matches:
                raise HTTPException(403, "请从当前网页核对备忘录。")
            if not active_session(token):
                raise HTTPException(401, "请先登录。")
            if auth.password_is_default:
                raise HTTPException(403, "请先修改默认密码。")

        return MemoCapacity(service, require_access, notify, bridge)

    @app.post(
        "/api/config/memos/preview",
        response_model=MemoCapacityReview,
        openapi_extra=_request_contract(MemoCapacityRequest),
    )
    async def preview_memo_capacity(
        request: Request, token: Annotated[str, Depends(require_active)]
    ) -> MemoCapacityReview:
        with _translate_errors(service):
            body = _runtime_request(MemoCapacityRequest, await _body(request))
            target = (
                RuntimeConfig().heartbeat.memos_max_items
                if body.restore_default
                else body.max_items
            )
            if target is None:
                raise HTTPException(422, "请填写备忘录条数上限。")
            async with service.write_lock:
                return await asyncio.to_thread(memo_capacity(request, token).preview, target)

    @app.put(
        "/api/config",
        response_model=RuntimeEditResponse,
        response_model_exclude_unset=True,
        openapi_extra=_request_contract(RuntimeEditRequest),
    )
    async def edit_config(
        request: Request, token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, Any]:
        with _translate_errors(service):
            raw = await _body(request)
            if not isinstance(raw.get("changes"), dict):
                raise HTTPException(422, detail="提交的配置改动必须是对象。")
            body = _runtime_request(RuntimeEditRequest, raw)
            _check_runtime_changes(body.changes)
            capacity = memo_capacity(request, token)
            async with service.write_lock:
                changed = await asyncio.to_thread(capacity.prepare_edit, body)
                names = runtime_field_names(changed)
                await _confirm_runtime_edit(names, auth, body, request)

                def save() -> tuple[dict[str, Any], RuntimeUpdate | None]:
                    update = (
                        service.write_runtime(changed, expected=body.expected) if changed else None
                    )
                    return {"ok": True, "changed": names}, update

                result = await capacity.commit(body, save)
                return {**result, "restart_required": service.runtime_restart_required(names)}

    @app.post(
        "/api/config/restore-default",
        response_model=RuntimeRestoreResponse,
        response_model_exclude_unset=True,
        openapi_extra=_request_contract(RuntimeRestoreRequest),
    )
    async def restore_runtime_default(
        request: Request, token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, Any]:
        with _translate_errors(service):
            raw = await _body(request)
            field = raw.get("field")
            if not isinstance(field, str):
                raise HTTPException(422, detail="需要指定一项要恢复默认的设置。")
            body = _runtime_request(RuntimeRestoreRequest, raw)
            async with service.write_lock:
                await _confirm_runtime_edit([field], auth, body, request)

                def restore() -> tuple[dict[str, Any], RuntimeUpdate]:
                    value, changed, update = service.restore_runtime(field, body.expected)
                    return {"value": value, "changed": changed}, update

                result = await memo_capacity(request, token).commit(body, restore)
                restart = result["changed"] and service.runtime_restart_required([field])
                return {**result, "restart_required": restart}

    @app.post(
        "/api/config/restore-defaults/preview",
        response_model=RuntimeResetPreview,
        response_model_exclude_unset=True,
        openapi_extra=_request_contract(RuntimeResetScope),
    )
    async def preview_runtime_defaults(
        request: Request, token: Annotated[str, Depends(require_active)]
    ) -> dict[str, Any]:
        with _translate_errors(service):
            scope = _runtime_request(RuntimeResetScope, await _body(request))
            async with service.write_lock:
                return await asyncio.to_thread(memo_capacity(request, token).preview_reset, scope)

    @app.post(
        "/api/config/restore-defaults",
        response_model=RuntimeRestoreAllResponse,
        response_model_exclude_unset=True,
        openapi_extra=_request_contract(RuntimeResetRequest),
    )
    async def restore_runtime_defaults(
        request: Request, token: Annotated[str, Depends(require_active)]
    ) -> dict[str, Any]:
        with _translate_errors(service):
            raw = await _body(request)
            async with service.write_lock:
                await _confirm(auth, raw, request)
                body = _runtime_request(RuntimeResetRequest, raw)

                def restore() -> tuple[dict[str, Any], RuntimeUpdate]:
                    config, changed, update = service.restore_all_runtime(
                        body.fields, body.protected, body.snapshot
                    )
                    return {"config": config, "changed": changed}, update

                result = await memo_capacity(request, token).commit(body, restore)
                restart = service.runtime_restart_required(result["changed"])
                return {**result, "restart_required": restart}

    @app.post("/api/keys/remove", response_model=KeyChangeResponse)
    async def remove_key(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, bool]:
        _require_local(request)
        with _translate_errors(service):
            body = await _body(request)
            await _confirm(auth, body, request)
            by_id = "id" in body
            name = _entry_id(body) if by_id else _key_name(body)
            async with service.key_change() as receipt:
                removed = await asyncio.to_thread(service.remove_key, name, by_id=by_id)
            if not removed:
                raise HTTPException(404, detail="没有这个密钥。")
            notify("keys")
            return receipt
