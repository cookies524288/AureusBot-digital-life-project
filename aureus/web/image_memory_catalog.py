"""Authorization-first projection and revision checks for the image console."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from sqlite3 import Connection, Row
from typing import TYPE_CHECKING, Literal, cast

from aureus.memory.image_links import ImageLink
from aureus.memory.image_maintenance import (
    ChangeConfirmation,
    ChangeReceipt,
    ImageMaintenance,
    ImageReview,
    ImageSelection,
    Impact,
)
from aureus.memory.image_observations import current_catalogue_text
from aureus.memory.image_occurrences import (
    ImageWitness,
    OccurrenceRef,
    StaleOccurrenceError,
    get_occurrence,
    occurrence_from_row,
)
from aureus.memory.image_targets import LinkAccess
from aureus.web import image_memory_contracts as c
from aureus.web.memory_history_api import ConversationChoice, conversation_label

if TYPE_CHECKING:
    from aureus.web.image_memory_access import ImageSession


def _source(w: ImageWitness) -> c.Source:
    return cast(c.Source, w.location.family if w.origin == "imported" else w.origin)


def _append_revision(previous: str, review: ImageReview) -> str:
    # Fixed-width review digests already bind each id, its owner and child versions.
    return sha256((previous + review.revision).encode()).hexdigest()


def _revision(items: Iterator[ImageReview]) -> str:
    digest = ""
    for review in items:
        digest = _append_revision(digest, review)
    return digest


def _date(timestamp: float | None) -> datetime | None:
    return datetime.fromtimestamp(timestamp, UTC) if timestamp is not None else None


@dataclass(frozen=True, slots=True)
class _Presentation:
    review: ImageReview
    conversation: ConversationChoice
    sender: ConversationChoice | None
    notes: tuple[Row, ...]
    text: str

    @property
    def ref(self) -> OccurrenceRef:
        return self.review.ref


class ImageCatalog:
    """Use one snapshot for all ownership decisions, counts, and exact selections."""

    def __init__(self, user: "ImageSession", conn: Connection) -> None:
        user.check_session()
        self.user = user
        self.conn = conn
        self.source = user.source
        self.history = user.history
        self.worker = user.history.worker
        self.index = user.history.media.index
        summary = self.worker.summary
        permissions = LinkAccess(
            user.allows,
            summary.check_evidence if summary else lambda *_: False,
            lambda db, w: self.source.current(w, "management", connection=db),
            user.history.clock.now(),
        )
        self.owner = ImageMaintenance(
            conn,
            permissions,
            user.authority,
            caption_current=self.source.caption_current,
            file_owner=self.source.file_owner,
        )
        self._available: dict[int, bool] = {}

    def visible(self, ref: OccurrenceRef) -> bool:
        """Verify the exact owner, independently of display grouping."""
        return self.owner.visible(ref)

    def _ref(self, handle: str) -> tuple[bool, OccurrenceRef, str]:
        kind, key, target = self.user.resolve("item", handle).split(":", 2)
        ref = get_occurrence(self.conn, int(key))
        if not ref or not self.visible(ref):
            raise KeyError(handle)
        return kind == "asset", ref, target

    def _occurrence(self, handle: str) -> OccurrenceRef:
        grouped, ref, target = self._ref(handle)
        if grouped or target:
            raise ValueError("请选择图片出现记录")
        return ref

    def _handle(self, ref: OccurrenceRef, grouped: bool = False) -> str:
        return self.user.issue("item", f"{'asset' if grouped else 'occurrence'}:{ref.id}:")

    def _group(self, ref: OccurrenceRef) -> Iterator[ImageReview]:
        if not ref.witness.digest:
            yield self.owner.review(ref.id)
            return
        for item in self._refs(ref.witness.digest):
            yield self.owner.review(item.id)

    def _refs(self, digest: str | None = None) -> Iterator[OccurrenceRef]:
        cursor = self.conn.cursor()
        cursor.row_factory = Row
        where = "AND digest=?" if digest else ""
        rows = cursor.execute(
            "SELECT * FROM memory_image_occurrences WHERE state IN ('pending','active','disabled') "
            f"{where} ORDER BY observed_at DESC,id DESC",
            (digest,) if digest else (),
        )
        for row in rows:
            ref = occurrence_from_row(row)
            if self.visible(ref):
                yield ref

    def _available_original(self, ref: OccurrenceRef) -> bool:
        if ref.id not in self._available:
            self._available[ref.id] = (
                ref.state == "active"
                and self.source.original(ref.witness, management=True) is not None
            )
        return self._available[ref.id]

    def _thumbnail(self, ref: OccurrenceRef) -> str | None:
        if self._available_original(ref):
            return self.user.issue("thumbnail", f"{ref.id}:{ref.revision}")
        return None

    def _index_status(self, ref: OccurrenceRef) -> Literal["ready", "disabled", "missing", "stale"]:
        if ref.state == "disabled" or not self.index or not self.index.enabled:
            return "disabled"
        if not ref.witness.digest:
            return "missing"
        result = self.index.vector_space.visual_candidates(
            self.conn,
            ref.witness,
            0,
            0,
            lambda *_: True,
            lambda: False,
            lambda owner, visibility: self.user.allows((owner, visibility)),
        )
        if result.status == "ready":
            return "ready"
        return "stale" if result.status == "stale" else "missing"

    def _labels(self, w: ImageWitness) -> tuple[ConversationChoice, ConversationChoice | None]:
        scope = w.location.owner_key, w.visibility
        if w.origin == "imported":
            key = self.user.issue("owner", scope[0])
            label = "已安装包" if w.location.family == "package" else "迁移来源"
            return ConversationChoice(key=key, label=f"{label} · {key[:6]}"), None
        key = self.user.access.controls.choice_key(scope, self.user.token)
        message_id = int(w.location.row_id)
        row = self.history.store.get_messages_by_ids((message_id,), connection=self.conn).get(
            message_id
        )
        if not row:
            raise StaleOccurrenceError("图片来源已变化")
        names = (
            {scope[0]: row.conversation_name}
            if row.conversation_name != row.conversation.recipient_id
            else {}
        )
        conversation = ConversationChoice(
            key=key, label=f"{conversation_label(scope, names)} · {key[:6]}"
        )
        if not w.speaker_id:
            return conversation, None
        sender = self.user.issue("sender", json.dumps((scope, w.speaker_id)))
        name = row.sender_name if row.sender_name and row.sender_name != w.speaker_id else "发言人"
        if w.origin == "sent":
            name = "自己"
        return conversation, ConversationChoice(key=sender, label=f"{name} · {sender[:6]}")

    def _target_text(self, review: ImageReview, link: ImageLink) -> str:
        # Review already checked the exact scoped support and current target revision.
        if link.target.kind == "action":
            return "已确认发送图片"
        if review.ref.witness.origin == "imported":
            row = self.conn.execute(
                "SELECT content FROM memory_history WHERE source_key=?", (link.target.identifier,)
            ).fetchone()
        elif link.target.kind in ("summary", "episode"):
            row = self.conn.execute(
                "SELECT summary FROM memory_summary_deltas WHERE id=?", (link.target.identifier,)
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT text FROM memory_summary_facts WHERE id=?", (link.fact_id,)
            ).fetchone()
        if not row:
            raise StaleOccurrenceError("关联依据已变化")
        return row[0]

    def _text(self, review: ImageReview, row: Row) -> str:
        if row["text"]:
            return row["text"]
        if row["kind"] == "catalogue":
            return (
                current_catalogue_text(
                    self.conn, review.ref.witness, row["owner_ref"], row["owner_revision"]
                )
                or ""
            )
        link = next((link for link in review.targets if link.observation_id == row["id"]), None)
        return self._target_text(review, link) if link else ""

    def _present(self, review: ImageReview) -> _Presentation:
        notes = tuple(
            row
            for row in reversed(review.observations)
            if row["state"] in ("active", "disabled", "superseded")
            and self.owner.current_note(review, row)
        )
        conversation, sender = self._labels(review.ref.witness)
        text = next((self._text(review, row) for row in notes if row["state"] == "active"), "")
        return _Presentation(
            review, conversation, sender, notes, text if review.ref.state != "disabled" else ""
        )

    def _item(self, first: _Presentation, asset: bool) -> c.ImageMemoryItem:
        ref = first.ref
        w = ref.witness
        return {
            "handle": self._handle(ref, asset),
            "type": "asset" if asset else "occurrence",
            "revision": "" if asset else first.review.revision,
            "kind": w.kind,
            "source": _source(w),
            "state": cast(c.ImageMemoryState, ref.state),
            "conversation": first.conversation["label"],
            "sender": first.sender["label"] if first.sender else None,
            "text": first.text[:256],
            "last_seen": w.observed_at,
            "available": False,
            "thumbnail": None,
            "index_status": self._index_status(ref),
            "occurrences": 0,
            "observations": 0,
            "links": 0,
        }

    def _include(self, card: c.ImageMemoryItem, entry: _Presentation) -> None:
        card["occurrences"] += 1
        card["observations"] += len(entry.notes)
        card["links"] += len(entry.review.targets)
        if not card["available"]:
            card["thumbnail"] = self._thumbnail(entry.ref)
            card["available"] = bool(card["thumbnail"])
        if card["type"] == "asset":
            card["revision"] = _append_revision(card["revision"], entry.review)

    def items(self, query: c.ImageMemoryFilters) -> c.ImageMemoryPage:
        """Filter before deduplication. Never combine unknown originals."""
        period = self.user.access.controls.request(
            "all", None, None, query.from_date, query.before_date
        )
        conversations = {}
        senders = {}
        observations = occurrences = links = 0
        assets: set[str | int] = set()
        page: dict[str | int, c.ImageMemoryItem] = {}
        revision = sha256()
        end = query.offset + query.limit
        grouped = query.view == "assets"
        for ref in self._refs():
            w = ref.witness
            if (
                (query.source and query.source != _source(w))
                or (query.kind and query.kind != w.kind)
                or (query.state and query.state != ref.state)
                or (period.since and (not w.observed_at or w.observed_at < period.since))
                or (period.before and (not w.observed_at or w.observed_at >= period.before))
            ):
                continue
            item = self._present(self.owner.review(ref.id))
            conversations[item.conversation["key"]] = item.conversation
            if item.sender:
                senders[item.sender["key"]] = item.sender
            if (
                (query.conversation and query.conversation != item.conversation["key"])
                or (query.sender and (not item.sender or query.sender != item.sender["key"]))
                or (
                    query.availability
                    and (query.availability == "available") != self._available_original(ref)
                )
            ):
                continue
            if query.q:
                texts = [item.conversation["label"], item.sender["label"] if item.sender else ""]
                if ref.state != "disabled":
                    texts.extend(
                        self._text(item.review, r) for r in item.notes if r["state"] == "active"
                    )
                if not any(query.q.casefold() in text.casefold() for text in texts):
                    continue
            key = w.digest or ref.id
            if query.offset <= (len(assets) if grouped else occurrences) < end and (
                not grouped or key not in assets
            ):
                page[key if grouped else ref.id] = self._item(item, grouped)
            selected = page.get(key if grouped else ref.id)
            if selected:
                self._include(selected, item)
            revision.update(item.review.revision.encode())
            assets.add(key)
            observations += len(item.notes)
            occurrences += 1
            links += len(item.review.targets)
        total = len(assets) if grouped else occurrences
        return {
            "items": list(page.values()),
            "total": total,
            "next_offset": end if end < total else None,
            "revision": revision.hexdigest(),
            "counts": {
                "assets": len(assets),
                "occurrences": occurrences,
                "observations": observations,
                "links": links,
            },
            "conversations": list(conversations.values()),
            "senders": list(senders.values()),
            "write_enabled": self.worker.enabled,
            "recall_enabled": self.worker.config.image_recall_enabled,
        }

    def _row(self, item: _Presentation) -> c.ImageMemoryDetailRow:
        ref = item.ref
        w = ref.witness
        key = self._handle(ref)
        return {
            "handle": key,
            "occurrence": key,
            "occurrence_state": cast(c.ImageMemoryState, ref.state),
            "revision": item.review.revision,
            "state": ref.state,
            "source": _source(w),
            "kind": w.kind,
            "text": item.text,
            "conversation": item.conversation["label"],
            "sender": item.sender["label"] if item.sender else None,
            "observed_at": w.observed_at,
            "confirmation": None,
            "target": None,
            "superseded_by": None,
            "score": None,
            "thumbnail": None,
        }

    def _rows(
        self, item: _Presentation, section: c.Section, window: slice, target: str
    ) -> list[c.ImageMemoryDetailRow]:
        row = self._row(item)
        if section == "occurrences":
            row["thumbnail"] = self._thumbnail(item.ref)
            return [row]
        if section == "observations":
            return [
                {
                    **row,
                    "handle": self.user.issue("observation", note["id"]),
                    "state": note["state"],
                    "kind": note["kind"],
                    "text": self._text(item.review, note),
                    "observed_at": _date(note["observed_at"]),
                    "confirmation": note["confirmation"],
                    "superseded_by": self.user.issue("observation", note["superseded_by"])
                    if note["superseded_by"]
                    else None,
                }
                for note in item.notes[window]
            ]
        states = {r["id"]: r["state"] for r in item.review.links}
        targets = item.review.targets
        if target:
            targets = tuple(link for link in targets if self._target_key(link) == target)
            if not targets:
                raise KeyError(target)
        return [
            {
                **row,
                "handle": self.user.issue("link", link.id),
                "state": states[link.id],
                "kind": link.target.kind,
                "target": self.user.issue("item", f"target:{item.ref.id}:{self._target_key(link)}"),
                "text": self._target_text(item.review, link),
                "observed_at": link.observed_at,
            }
            for link in targets[window]
        ]

    @staticmethod
    def _target_key(link: ImageLink) -> str:
        return (
            f"{link.id}:{link.revision}:{link.occurrence_revision}:"
            f"{link.observation_revision}:{link.target_revision}"
        )

    def _similar(
        self, seed: OccurrenceRef | None, window: slice
    ) -> tuple[list[c.ImageMemoryDetailRow], int]:
        if not seed or not self.index or not self.index.enabled:
            return [], 0
        by_digest = {}
        for ref in self._refs():
            if ref.state == "active" and ref.witness.digest:
                by_digest.setdefault(ref.witness.digest, ref)
        result = self.index.vector_space.visual_candidates(
            self.conn,
            seed.witness,
            len(by_digest),
            self.worker.config.image_similarity_explicit,
            lambda digest, _: digest in by_digest,
            lambda: False,
            lambda owner, visibility: self.user.allows((owner, visibility)),
        )
        rows = []
        for digest, score in result.scores[window]:
            ref = by_digest[digest]
            row = self._row(self._present(self.owner.review(ref.id)))
            row["score"] = score
            row["thumbnail"] = self._thumbnail(ref)
            rows.append(row)
        return rows, len(result.scores)

    def detail(self, handle: str, query: c.ImageMemorySection) -> c.ImageMemoryDetail:
        """Expand only currently visible members of the selected asset."""
        grouped, ref, target = self._ref(handle)
        if target and query.section != "links":
            raise KeyError(handle)
        reviews = self._group(ref) if grouped else iter((self.owner.review(ref.id),))
        item = None
        rows = []
        seed = None
        total = 0
        end = query.offset + query.limit
        for review in reviews:
            entry = self._present(review)
            if item is None:
                item = self._item(entry, grouped)
            self._include(item, entry)
            if query.section == "similar":
                if seed is None and entry.ref.state == "active":
                    seed = entry.ref
                continue
            size = {
                "occurrences": 1,
                "observations": len(entry.notes),
                "links": 1 if target else len(review.targets),
            }[query.section]
            if target or (size and total < end and total + size > query.offset):
                window = slice(max(0, query.offset - total), end - total)
                rows.extend(self._rows(entry, query.section, window, target))
            total += size
        if not item:
            raise KeyError(handle)
        if query.section == "similar":
            rows, total = self._similar(seed, slice(query.offset, end))
        return {
            "item": item,
            "revision": item["revision"],
            "section": query.section,
            "items": rows,
            "total": total,
            "next_offset": end if end < total else None,
        }

    def edit(self, body: c.ImageMemoryEdit) -> c.ImageMemoryEdited:
        """Manual corrections cannot cross occurrences."""
        ref = self._occurrence(body.occurrence)
        old = int(self.user.resolve("observation", body.observation)) if body.observation else None
        note = self.owner.edit_observation(
            ref.id, body.text, body.expected_revision, correction=old
        )
        return {
            "handle": self.user.issue("observation", note),
            "status": "active",
            "revision": self.owner.revision(ref.id),
        }

    def _selection(self, body: c.ImageMemoryChange) -> ImageSelection:
        if body.target in ("asset_selection", "occurrence"):
            ids = tuple(self._occurrence(handle).id for handle in body.handles)
        else:
            ids = tuple(int(self.user.resolve(body.target, handle)) for handle in body.handles)
        return ImageSelection(body.target, ids)

    def preview(self, body: c.ImageMemoryChange) -> Impact:
        """Review only the specified subset, bound to the selected detail's revision."""
        selection = self._selection(body)
        impact = self.owner.preview_change(selection, body.action)
        expected = impact.revision
        if selection.target == "asset_selection":
            expected = _revision(self._group(self._occurrence(body.handles[0])))
        if body.expected_revision != expected:
            raise StaleOccurrenceError("图片选择已变化")
        return impact

    def apply(self, body: c.ImageMemoryApply) -> ChangeReceipt:
        """The owner recalculates counts and compares the purpose and role at commit."""
        return self.owner.apply_change(
            self._selection(body),
            body.action,
            body.expected_revision,
            ChangeConfirmation(body.reference, body.counts.reviewed(), body.destructive),
        )
