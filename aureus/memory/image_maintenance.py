"""Review and change only selected image-memory owners in the caller's transaction (D528).

Adapted from A_Memorix 2.0.0 core/image/runtime.py add_observation, unlink
and core/storage/metadata_image.py invalidate_image_memory_link and
restore_image_memory_links (AGPL-3.0). Bind decisions to the reviewed generation,
retain explicit unlinks and leave original assets with their owners. See THIRD_PARTY.md.
"""

import json
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from hashlib import sha256
from sqlite3 import Connection, Row
from typing import Literal

from aureus.memory.history import MemorySource
from aureus.memory.image_imports import imported_observation_current
from aureus.memory.image_links import ImageLink, review_links
from aureus.memory.image_observations import (
    add_observation,
    current_catalogue_text,
    drop_observation_tokens,
    refresh_observation,
    supersede_observation,
)
from aureus.memory.image_occurrences import (
    ImageWitness,
    OccurrenceRef,
    StaleOccurrenceError,
    get_occurrence,
    grant_revision,
    image_excluded,
    occurrence_from_row,
)
from aureus.memory.image_targets import LinkAccess

type ChangeAction = Literal["disable", "restore", "unlink", "remove"]
type ChangeTarget = Literal["occurrence", "asset_selection", "observation", "link"]


@dataclass(frozen=True, slots=True)
class ImageSelection:
    """Resolved row IDs, never a client-supplied digest."""

    target: ChangeTarget
    ids: tuple[int, ...]

    def __post_init__(self) -> None:
        if (
            self.target not in ("occurrence", "asset_selection", "observation", "link")
            or not 1 <= len(self.ids) <= 100
            or len(set(self.ids)) != len(self.ids)
            or any(type(i) is not int or i <= 0 for i in self.ids)
            or (self.target == "occurrence" and len(self.ids) != 1)
        ):
            raise ValueError("请选择有效且不重复的图片记录")


@dataclass(frozen=True, slots=True)
class ChangeCounts:
    """Selected dependencies and independently retained owners visible to this operator."""

    occurrences: int = 0
    observations: int = 0
    links: int = 0
    work: int = 0
    pending_links: int = 0
    history: int = 0
    reinforcement: int = 0
    vectors: int = 0
    exclusions: int = 0
    surviving_occurrences: int = 0
    surviving_owners: int = 0
    shared_files: int = 0
    independent_targets: int = 0


@dataclass(frozen=True, slots=True)
class ChangeDetails:
    """Only public categories. Never disclose owner IDs or filenames."""

    dependencies: tuple[str, ...]
    target_kinds: tuple[str, ...]
    owner_kinds: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Impact:
    """Read-only, version-bound description of one requested action."""

    reference: str
    revision: str
    counts: ChangeCounts
    details: ChangeDetails


@dataclass(frozen=True, slots=True)
class ChangeConfirmation:
    """Echo reviewed counts and require a separate positive destructive intent."""

    reference: str
    counts: ChangeCounts
    destructive: bool = False


@dataclass(frozen=True, slots=True)
class ChangeReceipt:
    """The authorized impact and revision after applying the change."""

    revision: str
    counts: ChangeCounts
    details: ChangeDetails


def _digest(*parts: object) -> str:
    return sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def _rows(conn: Connection, sql: str, *args: object) -> tuple[Row, ...]:
    cursor = conn.cursor()
    cursor.row_factory = Row
    return tuple(cursor.execute(sql, args))


def _writer(conn: Connection) -> None:
    if not conn.in_transaction:
        raise RuntimeError("图片管理必须在写入事务内执行")


def _binding(ref: OccurrenceRef) -> tuple[str, str, str]:
    w = ref.witness
    return w.location.key, w.source_revision, w.binding_revision


_WORK = "location_key=? AND source_revision=? AND binding_revision=?"
_PENDING = "location_key=? AND source_revision=?"
_HISTORY = """location_key=? AND json_extract(witness,'$.source_revision')=?
              AND json_extract(witness,'$.binding_revision')=?"""
_COPIES = {
    "memory_reinforcement": ("history", "*"),
    "memory_knowledge_vectors": ("image", "embedding_space,fingerprint,updated_at"),
}


def _copy_key(ref: OccurrenceRef) -> str:
    return MemorySource("aureus", "memory", "image_occurrences", (ref.id,)).encode()


def _copy_tables(conn: Connection) -> set[str]:
    # Standalone Memory databases can omit the separate vector subsystem.
    return {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name IN (?,?)", tuple(_COPIES)
        )
    }


def purge_occurrence(conn: Connection, ref: OccurrenceRef) -> None:
    """Release one generation, also used on uninstall without an operator exclusion."""
    _writer(conn)
    if get_occurrence(conn, ref.id) != ref:
        raise StaleOccurrenceError("图片记录已变化")
    binding = _binding(ref)
    affected = conn.execute(
        f"DELETE FROM memory_image_history_positions WHERE {_HISTORY} RETURNING job_key", binding
    ).fetchall()
    # Keep the billed receipt. An empty reviewed scope can never authorize more work.
    conn.executemany(
        """UPDATE memory_image_history_jobs SET state='completed',revision=revision+1
           WHERE job_key=? AND state IN ('running','paused') AND NOT EXISTS(
               SELECT 1 FROM memory_image_history_positions WHERE job_key=?
               AND state IN ('pending','leased'))""",
        ((key, key) for (key,) in affected),
    )
    conn.execute(f"DELETE FROM memory_image_work WHERE {_WORK}", binding)
    conn.execute(f"DELETE FROM memory_image_pending_links WHERE {_PENDING}", binding[:2])
    for table in _copy_tables(conn):
        conn.execute(
            f"DELETE FROM {table} WHERE item_kind=? AND item_key=?",
            (_COPIES[table][0], _copy_key(ref)),
        )
    conn.execute(
        "DELETE FROM memory_image_fts WHERE rowid IN "
        "(SELECT id FROM memory_image_observations WHERE occurrence_id=?)",
        (ref.id,),
    )
    # Standalone and shared writers can differ in PRAGMA foreign_keys. Remove
    # the owned edges before their full supersession chain on both connections.
    conn.execute("DELETE FROM memory_image_links WHERE occurrence_id=?", (ref.id,))
    conn.execute("DELETE FROM memory_image_observations WHERE occurrence_id=?", (ref.id,))
    conn.execute("DELETE FROM memory_image_occurrences WHERE id=?", (ref.id,))


@dataclass(frozen=True, slots=True)
class ImageReview:
    """One authorized owner and its versioned dependencies for review."""

    ref: OccurrenceRef
    revision: str
    observations: tuple[Row, ...]
    links: tuple[Row, ...]
    targets: tuple[ImageLink, ...]
    work: tuple[Row, ...]
    pending: int
    history: int
    reinforcement: int
    vectors: int


def _work_ids(review: ImageReview, observation_ids: set[int] | None) -> tuple[int, ...]:
    generations = {
        row["owner_revision"]
        for row in review.observations
        if row["kind"] == "model_description" and observation_ids and row["id"] in observation_ids
    }
    return tuple(
        row["id"]
        for row in review.work
        if row["state"] not in ("done", "stale")
        and (
            observation_ids is None
            or (row["stage"] in ("compensate", "caption") and row["generation"] in generations)
        )
    )


def _cancel(conn: Connection, ids: tuple[int, ...]) -> None:
    if ids:
        conn.execute(
            """UPDATE memory_image_work SET state='stale',reason='operator_changed',
               lease_token=NULL,lease_until=NULL,revision=revision+1
               WHERE id IN (SELECT value FROM json_each(?))""",
            (json.dumps(ids),),
        )


class ImageMaintenance:
    """Use fresh operator authority and owner checks on each reader or writer snapshot."""

    def __init__(
        self,
        conn: Connection,
        access: LinkAccess,
        authority: str,
        *,
        caption_current: Callable[[Connection, ImageWitness, str], bool],
        file_owner: Callable[[Connection, ImageWitness], tuple[str, str] | None] = lambda *_: None,
    ) -> None:
        if not authority.strip():
            raise ValueError("缺少图片管理权限版本")
        self.conn = conn
        self.access = access
        self.authority = authority
        self.caption_current = caption_current
        self.file_owner = file_owner

    def visible(self, ref: OccurrenceRef) -> bool:
        """Check this exact source and its current management permission."""
        witness = ref.witness
        return (
            self.access.allows((witness.location.owner_key, witness.visibility))
            and self.access.current(self.conn, witness)
            and not image_excluded(self.conn, witness)
        )

    def review(self, identifier: int) -> ImageReview:
        """Resolve the same owner revision for review, editing and confirmation."""
        conn = self.conn
        ref = get_occurrence(conn, identifier)
        if not ref or not self.visible(ref):
            raise LookupError("未找到图片记录")
        observations = _rows(
            conn,
            "SELECT * FROM memory_image_observations WHERE occurrence_id=? ORDER BY id",
            ref.id,
        )
        links = _rows(
            conn, "SELECT * FROM memory_image_links WHERE occurrence_id=? ORDER BY id", ref.id
        )
        targets = review_links(conn, ref, self.access)
        binding = _binding(ref)
        work = _rows(
            conn,
            "SELECT id,stage,generation,state,revision FROM memory_image_work "
            f"WHERE {_WORK} ORDER BY id",
            *binding,
        )
        pending = _rows(
            conn,
            f"SELECT * FROM memory_image_pending_links WHERE {_PENDING} ORDER BY rowid",
            *binding[:2],
        )
        history = _rows(
            conn,
            f"SELECT * FROM memory_image_history_positions WHERE {_HISTORY} "
            "ORDER BY job_key,position",
            *binding,
        )
        copies = {}
        for table in _copy_tables(conn):
            kind, fields = _COPIES[table]
            copies[kind] = _rows(
                conn,
                f"SELECT {fields} FROM {table} WHERE item_kind=? AND item_key=? ORDER BY 1",
                kind,
                _copy_key(ref),
            )
        reinforcement, vectors = copies.get("history", ()), copies.get("image", ())
        revision = _digest(
            self.authority,
            ref.id,
            ref.revision,
            ref.witness.generation_key,
            grant_revision(conn, "global"),
            grant_revision(conn, ref.witness.location.owner_key),
            [(link.id, link.target_revision) for link in targets],
            [
                [tuple(row) for row in rows]
                for rows in (observations, links, work, pending, history, reinforcement, vectors)
            ],
        )
        return ImageReview(
            ref,
            revision,
            observations,
            links,
            targets,
            work,
            len(pending),
            len(history),
            len(reinforcement),
            len(vectors),
        )

    def revision(self, occurrence_id: int) -> str:
        """Bind edits to the entire selected encounter, including newly arrived children."""
        return self.review(occurrence_id).revision

    def current_note(self, review: ImageReview, row: Row) -> bool:
        """Do not display or restore stale cross-owner projections."""
        w = review.ref.witness
        if row["kind"] == "imported" and row["text"]:
            return imported_observation_current(self.conn, w, row["owner_ref"], row["text"])
        if row["kind"] == "model_description":
            return self.caption_current(self.conn, w, row["owner_revision"])
        if row["kind"] == "catalogue":
            return (
                current_catalogue_text(self.conn, w, row["owner_ref"], row["owner_revision"])
                is not None
            )
        return bool(row["text"] or any(link.observation_id == row["id"] for link in review.targets))

    def edit_observation(
        self,
        occurrence_id: int,
        text: str,
        expected_revision: str,
        *,
        correction: int | None = None,
    ) -> int:
        """Write a manual assertion or append a correction to one selected version."""
        _writer(self.conn)
        text = text.strip()
        if not 1 <= len(text) <= 2000:
            raise ValueError("图片观察需填写 1 至 2000 个字")
        review = self.review(occurrence_id)
        if review.revision != expected_revision or review.ref.state not in ("active", "pending"):
            raise StaleOccurrenceError("图片记录已变化，请刷新")
        if correction is not None:
            row = next((r for r in review.observations if r["id"] == correction), None)
            if not row:
                raise LookupError("未找到图片观察")
            if (
                row["state"] != "active"
                or row["superseded_by"]
                or not self.current_note(review, row)
            ):
                raise StaleOccurrenceError("图片观察已变化")
        result = add_observation(
            self.conn,
            review.ref,
            "manual" if correction is None else "correction",
            "confirmed",
            review.ref.witness.generation_key,
            review.revision,
            self.access.now,
            text=text,
            observed_at=self.access.now,
        )
        if result is None:
            raise StaleOccurrenceError("图片观察已变化")
        if correction is not None:
            _cancel(self.conn, _work_ids(review, {correction}))
            supersede_observation(self.conn, correction, result)
        return result

    def _selected(self, selection: ImageSelection, action: ChangeAction) -> tuple[ImageReview, ...]:
        target, ids = selection.target, selection.ids
        if not (
            action in ("disable", "restore")
            or (action == "unlink" and target == "link")
            or (action == "remove" and target in ("occurrence", "asset_selection"))
        ):
            raise ValueError("操作与图片记录类型不匹配")
        if target in ("observation", "link"):
            table = "memory_image_observations" if target == "observation" else "memory_image_links"
            owners = self.conn.execute(
                f"SELECT occurrence_id FROM {table} WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            ).fetchall()
            if len(owners) != len(ids):
                raise LookupError("未找到图片记录")
            ids = tuple(sorted({r[0] for r in owners}))
        reviews = tuple(self.review(i) for i in sorted(ids))
        if target == "asset_selection" or len(reviews) > 1:
            digests = {r.ref.witness.digest for r in reviews}
            if len(digests) != 1 or None in digests:
                raise ValueError("批量选择仅支持已确认的同一原图")
        for review in reviews:
            self._validate(review, selection, action)
        return reviews

    def _validate(
        self, review: ImageReview, selection: ImageSelection, action: ChangeAction
    ) -> None:
        if action == "remove":
            return
        ref = review.ref
        child = selection.target in ("link", "observation")
        if child or action == "disable":
            if ref.state not in ("pending", "active"):
                raise StaleOccurrenceError("图片记录未启用")
        elif ref.state != "disabled":
            raise StaleOccurrenceError("图片记录已变化")
        if not child:
            return
        expected = "disabled" if action == "restore" else "active"
        observations = {row["id"]: row for row in review.observations}
        if selection.target == "observation":
            for identifier in set(selection.ids) & observations.keys():
                row = observations[identifier]
                if (
                    row["state"] != expected
                    or row["superseded_by"]
                    or not self.current_note(review, row)
                ):
                    raise StaleOccurrenceError("图片观察已变化")
        else:
            valid = {link.id for link in review.targets}
            for row in review.links:
                if row["id"] not in selection.ids:
                    continue
                if (
                    row["state"] != expected
                    or row["id"] not in valid
                    or observations[row["observation_id"]]["state"] != "active"
                ):
                    raise StaleOccurrenceError("图片关联已变化")

    def _siblings(self, selected: tuple[ImageReview, ...]) -> tuple[OccurrenceRef, ...]:
        digest = selected[0].ref.witness.digest
        if not digest:
            return ()
        ids = {review.ref.id for review in selected}
        cursor = self.conn.cursor()
        cursor.row_factory = Row
        rows = cursor.execute(
            """SELECT * FROM memory_image_occurrences WHERE digest=?
               AND state IN ('active','disabled') ORDER BY id""",
            (digest,),
        )
        return tuple(
            ref
            for row in rows
            if row["id"] not in ids and self.visible(ref := occurrence_from_row(row))
        )

    def _impact(
        self, selected: tuple[ImageReview, ...], selection: ImageSelection, action: ChangeAction
    ) -> Impact:
        remove = action == "remove"
        whole = selection.target in ("occurrence", "asset_selection")
        notes = set(selection.ids) if selection.target == "observation" else set()
        links = set(selection.ids) if selection.target == "link" else set()
        observations = sum(len(r.observations) for r in selected) if whole else len(notes)
        edges = [
            row
            for r in selected
            for row in r.links
            if whole or row["observation_id"] in notes or row["id"] in links
        ]
        edge_ids = {row["id"] for row in edges}
        targets = {link.target for r in selected for link in r.targets if link.id in edge_ids}
        siblings = self._siblings(selected)
        witnesses = [ref.witness for ref in (*siblings, *(r.ref for r in selected))]
        owners = {(w.location.family, w.location.owner_key) for w in witnesses}
        files = Counter(key for w in witnesses if (key := self.file_owner(self.conn, w)))
        counts = ChangeCounts(
            occurrences=len(selected) if whole else 0,
            observations=observations,
            links=len(edges),
            work=sum(
                len(r.work) if remove else len(_work_ids(r, None if whole else notes))
                for r in selected
            ),
            pending_links=sum(r.pending for r in selected) if remove else 0,
            history=sum(r.history for r in selected) if remove else 0,
            reinforcement=sum(r.reinforcement for r in selected) if remove else 0,
            vectors=sum(r.vectors for r in selected) if remove else 0,
            exclusions=len(selected) if remove else 0,
            surviving_occurrences=len(siblings) + (0 if remove else len(selected)),
            surviving_owners=len(owners),
            shared_files=sum(n > 1 for n in files.values()),
            independent_targets=len(targets),
        )
        details = ChangeDetails(
            tuple(
                key
                for key, value in asdict(counts).items()
                if value
                and key
                in (
                    "occurrences",
                    "observations",
                    "links",
                    "work",
                    "pending_links",
                    "history",
                    "reinforcement",
                    "vectors",
                    "exclusions",
                )
            ),
            tuple(sorted({t.kind for t in targets})),
            tuple(sorted({kind for kind, _ in owners} | {kind for kind, _ in files})),
        )
        revision = self._revision(selected)
        reference = _digest(
            "image_memory",
            action,
            selection.target,
            sorted(selection.ids),
            revision,
            asdict(counts),
            asdict(details),
            [(r.id, r.revision) for r in siblings],
            sorted(files.items()),
        )
        return Impact(reference, revision, counts, details)

    @staticmethod
    def _revision(reviews: tuple[ImageReview, ...]) -> str:
        return reviews[0].revision if len(reviews) == 1 else _digest([r.revision for r in reviews])

    def preview_change(self, selection: ImageSelection, action: ChangeAction) -> Impact:
        """Preview exactly the server-resolved set, never expand by digest on apply."""
        return self._impact(self._selected(selection, action), selection, action)

    def apply_change(
        self,
        selection: ImageSelection,
        action: ChangeAction,
        expected_revision: str,
        confirmation: ChangeConfirmation,
    ) -> ChangeReceipt:
        """Recheck the entire preview before the first write. The caller owns rollback."""
        _writer(self.conn)
        selected = self._selected(selection, action)
        impact = self._impact(selected, selection, action)
        if (
            impact.revision != expected_revision
            or impact.reference != confirmation.reference
            or impact.counts != confirmation.counts
            or confirmation.destructive is not (action == "remove")
        ):
            raise StaleOccurrenceError("图片操作或影响范围已变化，请重新预览并确认")
        for review in selected:
            self._apply(review, selection, action)
        revision = (
            _digest("removed", impact.reference)
            if action == "remove"
            else self._revision(tuple(self.review(r.ref.id) for r in selected))
        )
        return ChangeReceipt(revision, impact.counts, impact.details)

    def _apply(self, review: ImageReview, selection: ImageSelection, action: ChangeAction) -> None:
        conn, ref = self.conn, review.ref
        if action == "remove":
            conn.execute(
                "INSERT INTO memory_image_exclusions VALUES(?)", (ref.witness.generation_key,)
            )
            purge_occurrence(conn, ref)
            return
        state = {"disable": "disabled", "restore": "active", "unlink": "unlinked"}[action]
        if selection.target in ("occurrence", "asset_selection"):
            _cancel(conn, _work_ids(review, None))
            if state == "active" and not ref.witness.digest:
                state = "pending"
            conn.execute(
                "UPDATE memory_image_occurrences SET state=?,revision=revision+1 WHERE id=?",
                (state, ref.id),
            )
            # Parent state gates children. Independent disables and unlinks survive restoration.
            for row in review.observations:
                if state == "active" and self.current_note(review, row):
                    refresh_observation(conn, row["id"])
                else:
                    drop_observation_tokens(conn, row["id"])
        elif selection.target == "observation":
            _cancel(conn, _work_ids(review, set(selection.ids)))
            for row in review.observations:
                if row["id"] in selection.ids:
                    conn.execute(
                        "UPDATE memory_image_observations SET state=?,revision=revision+1 "
                        "WHERE id=?",
                        (state, row["id"]),
                    )
                    refresh_observation(conn, row["id"])
        else:
            conn.execute(
                """UPDATE memory_image_links SET state=?,revision=revision+1
                WHERE occurrence_id=? AND id IN (SELECT value FROM json_each(?))""",
                (state, ref.id, json.dumps(selection.ids)),
            )
