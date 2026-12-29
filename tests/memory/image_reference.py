"""图片记忆的离线对照实现，源文件摘要见 tests/memory/sources/images.md。

A_Memorix 2.0.0 (AGPL-3.0), core/image/{component_paths,fingerprints,runtime}.py
and core/storage/metadata_image.py. MaiBot 1.4.8 (GPL-3.0), src/maisaka/
{memory/image_injector,builtin_tool/query_image_memory}.py and
src/webui/routers/memory.py. Use typed inputs, ready scores and local byte
inspection in place of the upstream host, index, file reads and RPC.
"""

import hashlib
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from aureus.memory.bundle_images import inspect_image


@dataclass(frozen=True)
class Component:
    type: str
    content: str | tuple["Component", ...] = ""
    binary_hash: str = ""
    forward_components: tuple["Component", ...] | None = None
    components: tuple["Component", ...] | None = None


def build_chat_external_ref(*, chat_id: str, message_id: str, component_path: str) -> str:
    return f"chat:{chat_id}:{message_id}:{component_path}"


def build_package_external_ref(*, installation_id: str, occurrence_id: str) -> str:
    return f"package:{installation_id}:{occurrence_id}"


def iter_message_image_components(
    components: Sequence[Component], *, include_emoji: bool = False, prefix: str = ""
) -> Iterator[tuple[str, Component]]:
    for index, component in enumerate(components):
        path = f"{prefix}.{index}" if prefix else str(index)
        component_type = str(getattr(component, "type", "") or "").lower()
        class_name = type(component).__name__.lower()
        is_image = component_type == "image" or class_name == "imagecomponent"
        is_emoji = component_type == "emoji" or "emoji" in class_name
        if is_image or (include_emoji and is_emoji):
            yield path, component
        nested = getattr(component, "forward_components", None)
        if nested is None:
            nested = getattr(component, "components", None)
        if nested is None:
            nested = getattr(component, "content", None)
        if isinstance(nested, (list, tuple)):
            yield from iter_message_image_components(
                nested, include_emoji=include_emoji, prefix=path
            )


def recent_queries(messages: Sequence[tuple[str, Sequence[Component]]]) -> list[tuple[str, str]]:
    queries: list[tuple[str, str]] = []
    for message_id, components in reversed(messages):
        for component_path, component in iter_message_image_components(components):
            content_hash = component.binary_hash.strip()
            if not content_hash:
                continue
            external_ref = build_chat_external_ref(
                chat_id="c", message_id=message_id, component_path=component_path
            )
            queries.append((content_hash, external_ref))
        if queries:
            break
    return queries[:3]


def compensation_id(descriptions: Sequence[tuple[str, str]]) -> str:
    references = sorted(
        (occurrence, hashlib.sha256(text.strip().encode("utf-8")).hexdigest())
        for occurrence, text in descriptions
    )
    if len(references) == 1:
        return f"image_description_compensation:{references[0][0]}:{references[0][1]}"
    fingerprint = hashlib.sha256(json.dumps(references).encode("utf-8")).hexdigest()
    return f"image_description_compensation_batch:{fingerprint}"


def build_image_embedding_fingerprint(
    *,
    model: str,
    provider: str,
    dimension: int,
    preprocess_version: str,
    normalization: str = "l2",
    request_protocol_hash: str = "",
) -> dict[str, str | int]:
    comparable: dict[str, str | int] = {
        "dimension": int(dimension),
        "modality": "image",
        "model": str(model or "").strip(),
        "normalization": str(normalization or "l2").strip(),
        "preprocess_version": str(preprocess_version or "identity_v1").strip(),
        "provider": str(provider or "").strip(),
        "version": 1,
    }
    if request_protocol_hash:
        comparable["request_protocol_hash"] = request_protocol_hash
    encoded = json.dumps(comparable, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {**comparable, "hash": f"sha256:{hashlib.sha256(encoded.encode('utf-8')).hexdigest()}"}


@dataclass(frozen=True)
class Match:
    asset_id: str
    match_kind: str
    similarity: float

    def tool_line(self, index: int) -> str:
        kind = "同一图片" if self.match_kind == "exact_hash" else "相似图片"
        return f"{index}. {kind}，相似度 {self.similarity:.3f}"


def search(
    query_asset_id: str,
    visible_assets: set[str],
    scores: Sequence[tuple[str, float]],
    *,
    candidate_limit: int = 8,
    similarity_threshold: float = 0.72,
) -> list[Match]:
    hits: dict[str, Match] = {}
    if query_asset_id in visible_assets:
        hits[query_asset_id] = Match(query_asset_id, "exact_hash", 1.0)
    for asset_id, similarity in scores:
        if asset_id not in visible_assets or similarity < similarity_threshold:
            continue
        if asset_id == query_asset_id and asset_id in hits:
            continue
        hits[asset_id] = Match(asset_id, "visual_similar", similarity)
    ordered = sorted(hits.values(), key=lambda item: item.similarity, reverse=True)
    return ordered[: max(1, candidate_limit)]


def backfill_positions(images: Sequence[bytes], *, preview: bool, written: list[int]) -> list[str]:
    categories = []
    for position, data in enumerate(images):
        if not data:
            categories.append("missing_file")
            continue
        try:
            inspect_image(data)
        except ValueError:
            categories.append("invalid_image")
            continue
        if not preview:
            written.append(position)
        categories.append("ready" if preview else "processed")
    return categories
