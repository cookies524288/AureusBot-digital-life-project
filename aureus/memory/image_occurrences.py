"""Reference-only image identity in the caller's writer transaction (D524).

Adapted from A_Memorix 2.0.0 (AGPL-3.0), core/image/component_paths.py
and core/storage/metadata_image.py, build_chat_external_ref,
build_package_external_ref and upsert_image_occurrence. Separate typed
locations, source revisions and live permissions. See THIRD_PARTY.md.
"""

import json
import re
from dataclasses import KW_ONLY, asdict, dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from sqlite3 import Connection, Row
from typing import Literal

type ImageFamily = Literal["inbox", "maibot", "package"]
type PositionKind = Literal["attachment", "segment", "component", "import"]
type ImageOrigin = Literal["received", "sent", "forward", "imported"]
type ImageKind = Literal["image", "sticker"]
type OccurrenceState = Literal["pending", "active", "disabled", "invalid", "superseded"]

_DIGEST = re.compile("[a-f0-9]{64}")
_POSITION = re.compile(r"0|[1-9][0-9]*")
_CURRENT = "state IN ('pending','active','disabled')"


class ImageExcludedError(ValueError):
    """The operator permanently removed this particular source generation."""


class StaleOccurrenceError(ValueError):
    """A previously read occurrence changed before publication."""


def _encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class ImageLocation:
    """A position belongs to one conversation, source installation or migration."""

    family: ImageFamily
    owner_key: str
    row_id: str
    position_kind: PositionKind
    path: str

    def __post_init__(self) -> None:
        if not all(value.strip() for value in (self.owner_key, self.row_id, self.path)):
            raise ValueError("图片记录缺少所属来源或位置")
        if self.family == "inbox":
            if (
                self.position_kind not in ("attachment", "segment")
                or not _POSITION.fullmatch(self.row_id)
                or self.row_id == "0"
                or not _POSITION.fullmatch(self.path)
            ):
                raise ValueError("收件箱图片位置无效")
        elif self.family not in ("maibot", "package") or self.position_kind not in (
            "component",
            "import",
        ):
            raise ValueError("导入图片位置无效")

    @property
    def key(self) -> str:
        """Avoid collisions between a platform ID, an attachment and a sent segment."""
        return _encode((self.family, self.owner_key, self.row_id, self.position_kind, self.path))


@dataclass(frozen=True, slots=True)
class ImageWitness:
    """Owner-provided binding. A stored grant revision is never a current permission."""

    location: ImageLocation
    source_revision: str
    origin: ImageOrigin
    kind: ImageKind
    attachment_id: str
    visibility: str
    _: KW_ONLY
    message_id: str = ""
    speaker_id: str | None = None
    reported_speaker: str | None = None
    observed_at: datetime | None = None
    digest: str | None = None
    grant_revision: str = ""
    binding_revision: str = ""

    def __post_init__(self) -> None:
        if not self.attachment_id.strip() or not self.source_revision.strip():
            raise ValueError("图片记录缺少可验证的来源")
        if self.observed_at is not None and self.observed_at.utcoffset() is None:
            raise ValueError("图片发生时间缺少时区")
        if self.digest is not None and not _DIGEST.fullmatch(self.digest):
            raise ValueError("原图摘要无效")
        if self.location.family == "inbox":
            if self.location.position_kind == "segment":
                if self.origin != "sent" or self.digest is None:
                    raise ValueError("发送记录缺少已确认的原图")
            elif self.origin not in ("received", "forward"):
                raise ValueError("收件箱附件来源无效")
        elif self.origin != "imported":
            raise ValueError("导入记录不能作为现场消息")

    @property
    def generation_key(self) -> str:
        """Do not let a grant change, eviction or later digest evade an exclusion."""
        fields = (self.location.key, self.source_revision, self.binding_revision)
        return sha256(_encode(fields).encode()).hexdigest()

    def encode(self) -> str:
        """Serialize only source pointers for durable work and reviewed selections."""
        fields = asdict(self)
        fields["observed_at"] = self.observed_at.isoformat() if self.observed_at else None
        return _encode(fields)

    @classmethod
    def decode(cls, value: str) -> "ImageWitness":
        """Restore a typed source snapshot for fresh checks by the owner."""
        fields = json.loads(value)
        fields["location"] = ImageLocation(**fields["location"])
        if fields["observed_at"] is not None:
            fields["observed_at"] = datetime.fromisoformat(fields["observed_at"])
        return cls(**fields)


@dataclass(frozen=True, slots=True)
class OccurrenceRef:
    """A single checked generation, independent of the asset's availability."""

    id: int
    revision: int
    state: OccurrenceState
    witness: ImageWitness


def image_cutover(conn: Connection) -> int:
    """Return the exclusive lower bound for live acquisition from Inbox."""
    return conn.execute("SELECT sequence FROM memory_image_cutover WHERE singleton=1").fetchone()[0]


def grant_revision(conn: Connection, owner_key: str) -> int:
    """An unchanged conversation starts at zero and needs no grant row."""
    row = conn.execute(
        "SELECT revision FROM memory_image_grants WHERE owner_key=?", (owner_key,)
    ).fetchone()
    return row[0] if row else 0


def revoke_grant(conn: Connection, owner_key: str) -> None:
    """Invalidate prior witnesses within the owner's revocation transaction."""
    _require_writer(conn)
    conn.execute(
        """INSERT INTO memory_image_grants(owner_key,revision) VALUES(?,1)
           ON CONFLICT(owner_key) DO UPDATE SET revision=revision+1""",
        (owner_key,),
    )


def activate_policy(conn: Connection, policy: str) -> int:
    """Fence earlier work when the effective acquisition policy changes across restarts."""
    _require_writer(conn)
    conn.execute(
        """INSERT INTO memory_image_grants(owner_key,revision,policy) VALUES('global',0,?)
           ON CONFLICT(owner_key) DO UPDATE SET revision=revision+1,policy=excluded.policy
           WHERE policy<>excluded.policy""",
        (policy,),
    )
    return grant_revision(conn, "global")


def image_excluded(conn: Connection, witness: ImageWitness) -> bool:
    """Honor explicit removal before materializing any occurrence or work."""
    return (
        conn.execute(
            "SELECT 1 FROM memory_image_exclusions WHERE generation_key=?",
            (witness.generation_key,),
        ).fetchone()
        is not None
    )


def query_revision(conn: Connection, witness: ImageWitness) -> tuple[int, int] | None:
    """An input may precede acquisition. A disabled generation cannot seed a lookup."""
    row = conn.execute(
        """SELECT id,revision,state FROM memory_image_occurrences WHERE location_key=?
           AND source_revision=? AND binding_revision=?""",
        (witness.location.key, witness.source_revision, witness.binding_revision),
    ).fetchone()
    if row is None:
        return (0, 0)
    return (row[0], row[1]) if row[2] in ("pending", "active") else None


def same_query_revision(expected: tuple[int, int] | None, actual: tuple[int, int] | None) -> bool:
    """Allow first acquisition and digest resolution, never a disable/restore cycle."""
    if not actual or not expected:
        return False
    if expected == actual:
        return True
    # A new binding starts at 1 and can resolve its digest once (2).
    # Re-enabling even an immediately disabled binding takes at least two more writes.
    return actual[1] in (1, 2) and (
        expected == (0, 0) or (expected == (actual[0], 1) and actual[1] == 2)
    )


def occurrence_from_row(row: Row) -> OccurrenceRef:
    """Decode a complete occurrence from an indexed Memory query."""
    location = ImageLocation(
        row["family"], row["owner_key"], row["row_id"], row["position_kind"], row["path"]
    )
    observed = row["observed_at"]
    witness = ImageWitness(
        location,
        row["source_revision"],
        row["origin"],
        row["kind"],
        row["attachment_id"],
        row["visibility"],
        message_id=row["message_id"],
        speaker_id=row["speaker_id"],
        reported_speaker=row["reported_speaker"],
        observed_at=datetime.fromtimestamp(observed, UTC) if observed is not None else None,
        digest=row["digest"],
        grant_revision=row["grant_revision"],
        binding_revision=row["binding_revision"],
    )
    return OccurrenceRef(row["id"], row["revision"], row["state"], witness)


def _find(conn: Connection, predicate: str, *values: object) -> OccurrenceRef | None:
    cursor = conn.cursor()
    cursor.row_factory = Row
    row = cursor.execute(
        f"SELECT * FROM memory_image_occurrences WHERE {predicate}", values
    ).fetchone()
    return occurrence_from_row(row) if row else None


def get_occurrence(conn: Connection, identifier: int) -> OccurrenceRef | None:
    """Read a specific generation including inactive versions for review."""
    return _find(conn, "id=?", identifier)


def occurrence_at(conn: Connection, location: ImageLocation) -> OccurrenceRef | None:
    """Return the live binding, including an operator-disabled generation."""
    return _find(conn, f"location_key=? AND {_CURRENT}", location.key)


def _require_writer(conn: Connection) -> None:
    if not conn.in_transaction:
        raise RuntimeError("图片记忆必须在写入事务内更新")


def _retire(
    conn: Connection, ref: OccurrenceRef, state: Literal["invalid", "superseded"]
) -> OccurrenceRef:
    witness = ref.witness
    conn.execute(
        "UPDATE memory_image_occurrences SET state=?,revision=revision+1 WHERE id=?",
        (state, ref.id),
    )
    conn.execute(
        "DELETE FROM memory_image_fts WHERE rowid IN "
        "(SELECT id FROM memory_image_observations WHERE occurrence_id=?)",
        (ref.id,),
    )
    for table in ("memory_image_observations", "memory_image_links"):
        conn.execute(
            f"UPDATE {table} SET state='invalid',revision=revision+1 "
            "WHERE occurrence_id=? AND state IN ('active','disabled')",
            (ref.id,),
        )
    conn.execute(
        """UPDATE memory_image_work SET state='stale',reason='source_changed',
            lease_token=NULL,lease_until=NULL,revision=revision+1
            WHERE location_key=? AND source_revision=? AND binding_revision=?
              AND state IN ('pending','leased','deferred','failed')""",
        (witness.location.key, witness.source_revision, witness.binding_revision),
    )
    conn.execute(
        "DELETE FROM memory_image_pending_links WHERE location_key=? AND source_revision=?",
        (witness.location.key, witness.source_revision),
    )
    return replace(ref, state=state, revision=ref.revision + 1)


def invalidate_occurrence(conn: Connection, ref: OccurrenceRef) -> OccurrenceRef:
    """Retire this exact binding on verified withdrawal or replacement, never on eviction."""
    _require_writer(conn)
    if get_occurrence(conn, ref.id) != ref or ref.state in ("invalid", "superseded"):
        raise StaleOccurrenceError("图片记录已变化")
    return _retire(conn, ref, "invalid")


def resolve_asset(
    conn: Connection, ref: OccurrenceRef, expected_revision: int, digest: str
) -> OccurrenceRef:
    """Attach a verified digest once after the owner rechecks the same original."""
    _require_writer(conn)
    if not _DIGEST.fullmatch(digest):
        raise ValueError("原图摘要无效")
    if (
        expected_revision != ref.revision
        or ref.state not in ("pending", "active")
        or get_occurrence(conn, ref.id) != ref
        or image_excluded(conn, ref.witness)
    ):
        raise StaleOccurrenceError("图片记录已变化")
    if ref.witness.digest == digest:
        return ref
    if ref.witness.digest is not None:
        # A cache ID returning new bytes must not transfer its existing observations.
        return _retire(conn, ref, "invalid")
    conn.execute(
        "UPDATE memory_image_occurrences SET digest=?,state='active',revision=revision+1 "
        "WHERE id=?",
        (digest, ref.id),
    )
    return replace(
        ref, state="active", revision=ref.revision + 1, witness=replace(ref.witness, digest=digest)
    )


def _replay(conn: Connection, ref: OccurrenceRef, witness: ImageWitness) -> OccurrenceRef:
    if ref.state in ("invalid", "superseded"):
        return ref
    bound = ref.witness
    if replace(witness, grant_revision=bound.grant_revision, digest=bound.digest) != bound:
        return _retire(conn, ref, "invalid")
    if witness.digest and witness.digest != bound.digest:
        if ref.state != "disabled":
            return resolve_asset(conn, ref, ref.revision, witness.digest)
        if bound.digest:
            return _retire(conn, ref, "invalid")
    return ref


def record_occurrence(conn: Connection, witness: ImageWitness, now: datetime) -> OccurrenceRef:
    """Publish a new checked original, without reviving old versions on replay."""
    _require_writer(conn)
    if image_excluded(conn, witness):
        raise ImageExcludedError("该来源的图片记忆已永久移除")
    location = witness.location
    same = _find(
        conn,
        "location_key=? AND source_revision=? AND binding_revision=?",
        location.key,
        witness.source_revision,
        witness.binding_revision,
    )
    if same is not None:
        return _replay(conn, same, witness)
    if previous := occurrence_at(conn, location):
        _retire(conn, previous, "superseded")
    state = "active" if witness.digest else "pending"
    row = conn.execute(
        """INSERT INTO memory_image_occurrences(
            location_key,family,owner_key,row_id,position_kind,path,source_revision,
            binding_revision,origin,kind,attachment_id,visibility,message_id,speaker_id,
            reported_speaker,observed_at,digest,grant_revision,recorded_at,state)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
        (
            location.key,
            location.family,
            location.owner_key,
            location.row_id,
            location.position_kind,
            location.path,
            witness.source_revision,
            witness.binding_revision,
            witness.origin,
            witness.kind,
            witness.attachment_id,
            witness.visibility,
            witness.message_id,
            witness.speaker_id,
            witness.reported_speaker,
            witness.observed_at.timestamp() if witness.observed_at else None,
            witness.digest,
            witness.grant_revision,
            now.timestamp(),
            state,
        ),
    ).fetchone()
    return OccurrenceRef(row[0], 1, state, witness)
