"""Validate and rebind only complete, ready image vectors (D528).

Adapted from A_Memorix 2.0.0, core/image/runtime.py import_vectors and
export_vectors (AGPL-3.0). Use bounded NPZ parsing and the installed P8
space, with one searchable reference per owner. See THIRD_PARTY.md.
"""

from __future__ import annotations

import json
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from math import hypot, isclose
from sqlite3 import Connection
from typing import Any

from aureus.memory.bundle_format import MemoryBundle, MemoryBundleError
from aureus.memory.bundle_vectors import parse_vectors
from aureus.memory.history import MemorySource
from aureus.memory.image_imports import imported_current, original_hash
from aureus.memory.image_occurrences import OccurrenceRef, get_occurrence
from aureus.memory.knowledge_vectors import vector_available

type ImageCompatibility = Callable[[str, int, bool], bool]
MEMBER = "vectors/images.npz"


def _item(identifier: int) -> str:
    return MemorySource("aureus", "memory", "image_occurrences", (identifier,)).encode()


def _fingerprint(metadata: str) -> str:
    return "sha256:" + sha256(metadata.encode()).hexdigest()


def _space(metadata: str, digest: str) -> str:
    return f"image:{_fingerprint(metadata)}:{digest}"


def _binding(metadata: str, ref: OccurrenceRef, blob: bytes) -> str:
    return original_hash(
        metadata,
        ref.witness.generation_key,
        ref.witness.grant_revision,
        ref.witness.digest,
        sha256(blob).hexdigest(),
    )


@dataclass(frozen=True, slots=True)
class PreparedVectors:
    """The payload is keyed by verified asset digest, never a local row number."""

    metadata: str
    vectors: dict[str, bytes]
    sticker: bool
    skipped: int

    def report(self, conn: Connection) -> dict[str, Any]:
        """Expose incompatible or incomplete imports as stale, without scheduling work."""
        ready = len(self.vectors) if vector_available(conn) else 0
        result: dict[str, Any] = {
            "name": MEMBER,
            "status": "install" if ready else "skip",
            "ready": ready,
            "stale": len(self.vectors) + self.skipped - ready,
        }
        if result["stale"]:
            result["reason"] = (
                "图片向量缺少可用且完全匹配的嵌入空间、归一化或原件绑定，已跳过，不自动重建。"
            )
        return result

    def publish(self, conn: Connection, refs: dict[str, OccurrenceRef], now: datetime) -> int:
        """Insert only new, authorized image references in the install transaction."""
        count = 0
        if not self.vectors or not vector_available(conn):
            return count
        for ref in refs.values():
            w = ref.witness
            if (
                not w.digest
                or not (blob := self.vectors.get(w.digest))
                or (w.kind == "sticker") != self.sticker
                or ref.state != "active"
                or not imported_current(conn, w)
            ):
                continue
            saved = json.dumps([self.metadata, ref.id, _binding(self.metadata, ref, blob)])
            count += conn.execute(
                """INSERT INTO memory_knowledge_vectors VALUES(?,?,?,?,?,?)
                 ON CONFLICT(embedding_space,item_kind,item_key) DO NOTHING""",
                (
                    _space(self.metadata, w.digest),
                    "image",
                    _item(ref.id),
                    saved,
                    blob,
                    now.timestamp(),
                ),
            ).rowcount
        return count


def prepare_image_vectors(
    bundle: MemoryBundle, compatible: ImageCompatibility | None
) -> PreparedVectors | None:
    """Validate closure even for unknown models. Never reinterpret text vectors as images."""
    if MEMBER not in bundle.binary_members:
        return None
    size, raw = parse_vectors(bundle.binary_members[MEMBER])
    images = bundle.images or {}
    assets = {item["asset_id"]: item["content_hash"] for item in images.get("assets", [])}
    if not raw.keys() <= assets.keys():
        raise MemoryBundleError("图片向量没有对应的包内资产。")
    meta = images.get("fingerprint")
    metadata = json.dumps(meta, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    sticker = isinstance(meta, dict) and meta.get("modality") == "sticker"
    accepted: dict[str, bytes] = {}
    if isinstance(meta, dict) and compatible and compatible(metadata, size, sticker):
        matching = {
            item["asset_id"]
            for item in images["occurrences"]
            if (item.get("kind") == "sticker") == sticker
        }
        for key, blob in raw.items():
            if key in matching and isclose(
                hypot(*struct.unpack(f"<{size}f", blob)), 1, abs_tol=1e-6
            ):
                accepted[assets[key]] = blob
    return PreparedVectors(metadata, accepted, sticker, len(raw) - len(accepted))


def release_vectors(conn: Connection, ids: list[int]) -> None:
    """An uninstall never rewrites vectors owned by a different occurrence."""
    if ids and vector_available(conn):
        conn.executemany(
            "DELETE FROM memory_knowledge_vectors WHERE item_kind='image' AND item_key=?",
            ((_item(identifier),) for identifier in ids),
        )


@dataclass(frozen=True, slots=True)
class InstalledVector:
    """A verified owner, vector row, and immutable version for dispatch."""

    rowid: int
    ref: OccurrenceRef
    provider: str
    values: tuple[float, ...]
    fingerprint: str
    metadata: str


def installed_vectors(
    conn: Connection,
    *,
    allows: Callable[[str, str], bool],
    cancelled: Callable[[], bool],
    digest: str | None = None,
    fingerprint: str | None = None,
    rowid: int | None = None,
) -> Iterator[InstalledVector]:
    """Bound reads to eligible rows. Reject changed blob, generation, owner or checksum."""
    if not vector_available(conn):
        return
    if rowid is not None:
        clause, args = "rowid=?", (rowid,)
    elif fingerprint:
        clause, args = "embedding_space GLOB ?", (f"image:{fingerprint}:*",)
    else:
        clause, args = "embedding_space GLOB ?", (f"image:*:{digest}",)
    cursor = conn.execute(
        f"""SELECT rowid,embedding_space,item_key,fingerprint,vector_blob
                  FROM memory_knowledge_vectors WHERE {clause} AND item_kind='image'""",
        args,
    )
    for identifier, space, key, encoded, blob in cursor:
        if cancelled():
            return
        try:
            metadata, occurrence, signature = json.loads(encoded)
            if not (
                type(occurrence) is int
                and 0 < occurrence < 2**63
                and key == _item(occurrence)
                and isinstance(metadata, str)
                and isinstance(blob, bytes)
                and 0 < len(blob) <= 8192 * 4
                and len(blob) % 4 == 0
            ):
                continue
            meta = json.loads(metadata)
            ref = get_occurrence(conn, occurrence)
            if not ref or ref.state != "active":
                continue
            w = ref.witness
            if not (
                w.digest
                and space == _space(metadata, w.digest)
                and _binding(metadata, ref, blob) == signature
                and meta["dimension"] == len(blob) // 4
                and meta["modality"] == w.kind
                and allows(w.location.owner_key, w.visibility)
                and imported_current(conn, w)
            ):
                continue
            yield InstalledVector(
                identifier,
                ref,
                meta["provider"],
                struct.unpack(f"<{len(blob) // 4}f", blob),
                _fingerprint(metadata),
                metadata,
            )
        except (KeyError, ValueError, TypeError, RecursionError):
            # A malformed optional vector is stale. The original is still available by hash.
            continue
