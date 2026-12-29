"""从明确选中的迁入资产归档生成 v2 图片成员。"""

import hashlib
import json
import re
from pathlib import Path
from sqlite3 import Connection
from typing import Any

from aureus.memory.bundle_closure import BundleClosure
from aureus.memory.bundle_images import CONTENT_HASH, IMAGE_LIMIT_BYTES, inspect_image
from aureus.memory.history import HistoricalMemory, MemorySource
from aureus.memory.image_imports import imported_current, imported_observation_current
from aureus.memory.image_occurrences import OccurrenceRef, get_occurrence


def _local_asset(record: HistoricalMemory, archive: Path | None) -> tuple[str, bytes] | None:
    if archive is None:
        return None
    for link in record.evidence:
        digest = link.reference.removeprefix("attachments/")
        if (
            link.kind != "attachment_archived"
            or link.reference == digest
            or not CONTENT_HASH.fullmatch(digest)
        ):
            continue
        root = (archive / "attachments").resolve()
        target = (root / digest).resolve()
        if root.parent != archive.resolve() or target.parent != root:
            return None
        try:
            with target.open("rb") as reader:
                data = reader.read(IMAGE_LIMIT_BYTES + 1)
        except OSError:
            return None
        if len(data) <= IMAGE_LIMIT_BYTES and hashlib.sha256(data).hexdigest() == digest:
            return digest, data
    return None


def _reference(record: HistoricalMemory, table: str) -> MemorySource | None:
    candidates = {
        link.source
        for link in record.evidence
        if link.source
        and link.source.table == table
        and (link.source.instance, link.source.role) == (record.source.instance, record.source.role)
    }
    return next(iter(candidates)) if len(candidates) == 1 else None


def _id(source: MemorySource) -> str:
    return hashlib.sha256(source.encode().encode()).hexdigest()


def export_images(
    conn: Connection,
    records: dict[str, HistoricalMemory],
    closure: BundleClosure,
    archive: Path | None,
    *,
    is_full: bool,
) -> tuple[dict[str, Any] | None, dict[str, bytes]]:
    """只带有获准原件的图片，不把聊天定位写进包。"""
    images: dict[str, Any] = {
        "assets": [],
        "occurrences": [],
        "observations": [],
        "links": [],
        "fingerprint": {},
    }
    members: dict[str, bytes] = {}
    assets: dict[str, dict[str, Any]] = {}
    occurrences: dict[str, OccurrenceRef | None] = {}
    for record in records.values():
        if record.source.table != "image_occurrences":
            continue
        source = _reference(record, "image_assets")
        asset = records.get(source.encode()) if source else None
        found = _local_asset(asset, archive) if asset else None
        if not found:
            closure.skip("图片出现没有获准且可校验的原件")
            continue
        digest, data = found
        origin = conn.execute(
            "SELECT origin FROM memory_bundle_origins WHERE instance=?", (record.source.instance,)
        ).fetchone()
        bound = conn.execute(
            """SELECT id FROM memory_image_occurrences WHERE family='maibot'
            AND owner_key=? AND row_id=? AND state='active' AND digest=?""",
            ("maibot:" + record.source.instance, str(record.source.key[0]), digest),
        ).fetchone()
        ref = get_occurrence(conn, bound[0]) if bound else None
        if (ref and not imported_current(conn, ref.witness)) or (not ref and origin and origin[0]):
            closure.skip("图片出现已移除、停用或无法核验迁入归属")
            continue
        if digest not in assets:
            try:
                mime, extensions, width, height = inspect_image(data)
            except ValueError:
                closure.skip("图片原件格式不支持")
                continue
            member = f"images/assets/{digest}.{min(extensions, key=lambda item: (len(item), item))}"
            assets[digest] = {
                "asset_id": digest,
                "content_hash": digest,
                "member": member,
                "mime_type": mime,
                "byte_size": len(data),
                "width": width,
                "height": height,
            }
            members[member] = data
        occurrence = _id(record.source)
        occurrences[occurrence] = ref
        metadata: dict[str, Any] = {}
        component = ""
        if ref:
            witness = ref.witness
            path = witness.location.path
            if re.fullmatch(r"[0-9]+(?:[./:][0-9]+)*", path):
                component = path
            elif path != "import":
                closure.skip("不支持的图片组件定位可能包含私人信息，未导出该定位")
            metadata["scope_type"] = "global" if witness.visibility == "public" else "private"
            metadata["kind"] = witness.kind
            if witness.observed_at:
                metadata["occurred_at"] = witness.observed_at.timestamp()
            if witness.reported_speaker or any(link.kind == "message" for link in record.evidence):
                closure.skip("图片聊天定位与私人发送者标识不导出")
            if conn.execute(
                """SELECT 1 FROM memory_image_observations WHERE occurrence_id=?
                AND kind!='imported' AND state='active'""",
                (ref.id,),
            ).fetchone():
                closure.skip("本机新增或更正的图片记录不属于所选迁入快照")
        images["occurrences"].append(
            {
                "occurrence_id": occurrence,
                "asset_id": digest,
                "source_kind": "bundle",
                "component_path": component,
                "status": "active",
                **metadata,
            }
        )
    _add_image_links(conn, images, closure, records, occurrences, is_full)
    images["assets"] = [assets[key] for key in sorted(assets)]
    return (images, members) if assets else (None, {})


def _add_image_links(
    conn: Connection,
    images: dict[str, Any],
    closure: BundleClosure,
    records: dict[str, HistoricalMemory],
    occurrences: dict[str, OccurrenceRef | None],
    is_full: bool,
) -> None:
    table_names = {"paragraphs": "paragraph", "entities": "entity", "relations": "relation"}
    if is_full:
        table_names["episodes"] = "episode"
        table_names["fact_claims"] = "fact"
    for record in records.values():
        if record.source.table not in ("image_observations", "image_memory_links"):
            continue
        source = _reference(record, "image_occurrences")
        if source is None or (occurrence := _id(source)) not in occurrences:
            closure.skip("图片观察或链接不在获准图片闭包")
            continue
        ref = occurrences[occurrence]
        if record.source.table == "image_observations":
            metadata: dict[str, Any] = {"confirm_status": "unconfirmed", "source_kind": "imported"}
            if ref:
                note = conn.execute(
                    """SELECT confirmation,observed_at,evidence FROM memory_image_observations
                     WHERE occurrence_id=? AND kind='imported' AND owner_ref=? AND state='active'
                     AND superseded_by IS NULL AND text=?""",
                    (ref.id, record.source.encode(), record.text.strip()),
                ).fetchone()
                if not note or not imported_observation_current(
                    conn, ref.witness, record.source.encode(), record.text.strip()
                ):
                    closure.skip("图片说明已更正、停用或不再有效")
                    continue
                evidence = json.loads(note[2])
                metadata["confirm_status"] = note[0]
                provenance = evidence.get("provenance") or "imported"
                if provenance not in (
                    "model_description",
                    "user_statement",
                    "correction",
                    "manual",
                    "imported",
                    "imported_knowledge",
                    "catalogue",
                ):
                    closure.skip("不支持的图片说明来源类型仅保留为导入记录")
                    provenance = "imported"
                metadata["source_kind"] = provenance
                if note[1] is not None:
                    metadata["created_at"] = note[1]
                if evidence.get("source") or evidence.get("reporter"):
                    closure.skip("图片说明的私人署名与外部证据元数据不导出")
            else:
                closure.skip("缺少图片说明的确认和来源元数据，按未确认的导入记录导出")
            if record.status == "active" and record.text:
                images["observations"].append(
                    {
                        "observation_id": _id(record.source),
                        "occurrence_id": occurrence,
                        "text": record.text,
                        **metadata,
                        "evidence_json": "{}",
                    }
                )
            continue
        candidates = [
            link.source
            for link in record.evidence
            if link.source
            and link.source.table in table_names
            and link.source.instance == source.instance
        ]
        if len(candidates) != 1 or candidates[0].encode() not in closure.keys:
            closure.skip("图片链接目标不在所选语义闭包")
            continue
        target = candidates[0]
        fields: dict[str, Any] = {"link_kind": "related"}
        if ref:
            link = conn.execute(
                """SELECT l.relation,v.owner_ref,v.text,v.evidence FROM memory_image_links l
               JOIN memory_image_observations v ON v.id=l.observation_id WHERE l.occurrence_id=?
               AND l.support_key=? AND l.target_id=? AND l.state='active' AND v.state='active'
               AND v.superseded_by IS NULL""",
                (ref.id, record.source.encode(), target.encode()),
            ).fetchone()
            if not link:
                closure.skip("图片关联已撤销、停用或证据失效")
                continue
            if link[2]:
                if link[1] not in records:
                    closure.skip("图片关联所需说明不在可导出闭包")
                    continue
                fields["observation_id"] = _id(records[link[1]].source)
            fields["link_kind"] = link[0]
            evidence = json.loads(link[3])
            details = evidence.get("links", {}).get(record.source.encode(), evidence)
            if details.get("observed") is not None:
                fields["created_at"] = details["observed"]
            if details.get("reporter") or details.get("has_metadata"):
                closure.skip("图片关联的私人报告者标识与外部证据元数据不导出")
        images["links"].append(
            {
                "link_id": _id(record.source),
                "occurrence_id": occurrence,
                "target_type": table_names[target.table],
                "target_id": closure.keys[target.encode()],
                **fields,
                "status": "active",
                "evidence_json": "{}",
            }
        )
