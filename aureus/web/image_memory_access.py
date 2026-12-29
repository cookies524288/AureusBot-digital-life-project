"""Resolve opaque selections under current grants and forward writes to the existing owner."""

import asyncio
import hmac
import json
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from secrets import token_bytes
from sqlite3 import Connection
from threading import Lock

from fastapi import HTTPException

from aureus.heartbeat.image_history import ImageHistory
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.memory.history_jobs import HistoryAction
from aureus.memory.image_history import (
    ImageHistoryJob,
    ImageHistoryPreview,
    ImageHistoryRequest,
    ImageLimits,
)
from aureus.memory.image_maintenance import ChangeReceipt, Impact
from aureus.memory.image_occurrences import get_occurrence
from aureus.memory.image_work_review import ImageWorkEntry
from aureus.memory.summary_protocol import SummaryScope
from aureus.memory.summary_work import StaleWorkError
from aureus.web import image_memory_contracts as contracts
from aureus.web.image_memory_catalog import ImageCatalog
from aureus.web.memory_history_api import ConversationChoice, HistoryAccess


class ImageReferences:
    """Retain only opaque work keys and local identifiers. Never cache original bytes or text."""

    def __init__(self) -> None:
        self.secret = token_bytes(32)
        self._records: OrderedDict[str, tuple[str, str, str]] = OrderedDict()
        self._lock = Lock()

    def issue(self, authority: str, kind: str, key: str) -> str:
        """Bind the public key to its exact purpose and authenticated operator."""
        value = (authority, kind, key)
        handle = hmac.digest(self.secret, json.dumps(value).encode(), "sha256").hex()
        if kind in ("owner", "sender"):
            # Selector options are compared against freshly authorized choices.
            return handle
        with self._lock:
            self._records[handle] = value
            self._records.move_to_end(handle)
            if len(self._records) > 16384:
                self._records.popitem(last=False)
        return handle

    def resolve(self, authority: str, kind: str, handle: str) -> str:
        """A match never replaces a fresh lookup of the underlying original."""
        with self._lock:
            bound, domain, key = self._records[handle]
        if authority != bound or domain != kind:
            raise KeyError(handle)
        return key


@dataclass(frozen=True, slots=True)
class ImageMemoryAccess:
    """One server's read policy and writer-backed image service."""

    history: ImageHistory | None
    controls: HistoryAccess
    active_session: Callable[[str], bool]
    private: Callable[[], bool]
    references: ImageReferences = field(default_factory=ImageReferences)


class ImageSession:
    """Scope every request to its current role, including changes made during paging."""

    def __init__(self, access: ImageMemoryAccess, history: ImageHistory, token: str) -> None:
        self.access = access
        self.history = history
        self.source = history.worker.source
        self.token = token
        self.private = access.private()
        self.authority = hmac.digest(
            access.references.secret, json.dumps((token, self.private)).encode(), "sha256"
        ).hex()

    def check_session(self) -> None:
        """Read-only session checks also run at the writer and after long scans."""
        if not self.access.active_session(self.token):
            raise HTTPException(401, "登录已失效，请重新登录。")
        if self.private != self.access.private():
            raise StaleWorkError("管理权限已变化")

    def allows(self, scope: SummaryScope) -> bool:
        """Apply deployment grants to Inbox and installation visibility to imports."""
        owner, visibility = scope
        if owner.startswith(("maibot:", "package:")):
            return visibility == "public" or (visibility == "user_only" and self.private)
        return self.access.controls.allows(scope) and self.source.allows(
            ConversationKey.from_scope_key(owner)
        )

    def authorize(self, scope: SummaryScope) -> bool:
        """Recheck sign-out through staging and publication."""
        self.check_session()
        return self.allows(scope)

    def issue(self, kind: str, value: str | int) -> str:
        """Keep the same visible handle while paging a session."""
        return self.access.references.issue(self.authority, kind, str(value))

    def resolve(self, kind: str, handle: str) -> str:
        """A stale or foreign handle does not disclose whether its source exists."""
        return self.access.references.resolve(self.authority, kind, handle)

    @contextmanager
    def reader(self) -> Iterator[Connection]:
        """Keep the entire review on a worker thread and a consistent snapshot."""
        self.check_session()
        with self.history.store.read_connection() as conn:
            conn.execute("BEGIN")
            yield conn

    def items(self, query: contracts.ImageMemoryFilters) -> contracts.ImageMemoryPage:
        """Filter and count only current appearances."""
        with self.reader() as conn:
            return ImageCatalog(self, conn).items(query)

    def detail(self, ref: str, query: contracts.ImageMemorySection) -> contracts.ImageMemoryDetail:
        """Use the same grants as the listing, including previous versions."""
        with self.reader() as conn:
            return ImageCatalog(self, conn).detail(ref, query)

    def thumbnail(self, handle: str) -> bytes:
        """Recheck the selected encounter after reading the exact local bytes."""
        key = self.resolve("thumbnail", handle)
        identifier, revision = map(int, key.split(":"))
        with self.reader() as conn:
            ref = get_occurrence(conn, identifier)
            if (
                not ref
                or ref.state != "active"
                or ref.revision != revision
                or not ImageCatalog(self, conn).visible(ref)
            ):
                raise KeyError(handle)
        data = self.source.original(ref.witness, management=True)
        with self.reader() as conn:
            if (
                not data
                or get_occurrence(conn, identifier) != ref
                or not ImageCatalog(self, conn).visible(ref)
            ):
                raise KeyError(handle)
        return data

    async def edit(self, body: contracts.ImageMemoryEdit) -> contracts.ImageMemoryEdited:
        """Check the selected version inside the owner transaction."""
        return await self.history.update(lambda conn: ImageCatalog(self, conn).edit(body))

    def preview(self, body: contracts.ImageMemoryChange) -> Impact:
        """Previewing is a read-only operation."""
        with self.reader() as conn:
            return ImageCatalog(self, conn).preview(body)

    async def apply(self, body: contracts.ImageMemoryApply) -> ChangeReceipt:
        """Freshly resolve every selected child before changing the first one."""
        return await self.history.update(lambda conn: ImageCatalog(self, conn).apply(body))

    def _choices(self) -> tuple[dict[str, SummaryScope], dict[str, str]]:
        choices = {}
        owners = {}
        with self.reader() as conn:
            for key, visibility in self.history.store.summary_queries.summary_scopes(
                connection=conn
            ):
                scope = key.language_scope_key(), str(visibility)
                if self.allows(scope) and self.source.learns(key):
                    choices[self.access.controls.choice_key(scope, self.token)] = scope
            for (identifier,) in conn.execute(
                """SELECT id FROM memory_image_occurrences WHERE family IN ('maibot','package')
                   AND state IN ('active','pending') ORDER BY id"""
            ):
                ref = get_occurrence(conn, identifier)
                if not ref:
                    continue
                witness = ref.witness
                owner = witness.location.owner_key
                if self.allows((owner, witness.visibility)) and self.source.current(
                    witness, "management", connection=conn
                ):
                    owners[self.issue("owner", owner)] = owner
        return choices, owners

    def _entry(self, item: ImageWorkEntry) -> ImageWorkEntry:
        return replace(
            item,
            key=self.issue("work", item.key),
            job_key=self.issue("job", item.job_key) if item.job_key else None,
        )

    def _job(self, job: ImageHistoryJob) -> ImageHistoryJob:
        return replace(job, key=self.issue("job", job.key))

    def work(self, query: contracts.ImageMemoryWorkFilter) -> contracts.ImageMemoryProgress:
        """Remove inaccessible aggregate jobs before exposing their shared totals."""
        choices, owners = self._choices()
        controls = self.access.controls
        history = self.history
        page = history.work_page(self.authorize, **query.model_dump())
        jobs = history.image_history_jobs(self.authorize)
        end = query.offset + query.limit
        return {
            "items": [self._entry(row) for row in page.items],
            "total": page.total,
            "next_offset": end if end < page.total else None,
            "stages": page.stages,
            "oldest_due": page.oldest_due,
            "jobs": [self._job(job) for job in jobs],
            "conversations": controls.choices(tuple(choices.values()), self.token),
            "owners": [
                ConversationChoice(
                    key=key,
                    label=("迁移来源" if owner.startswith("maibot:") else "已安装包")
                    + " · "
                    + key[:6],
                )
                for key, owner in owners.items()
            ],
            "can_preview": history.worker.enabled,
            "can_start": history.worker.enabled,
            "routes": {
                name: history.media.routes(name)
                for name in ("image_embedding", "vlm", "summarizer")
            },
        }

    async def retry(self, key: str, body: contracts.ImageMemoryRetry) -> ImageWorkEntry:
        """Resume only an explicitly reviewed allowance."""
        entry = await self.history.resume_work(
            self.resolve("work", key), body.revision, body.remaining, self.authorize
        )
        return self._entry(entry)

    def preview_history(self, body: contracts.ImageMemoryHistorySelection) -> ImageHistoryPreview:
        """Only current choices may select a historical source."""
        if not self.history.worker.enabled:
            raise StaleWorkError("图片写入已关闭")
        choices, owners = self._choices()
        scope = choices[body.conversation] if body.conversation else None
        owner = owners[body.owner] if body.owner else None
        request = self.access.controls.request(
            body.mode, body.person, scope, body.from_date, body.before_date
        )
        selected = ImageHistoryRequest(
            request, body.tier, tuple(body.kinds), ImageLimits(**body.limits.model_dump()), owner
        )
        result = self.history.preview_image_history(selected, self.authorize)
        return replace(result, reference=self.issue("plan", result.reference))

    async def start(self, body: contracts.ImageMemoryHistoryStart) -> ImageHistoryJob:
        """Keep a text approval, another session or a previous tier from authorizing work."""
        await asyncio.to_thread(self.check_session)
        if not self.history.worker.enabled:
            raise StaleWorkError("图片写入已关闭")
        ref = self.resolve("plan", body.reference)
        result = await self.history.start_image_history(
            ref,
            body.confirmed_count,
            self.authorize,
            tier=body.tier,
            limits=ImageLimits(**body.limits.model_dump()),
            intent=body.intent,
        )
        return self._job(result)

    async def control(self, key: str, action: HistoryAction, revision: int) -> ImageHistoryJob:
        """Pause or cancel remains possible when acquisition has stopped."""
        if action == "resume" and not self.history.worker.enabled:
            raise StaleWorkError("图片写入已关闭")
        result = await self.history.control_image_history(
            self.resolve("job", key), action, revision, self.authorize
        )
        return self._job(result)
