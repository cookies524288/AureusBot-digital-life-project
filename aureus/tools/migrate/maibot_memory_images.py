"""Adapt A_Memorix 2.0.0 core/image/runtime.py import_records (AGPL-3.0).

Keep the original four-table locators while the existing migration owns
archive verification and missing-target diagnostics. See THIRD_PARTY.md.
"""

import json
from collections import Counter
from dataclasses import replace
from datetime import tzinfo

from aureus.memory.history import HistoricalMemory, MemorySource
from aureus.memory.image_imports import ImageImport, ImportedEdge, ImportedNote, ImportedOccurrence

from .maibot_memory_rows import StagedRow, staged_text, staged_time


class StagedImages:
    """Collect only image rows from the same immutable staged snapshot."""

    def __init__(self, instance: str, zone: tzinfo) -> None:
        self.images = ImageImport("maibot", instance)
        self.zone = zone
        self.assets: dict[str, tuple[MemorySource, str | None]] = {}
        self.predecessors: dict[str, str] = {}

    def finish(self, counts: Counter[str]) -> None:
        """Normalize either direction of an upstream replacement without resurrecting old text."""
        for prior, nxt in self.predecessors.items():
            note = self.images.notes.get(prior)
            if not note or note.occurrence != self.images.notes[nxt].occurrence:
                counts["unresolved_replacement"] += 1
            elif not note.replaced_by:
                self.images.notes[prior] = replace(note, replaced_by=nxt)
        # Broken legacy history is still browsable in the archive. Never publish a
        # cyclic replacement or infer that an unresolved old note is current.
        checked: set[str] = set()
        invalid: set[str] = set()
        notes = self.images.notes
        for identifier in notes:
            path: dict[str, int] = {}
            key = identifier
            while key and key not in checked:
                if key in path:
                    invalid.update(list(path)[path[key] :])
                    break
                if key not in notes or notes[key].occurrence != notes[identifier].occurrence:
                    counts["unresolved_replacement"] += 1
                    break
                path[key] = len(path)
                key = notes[key].replaced_by
            checked.update(path)
        if invalid:
            counts["invalid_image_replacement"] += len(invalid)
            for key in invalid:
                del notes[key]

    def collect(self, row: StagedRow, record: HistoricalMemory, counts: Counter[str]) -> None:
        """Preserve opaque source keys. Legacy partial records remain in the archive."""
        source, raw = row.source, row.values
        if source.role != "memory" or source.table not in (
            "image_assets",
            "image_occurrences",
            "image_memory_links",
            "image_observations",
        ):
            return

        def value(name: str) -> str:
            return staged_text(raw, name)

        identifier = str(source.key[0])
        if record.status not in ("active", "missing", "superseded"):
            return
        if (
            not identifier.strip()
            or not identifier.isprintable()
            or len(source.encode()) > 2048
            or type(source.key[0]) not in (str, int)
        ):
            counts["invalid_image_key"] += 1
            return
        if source.table == "image_assets":
            digest = next(
                (
                    item.reference.removeprefix("attachments/")
                    for item in record.evidence
                    if item.kind == "attachment_archived"
                ),
                None,
            )
            self.assets[identifier] = (source, digest)
            return
        clock_field = "occurred_at" if source.table == "image_occurrences" else "created_at"
        instant = staged_time(raw.get(clock_field), self.zone)[0]
        if value(clock_field) and instant is None:
            counts["invalid_image_time"] += 1
        if source.table == "image_occurrences":
            asset = self.assets.get(value("asset_id"))
            path = value("component_path")
            if (
                not asset
                or len(path) > 512
                or (path and (not path.isprintable() or not path.strip()))
            ):
                counts["unresolved_image_position"] += 1
                return
            visibility = (
                "public"
                if value("scope_type") == "global" and not value("chat_id")
                else "user_only"
            )
            self.images.occurrences[identifier] = ImportedOccurrence(
                source,
                *asset,
                path,
                instant,
                value("sender_id") or None,
                visibility,
                value("kind") == "sticker",
            )
            return
        occurrence = value("occurrence_id")
        evidence = {}
        if raw_evidence := value("evidence_json"):
            try:
                parsed = json.loads(raw_evidence)
            except (ValueError, RecursionError):
                parsed = None
            if not isinstance(parsed, dict):
                counts["invalid_image_evidence"] += 1
            else:
                evidence = parsed
        reporter = evidence.get("reporter") or evidence.get("sender_id")
        author = reporter if isinstance(reporter, str) else ""
        if source.table == "image_observations":
            if (
                not record.text.strip()
                or len(value("confirm_status")) > 64
                or not value("confirm_status").isprintable()
                or "\x00" in record.text
            ):
                counts["invalid_image_observation"] += 1
                return
            self.images.notes[identifier] = ImportedNote(
                source,
                occurrence,
                record.text,
                value("source_kind"),
                value("confirm_status"),
                instant,
                value("superseded_by"),
                author,
                evidence,
            )
            if older := value("supersedes_id"):
                self.predecessors[older] = identifier
            return
        target = next(
            (
                item.source
                for item in record.evidence
                if item.kind == value("target_type") and item.source and item.status is None
            ),
            None,
        )
        relation = value("link_kind")
        if (
            target
            and len(target.encode()) <= 4096
            and len(relation) <= 128
            and relation.isprintable()
        ):
            self.images.edges.append(
                ImportedEdge(
                    source,
                    occurrence,
                    target,
                    relation,
                    instant,
                    author,
                    value("observation_id"),
                    bool(evidence),
                )
            )
        else:
            counts["unresolved_image_target"] += 1
