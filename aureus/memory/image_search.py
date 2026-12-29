"""Off-loop image recall over a reader snapshot and already prepared representations.

Ported from A_Memorix 2.0.0, core/image/runtime.py, ImageMemoryRuntime.search,
_target_content, get and core/runtime/services/image_service.py (AGPL-3.0).
Keep the exact-first keyed merge and inclusive score gate. Replace catalogue
materialization and on-demand encoding with indexed reads of authorized
occurrences and the existing owners' ready vectors. See THIRD_PARTY.md.
"""

import json
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from math import isfinite
from sqlite3 import Connection, Row
from typing import TYPE_CHECKING, Literal

from aureus.memory.consolidation import reinforced_retention_weight
from aureus.memory.history import MemorySource
from aureus.memory.image_imports import imported_observation_current
from aureus.memory.image_links import ImageLink, occurrences_for_targets, targets_for_occurrences
from aureus.memory.image_observations import ObservationKind, current_catalogue_text
from aureus.memory.image_occurrences import (
    ImageLocation,
    ImageWitness,
    OccurrenceRef,
    get_occurrence,
    image_excluded,
    occurrence_from_row,
    query_revision,
    same_query_revision,
)
from aureus.memory.image_targets import ImageTarget, LinkAccess, query_targets
from aureus.memory.knowledge_vectors import vector_available
from aureus.memory.sparse import search_terms, topic_terms
from aureus.memory.token_index import bigrams, normalize_term

if TYPE_CHECKING:
    from aureus.memory.index import MemoryIndex
    from aureus.memory.index_store import MemoryHit

type Status = Literal[
    "ok",
    "empty",
    "disabled",
    "unavailable",
    "stale",
    "budget",
    "timeout",
    "waiting",
    "cancelled",
    "failed",
]
type Match = Literal["exact", "visual_similar", "text", "linked"]
type VisualStatus = Literal["ready", "stale", "unavailable", "cancelled"]
type Allows = Callable[[str, str], bool]


@dataclass(frozen=True, slots=True)
class VisualCandidates:
    """Distinct ready assets from the active compatible image space only."""

    status: VisualStatus
    scores: tuple[tuple[str, float], ...] = ()
    scanned: int = 0
    peak: int = 0
    revisions: tuple[str, ...] = ()


type Eligible = Callable[[str, float], bool]
type VisualSearch = Callable[
    [Connection, ImageWitness, int, float, Eligible, Callable[[], bool], Allows],
    VisualCandidates,
]


@dataclass(frozen=True, slots=True)
class ImageQuery:
    """Bound references and independent authored signals for one incoming turn."""

    mode: Literal["auto", "by_message", "by_text", "by_memory"] = "auto"
    pictures: tuple[ImageWitness, ...] = ()
    incoming: tuple[ImageWitness, ...] = ()
    preferred: ImageLocation | None = None
    text: str = ""
    keywords: tuple[str, ...] = ()
    target: ImageTarget | None = None
    include_similar: bool | None = None
    speaker_id: str | None = None
    origin: Literal["sent", "received"] | None = None
    direct: bool = False
    actor_id: str | None = None


@dataclass(frozen=True, slots=True)
class ImageSearchContext:
    """Owner-supplied reads on the caller's worker thread, without any encoding API."""

    connection: Connection
    access: LinkAccess
    allows: Allows
    caption_current: Callable[[Connection, ImageWitness, str], bool]
    available: Callable[[ImageWitness], bool]
    visual: VisualSearch | None = None
    cancelled: Callable[[], bool] = lambda: False
    recalled: tuple["MemoryHit", ...] = ()
    index: "MemoryIndex | None" = None
    vector: tuple[str, tuple[float, ...]] | None = None
    ready_digest: Callable[[Connection, ImageWitness], str | None] | None = None
    visual_current: Callable[[Connection, ImageWitness, str, str, Allows], bool] | None = None
    reuse: tuple["ImageHit", ...] = ()


@dataclass(frozen=True, slots=True)
class ImageSearchLimits:
    """Active read switches, per-turn quotas and inclusive visual thresholds."""

    enabled: bool = True
    automatic: bool = True
    tool: bool = True
    exact: bool = True
    similar: bool = True
    text: bool = True
    sticker_auto: bool = False
    queries: int = 3
    candidates: int = 8
    results: int = 3
    explicit: float = 0.72
    context: float = 0.80
    high: float = 0.90
    reinforcement: bool = True
    half_life: float = 30
    max_half_life: float = 180


@dataclass(frozen=True, slots=True)
class ImageObservation:
    """An interpretation or attributed report with its original level of certainty."""

    id: int
    revision: int
    kind: ObservationKind
    confirmation: str
    text: str
    observed_at: datetime | None
    owner_revision: str
    reporter: str | None = None
    support_key: str | None = None
    provenance: str = ""


@dataclass(frozen=True, slots=True)
class ImageEncounter:
    """One authorized historical position, even when several share a digest."""

    ref: OccurrenceRef
    observations: tuple[ImageObservation, ...]
    targets: tuple[ImageLink, ...]
    available: bool

    @property
    def recall_key(self) -> str:
        """Share a dispatch key with explicit queries without crediting repeated copies."""
        return MemorySource("aureus", "memory", "image_occurrences", (self.ref.id,)).encode()


@dataclass(frozen=True, slots=True)
class ImageHit:
    """Keep a supplementary verified query digest separate from the original binding."""

    match_kind: Match
    query: ImageWitness | None
    aliases: tuple[ImageLocation, ...]
    similarity: float | None
    digest: str | None
    encounters: tuple[ImageEncounter, ...]
    query_digest: str | None = None
    visual_revision: str = ""
    query_revision: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class ImageSearchResult:
    """Internal hits and aggregate diagnostics. Only counts may enter telemetry."""

    status: Status
    hits: tuple[ImageHit, ...] = ()
    truncated: bool = False
    visual_status: VisualStatus | None = None
    queries: int = 0
    exact_candidates: int = 0
    visual_candidates: int = 0
    targets: int = 0
    excluded: tuple[tuple[str, int], ...] = ()
    scanned: int = 0
    peak: int = 0
    elapsed_ms: int = 0
    reused: int = 0
    late: bool = False


_PLACEHOLDERS = """图片 照片 表情 表情包 图像 这张 那张 之前 以前 上次 发过 发的
第一张 第二张 看过 记得 还有 有什么 image photo sticker"""
_GENERIC = frozenset(_PLACEHOLDERS.split())


def _terms(query: ImageQuery) -> tuple[str, ...]:
    words = query.keywords or (topic_terms(query.text) if query.text.strip() else ())
    return tuple(
        normalize_term(w) for w in search_terms(words) if normalize_term(w) not in _GENERIC
    )


def _allowed(ctx: ImageSearchContext, witness: ImageWitness) -> bool:
    return (
        ctx.allows(witness.location.owner_key, witness.visibility)
        and not image_excluded(ctx.connection, witness)
        and ctx.access.current(ctx.connection, witness)
    )


def _observation(
    ctx: ImageSearchContext, witness: ImageWitness, row: Row, links: tuple[ImageLink, ...]
) -> ImageObservation | None:
    kind, version, text = row["kind"], row["owner_revision"], row["text"]
    reporter = support = None
    provenance = ""
    if witness.origin == "imported" and kind == "imported":
        if not text or not imported_observation_current(
            ctx.connection, witness, row["owner_ref"], text
        ):
            return None
        evidence = json.loads(row["evidence"])
        reporter = evidence.get("reporter") or None
        provenance = evidence.get("provenance") or "imported"
    elif kind == "model_description":
        if not ctx.caption_current(ctx.connection, witness, version):
            return None
    elif kind == "catalogue":
        text = current_catalogue_text(ctx.connection, witness, row["owner_ref"], version)
        if text is None:
            return None
    elif not text:
        link = next((link for link in links if link.observation_id == row["id"]), None)
        if not link:
            return None
        reporter, support = link.reporter, link.support_key
        # The link owner has just verified this exact fact and observation on this snapshot.
        text = (
            ctx.connection.execute(
                "SELECT text FROM memory_summary_facts WHERE id=?", (link.fact_id,)
            ).fetchone()[0]
            if link.fact_id
            else ""
        )
    time = row["observed_at"]
    return ImageObservation(
        row["id"],
        row["revision"],
        kind,
        row["confirmation"],
        text or "",
        datetime.fromtimestamp(time, UTC) if time is not None else None,
        version,
        reporter,
        support,
        provenance,
    )


def _observations(
    ctx: ImageSearchContext, ref: OccurrenceRef, links: tuple[ImageLink, ...], limit: int
) -> Iterator[ImageObservation]:
    cursor = ctx.connection.cursor()
    cursor.row_factory = Row
    for row in cursor.execute(
        """SELECT * FROM memory_image_observations
        WHERE occurrence_id=? AND state='active' AND superseded_by IS NULL
        ORDER BY observed_at DESC,id DESC""",
        (ref.id,),
    ):
        if ctx.cancelled():
            break
        if observation := _observation(ctx, ref.witness, row, links):
            yield observation
            limit -= 1
            if not limit:
                break


def current_hit(hit: ImageHit, context: ImageSearchContext) -> bool:
    """Check only retained sources before dispatch. No vector search or file access."""
    conn = context.connection
    if hit.match_kind == "visual_similar" and not (
        hit.query
        and hit.digest
        and hit.visual_revision
        and context.visual_current
        and context.visual_current(conn, hit.query, hit.digest, hit.visual_revision, context.allows)
    ):
        return False
    if hit.query:
        if not _allowed(context, hit.query) or not same_query_revision(
            hit.query_revision, query_revision(conn, hit.query)
        ):
            return False
        if not hit.query.digest and (
            not context.ready_digest or context.ready_digest(conn, hit.query) != hit.query_digest
        ):
            return False
    for entry in hit.encounters:
        ref = entry.ref
        if (
            context.cancelled()
            or get_occurrence(conn, ref.id) != ref
            or not _allowed(context, ref.witness)
        ):
            return False
        if entry.targets:
            links = targets_for_occurrences(conn, [ref.id], context.access, limit=100)
            if not set(entry.targets).issubset(links):
                return False
        cursor = conn.cursor()
        cursor.row_factory = Row
        for note in entry.observations:
            row = cursor.execute(
                """SELECT * FROM memory_image_observations
              WHERE id=? AND occurrence_id=? AND state='active' AND superseded_by IS NULL""",
                (note.id, ref.id),
            ).fetchone()
            if not row or _observation(context, ref.witness, row, entry.targets) != note:
                return False
    return bool(hit.encounters)


def _timestamp(witness: ImageWitness) -> float:
    return witness.observed_at.timestamp() if witness.observed_at else float("-inf")


def _order(item: ImageWitness) -> tuple[float, int, int]:
    location = item.location
    return (
        -_timestamp(item),
        -int(location.row_id) if location.family == "inbox" else 0,
        int(location.path) if location.path.isdecimal() else 0,
    )


def _message(witness: ImageWitness) -> tuple[str, str, str]:
    place = witness.location
    return place.family, place.owner_key, witness.message_id or place.row_id


def _ranked_note(note: ImageObservation) -> int:
    if note.kind in ("correction", "manual"):
        return 2
    return int(note.confirmation in ("confirmed", "reported"))


class _Search:
    """Own all transient state for one read. Never retain it across turns."""

    def __init__(
        self, query: ImageQuery, context: ImageSearchContext, limits: ImageSearchLimits
    ) -> None:
        self.query, self.ctx, self.limits = query, context, limits
        self.conn = context.connection
        self.k = limits.candidates
        self.reinforce = limits.reinforcement and vector_available(self.conn)
        self.current = {_message(item) for item in query.incoming}
        self.reserved = {item.digest for item in (*query.incoming, *query.pictures) if item.digest}
        self.omit = {
            (_message(item), item.location.position_kind, item.location.path)
            for item in query.pictures
        }
        if query.mode == "auto":
            self.current.update(_message(item) for item in query.pictures)
        self.reasons: Counter[str] = Counter()
        self.words = _terms(query) if limits.text and query.mode != "by_memory" else ()
        self.targets: dict[ImageTarget, float] = {}
        self.text_scores: dict[int, float] = {}
        self.visual_status: VisualStatus | None = None
        self.scanned = self.peak = self.queries = self.exact = self.similar = self.reused = 0
        self.truncated = False
        self.failure: Status = "empty"
        self.hits: dict[str, ImageHit] = {}
        self.query_revisions: dict[ImageLocation, tuple[int, int]] = {}
        self.access = replace(context.access, current=self._visible)
        self.match = " OR ".join(f'"{bigrams(word)}"' for word in self.words)

    def _visible(self, conn: Connection, witness: ImageWitness) -> bool:
        query = self.query
        position = (_message(witness), witness.location.position_kind, witness.location.path)
        if position in self.omit or _message(witness) in self.current:
            self.reasons["current_turn"] += 1
            return False
        if (query.origin and witness.origin != query.origin) or (
            query.speaker_id and witness.speaker_id != query.speaker_id
        ):
            self.reasons["sender"] += 1
            return False
        if not self.ctx.allows(witness.location.owner_key, witness.visibility):
            return False
        if self.ctx.cancelled() or not self.ctx.access.current(conn, witness):
            self.reasons["stale"] += 1
            return False
        return True

    def _in_scope(self, witness: ImageWitness) -> bool:
        constraints = self.access.constraints
        if not constraints:
            return True
        person = None
        if (
            witness.origin != "imported"
            and witness.speaker_id
            and self.access.person_for_claim
            and (constraints.person_keys is not None or constraints.window_person_keys is not None)
        ):
            owner = self.access.person_for_claim(
                self.conn, (witness.location.owner_key, witness.visibility), witness.speaker_id
            )
            if owner is not None:
                person = f"aureus:{owner}"
        return constraints.check_history(person, witness.observed_at)

    def _prior(self, digest: str) -> Iterator[OccurrenceRef]:
        cursor = self.conn.cursor()
        cursor.row_factory = Row
        count = 0
        for row in cursor.execute(
            """SELECT * FROM memory_image_occurrences WHERE digest=?
                AND state='active' ORDER BY observed_at DESC,id DESC""",
            (digest,),
        ):
            if self.ctx.cancelled():
                break
            ref = occurrence_from_row(row)
            item = ref.witness
            if (
                self._visible(self.conn, item)
                and self._in_scope(item)
                and not image_excluded(self.conn, item)
            ):
                yield ref
                count += 1
                if count == self.k:
                    break

    def _routine(self, item: ImageWitness) -> bool:
        return (
            item.kind == "sticker"
            and self.query.mode == "auto"
            and not (self.limits.sticker_auto or self.query.direct)
        )

    def _visual_refs(
        self, item: ImageWitness, digest: str, score: float
    ) -> Iterator[OccurrenceRef]:
        # Test each occurrence independently, including duplicates of a selected digest.
        medium = score < self.limits.high and (
            self.query.mode == "auto" or self.query.include_similar is None
        )
        for ref in self._prior(digest):
            routine = self._routine(item) or self._routine(ref.witness)
            speaker = (
                self.query.actor_id
                and self.query.actor_id == ref.witness.speaker_id
                and ref.witness.origin == "received"
            )
            if (not routine and (not medium or speaker or self._matched(ref))) or any(
                link.target.kind != "action"
                for link in targets_for_occurrences(self.conn, [ref.id], self.access, limit=self.k)
            ):
                yield ref

    def _matched(self, ref: OccurrenceRef) -> bool:
        """Revalidate indexed evidence before it can corroborate a visual match."""
        if not self.match:
            return False
        for kind, version, owner, digest in self.conn.execute(
            """SELECT v.kind,v.owner_revision,v.owner_ref,v.content_digest
            FROM memory_image_observations v
            CROSS JOIN memory_image_fts f ON f.rowid=v.id
            WHERE v.occurrence_id=? AND v.state='active' AND v.superseded_by IS NULL
              AND memory_image_fts MATCH ?""",
            (ref.id, self.match),
        ):
            if kind == "imported" and not imported_observation_current(
                self.conn, ref.witness, owner, digest=digest
            ):
                continue
            if kind != "model_description" or self.ctx.caption_current(
                self.conn, ref.witness, version
            ):
                return True
        return False

    def _related(self, note: ImageObservation) -> bool:
        return any(word in normalize_term(note.text) for word in self.words)

    def _expand(
        self,
        refs: tuple[OccurrenceRef, ...],
        links: tuple[ImageLink, ...] | None = None,
        *,
        picture: ImageWitness | None = None,
        visual: bool = False,
    ) -> tuple[ImageEncounter, ...]:
        if links is None:
            links = targets_for_occurrences(
                self.conn, [r.id for r in refs], self.access, limit=self.k
            )
        result = []
        for ref in refs:
            selected = tuple(link for link in links if link.occurrence_id == ref.id)
            if (self._routine(ref.witness) or (picture and self._routine(picture))) and not any(
                link.target.kind != "action" for link in selected
            ):
                continue
            notes = tuple(
                sorted(
                    _observations(self.ctx, ref, selected, self.k), key=_ranked_note, reverse=True
                )
            )
            if visual:
                # Links remain internal witnesses only. A visual association never
                # transfers a human assertion, reported attribution or a receipt.
                notes = tuple(
                    note
                    for note in notes
                    if not note.support_key
                    and (
                        not note.provenance
                        or (note.provenance == "model_description" and not note.reporter)
                    )
                    and self._related(note)
                )
            result.append(ImageEncounter(ref, notes, selected, False))
        return tuple(result)

    def _images(self) -> Iterator[tuple[ImageWitness, str, tuple[ImageLocation, ...]]]:
        selected: dict[str, ImageWitness] = {}
        aliases: dict[str, list[ImageLocation]] = {}
        for picture in sorted(
            self.query.pictures,
            key=lambda item: (item.location != self.query.preferred, _order(item)),
        ):
            if self.ctx.cancelled():
                return
            if not _allowed(self.ctx, picture) or not (
                revision := query_revision(self.conn, picture)
            ):
                self.failure = "stale"
                continue
            self.query_revisions[picture.location] = revision
            digest = picture.digest
            if not digest and self.ctx.ready_digest:
                digest = self.ctx.ready_digest(self.conn, picture)
            if not digest:
                self.failure = "unavailable"
                continue
            self.reserved.add(digest)
            if digest not in selected and len(selected) >= self.limits.queries:
                self.truncated = True
                continue
            selected.setdefault(digest, picture)
            aliases.setdefault(digest, []).append(picture.location)
        for digest, item in selected.items():
            yield item, digest, tuple(dict.fromkeys(aliases[digest]))

    def _similar(
        self, item: ImageWitness, digest: str, aliases: tuple[ImageLocation, ...], limit: int
    ) -> None:
        if (
            not self.limits.similar
            or self.query.include_similar is False
            or not limit
            or self.ctx.cancelled()
        ):
            return
        visual = self.ctx.visual
        if not visual:
            self.visual_status = "unavailable"
            return
        threshold = (
            self.limits.explicit
            if self.query.mode != "auto" and self.query.include_similar
            else self.limits.context
        )

        def eligible(key: str, score: float) -> bool:
            if (
                key == digest
                or key in self.reserved
                or not isfinite(score)
                or not threshold <= score <= 1
            ):
                return False
            prior = self.hits.get(key)
            if prior and (prior.match_kind != "visual_similar" or (prior.similarity or 0) >= score):
                return False
            if next(self._visual_refs(item, key, score), None):
                return True
            self.reasons["ineligible"] += 1
            return False

        candidates = visual(
            self.conn, item, limit, threshold, eligible, self.ctx.cancelled, self.ctx.allows
        )
        self.scanned += candidates.scanned
        self.peak = max(self.peak, candidates.peak)
        self.visual_status = candidates.status
        if candidates.status == "cancelled":
            self.failure = "timeout"
            return
        if candidates.status != "ready":
            self.failure = candidates.status
            return
        # Explicit text and reverse lookups start from a grounded encounter.
        version = query_revision(self.conn, item)
        if version is None:
            return
        for i, (key, score) in enumerate(candidates.scores[:limit]):
            if not eligible(key, score):
                continue
            encounters = self._expand(
                tuple(self._visual_refs(item, key, score)), picture=item, visual=True
            )
            if encounters:
                self.similar += 1
                self.hits[key] = ImageHit(
                    "visual_similar",
                    item,
                    aliases,
                    score,
                    key,
                    encounters,
                    digest,
                    candidates.revisions[i] if candidates.revisions else "",
                    version,
                )

    def images(self) -> None:
        pictures = tuple(self._images())
        self.queries = len(pictures)
        reused = set()
        for item, digest, aliases in pictures:
            prior_hits = [h for h in self.ctx.reuse if h.query == item and h.query_digest == digest]
            if prior_hits and all(
                (h.match_kind == "exact" or h.digest not in self.reserved)
                and all(self._visible(self.conn, e.ref.witness) for e in h.encounters)
                and current_hit(h, self.ctx)
                for h in prior_hits
            ):
                for hit in prior_hits:
                    assert hit.digest
                    self.hits[hit.digest] = replace(hit, aliases=aliases)
                    if hit.match_kind == "exact":
                        self.exact += 1
                    else:
                        self.similar += 1
                        self.visual_status = "ready"
                reused.add(digest)
                continue
            if self.limits.exact and (
                prior := self._expand(tuple(self._prior(digest)), picture=item)
            ):
                self.exact += 1
                version = self.query_revisions[item.location]
                self.hits[digest] = ImageHit(
                    "exact", item, aliases, 1.0, digest, prior, digest, query_revision=version
                )
        self.reused = len(reused)
        for item, digest, aliases in pictures:
            exact = digest in self.hits
            if digest not in reused and (not exact or self.query.mode != "auto"):
                self._similar(item, digest, aliases, self.k - int(exact))

    def _ground(self, entry: ImageEncounter, kind: Match) -> None:
        digest = entry.ref.witness.digest
        key = digest or f"pending:{entry.ref.id}"
        prior = self.hits.get(key)
        if not prior:
            self.hits[key] = ImageHit(kind, None, (), None, digest, (entry,))
        elif len(prior.encounters) < self.k and not any(
            e.ref.id == entry.ref.id for e in prior.encounters
        ):
            self.hits[key] = replace(prior, encounters=(*prior.encounters, entry))

    def text(self) -> None:
        if self.query.mode == "by_memory" and self.query.target:
            self.targets = {self.query.target: 1.0}
        elif self.words:
            self.targets = query_targets(self.ctx, self.words, self.k)
        else:
            return
        self.queries = 1
        links = occurrences_for_targets(self.conn, tuple(self.targets), self.access, limit=self.k)
        for identifier in dict.fromkeys(link.occurrence_id for link in links):
            ref = get_occurrence(self.conn, identifier)
            if ref:
                for entry in self._expand((ref,), links):
                    self._ground(entry, "linked")
        if self.query.mode != "by_memory" and self.match:
            self._lexical()
        if self.hits and self.query.include_similar and self.query.mode != "auto":
            item = min(self.hits.values(), key=self._rank)
            if item.digest:
                self._similar(
                    item.encounters[0].ref.witness, item.digest, (), self.k - len(self.hits)
                )

    def _lexical(self) -> None:
        # Contentless FTS returns IDs only. Do not expose a posting unless the
        # current observation and its exact owner can still substantiate it.
        rows = self.conn.execute(
            """SELECT v.id,v.occurrence_id,bm25(memory_image_fts) AS score
            FROM memory_image_fts CROSS JOIN memory_image_observations v
              ON v.id=memory_image_fts.rowid
            WHERE memory_image_fts MATCH ? AND v.state='active' AND v.superseded_by IS NULL
            ORDER BY score,v.id DESC""",
            (self.match,),
        )
        for identifier, occurrence, score in rows:
            if self.ctx.cancelled():
                return
            if len(self.hits) >= self.k:
                self.truncated = True
                return
            ref = get_occurrence(self.conn, occurrence)
            if (
                not ref
                or ref.state != "active"
                or ref.id in self.text_scores
                or (
                    ref.witness.digest in self.hits
                    and len(self.hits[ref.witness.digest].encounters) >= self.k
                )
                or not self._visible(self.conn, ref.witness)
                or not self._in_scope(ref.witness)
                or image_excluded(self.conn, ref.witness)
            ):
                continue
            for entry in self._expand((ref,)):
                if any(
                    note.id == identifier and self._related(note) for note in entry.observations
                ):
                    self.text_scores[occurrence] = -score
                    self._ground(entry, "text")

    def _retention(self, entry: ImageEncounter) -> float:
        timestamp = _timestamp(entry.ref.witness)
        if not self.limits.reinforcement:
            return 1
        count = 0
        sources = {("history", entry.recall_key)}
        for fact in {link.fact_id for link in entry.targets if link.fact_id}:
            sources.add(
                ("fact", MemorySource("aureus", "memory", "summary_facts", (fact,)).encode())
            )
        for kind, key in sources if self.reinforce else ():
            row = self.conn.execute(
                "SELECT reinforce_count,last_reinforced_at FROM memory_reinforcement "
                "WHERE item_kind=? AND item_key=?",
                (kind, key),
            ).fetchone()
            if row and row[0] > 0:
                count = max(count, row[0])
                timestamp = max(timestamp, row[1])
        return reinforced_retention_weight(
            self.access.now.timestamp(),
            timestamp,
            self.limits.half_life,
            self.limits.max_half_life,
            count,
        )

    def _rank(self, hit: ImageHit) -> tuple[float, ...]:
        tier = (
            0
            if hit.match_kind in ("exact", "linked")
            else 1
            if hit.match_kind == "text" or (hit.similarity or 0) >= self.limits.high
            else 2
        )

        def rank(entry: ImageEncounter) -> tuple[float, ...]:
            correction = max((_ranked_note(note) for note in entry.observations), default=0)
            score = max((self.targets.get(link.target, 0) for link in entry.targets), default=0)
            score += self.text_scores.get(entry.ref.id, 0)
            witness = entry.ref.witness
            return (
                tier,
                self.query.preferred is not None and self.query.preferred not in hit.aliases,
                -correction,
                -score,
                -(hit.similarity or 0),
                -self._retention(entry),
                -_timestamp(witness),
                witness.origin == "forward",
                -entry.ref.id,
            )

        return min(rank(entry) for entry in hit.encounters)

    def result(self) -> ImageSearchResult:
        ordered = sorted(self.hits.values(), key=self._rank)
        selected = []
        for hit in ordered[: self.limits.results]:
            if self.ctx.cancelled():
                return ImageSearchResult("timeout")
            entries = tuple(
                replace(entry, available=self.ctx.available(entry.ref.witness))
                for entry in hit.encounters
            )
            selected.append(replace(hit, encounters=entries))
        targets = {
            link.target for hit in selected for entry in hit.encounters for link in entry.targets
        }
        return ImageSearchResult(
            "ok" if selected else self.failure,
            tuple(selected),
            self.truncated or len(ordered) > len(selected),
            self.visual_status,
            self.queries,
            self.exact,
            self.similar,
            len(targets),
            tuple(sorted(self.reasons.items())),
            self.scanned,
            self.peak,
            reused=self.reused,
        )


def search_images(
    query: ImageQuery, context: ImageSearchContext, limits: ImageSearchLimits
) -> ImageSearchResult:
    """Resolve eligible history on the caller's worker thread, without scheduling any work."""
    if not limits.enabled or not (limits.automatic if query.mode == "auto" else limits.tool):
        return ImageSearchResult("disabled")
    if min(limits.results, limits.queries, limits.candidates) <= 0:
        return ImageSearchResult("budget")
    if context.cancelled():
        return ImageSearchResult("timeout")
    images = query.mode == "by_message" or (query.mode == "auto" and bool(query.pictures))
    if images and not limits.exact and (not limits.similar or query.include_similar is False):
        return ImageSearchResult("disabled")
    if not images and not limits.text:
        return ImageSearchResult("disabled")
    search = _Search(query, context, limits)
    if images:
        search.images()
    else:
        search.text()
    if context.cancelled() or search.failure == "timeout":
        return ImageSearchResult("timeout")
    return search.result()
