"""把包内图像映射到记忆原件，不读取或恢复聊天定位。"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from aureus.memory.bundle_format import (
    MemoryBundle,
    MemoryBundleError,
    bundle_digest,
    paragraph_hash,
)
from aureus.memory.history import HistoricalMemory, MemoryEvidence, MemorySource
from aureus.memory.image_imports import ImageImport, ImportedEdge, ImportedNote, ImportedOccurrence


def semantic_targets(
    bundle: MemoryBundle, records: dict[MemorySource, HistoricalMemory]
) -> dict[tuple[str, str], MemorySource]:
    """根据实际投影建立跨容器版本的可携带资源键映射。"""
    types = {
        "paragraphs": "paragraph",
        "entities": "entity",
        "relations": "relation",
        "episodes": "episode",
        "fact_claims": "fact",
    }
    targets = {
        (types[source.table], str(source.key[0])): source
        for source in records
        if source.table in types
        and (
            records[source].status == "active"
            or (source.table == "entities" and records[source].status == "missing")
        )
    }
    if bundle.state is None:
        for (kind, key), source in list(targets.items()):
            if kind == "entity":
                targets[kind, hashlib.sha256(key.encode()).hexdigest()] = source
        for doc in bundle.knowledge["docs"]:
            paragraph = targets.get(("paragraph", paragraph_hash(doc["passage"])))
            if paragraph is None:
                continue
            for triple in doc.get("extracted_triples", []):
                relation = targets.get(("relation", bundle_digest(tuple(triple))))
                if relation is not None:
                    targets["relation", hashlib.sha256(str(tuple(triple)).encode()).hexdigest()] = (
                        relation
                    )
    return targets


def _time(row: dict[str, Any], field: str) -> datetime | None:
    value = row.get(field)
    if value is None:
        return None
    if type(value) not in (int, float):
        raise MemoryBundleError("图片记录时间格式无效。")
    try:
        return datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError) as error:
        raise MemoryBundleError("图片记录时间超出范围。") from error


def _evidence(row: dict[str, Any]) -> tuple[dict[str, Any], str]:
    raw = row.get("evidence_json")
    if raw in (None, ""):
        return {}, ""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError) as error:
            raise MemoryBundleError("图片记录证据格式无效。") from error
    if not isinstance(raw, dict):
        raise MemoryBundleError("图片记录证据必须为对象。")
    author = raw.get("reporter") or raw.get("sender_id")
    return raw, author if isinstance(author, str) else ""


def _successors(images: dict[str, Any]) -> dict[str, str]:
    owners = {r["observation_id"]: r["occurrence_id"] for r in images.get("observations", [])}
    newer: dict[str, str] = {}
    for row in images.get("observations", []):
        key = row["observation_id"]
        for before, after in ((key, row.get("superseded_by")), (row.get("supersedes_id"), key)):
            if not before or not after:
                continue
            if owners.get(before) != owners.get(after) or newer.setdefault(before, after) != after:
                raise MemoryBundleError("图片观察替代关系不在同一闭包内。")
    checked: set[str] = set()
    for key in newer:
        path: set[str] = set()
        while key in newer and key not in checked:
            if key in path:
                raise MemoryBundleError("图片观察替代关系不能成环。")
            path.add(key)
            key = newer[key]
        checked.update(path)
    for row in images.get("links", []):
        if (note := row.get("observation_id")) and owners.get(note) != row["occurrence_id"]:
            raise MemoryBundleError("图片关联证据不在所属出现记录闭包内。")
    return newer


def project_images(
    bundle: MemoryBundle, records: dict[MemorySource, HistoricalMemory]
) -> ImageImport | None:
    """核验链接都在本包语义闭包内，去除消息、来源路径和外部标识。"""
    if bundle.images is None:
        return None
    projection = ImageImport("package", bundle.installation_id)
    targets = semantic_targets(bundle, records)
    images = bundle.images
    successors = _successors(images)
    assets: dict[str, MemorySource] = {}
    occurrences: dict[str, MemorySource] = {}
    for row in images.get("assets", []):
        digest = row["content_hash"]
        source = MemorySource("a-memorix-bundle", "bundle-images", "image_assets", (digest,))
        assets[row["asset_id"]] = source
        records[source] = HistoricalMemory(
            source,
            "已安装包图片",
            evidence=(
                MemoryEvidence("attachment_archived", f"attachments/{digest}"),
                MemoryEvidence("media_type", row["mime_type"]),
            ),
        )
    for row in images.get("occurrences", []):
        if row.get("status", "active") != "active":
            raise MemoryBundleError("图片出现不属于有效的图片闭包。")
        source = _image_source(bundle, "image_occurrences", row, "occurrence_id")
        occurrences[row["occurrence_id"]] = source
        asset = assets[row["asset_id"]]
        stamp = _time(row, "occurred_at")
        public = row.get("scope_type") == "global" and not row.get("chat_id")
        projection.occurrences[row["occurrence_id"]] = ImportedOccurrence(
            source,
            asset,
            str(asset.key[0]),
            row.get("component_path", ""),
            stamp,
            row.get("sender_id") or None,
            "public" if public else "user_only",
            row.get("kind") == "sticker",
        )
        records[source] = HistoricalMemory(
            source,
            "",
            status="missing",
            recorded_at=stamp,
            evidence=(MemoryEvidence("image_asset", str(asset.key[0]), asset),),
        )
    for row in images.get("observations", []):
        source = _image_source(bundle, "image_observations", row, "observation_id")
        occurrence = occurrences[row["occurrence_id"]]
        replaces = successors.get(row["observation_id"], "")
        evidence, reporter = _evidence(row)
        stamp = _time(row, "created_at")
        projection.notes[row["observation_id"]] = ImportedNote(
            source,
            row["occurrence_id"],
            row["text"],
            row.get("source_kind", "imported"),
            row.get("confirm_status", "unconfirmed"),
            stamp,
            replaces,
            reporter,
            evidence,
        )
        records[source] = HistoricalMemory(
            source,
            row["text"],
            recorded_at=stamp,
            status="superseded" if replaces else "active",
            evidence=(MemoryEvidence("image_occurrence", str(occurrence.key[0]), occurrence),),
        )
    for row in images.get("links", []):
        target = targets.get((row["target_type"], row["target_id"]))
        if target is None:
            raise MemoryBundleError("图片链接指向未在本包语义闭包内的目标。")
        if row.get("status", "active") != "active":
            raise MemoryBundleError("图片关联不属于有效的图片闭包。")
        source = _image_source(bundle, "image_memory_links", row, "link_id")
        occurrence = occurrences[row["occurrence_id"]]
        if len(target.encode()) > 4096:
            raise MemoryBundleError("图片链接目标超出范围。")
        details, reporter = _evidence(row)
        projection.edges.append(
            ImportedEdge(
                source,
                row["occurrence_id"],
                target,
                row.get("link_kind", "related"),
                _time(row, "created_at"),
                reporter,
                row.get("observation_id", ""),
                bool(details),
            )
        )
        records[source] = HistoricalMemory(
            source,
            "",
            status="missing",
            evidence=(
                MemoryEvidence("image_occurrence", str(occurrence.key[0]), occurrence),
                MemoryEvidence(row["target_type"], str(target.key[0]), target),
            ),
        )
    return projection


def _image_source(bundle: MemoryBundle, table: str, row: dict[str, Any], key: str) -> MemorySource:
    return MemorySource("a-memorix-bundle", bundle.installation_id, table, (row[key],))
