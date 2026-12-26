"""Immutable review references over read-only, bounded historical source selections."""

import json
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
from sqlite3 import Connection
from threading import Lock
from uuid import uuid4

from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_jobs import (
    MAX_HISTORY_WINDOWS,
    HistoryBound,
    HistoryPreview,
    HistoryRequest,
    HistorySelection,
    HistorySelector,
)
from aureus.memory.summary_work import Partition, StaleWorkError, progress

_PREVIEW_TTL = timedelta(minutes=10)
_MAX_PREVIEWS = 32
_PAGE_SIZE = 20


@dataclass(frozen=True)
class ReviewedPlan:
    """Keep no raw text, original identifiers or candidate bodies between requests."""

    request: HistoryRequest
    preview: HistoryPreview
    digest: str
    expires: datetime
    size: int


class ReviewReferences:
    """A reference belongs to one live index. Restart always requires a fresh preview."""

    def __init__(self) -> None:
        self._plans: OrderedDict[str, ReviewedPlan] = OrderedDict()
        self._lock = Lock()
        self.confirmations = Lock()

    def remember(self, plan: ReviewedPlan) -> None:
        """Keep only bounded operator references, with no chat material."""
        with self._lock:
            self._plans[plan.preview.reference] = plan
            if len(self._plans) > _MAX_PREVIEWS:
                self._plans.popitem(last=False)

    def read(self, key: str, now: datetime, size: int) -> ReviewedPlan:
        """Require the exact window rule in effect at review time."""
        with self._lock:
            entry = self._plans.get(key)
            if entry and entry.expires > now and entry.size == size:
                return entry
        raise StaleWorkError("Expired history selection")

    def consume(self, key: str) -> None:
        """The durable job owns idempotent confirmation after activation."""
        with self._lock:
            self._plans.pop(key, None)


def _check(request: HistoryRequest, allows: ScopeCheck) -> None:
    filtered = any(
        f is not None for f in (request.person_id, request.scope, request.since, request.before)
    )
    if (
        request.mode not in ("selected", "all", "priority")
        or filtered != (request.mode == "selected")
        or any(f and f.tzinfo is None for f in (request.since, request.before))
        or (request.before and request.since and request.before <= request.since)
    ):
        raise ValueError("Invalid historical scope")
    if request.scope and not allows(request.scope):
        raise KeyError("Unknown historical scope")


def review(
    conn: Connection,
    selector: HistorySelector,
    request: HistoryRequest,
    allows: ScopeCheck,
    now: datetime,
    size: int,
    *,
    offset: int = 0,
    limit: int = _PAGE_SIZE,
    stage: Callable[[HistorySelection, int], None] | None = None,
) -> ReviewedPlan:
    """Version each selected revision and exact earlier context in a single read snapshot."""
    _check(request, allows)
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError("Invalid bounds page")
    fingerprint = sha256()
    fingerprint.update(json.dumps(asdict(request), default=datetime.isoformat).encode())
    windows = eligible = excluded = chars = 0
    bounds: dict[Partition, HistoryBound] = {}
    for page in selector(conn, request, allows, size):
        if len(page.windows) > MAX_HISTORY_WINDOWS:
            raise ValueError("Invalid preview page")
        for item in page.windows:
            p = item.partition
            if not allows(p.scope):
                raise KeyError("Unknown historical scope")
            previous = bounds.get(p)
            if (
                p.lane != "historical"
                or (request.scope and p.scope != request.scope)
                or not 1 <= len(item.refs) <= size
                or item.start < (previous.end if previous else progress(conn, p).resolved)
                or item.refs[0].sequence <= item.start
                or item.until > (item.through or item.until)
                or (item.through or item.until) > progress(conn, p).cutover
            ):
                raise StaleWorkError("Historical coverage changed")
            count = len(item.refs)
            eligible += count
            bounds[p] = (
                replace(previous, end=item.until, eligible=previous.eligible + count)
                if previous
                else HistoryBound(p.family, p.scope, item.refs[0].sequence - 1, item.until, count)
            )
        if page.windows and stage:
            stage(page, windows)
        fingerprint.update(json.dumps(asdict(page), separators=(",", ":")).encode())
        windows += len(page.windows)
        excluded += page.excluded
        chars += page.input_chars
    if not all(allows(p.scope) for p in bounds):
        raise StaleWorkError("Historical permissions changed")
    preview = HistoryPreview(
        uuid4().hex,
        request.mode,
        eligible,
        excluded,
        windows,
        tuple(bounds.values())[offset : offset + limit],
        len(bounds),
        chars,
    )
    return ReviewedPlan(request, preview, fingerprint.hexdigest(), now + _PREVIEW_TTL, size)
