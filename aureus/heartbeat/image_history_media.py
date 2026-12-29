"""Local-original-only historical embedding and recognition (D521, D522, D528)."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from hashlib import sha256
from math import hypot, isfinite
from sqlite3 import Connection

from aureus.common.config import VisionConfig
from aureus.common.image_signatures import image_mime
from aureus.memory.image_occurrences import ImageWitness
from aureus.memory.image_work import Claim, Outcome
from aureus.organs import CallPurpose, OrganCallError, OrganRequest, OrganResponse
from aureus.organs.embedding_organ import ImageEmbeddingRoute
from aureus.safety import CallRejectedError

from .deferred_image import OrganCall, describe_ordinary_image
from .image_memory_source import ImageMemorySource
from .inbox_captions import CaptionMatch, save_attachment_note
from .inbox_images import InboxImageIndex
from .inbox_notes import InboxImageNote
from .inbox_queries import ConversationKey, InboxMessage
from .perception import VisibilityScope

type Vector = tuple[tuple[float, ...], ImageEmbeddingRoute]
type Debit = Callable[[Claim], Awaitable[Outcome | None]]


@dataclass(frozen=True, slots=True)
class Recognition:
    """A checked B1 caption or B2 match, never an independently asserted fact."""

    note: InboxImageNote
    match: CaptionMatch | None = None


@dataclass(frozen=True, slots=True)
class HistoryMedia:
    """Bind effective producers and the ordinary gateway without constructing new organs."""

    source: ImageMemorySource
    vision: VisionConfig
    index: InboxImageIndex | None = None
    call: OrganCall | None = None
    routes: Callable[[str], bool] = lambda _: False
    generation: Callable[[], str] = lambda: ""
    interpretation: Callable[[], str] = lambda: ""

    def version(self, tier: int) -> str:
        """Bind the effective preprocessing settings and route generation."""
        routes = self.index.vector_space.routes() if self.index and tier >= 2 else ()
        return sha256(
            str(
                (
                    routes,
                    self.generation() if tier >= 2 else "",
                    self.interpretation() if tier >= 3 else "",
                    self.vision.image_max_side if tier >= 2 else None,
                    self.vision.image_compression_threshold_mb if tier >= 2 else None,
                    self.vision.background_descriptions if tier >= 3 else None,
                )
            ).encode()
        ).hexdigest()

    def reusable(self, conn: Connection, witness: ImageWitness) -> Vector | None:
        """Read an eligible compatible vector without inference."""
        if not self.index:
            return None
        return self.index.vector_space.reusable(
            conn,
            witness,
            lambda scope, _: self.source.allows(ConversationKey.from_scope_key(scope)),
        )

    def exact(self, witness: ImageWitness) -> CaptionMatch | None:
        """Apply ordinary caption sharing restrictions before borrowing a description."""
        if not self.index or not witness.digest or witness.origin != "received":
            return None
        request = (
            ConversationKey.from_scope_key(witness.location.owner_key),
            VisibilityScope(witness.visibility),
            witness.digest,
        )
        return self.index.exact_captions_for(
            [request], exclude_message_id=int(witness.location.row_id)
        ).get(request)

    def _cached(self, witness: ImageWitness) -> Vector | None:
        with self.source.store.read_connection() as conn:
            return self.reusable(conn, witness)

    def save(
        self,
        conn: Connection,
        witness: ImageWitness,
        row: InboxMessage,
        result: Vector | Recognition,
    ) -> bool:
        """Publish under the caller's lease without producing live work."""
        if isinstance(result, Recognition):
            return save_attachment_note(
                self.source.store.db_path,
                row.id,
                row.perception,
                int(witness.location.path),
                result.note,
                None,
                result.match,
                witness.digest,
                self.source.allows,
                connection=conn,
            )
        return bool(
            self.index
            and self.index.vector_space.save_history(conn, witness, row.perception, *result)
        )

    async def _vector(
        self, witness: ImageWitness, row: InboxMessage, data: bytes, mime: str, call: OrganCall
    ) -> Vector | Outcome:
        index = self.index
        assert index and witness.digest
        target = row.perception.attachments[int(witness.location.path)]
        if not target.is_emoji:
            prepared = await asyncio.to_thread(index._embedding_input, data, mime)
            if not prepared:
                return Outcome("failed", "invalid_image")
            data = prepared
        response = await call(
            OrganRequest(
                "image_embedding", "", embedding_inputs=(data,), purpose=CallPurpose.OPTIONAL
            )
        )
        space = response.metadata.get("embedding_space")
        if len(response.embeddings) != 1 or not isinstance(space, str):
            return Outcome("failed", "invalid_vector")
        proof = index.vector_space.proof(response.metadata, space, target, witness.digest)
        values = response.embeddings[0]
        norm = hypot(*values)
        if not proof or not norm or not isfinite(norm):
            return Outcome("failed", "invalid_vector")
        return tuple(x / norm for x in values), proof.route

    async def process(
        self, item: Claim, row: InboxMessage, debit: Debit
    ) -> Vector | Recognition | Outcome:
        """One bounded request. Each provider fallback needs a separate writer receipt."""
        witness = item.witness
        route = "image_embedding" if item.stage == "vector" else "vlm"
        blocked: Outcome | None = None
        sent = False

        async def admit() -> None:
            nonlocal blocked, sent
            if not blocked:
                blocked = await debit(item)
            if blocked:
                raise PermissionError("图片历史工作未获授权")
            sent = True

        async def call(request: OrganRequest) -> OrganResponse:
            assert self.call
            return await self.call(replace(request, admit_dispatch=admit))

        if item.stage == "vector":
            if not self.index:
                return Outcome("deferred", "no_route")
            if ready := await asyncio.to_thread(self._cached, witness):
                return ready
        else:
            if match := await asyncio.to_thread(self.exact, witness):
                return Recognition(InboxImageNote("vlm_exact", match.text), match)
        if not self.call or not self.routes(route):
            return Outcome("deferred", "no_route")
        try:
            data = await asyncio.to_thread(self.source.original, witness)
            if not data or not (mime := image_mime(data)):
                return Outcome("failed", "unavailable")
            if item.stage == "vector":
                result = await self._vector(witness, row, data, mime, call)
            else:
                text = (
                    await describe_ordinary_image(
                        call,
                        data,
                        mime,
                        image_max_side=self.vision.image_max_side,
                        image_compression_threshold_mb=self.vision.image_compression_threshold_mb,
                    )
                ).strip()
                result = (
                    Recognition(InboxImageNote("vlm_direct", text))
                    if text
                    else Outcome("failed", "empty_description")
                )
        except CallRejectedError:
            return Outcome("deferred", "budget")
        except (OrganCallError, PermissionError, TimeoutError):
            return blocked or Outcome("deferred", "provider_error" if sent else "no_route")
        except (OSError, ValueError):
            return Outcome("failed", "invalid_image")
        if blocked or isinstance(result, Outcome):
            return blocked or result
        return result if sent else Outcome("failed", "unverified_dispatch")
