"""提示词目录、逐项覆盖及无模型调用的预览（D90）。"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from aureus.common import Clock, ConfigError, RuntimeConfig
from aureus.heartbeat import build_prompt_scenes, catalog_template_keys
from aureus.identity import Identity
from aureus.organs import (
    BUILTIN_ORGANS,
    OrganRequest,
    PromptStore,
    PromptTemplateError,
    assemble_image_messages,
    assemble_messages,
    organ_tasks,
)

from .api_contracts import PromptPreviewResponse
from .config_files import ConfigService
from .core_bridge import Bridge, SameLoopBridge
from .prompt_contracts import PromptCatalogResponse, PromptTemplateResponse


class PromptUpdate(BaseModel):
    """一份模板的替换原文。"""

    source: str


def _scene_messages(
    request: OrganRequest, store: PromptStore, image_label: str | None
) -> list[dict[str, Any]]:
    messages = assemble_messages(request, store)
    if image_label is not None:
        return assemble_image_messages(messages, {"type": "image", "label": image_label})
    return messages


def register_prompt_routes(
    app: FastAPI,
    *,
    store: PromptStore,
    files: ConfigService,
    runtime: RuntimeConfig,
    identity: Callable[[], Identity],
    clock: Clock,
    require_ready: Callable[..., Awaitable[str]],
    bridge: Bridge | None = None,
    on_change: Callable[[str], None] | None = None,
) -> None:
    """提示词接口继承高级配置的会话及密码状态检查。

    on_change: 保存或恢复成功后按分区名通知网页刷新（3.151）；为 None 时不通知。
    """
    bridge = bridge if bridge is not None else SameLoopBridge()
    guard = [Depends(require_ready)]

    async def organs() -> dict[str, set[str]]:
        try:
            _, config = await asyncio.to_thread(files.read_models)
        except ConfigError as error:
            raise HTTPException(422, detail=str(error)) from None
        routes = organ_tasks(runtime, config.configured_text_organs())
        return {
            name: {task for task, assigned in routes.items() if assigned == name}
            for name in dict.fromkeys((*BUILTIN_ORGANS, *config.organs, *routes.values()))
        }

    def view(key: str) -> dict[str, Any]:
        if key not in store.templates:
            raise HTTPException(404, detail="找不到该提示词。")
        template = store.templates[key]
        override = store.snapshot().get(key)
        return {
            "key": key,
            "label": template.label,
            "source": (override or template.default).template,
            "variables": template.variables,
            "customized": override is not None,
            "editable": template.editable,
        }

    @app.get("/api/prompts", response_model=PromptCatalogResponse, dependencies=guard)
    async def list_prompts() -> dict[str, Any]:
        catalog = {
            name: catalog_template_keys(name, tasks) for name, tasks in (await organs()).items()
        }
        return {
            "organs": {name: sorted(keys) for name, keys in catalog.items()},
            "templates": [view(key) for key in store.templates],
        }

    async def update(key: str, source: str | None) -> dict[str, Any]:
        try:
            await asyncio.to_thread(store.write, key, source)
        except KeyError:
            raise HTTPException(404, detail="找不到该提示词。") from None
        except PromptTemplateError as error:
            raise HTTPException(422, detail=str(error)) from None
        if on_change is not None:
            on_change("prompts")
        return view(key)

    @app.put("/api/prompts/{key}", response_model=PromptTemplateResponse, dependencies=guard)
    async def save_prompt(key: str, body: PromptUpdate) -> dict[str, Any]:
        return await update(key, body.source)

    @app.delete("/api/prompts/{key}", response_model=PromptTemplateResponse, dependencies=guard)
    async def reset_prompt(key: str) -> dict[str, Any]:
        return await update(key, None)

    @app.get(
        "/api/organs/{organ}/prompt-preview",
        dependencies=guard,
        response_model=PromptPreviewResponse,
    )
    async def preview_prompt(organ: str) -> dict[str, Any]:
        registered = await organs()
        if organ not in registered:
            raise HTTPException(404, detail="找不到该器官。")
        scenes = build_prompt_scenes(
            organ,
            registered[organ],
            await bridge.run(identity, name="identity.read"),
            clock.now(),
            roleplay=runtime.heartbeat.roleplay_mode,
            meme_lookup=runtime.heartbeat.chat_meme_lookup_enabled,
            judge=runtime.judge,
            attention_drift=runtime.attention_drift,
        )
        return {
            "scenes": [
                {
                    "id": scene.key,
                    "label": scene.label,
                    "note": scene.note,
                    "messages": _scene_messages(scene.request, store, scene.image_label),
                }
                for scene in scenes
            ]
        }
