"""捕获实际发送的请求，核对每条路线独立决定的图片内容。"""

import base64
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from aureus.organs import KeyResolver, LLMOrgan, OrganRequest, VisionImage
from aureus.organs.model_config import ModelConfig, ModelRoute, ProviderConfig


def route(name: str, vision: bool) -> ModelRoute:
    provider = ProviderConfig(
        name="local", protocol="openai", base_url="http://127.0.0.1:12345/v1", max_retry=0
    )
    model = ModelConfig(name=name, identifier=name, provider="local", vision=vision)
    return ModelRoute(model, provider, None, None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("organ_id", ["planner", "replyer", "judge", "vlm"])
@pytest.mark.parametrize("routing", ["vision", "fallback", "text-first"])
async def test_actual_route_images(tmp_path: Path, organ_id: str, routing: str) -> None:
    bodies: list[dict[str, Any]] = []
    fallback = routing == "fallback"

    def respond(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        if fallback and len(bodies) == 1:
            return httpx.Response(400, json={"error": {"message": "无效测试模型"}})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "OK"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1},
            },
        )

    async def forbidden_completion(**kwargs: Any) -> Any:
        raise AssertionError("只允许假 HTTP 传输")

    routes = [route("vision", True), route("backup", organ_id == "vlm")]
    if routing == "text-first":
        routes.reverse()
    organ = LLMOrgan(
        organ_id,
        routes,
        KeyResolver(tmp_path / "absent", {}),
        forbidden_completion,
        transport=httpx.MockTransport(respond),
    )
    images = tuple(VisionImage(bytes([idx]), "image/png", idx, f"来源 {idx}") for idx in range(3))
    request = OrganRequest(
        organ_id,
        "有说明或[图片]",
        preceding_messages=(("user", "之前"), ("assistant", "收到")),
        vision_images=images,
    )
    if organ_id == "vlm":
        request = replace(request, media_bytes=b"single", media_type="image/png")
    result = await organ.process(request)
    assert len(bodies) == (2 if fallback else 1)
    for number, body in enumerate(bodies):
        assert body["model"] == routes[number].model.identifier
        messages = body["messages"]
        assert all(isinstance(item["content"], str) for item in messages[:-1])
        assert messages[-1]["role"] == "user"
        content = messages[-1]["content"]
        if organ_id == "vlm":
            assert len(content) == 2 and content[1]["image_url"]["url"].endswith("c2luZ2xl")
        elif organ_id == "judge" or not routes[number].model.vision:
            assert content == "有说明或[图片]"
        else:
            assert content[0] == {"type": "text", "text": "有说明或[图片]"}
            assert len(content) == 7
            for idx, image in enumerate(images):
                assert content[2 * idx + 1]["text"] == f"[图片 {idx + 1}/3 · {image.source_label}]"
                assert content[2 * idx + 2] == {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/png;base64,"
                        + base64.b64encode(image.data).decode("ascii")
                    },
                }
    assert result.metadata["vision_images_sent"] == (
        3 if organ_id in ("planner", "replyer") and routing == "vision" else 0
    )
