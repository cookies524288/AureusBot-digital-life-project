"""Job and registered read-model projections for background inspection."""

from typing_extensions import TypedDict


class JobCounts(TypedDict):
    """All JobState counters, including zero counts."""

    queued: int
    running: int
    succeeded: int
    failed: int
    cancelled: int


class RunningJob(TypedDict):
    """Public queue fields without a job payload or lease owner."""

    id: int
    kind: str
    priority: int
    attempts: int
    lease_until: float | None


class ReadModelStatus(TypedDict):
    """Status of a registered model, including one awaiting its first build."""

    name: str
    version: int
    status: str
    built_at: str | None
    stale: bool
    error: str | None


class ReadModelSummary(TypedDict):
    """Build and failure totals across registered models."""

    count: int
    built_at: str | None
    stale: bool
    failed: int


class BackgroundStatusResponse(TypedDict):
    """Read-only queue and snapshot status."""

    queue: JobCounts
    queue_length: int
    failed_jobs: int
    running: list[RunningJob]
    read_models: list[ReadModelStatus]
    read_models_summary: ReadModelSummary
    last_build_at: str | None


class ReadModelResponse(TypedDict):
    """Each registered read model defines its own JSON data shape."""

    data: object
    built_at: str
    stale: bool
    version: int


class ReadModelPending(TypedDict):
    """No snapshot is available yet. Retry-After carries the delay."""

    detail: str
